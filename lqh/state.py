"""Transactional local task state, validation, and gate rules."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile

from . import evidence as proof, project
from .repository import LqhError, changes, valid_anchor

TIERS = {"fast": (8000, 2400, 1), "standard": (22000, 6400, 1), "deep": (60000, 12000, 2)}
SCHEMA_VERSION = 2
PROMPT_LIMITS = {"fast": 16_000, "standard": 24_000, "deep": 40_000}
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z")
HIGH_RISK = re.compile(
    r"(?:^|[/_.-])(auth|payment|billing|migration[s]?|permission[s]?|"
    r"keystore|signing|lockfile|pubspec\.lock)(?=$|[/_.-])", re.IGNORECASE,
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
        if write and version < SCHEMA_VERSION:
            if version == 0:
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
        item = {"id": ac_id, "behavior": criterion["behavior"].strip(),
                "source": require_text(criterion, "source"), "checks": ids}
        normalized.append(item)
    risk = raw.get("risk", "normal")
    if risk not in ("normal", "high"):
        raise LqhError("Contract risk must be normal or high")
    result = {"goal": require_text(raw, "goal"), "criteria": normalized,
              "checks": checks, "risk": risk}
    if "kind" in raw:
        if raw["kind"] not in ("bug", "feature", "migration", "refactor"):
            raise LqhError("Contract kind must be bug, feature, migration or refactor")
        result["kind"] = raw["kind"]
    return result


def tier_for(task, files, policy=None):
    policy = policy or project.DEFAULTS
    counted = [item for item in files if not project.matches(item["path"], policy["generated_paths"])]
    tracked_lines = sum((item["added"] or 0) + (item["removed"] or 0) for item in counted)
    tier = "fast"
    if len(counted) > 3 or tracked_lines > 120:
        tier = "standard"
    if (len(counted) > 12 or tracked_lines > 450 or any(
        item["added"] is None or HIGH_RISK.search(item["path"])
        or project.matches(item["path"], policy["high_risk_paths"]) for item in files
    ) or (task["contract"] and task["contract"]["risk"] == "high")):
        tier = "deep"
    return max((task["tier"], tier), key=lambda name: TIERS[name][0])


def check_coverage(task, target, criterion, item):
    detail = require_text(item, "evidence")
    entry = {"status": item.get("status"), "evidence": detail}
    if entry["status"] not in ("covered", "covered-by-reasoning", "gap"):
        raise LqhError("Coverage status must be covered, covered-by-reasoning or gap")
    if entry["status"] == "covered":
        check = item.get("check")
        conditions = task["evidence"].get(target["fingerprint"], {})
        if check not in criterion["checks"] or conditions.get("checks", {}).get(check, {}).get("exit_code") != 0:
            raise LqhError(f"Criterion {criterion['id']} needs a passing declared check on this fingerprint")
        entry.update(check=check, evidence_level=proof.level(item.get("evidence_level"), 4))
    elif "evidence_level" in item:
        entry["evidence_level"] = proof.level(item["evidence_level"])
    return entry


def lens_records(raw, *, migration=False):
    if not isinstance(raw, dict) or set(raw) - set(proof.LENSES):
        raise LqhError("Lenses must be an object keyed by V1–V8")
    result = {}
    for name, item in raw.items():
        detail = require_text(item, "evidence")
        status = item.get("status")
        if status not in ("checked", "not-applicable", "gap"):
            raise LqhError(f"Invalid lens status for {name}")
        if migration and name == "V1" and status == "not-applicable":
            raise LqhError("V1 applies to migrations")
        result[name] = {"status": status, "evidence": detail}
    return result


def issue_records(raw, policy):
    if not isinstance(raw, dict) or set(raw) - set(policy.get("known_issue_ids", [])):
        raise LqhError("known_issues must be keyed by project known-issue IDs")
    result = {}
    for name, item in raw.items():
        status = require_text(item, "status")
        if status not in ("still-present", "fixed", "not-affected"):
            raise LqhError(f"Invalid known issue status for {name}")
        result[name] = {"status": status, "evidence_level": proof.level(item.get("evidence_level")),
                        "evidence": require_text(item, "evidence")}
        result[name].update(artifact_fields(item, result[name]["evidence_level"]))
    return result


def artifact_fields(record, grade):
    fields = {}
    if grade >= 4 or record.get("artifact") is not None:
        fields["artifact"] = proof.artifact(record.get("artifact"))
    if grade == 5:
        build = require_text(record, "build_hash")
        if not proof.BUILD_HASH.fullmatch(build):
            raise LqhError("Device evidence at level 5 requires a lowercase SHA-256 build hash")
        fields["build_hash"] = build
    return fields


def changed_anchor(root, target, files, path, side, line):
    return (path in files and files[path]["added"] is not None
            and valid_anchor(root, target, path, side, line))


def finding_record(root, target, files, finding, ids):
    finding_id = identifier(require_text(finding, "id"))
    path = project.safe_path(require_text(finding, "path"))
    side, line = finding.get("side", "after"), finding.get("line")
    if finding_id in ids or side not in ("before", "after") or type(line) is not int or line < 1:
        raise LqhError(f"Duplicate finding ID or invalid anchor for {finding_id}")
    ids.add(finding_id)
    anchor = finding.get("anchor", "changed")
    if anchor == "changed":
        if not changed_anchor(root, target, files, path, side, line):
            raise LqhError(f"Finding {finding_id} must cite a changed line on the selected side of the diff")
        related = None
    elif anchor == "context":
        related_raw = finding.get("related")
        if not isinstance(related_raw, dict):
            raise LqhError("Context findings must explain a related changed line")
        other_path = project.safe_path(require_text(related_raw, "path"))
        other_line = related_raw.get("line")
        other_side = related_raw.get("side", "after")
        explanation = require_text(related_raw, "reason")
        data = project.blob(root, target["tree"], path)
        if (side != "after" or path in files or not data or b"\x00" in data
                or line > len(data.splitlines()) or type(other_line) is not int or other_line < 1
                or other_side not in ("before", "after")
                or not changed_anchor(root, target, files, other_path, other_side, other_line)):
            raise LqhError("Context anchor needs an unchanged candidate line and a valid related changed line")
        related = {"path": other_path, "line": other_line, "side": other_side, "reason": explanation}
    else:
        raise LqhError("Anchor must be changed or context")
    status = finding.get("state")
    severity = finding.get("severity")
    if status not in ("proven", "suspected", "note") or severity not in ("blocker", "note"):
        raise LqhError("Finding needs a valid severity and state")
    if (severity == "note") != (status == "note"):
        raise LqhError("Only blocking findings may be proven or suspected")
    minimum = {"proven": 3, "suspected": 2, "note": 1}[status]
    grade = proof.level(finding.get("evidence_level"), minimum)
    result = {"id": finding_id, "severity": severity, "state": status, "path": path,
              "line": line, "side": side, "anchor": anchor, "evidence_level": grade,
              **{key: require_text(finding, key) for key in ("trigger", "impact", "evidence")}}
    result.update(artifact_fields(finding, grade))
    if related:
        result["related"] = related
    return result


def review_record(raw, task, root, target, files):
    reviewer = require_text(raw, "reviewer")
    if reviewer.casefold() == task["author"].casefold():
        raise LqhError("Use a separate review session with a reviewer ID distinct from the author ID")
    if raw.get("fingerprint") != target["fingerprint"]:
        raise LqhError("Review fingerprint is stale. Capture current context and review the new diff")
    if raw.get("schema", 2) != 2:
        raise LqhError("New reviews require schema 2")
    provider = require_text(raw, "provider")
    if provider not in proof.PROVIDERS:
        raise LqhError("Choose a supported review provider")
    model = require_text(raw, "model")
    coverage = raw.get("coverage")
    expected = {item["id"]: item for item in task["contract"]["criteria"]}
    if not isinstance(coverage, dict) or coverage.keys() != expected.keys():
        raise LqhError("Review must address all acceptance criterion IDs in coverage")
    findings = raw.get("findings")
    if not isinstance(findings, list):
        raise LqhError("findings must be a list")
    changed = {item["path"]: item for item in files}
    seen = set()
    return {
        "schema": 2, "reviewer": reviewer, "provider": provider, "model": model,
        "fingerprint": target["fingerprint"], "scope": require_text(raw, "scope"),
        "coverage": {key: check_coverage(task, target, criterion, coverage[key])
                     for key, criterion in expected.items()},
        "findings": [finding_record(root, target, changed, item, seen) for item in findings],
        "lenses": lens_records(raw.get("lenses", {}), migration=task["contract"].get("kind") == "migration"),
        "known_issues": issue_records(raw.get("known_issues", {}), target.get("policy", {})),
    }


def legacy_review(report):
    if report.get("schema") == 2:
        return report
    return {**report,
            "coverage": {key: {**item, "status": "covered-by-reasoning" if item["status"] == "covered"
                               else item["status"]} for key, item in report["coverage"].items()},
            "findings": [{**item, "state": "proven" if item["severity"] == "blocker" else "note",
                          "anchor": "changed", "evidence_level": 2}
                         for item in report["findings"]]}


def review_complete(report, tier, contract, checks, policy):
    for item in report["coverage"].values():
        status = item["status"]
        if status == "gap" or (tier == "deep" and status != "covered"):
            return False
        if status == "covered" and checks.get(item["check"], {}).get("exit_code") != 0:
            return False
    required = LENSES_BY_TIER[tier] if report.get("schema") == 2 or tier == "deep" else ()
    if contract.get("kind") == "migration":
        required = (*required, "V1")
    for name in required:
        status = report.get("lenses", {}).get(name, {}).get("status")
        if status not in ("checked", "not-applicable") or (name == "V1" and
                contract.get("kind") == "migration" and status != "checked"):
            return False
    known = report.get("known_issues", {})
    return tier != "deep" or (set(known) == set(policy.get("known_issue_ids", []))
                              and all("artifact" not in item or proof.artifact_valid(item["artifact"])
                                      for item in known.values()))


LENSES_BY_TIER = {"fast": (), "standard": proof.STANDARD_LENSES, "deep": proof.LENSES}


def gate_status(task, target, files):
    policy = target.get("policy", project.DEFAULTS)
    contract = task["contract"] or {}
    tier = tier_for(task, files, policy)
    budget, context_bytes, reviewers = TIERS[tier]
    key = target["fingerprint"]
    evidence = task["evidence"].get(key, {})
    reviews = [legacy_review(report) for report in evidence.get("reviews", {}).values()]
    checks = evidence.get("checks", {})
    dismissals = evidence.get("dismissals", {})
    unresolved = []
    for report in reviews:
        for finding in report["findings"]:
            decision = dismissals.get(report["reviewer"].casefold(), {}).get(finding["id"])
            if finding["state"] != "note" and not (decision and (
                "artifact" not in decision or proof.artifact_valid(decision["artifact"])
            )):
                unresolved.append({"reviewer": report["reviewer"], **finding})
    blockers = [item for item in unresolved if item["state"] == "proven"
                and ("artifact" not in item or proof.artifact_valid(item["artifact"]))]
    suspected = [item for item in unresolved if item not in blockers]
    missing = []
    if not contract:
        missing.append("acceptance contract")
    if not files:
        missing.append("candidate diff")
    for name in contract.get("checks", {}):
        if checks.get(name, {}).get("exit_code") != 0:
            missing.append(f"passing check {name}")
    complete = [report for report in reviews
                if review_complete(report, tier, contract, checks, policy)]
    if len(complete) < reviewers:
        missing.append(f"{reviewers} complete review(s) from distinct reviewer IDs")
    if needs_fix_checkpoint(task, target):
        missing.append("implementation checkpoint for revised candidate (V2, V5, V6)")
    if blockers:
        missing.append("unresolved blocking findings")
    if suspected:
        missing.append("suspected findings need verification")
    reported_tokens = sum(item["tokens"] for item in task["usage"].values())
    if not contract:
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
        "missing": missing, "blockers": blockers, "suspected": suspected,
        "checks": checks, "reviewer_ids": [entry["reviewer"] for entry in reviews],
        "coverage_by_reasoning": {report["reviewer"]: [key for key, item in report["coverage"].items()
                                  if item["status"] == "covered-by-reasoning"] for report in reviews},
        "tier": tier, "budget_target_tokens": budget, "context_limit_bytes": context_bytes,
        "reported_tokens": reported_tokens, "budget_target_reached": reported_tokens >= budget,
        "dismissals": dismissals,
        "token_reporting": "manual, may be incomplete",
    }




def needs_fix_checkpoint(task, target):
    key = target["fingerprint"]
    reviewed_before = any(previous != key and evidence.get("reviews")
                          for previous, evidence in task["evidence"].items())
    checkpoint = task["checkpoints"].get("implementation", {})
    return reviewed_before and checkpoint.get("fingerprint") != key


def evidence_for(task, target):
    return task["evidence"].setdefault(target["fingerprint"], {"checks": {}, "reviews": {}, "dismissals": {}})


def current_status(root, task, target):
    return {"task": task["id"], "target": target,
            **gate_status(task, target, changes(root, target))}
