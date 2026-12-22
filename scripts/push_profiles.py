"""Send fresh public profile deltas from the Mac over a private SSH channel."""
from __future__ import annotations

import argparse
import contextlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time

from scripts.hetzner_transport import ssh_command
from scripts.profile_delivery import (
    PROFILE, Conflict, DeliveryError, changed_files, copy_checked, inventory, line, read_line, receipt_digest,
)


def selection(path: Path, only: list[str] | None) -> list[str]:
    # Only profile names are shared with the existing localhost manifest.
    config = json.loads(path.read_text(encoding="utf-8"))
    names = config.get("usernames") if isinstance(config, dict) else None
    if (not isinstance(names, list) or not names
            or not all(isinstance(n, str) and PROFILE.fullmatch(n) for n in names)
            or len({n.casefold() for n in names}) != len(names)):
        raise DeliveryError("Invalid or ambiguous local roster.")
    if only is not None and (not only or len(set(only)) != len(only) or not set(only) <= set(names)):
        raise DeliveryError("Select distinct, exactly matching profiles.")
    return names if only is None else only


def transfer(process, name, apply, capture, *, due=False):
    """Capture only after the remote has recorded its version of this profile."""
    reader, writer = process.stdout, process.stdin
    writer.write(line({"protocol": "spyboxd-v1", "profile": name, "apply": apply, "due": due}))
    writer.flush()
    reply = read_line(reader)
    if reply.get("error") == "conflict":
        raise Conflict("Check that the server has an active, identity-bound full baseline.")
    if due and reply == {"protocol": "spyboxd-v1", "status": "not-due"}:
        writer.close()
        if reader.read(1) or process.wait(timeout=15) != 0:
            raise DeliveryError("Unconfirmed freshness status.")
        return "not-due", 0, 0
    if reply.get("protocol") != "spyboxd-v1" or reply.get("ready") is not True:
        raise DeliveryError("Server did not confirm the requested profile.")
    cached = reply["cached"]
    with tempfile.TemporaryDirectory(prefix="spyboxd-profile-") as work:
        root = Path(work).resolve()
        capture(name, root)
        index = inventory(root)
        changed = changed_files(index, cached)
        writer.write(line(index))
        for filename in changed:
            with (root / filename).open("rb") as source:
                copy_checked(source, writer, index[filename])
        writer.close()
        result = read_line(reader)
        if result.get("error") == "conflict":
            raise Conflict("Server conflict. Check identity, newer edits or removals; collect again.")
        if "error" in result:
            raise DeliveryError("Server refused the update; check source coverage and server health.")
        if (result.get("digest") != receipt_digest(index)
                or result.get("status") not in {"unchanged", "updated" if apply else "would-update"}
                or result.get("files_sent") != len(changed)
                or reader.read(1) or process.wait(timeout=15) != 0):
            raise DeliveryError("No matching completion receipt; check server status before retrying.")
        return result["status"], len(changed), sum(index[n][0] for n in changed)


def capture(name: str, root: Path) -> None:
    from scraper_html import EnhancedLetterboxdScraper
    from services.profile_loader import load_profile_data, validate_import_bundle

    with open(os.devnull, "w") as quiet, contextlib.redirect_stdout(quiet), contextlib.redirect_stderr(quiet):
        EnhancedLetterboxdScraper(name, str(root), debug=False).scrape_all()
        inventory(root)
        data = load_profile_data(str(root), name)
        validate_import_bundle(data, require_full_manifest=True)


def timed_out(*_args):
    raise TimeoutError("Transfer timed out.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--config", type=Path, default=Path("sync-profiles.json"))
    parser.add_argument("--ssh-dir", type=Path, required=True)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--only", nargs="+", metavar="PROFILE")
    group.add_argument("--all", action="store_true")
    group.add_argument("--due", action="store_true",
                       help="Skip profiles checked within 24 hours unless the server reports an RSS gap.")
    parser.add_argument("--apply", action="store_true",
                        help="Commit validated changes. Without this flag, still sends files for a private preview.")
    args = parser.parse_args()
    os.umask(0o077)
    signal.signal(signal.SIGALRM, timed_out)
    try:
        names = selection(args.config, args.only)
        command = ssh_command(args.ssh_dir)
        conflicts = []
        for i, name in enumerate(names, 1):
            print(f"[{i}/{len(names)}] {'Apply' if args.apply else 'Preview'}: capture and reconcile", flush=True)
            signal.alarm(3600)
            try:
                with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      env={"PATH": "/usr/bin:/bin"}) as process:
                    try:
                        status, count, size = transfer(process, name, args.apply, capture, due=args.due)
                    except BaseException:
                        process.kill()
                        raise
            except Conflict as exc:
                # Other profiles are independent. Transport/upstream failures
                # still stop the entire batch so we do not retry into a block.
                conflicts.append(i)
                print(str(exc), file=sys.stderr)
                status, count, size = "held", 0, 0
            finally:
                signal.alarm(0)
            if status != "held":
                print(f"{status}: {count} files, {size} bytes of file content.")
            if status != "not-due" and i < len(names):
                time.sleep(2)
        if conflicts:
            print(f"Review selection positions: {conflicts}. Other completed profiles were retained.", file=sys.stderr)
            return 1
        return 0
    except DeliveryError as exc:
        print(str(exc), file=sys.stderr)
    except Exception:
        print("Delivery interrupted. Check the host, source and last accepted sync before retrying.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
