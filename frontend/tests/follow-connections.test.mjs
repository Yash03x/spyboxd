import assert from 'node:assert/strict';
import test from 'node:test';

import { commentCounterpart, followConnections } from '../src/lib/followConnections.ts';

const edge = (counterpart_username, direction, extra = {}) => ({
  counterpart_username, direction, removed_at: null, ...extra,
});

test('follow state keeps each direction, scopes navigation and merges case variants', () => {
  assert.deepEqual(followConnections([
    edge('outside', 'follower', { is_imported_profile: true }),
    edge('overlap', 'follower', { is_mutual: true }),
    edge('echo', 'following'),
    edge('ECHO', 'follower'),
    edge('echo', 'following'),
    edge('alpha', 'following'),
    edge('alpha', 'follower', { removed_at: '2026-07-12' }),
    edge('old', 'following', { removed_at: '2026-07-12' }),
  ], ['alpha', 'Echo']), [
    { username: 'Echo', kind: 'mutual', tracked: true },
    { username: 'alpha', kind: 'following', tracked: true },
    { username: 'overlap', kind: 'mutual', tracked: false },
    { username: 'outside', kind: 'follower', tracked: false },
  ]);
});

test('exported comment targets require a member URL on the correct site', () => {
  assert.equal(commentCounterpart('https://www.letterboxd.com/Alpha/film/example/'), 'alpha');
  assert.equal(commentCounterpart('https://letterboxd.com/Bravo/'), 'bravo');
  for (const value of ['invalid', 'https://boxd.it/short', 'https://site.test/letterboxd.com/name/',
    'https://otherletterboxd.com/member/', 'https://letterboxd.com/film/name/',
    'https://letterboxd.com/', 'https://letterboxd.com/members/following/']) {
    assert.equal(commentCounterpart(value), null);
  }
});
