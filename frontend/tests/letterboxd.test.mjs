import test from 'node:test';
import assert from 'node:assert/strict';
import { canonicalLetterboxdFilmUrl } from '../src/lib/letterboxd.ts';

test('film links accept only canonical Letterboxd destinations', () => {
  assert.equal(canonicalLetterboxdFilmUrl('/film/film:12345'), 'https://letterboxd.com/film/film:12345/');
  assert.equal(canonicalLetterboxdFilmUrl('/film/arrival-2016/'), 'https://letterboxd.com/film/arrival-2016/');
  assert.equal(canonicalLetterboxdFilmUrl('https://LETTERBOXD.com:443/film/arrival-2016'), 'https://letterboxd.com/film/arrival-2016/');
});

test('film links reject alternate origins and parser-confusing forms', () => {
  for (const href of [
    '/film/film:0/',
    '/film/film:01234/',
    '/film/film%3A1234/',
    '/film/film:123456789012345678/',
    '/film/film:not-a-number/',
    '//attacker.example/film/arrival-2016/',
    'javascript:alert(1)',
    'https://letterboxd.com.attacker.example/film/arrival-2016/',
    'https://letterboxd.com@attacker.example/film/arrival-2016/',
    'https://@letterboxd.com/film/arrival-2016/',
    'https://attacker@letterboxd.com/film/arrival-2016/',
    'https://letterboxd.com:444/film/arrival-2016/',
    'https://letterboxd.com:/film/arrival-2016/',
    'https:\\letterboxd.com\\film\\arrival-2016\\',
    'https://letterboxd.com/member/arrival-2016/',
    'https://letterboxd.com/film/arrival-2016/reviews/',
    'https://letterboxd.com/film/placeholder/../arrival-2016/',
    'https://letterboxd.com/film/placeholder/%2e%2e/arrival-2016/',
    'https://letterboxd.com/film/arrival-2016/?from=provider',
    'https://letterboxd.com/film/arrival-2016/?',
    'https://letterboxd.com/film/arrival%2F2016/',
  ]) assert.equal(canonicalLetterboxdFilmUrl(href), null);
});
