"""Rules shared by checks, review and the local quality gate."""
import hashlib
from pathlib import Path
import re

from .repository import LqhError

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






def artifact_valid(result):
    try:
        return artifact(result["path"])["sha256"] == result["sha256"]
    except (KeyError, TypeError, OSError, LqhError):
        return False




