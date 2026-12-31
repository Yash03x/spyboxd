import test from 'node:test';
import assert from 'node:assert/strict';
import { recentActivity } from '../src/lib/recentActivity.ts';

const watch = { movie_title: 'Echo', movie_year: 2001, rating: 3, watched_date: '2026-07-12' };

test('different film IDs with the same title and year stay separate, while reviews keep missing stars', () => {
  const entries = recentActivity({
    recent_watching_trend: [
      { ...watch, movie_id: 1 }, { ...watch, movie_id: 2, rating: 4, is_rewatch: true },
      { ...watch, movie_id: 1, watched_date: '2026-06-01' },
    ],
    recent_ratings: [{ ...watch, movie_id: 2, rating: 4 }],
    recent_reviews: [{ ...watch, movie_id: 1, published_date: watch.watched_date, rating: null }],
  });
  assert.deepEqual(entries.map(row => [row.kind, row.star, row.when]), [
    ['review', 3, '2026-07-12'], ['rewatch', 4, '2026-07-12'], ['watch', 3, '2026-06-01'],
  ]);
});

test('legacy activity distinguishes release years, skips undated entries and limits after merging', () => {
  const entries = recentActivity({
    recent_watching_trend: [watch, { ...watch, movie_year: 1970, rating: null }],
    recent_ratings: [watch, { ...watch, watched_date: null }],
    recent_reviews: Array.from({ length: 11 }, (_, i) => ({
      ...watch, published_date: `2026-06-${i + 10}`,
    })),
  });
  assert.equal(entries.length, 10);
  assert.equal(entries[0].kind, 'rating');
  assert.equal(entries[1].kind, 'watch');
  assert.equal(entries[1].star, null);
  assert.equal(entries[2].when, '2026-06-20');
  assert.equal(entries.at(-1).when, '2026-06-13');
  assert.deepEqual(recentActivity(), []);
});
