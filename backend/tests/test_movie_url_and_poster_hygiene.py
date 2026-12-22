"""Movie links must be absolute and placeholder posters must never persist."""
from __future__ import annotations

from bs4 import BeautifulSoup
import pytest
from sqlalchemy import BigInteger, Integer, create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker

from backend.database.models import Movie, Profile, ProfileSync
from backend.services.import_contracts import MovieIdentity, movie_identity_from_row, normalize_letterboxd_film_url
from backend.services.movie_resolver import MovieResolver
from scraper_html import EnhancedLetterboxdScraper


@compiles(BigInteger, "sqlite")
def _compile_big_integer_as_sqlite_integer(_type, _compiler, **_kwargs):
    return Integer().compile(dialect=_compiler.dialect)


EMPTY_POSTER = "https://s.ltrbxd.com/static/img/empty-poster-150-DtnLDE3k.png"


def _session():
    engine = create_engine("sqlite:///:memory:")
    for table in (Profile.__table__, ProfileSync.__table__, Movie.__table__):
        table.create(engine, checkfirst=True)
    return sessionmaker(bind=engine, expire_on_commit=False)()


def _identity(**overrides) -> MovieIdentity:
    values = {
        "title": "The Dark Knight",
        "release_year": 2008,
        "letterboxd_id": "51896",
        "letterboxd_slug": "the-dark-knight",
        "letterboxd_url": "/film/the-dark-knight/",
        "poster_url": EMPTY_POSTER,
    }
    values.update(overrides)
    return MovieIdentity(**values)


def test_relative_film_link_is_stored_absolute():
    # A site-relative href would render as an in-app link.
    db = _session()
    movie = MovieResolver(db, profile_sync_id=1).resolve(_identity())
    assert movie.letterboxd_url == "https://letterboxd.com/film/the-dark-knight/"
    db.close()


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("/film/the-dark-knight/", "https://letterboxd.com/film/the-dark-knight/"),
        ("/film/film:12345", "https://letterboxd.com/film/film:12345/"),
        ("https://letterboxd.com/film/the-dark-knight", "https://letterboxd.com/film/the-dark-knight/"),
        ("https://LETTERBOXD.com:443/film/the-dark-knight/", "https://letterboxd.com/film/the-dark-knight/"),
    ],
)
def test_film_links_are_canonicalized(value, expected):
    assert normalize_letterboxd_film_url(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        "//attacker.example/film/the-dark-knight/",
        "/film/film:0/",
        "/film/film:01234/",
        "/film/film%3A1234/",
        "/film/film:123456789012345678/",
        "/film/film:not-a-number/",
        "http://letterboxd.com/film/the-dark-knight/",
        "javascript:alert(1)",
        "data:text/html,attack",
        "file:///film/the-dark-knight/",
        "https://letterboxd.com.attacker.example/film/the-dark-knight/",
        "https://letterboxd.com@attacker.example/film/the-dark-knight/",
        "https://@letterboxd.com/film/the-dark-knight/",
        "https://attacker@letterboxd.com/film/the-dark-knight/",
        "https://letterboxd.com:444/film/the-dark-knight/",
        "https://letterboxd.com:/film/the-dark-knight/",
        "https://www.letterboxd.com/film/the-dark-knight/",
        "https:\\letterboxd.com\\film\\the-dark-knight\\",
        "https://letterboxd.com/member/film/the-dark-knight/",
        "https://letterboxd.com/film/the-dark-knight/reviews/",
        "https://letterboxd.com/film/placeholder/../the-dark-knight/",
        "https://letterboxd.com/film/placeholder/%2e%2e/the-dark-knight/",
        "https://letterboxd.com/film/the-dark-knight/?from=provider",
        "https://letterboxd.com/film/the-dark-knight/?",
        "https://letterboxd.com/film/the-dark-knight/#reviews",
        "https://letterboxd.com/film/the%2Fdark-knight/",
    ],
)
def test_noncanonical_film_links_are_rejected(value):
    assert normalize_letterboxd_film_url(value) is None


def test_numeric_film_link_must_agree_with_the_source_id():
    row = {"Name": "Future film", "Film_ID": "12345", "Film_URL": "/film/film:12345/"}
    identity = movie_identity_from_row(row)
    assert identity.letterboxd_slug == "film:12345"
    with _session() as db:
        resolver = MovieResolver(db, profile_sync_id=1)
        movie = resolver.resolve(identity)
        assert movie.letterboxd_url == "https://letterboxd.com/film/film:12345/"
        mismatch = movie_identity_from_row({**row, "Film_URL": "/film/film:23456/", "Slug": "film:23456"})
        assert mismatch.letterboxd_url is None
        assert mismatch.letterboxd_slug is None
        assert resolver.resolve(mismatch).letterboxd_url == movie.letterboxd_url
        assert movie.letterboxd_url == "https://letterboxd.com/film/film:12345/"


def test_resolver_does_not_persist_an_unsafe_film_link():
    with _session() as db:
        movie = MovieResolver(db, profile_sync_id=1).resolve(
            _identity(letterboxd_url="https://attacker.example/film/the-dark-knight/")
        )
        assert movie.letterboxd_url is None


def test_resolver_repairs_an_existing_unsafe_film_link():
    with _session() as db:
        resolver = MovieResolver(db, profile_sync_id=1)
        movie = resolver.resolve(_identity())
        movie.letterboxd_url = "https://attacker.example/film/the-dark-knight/"
        resolver.resolve(_identity())
        assert movie.letterboxd_url == "https://letterboxd.com/film/the-dark-knight/"


