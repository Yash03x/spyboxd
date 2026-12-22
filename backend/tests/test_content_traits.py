from types import SimpleNamespace

from database.models import Movie, MovieEnrichment, Profile
from services.content_traits import catalogue_labels, film_themes, microgenres
from services.insights import InsightsService


def test_categories_are_evidenced_conjunctions_with_no_duplicate_or_production_tags():
    keywords = [{'name': 'time travel'}, {'name': 'Time Travel'}, {'name': 'aftercreditsstinger'}, None]
    assert film_themes(keywords) == ['time travel']
    assert microgenres([{'name': 'Science Fiction'}, {'name': 'Science Fiction'}], film_themes(keywords)) == ['Science Fiction · time travel']
    assert microgenres(['Drama'], ['drama']) == []
    assert catalogue_labels('time travel') == []
    assert catalogue_labels([{}, False, {'name': 'x' * 101}]) == []


def test_group_categories_preserve_viewers_distinct_films_and_unrated_samples(monkeypatch):
    service = InsightsService(None)
    profiles = [Profile(id=1, username='alpha'), Profile(id=2, username='bravo')]
    one = Movie(id=1, title='One', release_year=2020)
    two = Movie(id=2, title='Two', release_year=2021)
    enrichment = MovieEnrichment(genres=[{'name': 'Science Fiction'}], keywords=[{'name': 'time travel'}, {'name': 'time travel'}])
    states = [SimpleNamespace(profile_id=pid, movie_id=movie.id, movie=movie, rating=rating, liked=False, enrichment=enrichment)
              for pid, movie, rating in [(1, one, 4.0), (2, one, None), (1, two, 2.0)]]
    monkeypatch.setattr(service, '_resolve_profiles', lambda *_a, **_k: profiles)
    monkeypatch.setattr(service, '_state_rows', lambda *_a, **_k: states)
    monkeypatch.setattr(service, '_event_rows', lambda *_a, **_k: [])
    monkeypatch.setattr(service, '_semantic_neighbors', lambda *_a, **_k: [])
    monkeypatch.setattr(service, '_feature_coverage', lambda *_a, **_k: {'status': 'ready', 'warnings': [], 'blockers': []})
    queried = []
    def states_for_content(*_args, **kwargs):
        queried.append(kwargs)
        return states
    monkeypatch.setattr(service, '_state_rows', states_for_content)
    monkeypatch.setattr(service, '_semantic_neighbors', lambda *_a: (_ for _ in ()).throw(AssertionError('Unrequested semantic neighbors must not run')))
    result = service.taste_dna(['alpha', 'bravo'], dimensions=['theme', 'microgenre'], limit=50, sort_by='watched', include_neighbors=False)
    assert queried == [{'analytical_enrichment': True, 'content_only': True}]
    trait = result['dimensions']['microgenre'][0]
    assert trait['label'] == 'Science Fiction · time travel'
    assert trait['sample_size'] == 3 and trait['unique_films'] == 2
    assert trait['average_rating'] == 3.0
    assert trait['per_profile'][1]['rated_sample_size'] == 0
    assert trait['top_movies'] == []  # Nobody pretends both people rated the film.
    assert [example['watched_by'] for example in trait['examples']] == [['alpha', 'bravo'], ['alpha']]
    assert result['trait_coverage']['microgenre'] == {'films': 2, 'total_films': 2}


def test_labels_are_exact_explainable_and_normalised_across_films():
    from services import content_traits as traits

    terms, sources = traits.theme_evidence([
        "ＧＨＯＳＴ  writer", "ghost town", "ghosts of the past", "ghost bandits",
        "haunted house", "horror", "post-credits scene", "directorial debut", "based on a play",
        "Roadtrip", "road trip", "Road  trip", {"name": "gun fight"},
    ])
    assert "ghost" not in terms
    assert terms.count("road trip") == 1
    assert sources == {"gunfight": {"kind": "alias", "source": "gun fight"}}
    assert not set(terms) & {"directorial debut", "post-credits scene", "based on a play"}
    terms, sources = traits.theme_evidence(["ghost child", "vengeful ghost"])
    assert terms == ["ghost", "ghost child", "vengeful ghost"]
    assert sources["ghost"] == {"kind": "subtype", "source": "ghost child"}
    review = traits.FilmReview(sources=((("ghost",), "Review", "https://example.org/review"),))
    assert traits.theme_evidence([], review)[1]["ghost"]["source"] == "Review"
    assert traits.theme_evidence(["ghost", "ghost story"], review)[1] == {}
    assert traits.theme_evidence([]) == ([], {})
    assert microgenres(["Horror"], film_themes(["Horror", "Ghost", "ghosts"], review)) == ["Horror · ghost"]
    assert film_themes(["con man", "conman", "con artist"]) == ["con artist"]


