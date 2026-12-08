"""Store lesson proposals and promote explicitly reviewed knowledge."""
import difflib
import hashlib
import os
from pathlib import Path
import tempfile

from . import project
from .repository import LqhError

SOURCES = ("review-miss", "post-merge-bug", "user-correction", "wasted-work")
ROUTES = ("check", "knowledge", "playbook", "benchmark")


def promote(root, task, lesson_id):
    lesson = next((item for item in task["lessons"] if item.get("id") == lesson_id), None)
    if lesson is None:
        raise LqhError(f"Unknown lesson {lesson_id}")
    if lesson["route"] != "knowledge":
        return {"task": task["id"], "lesson": lesson, "status": "action-needed",
                "destination": {"check": "checks or gate", "playbook": "playbook",
                                "benchmark": "synthetic benchmark corpus"}[lesson["route"]]}
    relative = ".qstack/knowledge/rules.md"
    path = project.workspace_file(root, relative)
    path.parent.mkdir(parents=True, exist_ok=True)
    before = path.read_text(encoding="utf-8") if path.exists() else ""
    marker = f"<!-- qstack-lesson:{task['id']}:{lesson_id} -->"
    if marker in before.splitlines():
        return {"task": task["id"], "lesson": lesson, "status": "already-promoted", "diff": ""}
    after = (before or project.FILES["rules.md"]).rstrip() + f"\n\n{marker}\n{lesson['proposal']}\n"
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8",
                                     newline="\n") as pending:
        temporary = Path(pending.name)
        pending.write(after)
    try:
        if path.exists() and path.read_text(encoding="utf-8") != before:
            raise LqhError("Project rules changed during promotion. Retry with the current file")
        if path.exists():
            temporary.chmod(path.stat().st_mode)
            os.replace(temporary, path)
        else:
            os.link(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    patch = "".join(difflib.unified_diff(before.splitlines(keepends=True), after.splitlines(keepends=True),
                                         f"a/{relative}", f"b/{relative}"))
    return {"task": task["id"], "lesson": lesson, "status": "promoted", "path": relative, "diff": patch}


def proposal(task, fingerprint, args, content):
    lesson = {"fingerprint": fingerprint, "proposal": content,
              "source": args.source, "route": args.route}
    key = hashlib.sha256(repr(tuple(lesson.values())).encode("utf-8")).hexdigest()[:16]
    lesson["id"] = key
    if lesson not in task["lessons"]:
        task["lessons"].append(lesson)
    return {"task": task["id"], "lesson": lesson, "status": "proposed"}
