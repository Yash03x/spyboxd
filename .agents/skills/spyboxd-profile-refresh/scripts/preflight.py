"""Check a local batch manifest and exact selection. No network, writes or secrets."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "backend"))
from services.profile_username import is_valid_profile_username  # noqa: E402


def inspect_config(path: Path, only: list[str] | None) -> tuple[int, int]:
    path = path.resolve()
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("api_base_url") not in (
        "http://localhost:8000", "http://127.0.0.1:8000",
    ):
        raise ValueError("Set an explicit local API on port 8000.")
    output = data.get("output_root", "")
    if not isinstance(output, str):
        raise ValueError("Invalid output_root.")
    if output:
        cache = ROOT / "data/local-sync-cache"
        dest = (path.parent / output).resolve()
        if output != output.strip() or not dest.is_relative_to(cache):
            raise ValueError("Use the ignored data/local-sync-cache directory or omit output_root.")
    users = data.get("usernames")
    if not isinstance(users, list) or not users or not all(map(is_valid_profile_username, users)):
        raise ValueError("Expected a non-empty list of valid profile names.")
    if len({user.casefold() for user in users}) != len(users):
        raise ValueError("Duplicate or case-ambiguous profiles in manifest.")
    selected = users if only is None else only
    if not selected or len(set(selected)) != len(selected) or not set(selected).issubset(users):
        raise ValueError("Select distinct, exactly matching profiles from the manifest.")
    if output and any((dest / user).is_symlink() for user in selected):
        raise ValueError("Refusing a linked profile output directory.")
    return len(users), len(selected)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--config", type=Path, required=True)
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--all", action="store_true")
    selection.add_argument("--only", nargs="+", metavar="PROFILE")
    args = parser.parse_args()
    try:
        total, count = inspect_config(args.config, args.only)
    except (OSError, UnicodeError, json.JSONDecodeError, RuntimeError):
        parser.error("Cannot read the manifest or resolve its paths.")
    except ValueError as exc:
        parser.error(str(exc))
    print(f"Local manifest: {count}/{total} selected. No requests or uploads made.")


if __name__ == "__main__":
    main()
