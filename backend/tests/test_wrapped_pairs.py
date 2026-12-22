from hashlib import sha256
import json

import pytest

from services.content_traits import _read_review
from services.wrapped_pairs import RULES, read_register, review_basis


@pytest.mark.parametrize("change", [
    {"type": "series"}, {"letterboxd_id": "unsafe"}, {"tmdb_id": True}, {"basis": ""},
    {"pairs": []}, {"pairs": [["Drama", "ghosts"]]}, {"pairs": [["Drama", "3d"]]},
    {"pairs": [["Drama", "drama"]]}, {"pairs": [["TV Movie", "ghost"]]},
    {"pairs": [["Drama", "ghost"], ["Horror", "ghost"]]},
    {"pairs": [["Drama", "ghost · island"]]},
    {"sources": {"ghost": {"source": "Journal", "url": "javascript:alert(1)"}}},
    {"sources": {"island": {"source": "Journal", "url": "https://example.org/a"}}},
    {"unrecognized": "field"}, {"tmdb_id": 1}, {"letterboxd_id": "1"},
])
def test_invalid_or_duplicate_records_are_never_partially_accepted(tmp_path, change):
    directory = tmp_path.resolve()
    path = directory / "reviewed-pairs-2026.json"
    base = dict(type="movie", letterboxd_id="1", tmdb_id=1, basis="1" * 64, pairs=[["Horror", "ghost"]], sources={})
    other = {**base, "letterboxd_id": "2", "tmdb_id": 2, **change}
    path.write_text(json.dumps({"rules": RULES, "year": 2026, "films": [base, other]}))
    path.with_suffix(".sha256").write_text(sha256(path.read_bytes()).hexdigest())
    with pytest.raises(ValueError):
        read_register(directory, 2026)


def test_pair_basis_is_bound_to_the_actual_work_not_title_or_keywords():
    film = dict(_identity=["4", 9, None, None, None, "9"], title="Alike", year=2024,
                tmdb_url="https://example.org/movie/9", traits={"genres": ["Drama"], "themes": ["family"]},
                theme_sources={}, genre_source=None)
    plot = "A return home."
    basis = review_basis(film, plot, plot)
    assert basis and review_basis(film, plot, " A return   home. ") == basis
    assert review_basis({**film, "poster_url": "updated", "audience": 5}, plot, plot) == basis
    assert not review_basis(film, plot, "A new plot.")
    assert not review_basis(film, "", "")
    assert review_basis(film, "A new plot.", "A new plot.") != basis
    for changed in ({"genres": ["Comedy"]}, {"themes": ["island"]}):
        assert review_basis({**film, "traits": {**film["traits"], **changed}}, plot, plot) != basis
    for identity in (["4", None, 9, None, None, "9"], ["4", 9, 9, None, None, "9"],
                     ["4", 9, None, None, None, "8"], ["5", 9, None, None, None, "9"]):
        assert review_basis({**film, "_identity": identity}, plot, plot) != basis


def test_specific_editions_need_complete_distinct_sources_and_consistent_units():
    primary = "https://example.org/primary"
    other = "https://example.org/other"
    film = dict(letterboxd_id="99", tmdb_id=3)
    season = dict(minutes=91, url=primary, basis="season_one", episode_seconds=[2729, 2729])
    _, tv = _read_review({**film, "type": "tv", "runtime": season})
    assert tv.episode_seconds == (2729, 2729) and tv.runtime_basis == "Season 1 total"
    runtime = dict(minutes=112, url=primary, basis="streaming_cut", alternate_minutes=110, alternate_url=other)
    origin = dict(previous=["CA"], countries=["GB"], url=primary, alternate_url=other)
    _, movie = _read_review({**film, "origin": origin, "runtime": runtime})
    assert movie.runtime_for(0) == (112, primary) and movie.alternate_runtime == (110, other)
    assert movie.runtime_for(115) == (115, None)
    assert movie.origin_for(["CA"]) == (["GB"], primary) and movie.origin_for(["DE"]) == (["DE"], None)
    for fields in ({"runtime": season}, {"type": "tv", "runtime": {**season, "minutes": 90}},
                   {"type": "tv", "runtime": {**season, "episode_seconds": [True, 5459]}},
                   {"runtime": {**runtime, "alternate_minutes": 112}},
                   {"runtime": {**runtime, "alternate_url": primary}},
                   {"origin": {**origin, "countries": ["CA"]}}, {"origin": {**origin, "alternate_url": primary}}):
        with pytest.raises(ValueError):
            _read_review({**film, **fields})
