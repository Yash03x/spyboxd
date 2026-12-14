"""Offline repository contracts: no real manifests, accounts or providers."""
import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
AGENTS = ROOT / ".agents"
PREFLIGHT = AGENTS / "skills/spyboxd-profile-refresh/scripts/preflight.py"


def test_project_skill_routes_and_metadata():
    subprocess.run([sys.executable, AGENTS / "check.py"], cwd=ROOT, check=True)


def preflight(tmp_path, *args, **changes):
    config = tmp_path / "synthetic.json"
    manifest = {
        "api_base_url": "http://localhost:8000",
        "usernames": ["example_a", "example_b"],
        **changes,
    }
    config.write_text(json.dumps(manifest), encoding="utf-8")
    result = subprocess.run(
        [sys.executable, PREFLIGHT, "--config", config, *args],
        cwd=tmp_path, text=True, capture_output=True,
    )
    assert set(tmp_path.iterdir()) == {config}
    assert "example_a" not in result.stdout + result.stderr
    return result


@pytest.mark.parametrize(("selection", "count"), [
    (["--all"], "2/2"),
    (["--only", "example_a"], "1/2"),
])
def test_preflight_summarizes_scope_without_upload(tmp_path, selection, count):
    result = preflight(tmp_path, *selection)
    assert result.returncode == 0, result.stderr
    assert count in result.stdout


@pytest.mark.parametrize(("selection", "overrides"), [
    ([], {}),
    (["--only"], {}),
    (["--all", "--only", "example_a"], {}),
    (["--only", "example_a", "missing"], {}),
    (["--only", "example_a", "example_a"], {}),
    (["--all"], {"usernames": []}),
    (["--all"], {"usernames": ["example_a", "EXAMPLE_A"]}),
    (["--all"], {"usernames": ["../elsewhere"]}),
    (["--all"], {"api_base_url": "http://localhost:8000@elsewhere.invalid"}),
    (["--all"], {"api_base_url": ""}),
    (["--all"], {"output_root": "./outside-cache"}),
])
def test_preflight_refuses_ambiguous_or_nonlocal_batches(tmp_path, selection, overrides):
    result = preflight(tmp_path, *selection, **overrides)
    assert result.returncode == 2
    assert "selected" not in result.stdout
