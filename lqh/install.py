"""Install portable project adapters without replacing existing files."""
from hashlib import sha256
from importlib.resources import files
import os
from pathlib import Path
import tempfile

from . import state
from .repository import LqhError

PROVIDERS = {
    "codex": ".agents/skills",
    "antigravity": ".agents/skills",
    "claude": ".claude/skills",
}
ENTRYPOINTS = {
    "lqh-investigate": ("Investigate a Redmine ticket or local issue and prepare its acceptance contract.", "investigate"),
    "lqh-design": ("Design the smallest implementation that satisfies a Lean Quality Harness contract.", "design"),
    "lqh-implement": ("Implement a contracted Lean Quality Harness ticket and prepare checks and handoff.", "implement"),
    "lqh-review": ("Review a Lean Quality Harness candidate independently and record evidence-backed findings.", "review"),
    "lqh-verify": ("Run declared checks and inspect the Lean Quality Harness merge gate.", "verify"),
    "lqh-verify-app": ("Run a declared check on an Android or Flutter device and record evidence.", "verify-app"),
    "lqh-learn": ("Record a proposed lesson from a completed Lean Quality Harness task.", "learn"),
}

# Shipped playbooks can be upgraded. User-edited content is preserved.
PREVIOUS_PLAYBOOKS = {
    "design.md": "03d9af1d067fbba71ac0e01bb9f947b7a8ba84680471a0092970db91023cd7fa",
    "implement.md": "3f79abada8d9b98af8d76657bce6b88c63bf89c701d8b2ea12d182f07f777df7",
    "investigate.md": "7c3121b852d446c3075645cd95a5a14f91f298b0c31be05551f8b3dfcbdf30e3",
    "learn.md": "e23895f2dcced212387203a2d2c7bae2cc14124a33b6ef703eebf989442e334b",
    "review.md": ("265d8786ef8fba83ceb724a45062faed8419372dd0efe45e42e8292116aa0012",
                  "7d8bc2fb2997312eab41f36137a6849e52bef5946ba253eeca460eb9914cd09d",
                  "ad7eda7655d117726ff25e0d9e3cc671381c848192cb5aa8eb678371ddadbfc8"),
    "verify.md": "5ced6e514a6854974e26c25414a0bdc5c684b8748ed857d00ba97feca140061d",
}


def update_playbook(path, before, content):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as pending:
        temporary = Path(pending.name)
        pending.write(content)
    try:
        if path.is_symlink() or not path.is_file() or path.read_bytes() != before:
            raise LqhError(f"Adapter already has different content: {path}")
        temporary.chmod(path.stat().st_mode)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def install(root, provider):
    scopes = set(PROVIDERS.values()) if provider == "all" else {PROVIDERS[provider]}
    resources = files("lqh").joinpath("playbook")
    targets = {
        root / scope / name / "SKILL.md": (
            f"---\nname: {name}\ndescription: {description}\n"
            + ("disable-model-invocation: true\n" if scope == ".claude/skills" else "")
            + f"---\n\nRead `.lqh/playbook/{fragment}.md` from the repository root "
            "and apply it to the task ID given by the user. "
            "For a shell without `lqh` on PATH, try `python -m lqh`.\n"
        )
        for scope in scopes for name, (description, fragment) in ENTRYPOINTS.items()
    }
    for resource in resources.iterdir():
        if resource.name.endswith(".md"):
            targets[root / ".lqh" / "playbook" / resource.name] = resource.read_text("utf-8")
    upgrades = {}
    for path, content in targets.items():
        relative = path.relative_to(root)
        for component in (relative, *relative.parents):
            if (root / component).is_symlink():
                raise LqhError(f"Adapter path contains a symlink: {component}")
        if path.exists():
            if not path.is_file():
                raise LqhError(f"Adapter already has different content: {relative}")
            before = path.read_bytes()
            if before == content.encode("utf-8"):
                continue
            previous = PREVIOUS_PLAYBOOKS.get(path.name) if relative.parent.parts == (".lqh", "playbook") else None
            allowed = previous if isinstance(previous, tuple) else (previous,)
            if sha256(before).hexdigest() not in allowed:
                raise LqhError(f"Adapter already has different content: {relative}")
            upgrades[path] = before
    state.init(root)
    for path, content in targets.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        if path in upgrades:
            update_playbook(path, upgrades[path], content.encode("utf-8"))
            continue
        try:
            with path.open("xb") as stream:
                stream.write(content.encode("utf-8"))
        except FileExistsError:
            if path.read_bytes() != content.encode("utf-8"):
                raise LqhError(f"Adapter already has different content: {path.relative_to(root)}") from None
    return sorted(str(path.relative_to(root)) for path in targets)
