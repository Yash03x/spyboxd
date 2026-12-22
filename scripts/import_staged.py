"""Operator-only: verify a private copy and load an empty staging DB, never live."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys

import psycopg

from scripts.profile_delivery import DIGEST, DeliveryError, read_line
from scripts.seed_database import SEED_ROLE, STAGE_NAME, load_empty
from scripts.seed_layout import TABLE_FILES, asset, check, inspect_file, private_directory, verify_catalogue

SEALED = Path("/var/lib/spyboxd-seed/sealed")


def verify(root: Path, expected: str) -> dict:
    private_directory(root)
    private_directory(root / "catalogue")
    if {p.name for p in root.iterdir()} != TABLE_FILES | {"manifest.json", "catalogue"}:
        raise DeliveryError("Unexpected staged files.")
    manifest = root / "manifest.json"
    inspect_file(manifest)
    with manifest.open("rb") as source:
        header = read_line(source)
        if source.read(1) or check(header) != expected:
            raise DeliveryError("Incorrect receipt. Do not import.")
    if {p.name for p in (root / "catalogue").iterdir()} != header["files"].keys() - TABLE_FILES:
        raise DeliveryError("Catalogue file set differs.")
    for name, info in header["files"].items():
        if inspect_file(asset(root, name), table=name in TABLE_FILES) != info:
            raise DeliveryError("Staging checksum or row count differs.")
    verify_catalogue(root / "catalogue")
    return header


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--receipt", required=True, help="Digest from the sending Mac, not the staging inbox.")
    parser.add_argument("--into-empty", help="Without this flag, verify files only.")
    args = parser.parse_args()
    if not DIGEST.fullmatch(args.receipt) or (
            args.into_empty is not None and not STAGE_NAME.fullmatch(args.into_empty)):
        parser.error("Expected a complete receipt and an optional unique staging database name.")
    os.umask(0o077)
    try:
        if os.geteuid() == 0 or any(key.startswith("PG") for key in os.environ):
            raise DeliveryError("Use the isolated import account without PG overrides.")
        header = verify(SEALED, args.receipt)
        if args.into_empty is None:
            print("Staged files verified. No database connection made.")
            return 0
        with psycopg.connect(host="/var/run/postgresql", port=5432, dbname=args.into_empty,
                             user=SEED_ROLE, connect_timeout=8) as conn:
            load_empty(conn, SEALED, header)
        print(f"Imported and matched all {len(TABLE_FILES)} tables. Staging only. No cutover.")
        return 0
    except DeliveryError as exc:
        print(str(exc), file=sys.stderr)
    except Exception:
        print("Staging failed. Check the receipt, isolated user, schema and destination.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
