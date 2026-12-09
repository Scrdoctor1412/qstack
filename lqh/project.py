"""Read project policy from the pinned candidate and maintain shared knowledge."""
from fnmatch import fnmatchcase
import hashlib
import json
from functools import lru_cache
import re

from .repository import LqhError, git

FILES = {
    "rules.md": "# Project rules\n",
    "invariants.md": "# Invariants\n\n<!-- State the behavior, check and expected result. -->\n",
    "known-issues.md": "# Known issues\n\n<!-- Entries start with `- ID:`. Include location, status and check. -->\n",
    "legacy.md": "# Legacy behavior to preserve\n",
    "evidence.md": "# Evidence rules\n",
}
DEFAULTS = {"generated_paths": [], "high_risk_paths": [], "check_timeouts": {},
            "knowledge_budget_bytes": 4000}
ISSUE = re.compile(r"^\s*-\s+([A-Za-z0-9][A-Za-z0-9_-]{0,63}):", re.MULTILINE)


def safe_path(path):
    if (not isinstance(path, str) or not path or "\\" in path or "\x00" in path
            or path.startswith("/") or ":" in path or any(
                part in ("", ".", "..") or part.casefold() == ".git" for part in path.split("/")
            )):
        raise LqhError(f"Expected a repository-relative path: {path!r}")
    return path


def patterns(raw):
    if not isinstance(raw, list) or len(raw) != len(set(item for item in raw if isinstance(item, str))):
        raise LqhError("Expected unique repository-relative paths or glob patterns")
    return [safe_path(path) for path in raw]


def matches(path, rules):
    parts = tuple(path.split("/"))

    @lru_cache(maxsize=4096)
    def match(tail, rule):
        if not rule:
            return not tail
        if rule[0] == "**":
            return match(tail, rule[1:]) or bool(tail and match(tail[1:], rule))
        return bool(tail and fnmatchcase(tail[0], rule[0]) and match(tail[1:], rule[1:]))

    return any(match(parts, tuple(rule.split("/"))) for rule in rules)


def workspace_file(root, relative):
    path = root / safe_path(relative)
    for parent in (path, *path.parents):
        if parent == root:
            break
        if parent.is_symlink():
            raise LqhError(f"Symlink not allowed for {relative}")
    return path


def blob(root, tree, path, *, limit=2_000_000):
    safe_path(path)
    entry = git(root, "ls-tree", "-z", tree, "--", path)
    if not entry:
        return None
    meta, _, _ = entry.partition(b"\t")
    mode, _, oid = meta.split(b" ", 2)
    if mode not in (b"100644", b"100755"):
        raise LqhError(f"Expected a regular Git file: {path}")
    oid = oid.decode("ascii")
    if int(git(root, "cat-file", "-s", oid)) > limit:
        raise LqhError(f"Git file exceeds the size limit: {path}")
    return git(root, "cat-file", "blob", oid)


def snapshot(root, tree):
    policy = dict(DEFAULTS)
    directory = git(root, "ls-tree", "-z", tree, "--", ".qstack")
    if not directory:
        return policy, None
    if not directory.startswith(b"040000 tree "):
        raise LqhError(".qstack must be a directory")
    raw = blob(root, tree, ".qstack/config.json", limit=100_000)
    if raw is not None:
        config = json.loads(raw)
        if not isinstance(config, dict):
            raise LqhError(".qstack/config.json must contain an object")
        for key in ("generated_paths", "high_risk_paths"):
            policy[key] = patterns(config.get(key, []))
        timeouts = config.get("check_timeouts", {})
        if not isinstance(timeouts, dict) or any(type(n) is not int or n <= 0 for n in timeouts.values()):
            raise LqhError("check_timeouts must map check names to positive seconds")
        policy["check_timeouts"] = timeouts
        budget = config.get("knowledge_budget_bytes", 4000)
        if type(budget) is not int or not 0 <= budget <= 12_000:
            raise LqhError("knowledge_budget_bytes must be between 0 and 12000")
        policy["knowledge_budget_bytes"] = budget
    known = blob(root, tree, ".qstack/knowledge/known-issues.md", limit=100_000)
    if known is not None:
        policy["known_issue_ids"] = sorted(set(ISSUE.findall(known.decode("utf-8"))))
    return policy, hashlib.sha256(directory).hexdigest()


def knowledge(root, tree, budget):
    parts = []
    for filename in FILES:
        raw = blob(root, tree, f".qstack/knowledge/{filename}", limit=100_000)
        if raw is None:
            continue
        part = f"\n--- {filename} ---\n".encode() + raw
        if not budget:
            break
        parts.append(part[:budget].decode("utf-8", errors="ignore"))
        budget -= min(budget, len(part))
    return "".join(parts)


def initialize(root):
    templates = {".qstack/config.json": json.dumps(DEFAULTS, indent=2) + "\n",
                 **{f".qstack/knowledge/{name}": contents for name, contents in FILES.items()}}
    created = []
    for relative, content in templates.items():
        path = workspace_file(root, relative)
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with path.open("x", encoding="utf-8") as stream:
                stream.write(content)
        except FileExistsError:
            if not path.is_file():
                raise LqhError(f"Expected a regular file: {relative}")
        else:
            created.append(relative)
    return created
