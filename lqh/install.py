"""Install portable project adapters without replacing existing files."""
from importlib.resources import files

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
    "lqh-learn": ("Record a proposed lesson from a completed Lean Quality Harness task.", "learn"),
}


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
    for path, content in targets.items():
        relative = path.relative_to(root)
        for component in (relative, *relative.parents):
            if (root / component).is_symlink():
                raise LqhError(f"Adapter path contains a symlink: {component}")
        if path.exists() and (not path.is_file() or path.read_bytes() != content.encode("utf-8")):
            raise LqhError(f"Adapter already has different content: {relative}")
    state.init(root)
    for path, content in targets.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with path.open("xb") as stream:
                stream.write(content.encode("utf-8"))
        except FileExistsError:
            if path.read_bytes() != content.encode("utf-8"):
                raise LqhError(f"Adapter already has different content: {path.relative_to(root)}") from None
    return sorted(str(path.relative_to(root)) for path in targets)