def test_local_reviews_require_both_identities_and_yield_to_new_credits(tmp_path, monkeypatch):
    import json
    from services import content_traits as traits

    path = tmp_path / "reviews.json"
    assert traits.load_film_reviews(path) == {}
    url = "https://example.org/credits"
    row = {
        "language": {"previous": None, "code": "ja", "url": url},
        "runtime": {"minutes": 116, "url": url},
        "type": "episode", "letterboxd_id": "51", "tmdb_id": 82, "coordinates": [99, 0, 3],
        "synopsis": ["Roadtrip", "road trip"], "letterboxd_genres": ["Drama"],
        "review": {"url": url, "source": "Review", "themes": ["ghost"]},
        "origin": {"previous": ["XA", "XB"], "countries": ["NL", "CA"], "url": url},
    }
    path.write_text(json.dumps([row]))
    monkeypatch.setattr(traits, "FILM_REVIEWS", traits.load_film_reviews(path))
    review = traits.film_review("51", tmdb_episode_id=82)
    themes, sources = traits.theme_evidence([], review)
    assert themes == ["ghost", "road trip"]
    assert sources["road trip"]["url"].endswith("/tv/99/season/0/episode/3")
    assert sources["ghost"]["url"] == url
    assert review.genres_for(None) == ["Drama"]
    assert review.genres_for(["Action"]) == ["Action"]
    assert review.origin_for(["XB", "XA"]) == (["NL", "CA"], url)
    assert review.origin_for(["US"]) == (["US"], None)
    assert review.language_for(None) == ("ja", url)
    assert review.language_for("de") == ("de", None)
    assert review.runtime_for(None) == review.runtime_for(0) == (116, url)
    assert review.runtime_for(122) == (122, None)
    for other in (traits.film_review("51", 82), traits.film_review("51", tmdb_tv_id=82),
                  traits.film_review("52", tmdb_episode_id=82), traits.film_review("51"),
                  traits.film_review("51", 99, tmdb_episode_id=82)):
        assert other == traits.FilmReview()
    only = {"type": "letterboxd", "letterboxd_id": "51", "synopsis": ["ocean"]}
    path.write_text(json.dumps([only]))
    monkeypatch.setattr(traits, "FILM_REVIEWS", traits.load_film_reviews(path))
    assert film_themes([], traits.film_review("51")) == ["ocean"]
    assert film_themes([], traits.film_review("51", 82)) == []


def test_invalid_reviews_never_produce_partial_or_uncited_credits(tmp_path):
    import json
    from services.content_traits import load_film_reviews

    path = tmp_path / "reviews.json"
    good = {"letterboxd_id": "52", "tmdb_id": 88, "synopsis": ["astronaut"]}
    for bad in ({"synopsis": ["aftercreditsstinger"]}, {"type": "episode"}, {"tmdb_id": True},
                {"runtime": {"minutes": -2, "url": "https://example.org/film"}},
                {"runtime": {"minutes": True, "url": "https://example.org/film"}},
                {"runtime": {"minutes": 88}},
                {"language": {"previous": None, "code": "123", "url": "https://example.org/film"}},
                {"language": {"previous": "en", "url": "https://example.org/film"}},
                {"letterboxd_id": "abc"}, {"origin": {"countries": ["US"]}},
                {"review": {"url": "javascript:alert(1)", "source": "Bad", "themes": ["lost"]}},
                {"genre_credit": {"url": "http://example.org", "genres": ["Drama"]}}):
        path.write_text(json.dumps([good, {**good, "letterboxd_id": "41", **bad}]))
        assert load_film_reviews(path) == {}
    path.write_text(json.dumps([good, good]))
    assert load_film_reviews(path) == {}
    path.write_text("{")
    assert load_film_reviews(path) == {}


def test_catalogue_rules_are_exact_and_pinned(tmp_path):
    import json
    from hashlib import sha256
    from services import content_traits as traits

    path = tmp_path / "reviews.json"
    assert traits.read_catalogue(path) == ({}, "provider_only")
    item = {"letterboxd_id": "51", "tmdb_id": 82, "exclude_keywords": ["scene name"], "synopsis": ["island"]}
    path.write_text(json.dumps([item]))
    assert traits.read_catalogue(path)[1] == "unverified"
    path.with_suffix(".sha256").write_text(sha256(path.read_bytes()).hexdigest())
    reviews, status = traits.read_catalogue(path)
    assert status == "pinned"
    review = reviews["movie", 82, "51"]
    keywords = ["  scene name", "SCENE name sequel", "admiring", "suspenseful", "parallel universe",
                "warriors", "warrior", "gho\u200bst writer", "drama · conflict", "tv movie"]
    terms = ["ghost writer", "island", "parallel universe", "scene name sequel", "warrior"]
    assert film_themes(keywords, review) == film_themes(keywords[::-1], review) == terms
    assert "scene name" in film_themes(keywords)
    assert microgenres(["TV Movie", "Drama"], terms) == ["Drama · " + t for t in terms]
    path.write_text(json.dumps([{**item, "tmdb_id": 83}]))
    assert traits.read_catalogue(path) == ({}, "invalid")
    path.unlink()
    assert traits.read_catalogue(path) == ({}, "invalid")
