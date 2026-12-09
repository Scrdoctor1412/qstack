"""Capture the worktree as a Git tree without staging user changes."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


class LqhError(Exception):
    """An actionable workflow error."""


def git_environment(env=None):
    return {key: value for key, value in (os.environ if env is None else env).items()
            if key not in ("LQH_CI_SIGNING_KEY", "LQH_REDMINE_API_KEY")}


def git(cwd, *args, env=None):
    result = subprocess.run(
        ["git", "--no-optional-locks", "--literal-pathspecs", *args], cwd=cwd,
        env=git_environment(env), capture_output=True, check=False,
    )
    if result.returncode:
        raise LqhError(result.stderr.decode("utf-8", "replace").strip() or "Git failed")
    return result.stdout


def repository(cwd):
    return Path(os.fsdecode(git(cwd, "rev-parse", "--show-toplevel").rstrip(b"\r\n")))


def revision(root, ref):
    return git(root, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}").decode().strip()


def snapshot(root, base):
    head = revision(root, "HEAD")
    try:
        git(root, "merge-base", "--is-ancestor", base, head)
    except LqhError as exc:
        raise LqhError("Task base is no longer an ancestor of HEAD. Start a new task against the new base") from exc
    if git(root, "ls-files", "-u"):
        raise LqhError("Resolve Git index conflicts before capturing evidence")
    status = git(root, "status", "--porcelain=v2", "-z", "--no-renames", "--ignore-submodules=none")
    for entry in status.split(b"\0"):
        if entry.startswith((b"1 ", b"2 ")):
            submodule = entry.split(b" ", 4)[2]
            if submodule.startswith(b"S") and submodule[2:] != b"..":
                raise LqhError("Commit or clean changes inside the submodule before reviewing its Git link")
    index_name = git(root, "rev-parse", "--path-format=absolute", "--git-path", "index")
    real_index = Path(os.fsdecode(index_name.rstrip(b"\r\n")))
    with tempfile.TemporaryDirectory(prefix="lqh-index-") as temp:
        index = Path(temp) / "index"
        env = {**git_environment(), "GIT_INDEX_FILE": str(index)}
        staged_tree = head
        if real_index.exists():
            shutil.copyfile(real_index, index)
            staged_tree = git(root, "write-tree", env=env).decode().strip()
            index.unlink()
        # Seed a fresh stat cache so a copied index cannot hide a same-size edit.
        git(root, "read-tree", staged_tree, env=env)
        # A glob keeps Git from treating the ignored root directory as an explicit path.
        result = subprocess.run(
            ["git", "--no-optional-locks", "-c", "core.splitIndex=false", "add",
             "-A", "--", ".", ":(top,exclude,glob).[l]qh/**"],
            cwd=root, env=env, capture_output=True, check=False,
        )
        if result.returncode:
            raise LqhError(result.stderr.decode("utf-8", "replace").strip() or "Could not snapshot Git worktree")
        tree = git(root, "write-tree", env=env).decode().strip()
    if revision(root, "HEAD") != head:
        raise LqhError("HEAD moved during capture. Retry the operation")
    key = hashlib.sha256(f"{base}/{head}/{tree}".encode()).hexdigest()
    return {"base": base, "head": head, "tree": tree, "fingerprint": key}


def diff(root, target, *options, paths=()):
    return git(
        root, "-c", "core.quotePath=false", "diff", "--no-ext-diff", "--no-textconv",
        "--no-color", "--no-renames", "--ignore-submodules=none", *options,
        target["base"], target["tree"], "--", *paths,
    )


def bounded_patch(root, target, limit, paths, *, context_lines=3):
    args = [
        "git", "--no-optional-locks", "--literal-pathspecs", "-c", "core.quotePath=false",
        "diff", "--no-ext-diff", "--no-textconv", "--no-color", "--no-renames",
        "--ignore-submodules=none", f"--unified={context_lines}", target["base"], target["tree"], "--", *paths,
    ]
    with tempfile.TemporaryFile() as stderr, subprocess.Popen(
        args, cwd=root, env=git_environment(), stdout=subprocess.PIPE, stderr=stderr,
    ) as process:
        patch = process.stdout.read(limit + 1)
        if len(patch) > limit:
            process.terminate()
            return None
        if process.wait():
            stderr.seek(0)
            raise LqhError(stderr.read(4096).decode("utf-8", "replace") or "Could not read patch")
    return patch


def changes(root, target):
    result = []
    for entry in diff(root, target, "--numstat", "-z").split(b"\0"):
        if entry:
            added, removed, path = entry.split(b"\t", 2)
            result.append({
                "path": os.fsdecode(path),
                "added": int(added) if added.isdigit() else None,
                "removed": int(removed) if removed.isdigit() else None,
            })
    return result


HUNK = re.compile(rb"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", re.MULTILINE)


def valid_anchor(root, target, path, side, line):
    patch = diff(root, target, "--unified=0", "--text", paths=[path])
    range_start = 1 if side == "before" else 3
    for hunk in HUNK.finditer(patch):
        start = int(hunk[range_start])
        count = int(hunk[range_start + 1] or b"1")
        if start <= line < start + count:
            return True
    return False