def test_movie_id_repairs_only_a_split_key_with_matching_source_evidence():
    with _session() as db:
        movie = MovieResolver(db, profile_sync_id=1).resolve(_identity())
        movie.letterboxd_id = "old-id"
        db.flush()
        MovieResolver(db, profile_sync_id=2).resolve(_identity())
        assert movie.letterboxd_id == "51896"
        assert movie.canonical_key == "letterboxd:51896"
        MovieResolver(db, profile_sync_id=3).resolve(_identity(letterboxd_id=None))
        assert movie.canonical_key == "letterboxd:51896"
        MovieResolver(db, profile_sync_id=4).resolve(_identity(letterboxd_id="different-id"))
        assert movie.letterboxd_id == "51896"
        assert movie.canonical_key == "letterboxd:51896"


def test_placeholder_poster_is_never_persisted():
    # Letterboxd resolves posters client-side; the scraped src is a static
    # placeholder that would otherwise block TMDB artwork forever.
    db = _session()
    movie = MovieResolver(db, profile_sync_id=1).resolve(_identity())
    assert movie.poster_url is None
    db.close()


def test_reassigned_slug_cannot_move_a_new_identity_onto_the_old_history():
    with _session() as db:
        resolver = MovieResolver(db, profile_sync_id=1)
        first = _identity(title="Another Train", release_year=2007, letterboxd_id="182",
                          letterboxd_slug="another-train", letterboxd_url="/film/another-train/")
        second = _identity(title="Another Train", release_year=2007, letterboxd_id="183",
                           letterboxd_slug="another-train", letterboxd_url="/film/another-train/")
        a = resolver.resolve(first)
        a.tmdb_id = 901
        b = resolver.resolve(second)
        assert a.id != b.id
        assert (a.letterboxd_id, a.tmdb_id) == ("182", 901)
        assert (b.letterboxd_id, b.tmdb_id) == ("183", None)
        assert resolver.resolve(first) == a and resolver.resolve(second) == b
        for check in (resolver, MovieResolver(db, profile_sync_id=2)):
            with pytest.raises(ValueError, match="Ambiguous"):
                check.resolve(_identity(title="Another Train", release_year=2007, letterboxd_id=None,
                                        letterboxd_slug="another-train", letterboxd_url="/film/another-train/"))


def test_existing_placeholder_and_relative_values_are_upgraded():
    db = _session()
    resolver = MovieResolver(db, profile_sync_id=1)
    movie = resolver.resolve(_identity())
    movie.poster_url = EMPTY_POSTER
    movie.letterboxd_url = "/film/the-dark-knight/"
    db.flush()

    MovieResolver(db, profile_sync_id=2).resolve(
        _identity(poster_url="https://a.ltrbxd.com/real-poster.jpg")
    )
    assert movie.poster_url == "https://a.ltrbxd.com/real-poster.jpg"
    assert movie.letterboxd_url == "https://letterboxd.com/film/the-dark-knight/"
    db.close()


PROFILE_METADATA_MARKUP = """
<section class="profile-metadata js-profile-metadata">
  <div class="metadatum -has-label"><span class="label">🇩🇪</span></div>
  <a class="metadatum -has-label" href="https://myanimelist.net/profile/whiteknight03X"
     rel="me nofollow"><span class="label">myanimelist.net</span></a>
  <a class="metadatum -has-label" href="https://twitter.com/InfiniteVibesss"
     rel="me nofollow"><span class="label">InfiniteVibesss</span></a>
  <a class="metadatum" href="/whiteknight03x/films/">Films</a>
</section>
"""


def _scrape_metadata(markup: str):
    """Exercise the scraper's own extraction, not a copy of it."""
    soup = BeautifulSoup(markup, "html.parser")
    profile_metadata = soup.select_one(
        "section.profile-metadata, div.profile-metadata, .js-profile-metadata"
    )
    anchors = profile_metadata.select("a.metadatum[href], a.url[href]")
    return EnhancedLetterboxdScraper._extract_external_links(anchors)


def test_all_external_profile_links_are_captured():
    # Letterboxd allows several links; only one used to survive.
    links = _scrape_metadata(PROFILE_METADATA_MARKUP)
    assert [link["url"] for link in links] == [
        "https://myanimelist.net/profile/whiteknight03X",
        "https://twitter.com/InfiniteVibesss",
    ]
    assert links[1]["label"] == "InfiniteVibesss"
    # Internal Letterboxd navigation is not an external link.
    assert all("letterboxd.com" not in link["url"] for link in links)


def test_letterboxd_host_check_is_not_a_substring_match():
    is_lbx = EnhancedLetterboxdScraper._is_letterboxd_host
    assert is_lbx("https://letterboxd.com/user/") is True
    assert is_lbx("https://www.letterboxd.com/user/") is True
    # A lookalike domain that merely contains the string is not Letterboxd,
    # and a host that ends with it must be a real subdomain.
    assert is_lbx("https://letterboxd.com.attacker.example/") is False
    assert is_lbx("https://notletterboxd.com/") is False
    assert is_lbx("https://myanimelist.net/profile/x") is False


def test_slug_without_id_cannot_be_reused_by_an_unrelated_year_and_title():
    with _session() as db:
        resolver = MovieResolver(db, profile_sync_id=1)
        original = resolver.resolve(_identity())
        with pytest.raises(ValueError, match="title and year"):
            resolver.resolve(_identity(title="The Red House", release_year=1994, letterboxd_id=None))
        assert original.letterboxd_id == "51896" and original.release_year == 2008
