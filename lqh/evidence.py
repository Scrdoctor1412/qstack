"""Rules shared by checks, review and the local quality gate."""
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import re
import tempfile

from . import project
from .repository import LqhError, git

LENSES = tuple(f"V{n}" for n in range(1, 9))
FIX_LENSES = ("V2", "V5", "V6")
STANDARD_LENSES = ("V2", "V5", "V7")
PROVIDERS = ("codex", "claude", "antigravity")
REGULAR_MODES = (b"100644", b"100755")
BUILD_HASH = re.compile(r"[0-9a-f]{64}\Z")


def level(value, minimum=1):
    if type(value) is not int or not minimum <= value <= 5:
        raise LqhError(f"Evidence level must be an integer from {minimum} to 5")
    return value


def digest(path):
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(65_536), b""):
            result.update(chunk)
    return result.hexdigest()


def artifact(path):
    if not isinstance(path, str) or not path.strip():
        raise LqhError("Provide the path to an evidence artifact")
    file = Path(path).absolute()
    if file.is_symlink() or not file.is_file():
        raise LqhError(f"Evidence artifact must be a regular file: {file}")
    return {"path": str(file), "sha256": digest(file)}


def device_files(path):
    root = Path(path).absolute()
    if root.is_symlink() or not root.is_dir():
        raise LqhError("Device artifact must be a local directory")
    files = {}
    def traversal_failed(exc):
        raise LqhError(f"Could not read a device artifact directory: {exc.filename}") from exc

    for folder, directories, names in os.walk(root, onerror=traversal_failed):
        for dirname in directories:
            if (Path(folder) / dirname).is_symlink():
                raise LqhError("Device artifacts cannot contain symlinks")
        for name in names:
            file = Path(folder) / name
            files[file.relative_to(root).as_posix()] = artifact(str(file))["sha256"]
    if not files:
        raise LqhError("Device artifact must contain at least one file")
    return {"directory": str(root), "files": files}


def device_valid(result):
    try:
        return (result["cleanup_confirmed"]
                and device_files(result["directory"])["files"] == result["files"])
    except (KeyError, OSError, LqhError):
        return False


def artifact_valid(result):
    try:
        return artifact(result["path"])["sha256"] == result["sha256"]
    except (KeyError, TypeError, OSError, LqhError):
        return False


def check_passes(name, checks, devices, device_results):
    if name not in devices:
        return checks.get(name, {}).get("exit_code") == 0
    result = device_results.get(name)
    if not result or (devices[name].get("build_hash") and devices[name]["build_hash"] != result["build_hash"]):
        return False
    return device_valid(result)


@contextmanager
def base_checkout(root, target, paths):
    with tempfile.TemporaryDirectory(prefix="qstack-regression-") as folder:
        checkout = Path(folder) / "base"
        git(root, "worktree", "add", "--quiet", "--detach", str(checkout), target["base"])
        try:
            for relative in paths:
                data = project.blob(root, target["tree"], relative)
                if data is None:
                    raise LqhError(f"Regression test path is missing from the candidate: {relative}")
                path = project.workspace_file(checkout, relative)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
                if git(root, "ls-tree", target["tree"], "--", relative).startswith(REGULAR_MODES[1]):
                    path.chmod(path.stat().st_mode | 0o111)
                else:
                    path.chmod(path.stat().st_mode & ~0o111)
            yield checkout
        finally:
            git(root, "worktree", "remove", "--force", str(checkout))
