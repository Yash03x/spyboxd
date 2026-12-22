"""Private checkpoint tests: never bootstrap a real catalogue from aggregate counts."""
from copy import deepcopy
import json
from types import SimpleNamespace

import pytest

from scripts import check_wrapped_catalogue as checker


def checkpoint():
    return {
        "version": 1, "year": 2026, "scope": "scope", "register": "digest",
        "rules": "test", "gaps": {"diary_origin": 1, "edition_origin": 1},
        "films": {"1": {"identity": "a", "themes": "b"}, "2": {"identity": "c", "themes": "d"}},
        "diaries": {"2025": {"1": "a", "2": "b"}, "2026": {"3": "z"}},
    }


def test_same_totals_hide_different_contributors():
    old, new = checkpoint(), checkpoint()
    assert checker.differences(old, new) == ({}, {})
    new["films"]["2"]["themes"], new["films"]["1"]["themes"] = "b", "d"
    new["films"]["2"]["identity"] = "e"
    new["diaries"]["2025"] = {"1": "x", "4": "y"}
    new["diaries"]["2026"]["5"] = "roll"
    changes, review = checker.differences(old, new)
    assert changes == {
        "films": {"identity": 1, "themes": 2},
        "diaries": {
            "2025": {"added": 1, "removed": 1, "changed": 1},
            "2026": {"added": 1, "removed": 0, "changed": 0},
        },
    }
    assert review == {"1": ["themes"], "2": ["identity", "themes"]}


def test_required_year_cannot_lose_its_entire_catalogue(tmp_path, monkeypatch):
    from services import catalogue_checkpoint as checks

    monkeypatch.setattr(checks, "DIRECTORY", tmp_path.resolve() / "missing")
    monkeypatch.setenv("SPYBOXD_REVIEWED_WRAPPED_YEARS", "2026, 2027")
    assert checks.pairing_register(2025) is None
    with pytest.raises(ValueError):
        checks.pairing_register(2026)
    with pytest.raises(ValueError):
        checks.refresh_checkpoint()
    opts = SimpleNamespace(year=2026, strict=False, check=False, freeze=True, edition="first")
    assert checker.run(opts, (checkpoint(), {}, {}), tmp_path)["issues"] == {"missing_pair_register": 1}
    monkeypatch.setenv("SPYBOXD_REVIEWED_WRAPPED_YEARS", "2026,20X7")
    with pytest.raises(ValueError):
        checks.pairing_register(2026)


def test_checkpoint_exclusive_private_and_strict(tmp_path):
    opts = SimpleNamespace(year=2026, edition="first", strict=True, check=False, freeze=True, show_films=False)
    snap = checkpoint()
    result = checker.run(opts, (snap, {}, {}), tmp_path)
    assert result["issues"] == {"incomplete_diary_fields": 1}
    assert not list(tmp_path.iterdir())
    opts.strict = False
    opts.require_pairs = True
    assert checker.run(opts, (snap, {}, {}), tmp_path)["issues"] == {"missing_pair_register": 1}
    assert not list(tmp_path.iterdir())
    opts.require_pairs = False
    assert checker.run(opts, (snap, {}, {}), tmp_path)["baseline"] == "created"
    path, = list(tmp_path.iterdir())
    assert path.stat().st_mode & 0o077 == 0
    with pytest.raises(FileExistsError):
        checker.run(opts, (snap, {}, {}), tmp_path)
    assert list(tmp_path.iterdir()) == [path]
    opts.freeze, opts.check = False, True
    assert checker.run(opts, (snap, {}, {}), tmp_path)["changes"] == {}
    changed = deepcopy(snap)
    changed["films"].pop("1")
    changed["films"]["3"] = {"identity": "x"}
    result = checker.run(opts, (changed, {}, {}), tmp_path)
    assert result["issues"] == {"baseline_drift": True}
    assert result["changes"] == {"films": {"added": 1, "removed": 1}}
    assert "local_movie_ids" not in result
    assert json.loads(path.read_text()) == snap
    with pytest.raises(ValueError):
        checker.differences({}, snap)


def test_activation_refuses_drift_and_tampered_checkpoint(tmp_path, monkeypatch):
    from services import catalogue_checkpoint as checks

    monkeypatch.setattr(checks, "DIRECTORY", tmp_path.resolve())
    monkeypatch.setattr(checks, "REVIEW_STATUS", "pinned")
    data = checkpoint()
    data["rules"] = checks.THEME_RULES
    opts = SimpleNamespace(year=2026, edition="first", strict=False, check=False,
                           freeze=True, activate=False, show_films=False)
    assert checks.refresh_checkpoint() == {}
    checker.run(opts, (data, {}, {}), tmp_path)
    opts.freeze, opts.activate = False, True
    with pytest.raises(ValueError, match="checkpoint"):
        checks.refresh_checkpoint()
    changed = {**data, "scope": "different"}
    assert checker.run(opts, (changed, {}, {}), tmp_path)["issues"]["baseline_drift"]
    with pytest.raises(ValueError, match="checkpoint"):
        checks.refresh_checkpoint()
    assert checker.run(opts, (data, {}, {}), tmp_path)["baseline"] == "activated"
    assert checks.refresh_checkpoint() == data["films"]
    with pytest.raises(FileExistsError):
        checker.run(opts, (data, {}, {}), tmp_path)
    path = checks.checkpoint_path(tmp_path, 2026, "first")
    path.unlink()
    checker.save_new(path, changed)
    with pytest.raises(ValueError, match="checkpoint"):
        checks.refresh_checkpoint()
    opts.activate, opts.check = False, True
    with pytest.raises(ValueError, match="checksum"):
        checker.run(opts, (changed, {}, {}), tmp_path)


def test_switch_requires_exact_active_edition_and_keeps_old_baseline(tmp_path, monkeypatch):
    from services import catalogue_checkpoint as checks

    tmp_path = tmp_path.resolve()
    monkeypatch.setattr(checks, "DIRECTORY", tmp_path)
    monkeypatch.setattr(checks, "REVIEW_STATUS", "pinned")
    first = checkpoint()
    first["rules"] = checks.THEME_RULES
    revision = deepcopy(first)
    revision["films"]["2"]["themes"] = "different"
    opts = SimpleNamespace(year=2026, edition=None, strict=False, check=False,
                           freeze=True, activate=False, show_films=False)
    checker.run(opts, (first, {}, {}), tmp_path)
    opts.freeze, opts.activate = False, True
    checker.run(opts, (first, {}, {}), tmp_path)
    opts.freeze, opts.activate, opts.edition = True, False, "revised"
    checker.run(opts, (revision, {}, {}), tmp_path)
    opts.freeze, opts.activate, opts.replace_active = False, True, "unknown"
    with pytest.raises(ValueError, match="does not match"):
        checker.run(opts, (revision, {}, {}), tmp_path)
    assert checks.refresh_checkpoint() == first["films"]
    opts.replace_active = "first"
    assert checker.run(opts, (revision, {}, {}), tmp_path)["active"] == "revised"
    assert checks.refresh_checkpoint() == revision["films"]
    with pytest.raises(ValueError, match="does not match"):
        checker.run(opts, (revision, {}, {}), tmp_path)
    old = checks.checkpoint_path(tmp_path, 2026, "first")
    assert json.loads(old.read_bytes()) == first
    opts.activate, opts.check, opts.edition = False, True, None
    result = checker.run(opts, (revision, {}, {}), tmp_path)
    assert result["changes"] == {} and result["active"] == "revised"
    opts.edition = "first"
    assert checker.run(opts, (revision, {}, {}), tmp_path)["changes"] == {"films": {"themes": 1}}
