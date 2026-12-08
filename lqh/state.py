"""Transactional local task state, validation, and gate rules."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile

from .repository import LqhError, changes, valid_anchor

TIERS = {"fast": (8000, 2400, 1), "standard": (22000, 6400, 1), "deep": (60000, 12000, 2)}
SCHEMA_VERSION = 1
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z")
HIGH_RISK = re.compile(
    r"(?:^|[/_.-])(auth|payment|billing|migration[s]?|permission[s]?|"
    r"keystore|signing|lockfile)(?=$|[/_.-])", re.IGNORECASE,
)


def identifier(value):
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise LqhError("IDs must use 1–64 ASCII letters, digits, underscores or hyphens")
    return value


def payload_file(path):
    with Path(path).open("rb") as source:
        raw = source.read(2_000_001)
    if len(raw) > 2_000_000:
        raise LqhError("Input exceeds 2 MB")
    return raw


def payload_text(path):
    return payload_file(path).decode("utf-8-sig")


def payload_json(path):
    return json.loads(payload_text(path))


def workspace(root, *, create=False):
    path = root / ".lqh"
    if path.is_symlink():
        raise LqhError(".lqh must be a local directory")
    if create:
        path.mkdir(exist_ok=True)
        ignore = path / ".gitignore"
        if not ignore.exists():
            ignore.write_text("*\n", encoding="utf-8")
    if not path.is_dir():
        raise LqhError("Run lqh init or lqh install first")
    return path


@contextmanager
def database(root, *, write=False):
    path = workspace(root) / "tasks.sqlite3"
    db = (sqlite3.connect(path, timeout=10) if write else
          sqlite3.connect(path.resolve().as_uri() + "?mode=ro", timeout=10, uri=True))
    try:
        if write:
            db.execute("BEGIN IMMEDIATE")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            raise LqhError(f"Task database schema {version} requires a newer QStack")
        if write and version == 0:
            db.execute("CREATE TABLE IF NOT EXISTS tasks (id TEXT PRIMARY KEY, body TEXT NOT NULL)")
            columns = {row[1]: (row[2].upper(), row[3], row[5])
                       for row in db.execute("PRAGMA table_info(tasks)")}
            if columns != {"id": ("TEXT", 0, 1), "body": ("TEXT", 1, 0)}:
                raise LqhError("Unrecognized legacy task database schema")
            db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        yield db
    finally:
        if db.in_transaction:
            db.rollback()
        db.close()


def init(root):
    workspace(root, create=True)
    with database(root, write=True) as db:
        db.commit()


def backup(root, destination):
    destination = Path(destination).absolute()
    if destination.exists():
        raise LqhError("Backup destination already exists")
    with database(root) as source, tempfile.TemporaryDirectory(
        prefix=".qstack-backup-", dir=destination.parent,
    ) as folder:
        temporary = Path(folder) / "tasks.sqlite3"
        target = sqlite3.connect(temporary)
        try:
            source.backup(target)
            version = target.execute("PRAGMA user_version").fetchone()[0]
        finally:
            target.close()
        os.link(temporary, destination)
    return {"file": str(destination), "schema": version}


def load(db, task_id):
    row = db.execute("SELECT body FROM tasks WHERE id = ?", (identifier(task_id),)).fetchone()
    if row is None:
        raise LqhError(f"Unknown task {task_id}")
    return json.loads(row[0])


def create(db, task):
    try:
        db.execute("INSERT INTO tasks VALUES (?, ?)", (task["id"], json.dumps(task)))
        db.commit()
    except sqlite3.IntegrityError:
        raise LqhError(f'Task {task["id"]} already exists. Use lqh resume') from None


def save(db, task):
    db.execute("UPDATE tasks SET body = ? WHERE id = ?", (json.dumps(task), task["id"]))
    db.commit()


def require_text(record, field):
    value = record.get(field) if isinstance(record, dict) else None
    if not isinstance(value, str) or not value.strip():
        raise LqhError(f"Missing text field {field}")
    return value.strip()


def contract(raw):
    if not isinstance(raw, dict):
        raise LqhError("Contract must be a JSON object")
    checks = raw.get("checks")
    if not isinstance(checks, dict) or not checks:
        raise LqhError("Declare at least one executable check in checks")
    for name, argv in checks.items():
        identifier(name)
        if (not isinstance(argv, list) or not argv
                or any(not isinstance(arg, str) or "\x00" in arg for arg in argv)
                or not argv[0].strip()):
            raise LqhError(f"Check {name} must contain an executable and arguments as a JSON array")
    criteria = raw.get("criteria")
    if not isinstance(criteria, list) or not criteria:
        raise LqhError("Declare at least one acceptance criterion")
    normalized = []
    seen = set()
    for criterion in criteria:
        require_text(criterion, "behavior")
        ids = criterion.get("checks")
        ac_id = identifier(criterion.get("id"))
        if ac_id in seen or not isinstance(ids, list) or not ids or any(
            not isinstance(name, str) or name not in checks for name in ids
        ):
            raise LqhError(f"Criterion {ac_id} needs a unique ID and at least one declared check")
        seen.add(ac_id)
        normalized.append({
            "id": ac_id, "behavior": criterion["behavior"].strip(),
            "source": require_text(criterion, "source"), "checks": ids,
        })
    risk = raw.get("risk", "normal")
    if risk not in ("normal", "high"):
        raise LqhError("Contract risk must be normal or high")
    return {"goal": require_text(raw, "goal"), "criteria": normalized,
            "checks": checks, "risk": risk}


def tier_for(task, files):
    tracked_lines = sum((item["added"] or 0) + (item["removed"] or 0) for item in files)
    tier = "fast"
    if len(files) > 3 or tracked_lines > 120:
        tier = "standard"
    if (len(files) > 12 or tracked_lines > 450 or any(
        item["added"] is None or HIGH_RISK.search(item["path"]) for item in files
    ) or (task["contract"] and task["contract"]["risk"] == "high")):
        tier = "deep"
    floor = task["tier"]
    return max((floor, tier), key=lambda name: TIERS[name][0])


def review_record(raw, task, root, target, files):
    reviewer = require_text(raw, "reviewer")
    if reviewer.casefold() == task["author"].casefold():
        raise LqhError("Use a separate review session with a reviewer ID distinct from the author ID")
    if raw.get("fingerprint") != target["fingerprint"]:
        raise LqhError("Review fingerprint is stale. Capture current context and review the new diff")
    coverage = raw.get("coverage")
    expected = {item["id"] for item in task["contract"]["criteria"]}
    if not isinstance(coverage, dict) or coverage.keys() != expected:
        raise LqhError("Review must address all acceptance criterion IDs in coverage")
    for ac_id in expected:
        item = coverage[ac_id]
        require_text(item, "evidence")
        if item.get("status") not in ("covered", "gap"):
            raise LqhError(f"Coverage for {ac_id} must be covered or gap")
    findings = raw.get("findings")
    if not isinstance(findings, list):
        raise LqhError("findings must be a list")
    changed_paths = {item["path"]: item for item in files}
    ids = set()
    normalized = []
    for finding in findings:
        finding_id = identifier(require_text(finding, "id"))
        severity = finding.get("severity")
        require_text(finding, "path")
        path = finding["path"]
        line = finding.get("line")
        side = finding.get("side", "after")
        if finding_id in ids or severity not in ("blocker", "note"):
            raise LqhError(f"Duplicate finding ID or invalid severity for {finding_id}")
        file = changed_paths.get(path)
        if (not file or file["added"] is None or type(line) is not int or line < 1
                or side not in ("before", "after") or not valid_anchor(root, target, path, side, line)):
            raise LqhError(f"Finding {finding_id} must cite a changed line on the selected side of the diff")
        ids.add(finding_id)
        normalized.append({
            "id": finding_id, "severity": severity, "path": path, "line": line,
            "side": side, **{
                key: require_text(finding, key) for key in ("trigger", "impact", "evidence")
            },
        })
    return {
        "reviewer": reviewer, "fingerprint": target["fingerprint"], "coverage": coverage,
        "findings": normalized, "scope": require_text(raw, "scope"),
    }


def gate_status(task, target, files):
    tier = tier_for(task, files)
    budget, context_bytes, reviewers = TIERS[tier]
    key = target["fingerprint"]
    evidence = task["evidence"].get(key, {})
    reviews = evidence.get("reviews", {})
    checks = evidence.get("checks", {})
    dismissals = evidence.get("dismissals", {})
    blockers = [
        {"reviewer": report["reviewer"], **finding}
        for report in reviews.values() for finding in report["findings"]
        if finding["severity"] == "blocker"
        and finding["id"] not in dismissals.get(report["reviewer"].casefold(), {})
    ]
    missing = []
    if not task["contract"]:
        missing.append("acceptance contract")
    if not files:
        missing.append("candidate diff")
    if task["contract"]:
        for name in task["contract"]["checks"]:
            result = checks.get(name)
            if not result or result["exit_code"] != 0:
                missing.append(f"passing check {name}")
    complete_reviews = sum(
        all(item["status"] == "covered" for item in report["coverage"].values())
        for report in reviews.values()
    )
    if complete_reviews < reviewers:
        missing.append(f"{reviewers} complete review(s) from distinct reviewer IDs")
    if blockers:
        missing.append("unresolved blocking findings")
    reported_tokens = sum(item["tokens"] for item in task["usage"].values())
    if not task["contract"]:
        phase = "investigate"
    elif not files:
        phase = "implement" if "design" in task["checkpoints"] else "design"
    elif blockers:
        phase = "fix"
    elif missing:
        phase = "review-and-verify"
    else:
        phase = "ready"
    return {
        "phase": phase,
        "status": "PASS" if not missing else "BLOCKED" if blockers else "PENDING",
        "missing": missing, "blockers": blockers,
        "checks": checks, "reviewer_ids": [review["reviewer"] for review in reviews.values()],
        "tier": tier, "budget_target_tokens": budget, "context_limit_bytes": context_bytes,
        "reported_tokens": reported_tokens, "budget_target_reached": reported_tokens >= budget,
        "dismissals": dismissals,
        "token_reporting": "manual, may be incomplete",
    }


def evidence_for(task, target):
    return task["evidence"].setdefault(target["fingerprint"], {"checks": {}, "reviews": {}, "dismissals": {}})


def current_status(root, task, target):
    return {"task": task["id"], "target": target,
            **gate_status(task, target, changes(root, target))}
