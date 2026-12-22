"""Synthetic fixtures only. No test can contact a paid provider."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from unittest.mock import Mock

import pytest
import requests
from sqlalchemy.orm import sessionmaker

from backend.tests.test_wrapped import diary, run
from backend.tests.test_film_intake import arrival, _run, _events, postgres_rss
from database.models import Movie, MovieEnrichment, Profile, WatchEvent
from scripts.check_wrapped_catalogue import activate, save_new
from services import automatic_pair_store as store, catalogue_checkpoint as checks
from services import pair_review_worker as worker, synopsis_review as api
from services.automatic_pairs import review_key, valid_pairs
from services.insights import InsightRequestError
from services.wrapped import _films, build_wrapped
from services.wrapped_pairs import RULES, read_register

NOW = datetime(2026, 12, 21, 12, tzinfo=timezone.utc)
PLOT = "An archivist has disappeared. Her brother sets out to solve the disappearance."
IDEA = {"genre": "Drama", "theme": "disappearance", "sentence": 1}
ACCEPT = {"index": 0, "accept": True, "sentence": 0}


def reply(items=None, *, status=200, raw=None):
    response = Mock(status_code=status, headers={})
    part = {"type": "output_text", "text": raw or json.dumps({"items": items})}
    response.json.return_value = {"status": "completed", "output": [
        {"type": "reasoning"},
        {"type": "message", "role": "assistant", "status": "completed", "content": [part]},
    ]}
    return response


@pytest.fixture(autouse=True)
def wire(monkeypatch, tmp_path):
    post = Mock(side_effect=[reply([IDEA]), reply([ACCEPT])])
    monkeypatch.setattr(requests.Session, "post", post)
    monkeypatch.setenv("SPYBOXD_REVIEWED_WRAPPED_YEARS", "2026")
    monkeypatch.setenv("SPYBOXD_AUTO_REVIEW_PAIRS", "true")
    monkeypatch.setenv("OPENAI_API_KEY", "test-bearer")
    monkeypatch.setattr(checks, "REVIEW_STATUS", "pinned")
    monkeypatch.setattr(checks, "DIRECTORY", tmp_path.resolve())
    monkeypatch.setattr(worker, "datetime", Mock(now=Mock(return_value=NOW)))
    return post


def submit():
    return api.review("test-bearer", api.Synopsis(PLOT, ("Drama",)), stop=lambda: False)


def test_two_fresh_structured_requests_no_context_or_unverified_prose(wire, monkeypatch):
    monkeypatch.setenv("OPENAI_BASE_URL", "https://not-the-api.invalid")
    result, = submit()
    assert result["genre"] == "Drama" and result["theme"] == "disappearance"
    assert result["support"] != result["verification"]
    assert wire.call_count == 2
    for i, call in enumerate(wire.call_args_list):
        assert call.args == ("https://api.openai.com/v1/responses",)
        assert call.kwargs["allow_redirects"] is False
        assert call.kwargs["headers"] == {"Authorization": "Bearer test-bearer"}
        body = call.kwargs["json"]
        assert set(body) == {"model", "store", "text", "max_output_tokens", "input", "instructions", "reasoning"}
        assert body["store"] is False and body["text"]["format"]["strict"] is True
        assert body["text"]["format"]["schema"]["additionalProperties"] is False
        data = json.loads(body["input"])
        assert data.pop("genres") == ["Drama"]
        assert data.pop("synopsis") == [{"index": n, "sentence": s} for n, s in enumerate(api.sentences(PLOT))]
        if i:
            assert data.pop("candidates") == [{"index": 0, "genre": "Drama", "theme": "disappearance"}]
        assert not data


@pytest.mark.parametrize("changes", [
    {"genre": "Comedy"}, {"genre": "TV Movie"}, {"theme": "sequel"}, {"theme": "ghosts"},
    {"theme": "doom · gloom"}, {"theme": "drama"}, {"theme": "dramatic"}, {"theme": "unknown"},
    {"theme": "evil\nrole"}, {"theme": "https://example.org"}, {"theme": ["invalid"]},
    {"sentence": 12}, {"sentence": -1}, {"sentence": True}, {"extra": "URL"},
])
def test_malformed_or_unsupported_proposal_never_reaches_second_pass(wire, changes):
    wire.side_effect = [reply([{**IDEA, **changes}])]
    assert submit() == [] and wire.call_count == 1


@pytest.mark.parametrize("items", [[], [IDEA, IDEA], [{"accept": True}], [dict(ACCEPT, accept=False)],
                                   [dict(ACCEPT, index=1)], [dict(ACCEPT, accept=1)], [dict(ACCEPT, sentence=2)]])
def test_no_approval_on_veto_unknown_index_bad_evidence_or_duplicate(wire, items):
    wire.side_effect = [reply([IDEA]), reply(items)]
    assert submit() == []


def test_incomplete_refusal_duplicates_and_interruption(wire):
    refusal = reply()
    refusal.json.return_value["output"][1]["content"] = [{"type": "refusal", "refusal": "declined"}]
    incomplete = reply([IDEA])
    incomplete.json.return_value["status"] = "incomplete"
    wire.side_effect = [refusal, incomplete, reply(raw='{"items": [], "items": []}'), reply([IDEA])]
    assert not submit() and not submit() and not submit()
    with pytest.raises(api.Unavailable):
        api.review("test-bearer", api.Synopsis(PLOT, ("Drama",)), stop=lambda: True)
    assert wire.call_count == 4


def pin(db, checkpointed=()):
    directory = checks.DIRECTORY
    path = directory / "reviewed-pairs-2026.json"
    fixed = dict(type="movie", letterboxd_id="979", tmdb_id=979, basis="1" * 64,
                 pairs=[["Drama", "island"]], sources={})
    path.write_text(json.dumps({"rules": RULES, "year": 2026, "films": [fixed]}))
    path.with_suffix(".sha256").write_text(sha256(path.read_bytes()).hexdigest())
    register = read_register(directory, 2026)
    saved = checks.checkpoint_path(directory, 2026, "proof")
    records = {str(i): checks.film_record(f) for i, f in _films(db, checkpointed).items()}
    save_new(saved, {"version": checks.VERSION, "year": 2026, "rules": checks.rules_for(register),
                     "films": {"979": {}, **records}})
    activate(directory, 2026, "proof", sha256(saved.read_bytes()).hexdigest())
    return path.read_bytes(), saved.read_bytes()


@pytest.fixture
def ready(diary):
    service, add = diary
    db = service.db
    for i in [1, 2, 3]:
        movie = db.get(Movie, i)
        movie.letterboxd_id, movie.tmdb_id = str(10 + i), i
        movie.intake_status = "verified" if i != 2 else None
        db.add(MovieEnrichment(
            movie_id=i, genres=["Drama"], keywords=["private keyword", "sequel"], overview=PLOT,
            raw_payload={"details": {"id": i, "overview": PLOT, "genres": [{"name": "Drama"}]},
                         "_spyboxd": {"other": "never sent", "film_link": {
                             "letterboxd_id": str(10 + i), "media_type": "movie", "tmdb_id": i}}},
        ))
    db.commit()
    originals = pin(db, [2])
    factory = sessionmaker(bind=db.get_bind())
    return service, add, factory, originals


def sweep(factory):
    worker.run_reviews(factory, stop=lambda: False)
    return store.read(checks.DIRECTORY)


def test_scoped_two_years_watchlist_existing_and_fresh_title_once_only(ready, wire):
    service, add, factory, originals = ready
    db = service.db
    add(1, 1, 3, "2025-12-31")
    add(1, 1, 5)
    add(1, 1, 3, "2026-03-10", is_rewatch=True)
    add(2, 1, 5)
    add(2, 2, 3)
    db.commit()
    assert run(service)["catalogue"]["pair_review"]["pending"] == 1
    assert wire.call_count == 0
    before = _events(db)
    wire.side_effect = [reply([IDEA]), reply([ACCEPT])] * 2
    for n in (1, 2, 2):
        data = sweep(factory)
        assert data["used"] == n and len(data["entries"]) == n
        assert wire.call_count == n * 2
    assert _events(db) == before
    for call in wire.call_args_list:
        assert all(value not in repr(call.kwargs["json"]) for value in (
            "never sent", "private keyword", "bravo", "alpha", "Title 1", "2025-12-31", "test-bearer"))
    result = run(service)
    assert result["catalogue"]["pair_review"] == dict(
        rules=RULES, automatic=1, reviewed=1, pairs=1, changed=0, pending=0)
    assert result["current"]["watches"] == 2 and result["previous"]["watches"] == 1
    for period in ("current", "previous"):
        film, = result[period]["evidence"]
        assert film["pair_method"] == "automatic" and film["pair_status"] == "reviewed"
        assert film["traits"]["microgenres"] == ["Drama · disappearance"]
        assert film["theme_sources"]["disappearance"]["url"] == "https://www.themoviedb.org/movie/1"
        assert "sequel" in film["catalogue_tags"]["keywords"]
        assert PLOT not in repr(film) and "_synopsis" not in repr(film)
    group = run(service, group=True, profiles=["alpha", "bravo"])
    assert group["current"]["taste"]["themes"]["top"] == [{"label": "disappearance", "films": 2}]
    assert group["catalogue"]["pair_review"]["automatic"] == 2
    assert group["catalogue"]["checkpoint"]["changes"] == {"1": ["new"], "2": ["pairings"]}
    directory = checks.DIRECTORY
    assert (directory / "reviewed-pairs-2026.json").read_bytes() == originals[0]
    assert (directory / "wrapped-2026-proof.json").read_bytes() == originals[1]
    supplement = directory / store.FILE
    assert supplement.stat().st_mode & 0o077 == 0
    assert not any(s in supplement.read_text() for s in ("test-bearer", "alpha", PLOT, "Title 1"))
    assert wire.call_count == 4


def test_rss_intake_no_tags_new_title_verified_proof(arrival, wire):
    db, mid, client, factory = arrival
    pin(db)
    before = _events(db)
    client.get_movie_details.return_value.update(overview=PLOT, keywords={"keywords": []})
    movie = _run(arrival)
    assert movie.intake_issues == ["themes", "microgenres"]
    state = sweep(factory)
    assert wire.call_count == 2
    assert next(iter(state["entries"].values()))["status"] == "approved"
    assert _events(db) == before
    assert db.get(MovieEnrichment, mid).keywords == []
    db.get(Movie, mid).intake_issues = ["identity"]
    db.commit()
    assert worker._candidate(db, NOW, {}) is None


def test_repeated_disagreement_held_until_changed_public_evidence(ready, wire):
    service, add, factory, _ = ready
    db = service.db
    add(1, 1, 4)
    db.commit()
    wire.side_effect = [reply([IDEA]), reply([{**ACCEPT, "accept": False}]), reply([IDEA]), reply([ACCEPT])]
    assert sweep(factory)["used"] == sweep(factory)["used"] == 1
    assert run(service)["catalogue"]["pair_review"]["pending"] == 1
    assert run(service)["current"]["evidence"][0]["pair_method"] == "inconclusive"
    meta = db.get(MovieEnrichment, 1)
    meta.overview = PLOT + " A clue emerges."
    db.commit()
    assert sweep(factory)["used"] == 1  # Tampered or uncorroborated plot.
    meta.raw_payload = {**meta.raw_payload, "details": {**meta.raw_payload["details"], "overview": meta.overview}}
    db.commit()
    assert sweep(factory)["used"] == 2
    assert run(service)["catalogue"]["pair_review"]["automatic"] == 1
    db.get(Movie, 1).poster_url = "https://example.org/poster"
    db.commit()
    assert sweep(factory)["used"] == 2
    db.get(Movie, 1).tmdb_id = 7373
    db.commit()
    assert run(service)["catalogue"]["pair_review"]["pending"] == 1
    assert sweep(factory)["used"] == 2


@pytest.mark.parametrize("reason", [
    "disabled", "key", "year", "inactive", "unfinished", "future", "outside", "superseded",
    "queued", "review", "unknown", "invalid_pin", "genre_tamper", "pinned_id", "pinned_target",
    "in_progress", "lease", "checkpoint_changed", "link_changed",
])
def test_no_provider_request_when_ineligible(ready, wire, monkeypatch, reason):
    service, add, factory, _ = ready
    db = service.db
    day = {"future": "2026-12-30", "outside": "2024-12-31"}.get(reason, "2026-02-01")
    mid = 2 if reason == "checkpoint_changed" else 1
    add(1, mid, 2, day, superseded_at=NOW if reason == "superseded" else None)
    if reason == "disabled":
        monkeypatch.delenv("SPYBOXD_AUTO_REVIEW_PAIRS")
    if reason == "key":
        monkeypatch.delenv("OPENAI_API_KEY")
    if reason == "year":
        monkeypatch.delenv("SPYBOXD_REVIEWED_WRAPPED_YEARS")
    if reason == "inactive":
        db.get(Profile, 1).is_active = False
    if reason == "unfinished":
        db.get(Profile, 1).scraping_status = "pending"
    if reason in ("queued", "review", "unknown"):
        db.get(Movie, 1).intake_status = None if reason == "unknown" else reason
    if reason == "invalid_pin":
        (checks.DIRECTORY / "reviewed-pairs-2026.sha256").write_text("0" * 64)
    if reason == "genre_tamper":
        db.get(MovieEnrichment, 1).genres = ["Comedy"]
    if reason == "pinned_id":
        db.get(Movie, 1).letterboxd_id = "979"
    if reason == "pinned_target":
        db.get(Movie, 1).tmdb_id = 979
        meta = db.get(MovieEnrichment, 1)
        meta.raw_payload = {"details": {**meta.raw_payload["details"], "id": 979}}
    if reason == "checkpoint_changed":
        db.get(Movie, 2).title = "Something else"
    if reason == "link_changed":
        meta = db.get(MovieEnrichment, 1)
        meta.raw_payload = {"details": meta.raw_payload["details"]}
    db.commit()
    if reason == "lease":
        with store.locked(checks.DIRECTORY):
            sweep(factory)
    else:
        worker.run_reviews(factory, stop=lambda: reason == "in_progress")
    assert wire.call_count == 0
    assert not (checks.DIRECTORY / store.FILE).exists()


@pytest.mark.parametrize("status", [401, 403, 429, 503, 302, 0])
def test_pause_survives_restart_no_errors_in_logs(ready, wire, caplog, status):
    service, add, factory, _ = ready
    add(1, 1, 2)
    add(2, 2, 3)
    service.db.commit()
    failure = reply(status=status)
    failure.headers["Retry-After"] = "7400"
    wire.side_effect = [failure if status else requests.ConnectionError("test-bearer")]
    state = sweep(factory)
    assert state["pause_until"] > NOW.timestamp()
    assert state["used"] == 1
    if status == 429:
        assert state["pause_until"] >= NOW.timestamp() + 7400
    assert sweep(factory) == state and wire.call_count == 1
    assert "test-bearer" not in caplog.text and PLOT not in caplog.text


def test_prepaid_budget_rolls_over_but_does_not_repeat_existing_film(ready, wire, monkeypatch):
    service, add, factory, _ = ready
    add(1, 1, 2)
    add(2, 2, 3)
    service.db.commit()
    state = store.read(checks.DIRECTORY)
    state.update(day=NOW.date().isoformat(), used=store.DAILY_MAX - 1)
    store.write(checks.DIRECTORY, state)
    def answer(*args, **kwargs):
        assert store.read(checks.DIRECTORY)["used"] == store.DAILY_MAX
        return reply([IDEA] if wire.call_count == 1 else [ACCEPT])
    wire.side_effect = answer
    assert sweep(factory)["used"] == store.DAILY_MAX
    assert sweep(factory)["used"] == store.DAILY_MAX and wire.call_count == 2
    monkeypatch.setattr(worker, "datetime", Mock(now=Mock(return_value=NOW + timedelta(days=1))))
    wire.side_effect = [reply([IDEA]), reply([ACCEPT])]
    assert sweep(factory)["used"] == 1 and wire.call_count == 4
    assert sweep(factory)["used"] == 1 and wire.call_count == 4


def test_public_evidence_changed_between_calls_never_published(ready, wire):
    service, add, factory, _ = ready
    add(1, 1, 4)
    service.db.commit()

    def answer(*args, **kwargs):
        if wire.call_count == 2:
            service.db.get(Movie, 1).title = "Relinked"
            service.db.commit()
            return reply([ACCEPT])
        return reply([IDEA])

    wire.side_effect = answer
    state = sweep(factory)
    assert next(iter(state["entries"].values()))["status"] == "held"
    assert run(service)["catalogue"]["pair_review"]["pending"] == 1


def test_carry_review_method_through_new_year_not_before(ready, wire, monkeypatch):
    service, add, factory, _ = ready
    later = NOW + timedelta(days=14)
    monkeypatch.setattr(worker, "datetime", Mock(now=Mock(return_value=later)))
    add(1, 1, 4, "2027-01-02")
    add(1, 1, 4, "2026-12-30")
    service.db.commit()
    assert sweep(factory)["used"] == 1
    result = build_wrapped(service, "alpha", 2027, today=later.date())
    assert result["catalogue"]["pair_review"]["automatic"] == 1
    assert result["current"]["taste"]["themes"]["top"] == result["previous"]["taste"]["themes"]["top"]
    assert "pair_review" not in build_wrapped(service, "alpha", 2025, today=later.date())["catalogue"]
    assert not list(checks.DIRECTORY.glob("wrapped-2027*"))


def test_store_and_evidence_corruption_fail_closed(ready, wire):
    service, add, factory, _ = ready
    add(1, 1, 3)
    service.db.commit()
    state = sweep(factory)
    film = _films(service.db, [1])[1]
    entry = state["entries"][review_key(film)]
    entry["pairs"][0]["support"][0] += 1
    with pytest.raises(ValueError):
        valid_pairs(film, entry["pairs"])
    path = checks.DIRECTORY / store.FILE
    path.write_text(path.read_text().replace("disappearance", "island"))
    with pytest.raises(InsightRequestError) as err:
        run(service)
    assert err.value.status_code == 503
    worker.run_reviews(factory, stop=lambda: False)
    assert wire.call_count == 2


@pytest.mark.parametrize("theme, passage, expected", [
    ("ghost", "A ghost writer finishes his first memoir.", False),
    ("ghost", "Old friends reunite in a ghost town.", False),
    ("ghost", "She confronts the ghosts of her past.", False),
    ("ghost", "There are no ghosts in this building.", False),
    ("ghost", "A spectral ghost haunts their home.", True),
    ("ghost", "A ghostwriter meets a real ghost.", True),
    ("kidnapping", "The young prince has been abducted.", True),
    ("heist", "She leads the crew in a heist.", True),
    ("bank robbery", "She assembles an unlikely crew to rob the bank vault before the tunnel floods.", True),
    ("alien", "A solitary man feels alienated.", False),
])
def test_local_evidence_vetoes_even_unanimous_answers(theme, passage, expected):
    from services.automatic_pairs import supported
    assert supported(theme, [passage], {"traits": {"themes": ["ghost"]}}) is expected
