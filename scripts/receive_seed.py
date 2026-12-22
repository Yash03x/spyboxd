"""Write one private, sealed inbox. No database driver, extraction or SQL."""
from __future__ import annotations

import fcntl
import os
from pathlib import Path
import shutil
import signal
import sys
import tempfile

from scripts.profile_delivery import DeliveryError, copy_checked, line, read_line
from scripts.seed_layout import FORMAT, asset, check, private_directory

INBOX = Path("/var/lib/spyboxd-stage")


def receive(reader, writer, inbox: Path):
    private_directory(inbox)
    with os.fdopen(
            os.open(inbox / ".lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600), "r+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        target = inbox / "sealed"
        if target.exists() or target.is_symlink() or any(p.name != ".lock" for p in inbox.iterdir()):
            raise DeliveryError("Inbox already occupied.")
        header = read_line(reader)
        digest = check(header)
        required = sum(info[0] for info in header["files"].values())
        if shutil.disk_usage(inbox).free < 4 * required + 1024**3:
            raise DeliveryError("Insufficient staging space.")
        with tempfile.TemporaryDirectory(dir=inbox) as work:
            root = Path(work) / "incoming"
            root.mkdir(mode=0o700)
            (root / "catalogue").mkdir(mode=0o700)
            writer.write(line({"ready": digest}))
            writer.flush()
            for name, info in sorted(header["files"].items()):
                with asset(root, name).open("xb") as dest:
                    copy_checked(reader, dest, info[:2])
            if reader.read(1):
                raise DeliveryError("Unexpected trailing bytes.")
            with (root / "manifest.json").open("xb") as manifest:
                manifest.write(line(header))
            root.rename(target)
        writer.write(line({"sealed": digest}))
        writer.flush()


def main() -> int:
    if os.environ.get("SSH_ORIGINAL_COMMAND") != FORMAT:
        return 1
    os.umask(0o077)
    signal.alarm(3600)
    try:
        receive(sys.stdin.buffer, sys.stdout.buffer, INBOX)
    except Exception:
        print("Staging refused. Check inbox, transfer and free space.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
