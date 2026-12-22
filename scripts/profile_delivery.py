"""Bounded file-delta protocol shared by the Mac and the SSH-only receiver."""
from __future__ import annotations

import hashlib
import json
import re
import stat
from pathlib import Path
from typing import BinaryIO

MAX_FILE = 100 * 1024**2
MAX_TOTAL = 512 * 1024**2
MAX_HEADER = 16 * 1024
DIGEST = re.compile(r"[a-f0-9]{64}")
PROFILE = re.compile(r"[A-Za-z0-9_]{2,15}")
FILES = frozenset({
    "manifest.json", "profile.csv", "films_comprehensive.csv", "ratings.csv",
    "diary.csv", "likes.csv", "reviews.csv", "watchlist.csv", "lists.csv",
    "list_items.csv", "favorites.csv", "following.csv", "followers.csv",
    "likes/reviews.csv", "likes/lists.csv", "likes_resolved.json",
})


class DeliveryError(Exception):
    """Only fixed, non-private messages may be shown by the client."""


class Conflict(DeliveryError):
    """The live baseline must be checked before this profile can be updated."""


def receipt_digest(index: dict) -> str:
    return hashlib.sha256(line(index)).hexdigest()


def line(record: dict) -> bytes:
    data = json.dumps(record, sort_keys=True, separators=(",", ":"), allow_nan=False).encode() + b"\n"
    if len(data) > MAX_HEADER:
        raise DeliveryError("Oversized control record.")
    return data


def read_line(stream: BinaryIO) -> dict:
    raw = stream.readline(MAX_HEADER + 1)
    if not raw.endswith(b"\n") or len(raw) > MAX_HEADER:
        raise DeliveryError("Missing or oversized control record.")
    value = json.loads(raw)
    if not isinstance(value, dict) or line(value) != raw:
        raise DeliveryError("Noncanonical control record.")
    return value


def validate_index(index: dict) -> None:
    if not isinstance(index, dict) or not index.keys() <= FILES or "manifest.json" not in index:
        raise DeliveryError("Unsupported residential file set.")
    size = 0
    for info in index.values():
        if (not isinstance(info, list) or len(info) != 2 or type(info[0]) is not int
                or not 0 < info[0] <= MAX_FILE or not isinstance(info[1], str)
                or not DIGEST.fullmatch(info[1])):
            raise DeliveryError("Invalid source size or digest.")
        size += info[0]
    if size > MAX_TOTAL or index["manifest.json"][0] > MAX_HEADER:
        raise DeliveryError("Bundle exceeds the delivery budget.")


def file_info(path: Path) -> list:
    st = path.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or not 0 < st.st_size <= MAX_FILE:
        raise DeliveryError("Refusing non-regular or oversized file.")
    with path.open("rb") as handle:
        return [st.st_size, hashlib.file_digest(handle, "sha256").hexdigest()]


def inventory(root: Path) -> dict:
    if root.is_symlink() or not root.is_dir():
        raise DeliveryError("Unsafe bundle directory.")
    index = {}
    for path in root.rglob("*"):
        name = path.relative_to(root).as_posix()
        if path.is_symlink():
            raise DeliveryError("Refusing linked source.")
        if name == "likes" and path.is_dir():
            continue
        if name not in FILES:
            raise DeliveryError("Unexpected file in fresh scrape.")
        index[name] = file_info(path)
    validate_index(index)
    return index


def changed_files(index: dict, cached: dict) -> list[str]:
    validate_index(index)
    if cached:
        validate_index(cached)
    return sorted(name for name, info in index.items() if cached.get(name) != info)


def copy_checked(source: BinaryIO, dest: BinaryIO, info: list) -> None:
    remaining, checksum = info
    digest = hashlib.sha256()
    while remaining:
        block = source.read(min(remaining, 1024**2))
        if not block:
            raise DeliveryError("Incomplete transfer.")
        remaining -= len(block)
        digest.update(block)
        if dest.write(block) != len(block):
            raise DeliveryError("Short write.")
    if digest.hexdigest() != checksum:
        raise DeliveryError("File checksum mismatch.")
