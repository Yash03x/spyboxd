"""The full-loader must preserve the HTTP transport's coherent header profile."""
from types import SimpleNamespace
from unittest.mock import call, Mock

import pytest
from bs4 import BeautifulSoup

import scraper_html


@pytest.mark.parametrize('use_curl', [True, False])
def test_scraper_preserves_transport_managed_headers(monkeypatch, tmp_path, use_curl):
    managed = {
        'User-Agent': 'transport-selected-user-agent',
        'Sec-Ch-Ua': 'transport-selected-client-hints',
        'Sec-Ch-Ua-Platform': 'transport-selected-platform',
        'Accept': 'transport-selected-accept',
        'Accept-Encoding': 'transport-selected-encoding',
    }
    session = Mock(headers=dict(managed))
    factory = Mock(return_value=session)
    if use_curl:
        monkeypatch.setattr(scraper_html, 'curl_requests', SimpleNamespace(Session=factory))
    else:
        monkeypatch.setattr(scraper_html, 'curl_requests', None)
        monkeypatch.setattr(scraper_html.cloudscraper, 'create_scraper', factory)

    scraper = scraper_html.EnhancedLetterboxdScraper('viewer', str(tmp_path))

    assert scraper.session is session
    assert {name: session.headers[name] for name in managed} == managed
    assert session.headers['Accept-Language'] == 'en-US,en;q=0.9'
    assert set(session.headers) == set(managed) | {'Accept-Language'}
    if use_curl:
        factory.assert_called_once_with(impersonate='chrome')
    else:
        factory.assert_called_once_with(
            browser={'browser': 'chrome', 'platform': 'darwin', 'mobile': False},
            disableCloudflareV1=True,
        )


def test_scraper_does_not_install_a_frozen_browser_profile(monkeypatch, tmp_path):
    session = Mock(headers={})
    monkeypatch.setattr(scraper_html, 'curl_requests', SimpleNamespace(
        Session=Mock(return_value=session),
    ))

    scraper_html.EnhancedLetterboxdScraper('viewer', str(tmp_path))

    assert session.headers == {'Accept-Language': 'en-US,en;q=0.9'}


def _scraper_with_session(session):
    scraper = scraper_html.EnhancedLetterboxdScraper.__new__(
        scraper_html.EnhancedLetterboxdScraper
    )
    scraper.session = session
    scraper._curl_impersonation = False
    return scraper


@pytest.mark.parametrize(
    'url',
    [
        'http://letterboxd.com/viewer/films/',
        'https://letterboxd.com.attacker.example/viewer/films/',
        'https://user:secret@letterboxd.com/viewer/films/',
        'https://letterboxd.com:444/viewer/films/',
        'https://letterboxd.com:/viewer/films/',
        'https://127.0.0.1/admin',
        'https://169.254.169.254/latest/meta-data/',
        'https://192.168.1.10/admin',
    ],
)
def test_scraper_rejects_untrusted_request_origins(url):
    session = Mock()
    scraper = _scraper_with_session(session)

    with pytest.raises(scraper_html.ScrapeValidationError):
        scraper.fetch_with_retry(url)

    session.get.assert_not_called()


@pytest.mark.parametrize(
    'href',
    [
        'https://attacker.example/page/2/',
        '//127.0.0.1/admin',
        'http://letterboxd.com/viewer/films/page/2/',
    ],
)
def test_pagination_rejects_untrusted_destinations(href):
    soup = BeautifulSoup(f'<a rel="next" href="{href}">Next</a>', 'html.parser')

    with pytest.raises(scraper_html.ScrapeValidationError):
        scraper_html.EnhancedLetterboxdScraper._next_page_url(
            soup, 'https://letterboxd.com/viewer/films/'
        )


def test_pagination_accepts_relative_letterboxd_link():
    soup = BeautifulSoup('<a rel="next" href="page/2/">Next</a>', 'html.parser')

    assert scraper_html.EnhancedLetterboxdScraper._next_page_url(
        soup, 'https://letterboxd.com/viewer/films/'
    ) == 'https://letterboxd.com/viewer/films/page/2/'


def test_list_memberships_reject_cross_origin_list_url():
    scraper = _scraper_with_session(Mock())

    with pytest.raises(scraper_html.ScrapeValidationError):
        scraper._scrape_list_memberships([
            {
                'title': 'Untrusted list',
                'url': 'https://192.168.1.10/private-list/',
                'film_count': 1,
            }
        ])

    scraper.session.get.assert_not_called()


def test_scraper_rejects_cross_origin_redirect_without_following_it():
    redirect = SimpleNamespace(
        status_code=302,
        headers={'Location': 'http://127.0.0.1/admin'},
    )
    session = Mock()
    session.get.return_value = redirect
    scraper = _scraper_with_session(session)

    with pytest.raises(scraper_html.ScrapeValidationError):
        scraper.fetch_with_retry('https://letterboxd.com/viewer/films/')

    session.get.assert_called_once_with(
        'https://letterboxd.com/viewer/films/', timeout=30, allow_redirects=False
    )


def test_scraper_follows_bounded_same_origin_redirect():
    redirect = SimpleNamespace(status_code=302, headers={'Location': '/viewer/films/page/2/'})
    final = Mock(status_code=200)
    session = Mock()
    session.get.side_effect = [redirect, final]
    scraper = _scraper_with_session(session)

    assert scraper.fetch_with_retry('https://letterboxd.com/viewer/films/') is final
    assert session.get.call_args_list == [
        call('https://letterboxd.com/viewer/films/', timeout=30, allow_redirects=False),
        call('https://letterboxd.com/viewer/films/page/2/', timeout=30, allow_redirects=False),
    ]
    final.raise_for_status.assert_called_once_with()


def test_scraper_stops_at_redirect_limit():
    redirect = SimpleNamespace(status_code=302, headers={'Location': '/viewer/films/'})
    session = Mock()
    session.get.side_effect = [redirect] * 6
    scraper = _scraper_with_session(session)

    with pytest.raises(scraper_html.ScrapeValidationError, match='5-redirect limit'):
        scraper.fetch_with_retry('https://letterboxd.com/viewer/films/')

    assert session.get.call_count == 6
