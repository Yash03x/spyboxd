"""Prepare the first Spyboxd installation on a Mac. Local only unless --send."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile

import psycopg
from dotenv import dotenv_values
from sqlalchemy.engine import make_url

from scripts.hetzner_transport import ssh_command
from scripts.profile_delivery import DeliveryError, copy_checked, line, read_line
from scripts.push_profiles import timed_out
from scripts.seed_database import export_database
from scripts.seed_layout import FORMAT, REVIEW, asset, check, inspect_file, verify_catalogue

PROJECT = Path(__file__).resolve().parents[1]


def local_connection():
    config = PROJECT / ".env"
    if config.is_symlink() or not config.is_file():
        raise DeliveryError("Expected the local root configuration.")
    url = make_url(dotenv_values(config, interpolate=False)["DATABASE_URL"])
    if (url.get_backend_name() != "postgresql" or url.host not in ("localhost", "127.0.0.1")
            or url.database != "spyboxd" or url.query or url.port not in (None, 5432)):
        raise DeliveryError("Expected the native loopback Spyboxd source.")
    if any(key.startswith("PG") for key in os.environ):
        raise DeliveryError("Use a clean shell without PostgreSQL connection overrides.")
    return psycopg.connect(host="127.0.0.1", hostaddr="127.0.0.1", port=5432, dbname="spyboxd",
                           user=url.username, password=url.password, connect_timeout=8,
                           options="-cdefault_transaction_read_only=on")


def review_inventory(directory: Path):
    if directory.resolve() != directory or not directory.is_dir():
        raise DeliveryError("Missing or linked Mac catalogue.")
    files = {}
    for path in directory.iterdir():
        if path.name == ".automatic-pairs.lock":
            continue
        if not REVIEW.fullmatch(path.name):
            raise DeliveryError("Unknown catalogue file. Review before staging.")
        files[path.name] = inspect_file(path)
    return files


def prepare(root: Path, catalogue: Path, connect=local_connection):
    reviews = review_inventory(catalogue)
    with connect() as conn:
        header = {"format": FORMAT, **export_database(conn, root)}
    header["files"].update(reviews)
    check(header)
    (root / "catalogue").mkdir(mode=0o700)
    for name, info in reviews.items():
        with (catalogue / name).open("rb") as src, asset(root, name).open("xb") as dest:
            copy_checked(src, dest, info[:2])
    if reviews != review_inventory(catalogue):
        raise DeliveryError("Catalogue changed during snapshot. Pause writers and try again.")
    verify_catalogue(root / "catalogue")
    return header


def send(process, root: Path, header: dict):
    digest = check(header)
    reader, writer = process.stdout, process.stdin
    writer.write(line(header))
    writer.flush()
    if read_line(reader) != {"ready": digest}:
        raise DeliveryError("Receiver not ready.")
    for name, info in sorted(header["files"].items()):
        with asset(root, name).open("rb") as src:
            copy_checked(src, writer, info[:2])
    writer.close()
    if (read_line(reader) != {"sealed": digest} or reader.read(1) or process.wait(timeout=15) != 0):
        raise DeliveryError("No matching receipt. Check the remote inbox before retrying.")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--send", action="store_true", help="Send private app records to the verified offline inbox.")
    parser.add_argument("--ssh-dir", type=Path)
    args = parser.parse_args()
    if bool(args.ssh_dir) != args.send:
        parser.error("--send and --ssh-dir must be used together")
    os.umask(0o077)
    signal.signal(signal.SIGALRM, timed_out)
    signal.alarm(3600)
    try:
        command = ssh_command(args.ssh_dir, staging=True) if args.send else None
        with tempfile.TemporaryDirectory(prefix="spyboxd-stage-") as work:
            root = Path(work).resolve()
            header = prepare(root, PROJECT / "data/catalogue")
            files = header["files"]
            print(f"Snapshot: {len(files)} files, {sum(info[0] for info in files.values())} bytes.")
            if command is None:
                print("Local check only. No files sent or retained.")
                return 0
            with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  env={"PATH": "/usr/bin:/bin"}) as process:
                try:
                    send(process, root, header)
                except BaseException:
                    process.kill()
                    raise
            print("Inbox sealed. Not imported. Verify independently on the server:", check(header))
            return 0
    except DeliveryError as exc:
        print(str(exc), file=sys.stderr)
    except Exception:
        print("Snapshot failed. Check source, pinned catalogue and staging channel.", file=sys.stderr)
    finally:
        signal.alarm(0)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
