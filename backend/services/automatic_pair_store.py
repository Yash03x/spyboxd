"""Small, private, checksum-checked supplement. Never edits the pinned register."""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import tempfile

from services.catalogue_checkpoint import fingerprint
from services.wrapped_pairs import _object

FILE = "automatic-pairs.json"
DAILY_MAX = 10


def read(directory: Path):
    path = directory / FILE
    if directory.resolve() != directory or path.is_symlink():
        raise ValueError
    if not path.exists():
        return {"version": 1, "day": "", "used": 0, "pause_until": 0, "entries": {}}
    if not path.is_file() or path.stat().st_size > 32_000_000:
        raise ValueError
    signed = json.loads(path.read_bytes(), object_pairs_hook=_object)
    data = signed["data"]
    if (fingerprint(data) != signed["checksum"] or data["version"] != 1
            or not isinstance(data["entries"], dict) or not isinstance(data["day"], str)
            or type(data["used"]) is not int or not 0 <= data["used"] <= DAILY_MAX
            or type(data["pause_until"]) is not int):
        raise ValueError
    return data


def write(directory: Path, data):
    path = directory / FILE
    if directory.resolve() != directory or path.is_symlink():
        raise ValueError
    with tempfile.NamedTemporaryFile(dir=directory, mode="w", delete=False) as handle:
        temp = Path(handle.name)
        try:
            json.dump({"data": data, "checksum": fingerprint(data)}, handle,
                      allow_nan=False, sort_keys=True, separators=(",", ":"))
            handle.flush()
            os.fsync(handle.fileno())
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


@contextmanager
def locked(directory: Path):
    """Cover both the pre-paid reservation and wire calls, never a DB transaction."""
    import fcntl
    if directory.resolve() != directory:
        raise ValueError
    with os.fdopen(os.open(directory / ".automatic-pairs.lock",
                           os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600), "r+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield read(directory)
