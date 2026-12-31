import test from 'node:test';
import assert from 'node:assert/strict';
import {
  animeChangeFilters, animeFilters, animeHref, animeIssues, filterAnime,
  filterAnimeChanges, remainingEpisodes,
} from '../src/lib/anime.ts';
import { safeWorkspaceHref } from '../src/lib/workspacePreferences.ts';

const rows = [
  { mal_id: 1, title: 'Bravo', media_type: 'TV', status: 'completed', score: 9, episodes: 12, episodes_watched: 12, finished_date: '2025-01-01', started_date: '2025-01-01', issues: [] },
  { mal_id: 2, title: 'Alpha', media_type: 'Movie', status: 'completed', score: null, episodes: 1, episodes_watched: 1, finished_date: null, started_date: null, issues: [] },
  { mal_id: 3, title: 'Charlie', media_type: 'TV', status: 'watching', score: 9, episodes: null, episodes_watched: 2, finished_date: null, started_date: '2099-01-01', issues: [] },
  { mal_id: 4, title: 'Delta', media_type: 'TV', status: 'on_hold', score: 6, episodes: 12, episodes_watched: 13, finished_date: null, started_date: null, issues: ['progress_exceeds_total'] },
];
const select = (query) => filterAnime(rows, animeFilters(new URLSearchParams(query)), '2026-01-01');

test('anime filters combine, and unscored means null rather than zero', () => {
  assert.deepEqual(select('anime_status=completed&anime_format=TV&anime_score=9').map(r => r.mal_id), [1]);
  assert.deepEqual(select('anime_score=unrated').map(r => r.mal_id), [2]);
  assert.deepEqual(select('anime_q=2').map(r => r.mal_id), [2]);
  assert.equal(select('anime_q=no-match').length, 0);
});
test('timeline drilldowns require completed titles and valid non-future dates', () => {
  assert.deepEqual(select('anime_year=2025').map(r => r.mal_id), [1]);
  assert.deepEqual(select('anime_year=undated').map(r => r.mal_id), [2]);
  assert.deepEqual(select('anime_issue=future_date').map(r => r.mal_id), [3]);
  assert.deepEqual(select('anime_issue=progress_exceeds_total').map(r => r.mal_id), [4]);
});
test('stable sorting keeps missing values last without mutating original rows', () => {
  assert.deepEqual(select('anime_sort=score').map(r => r.mal_id), [1, 3, 4, 2]);
  assert.deepEqual(select('anime_sort=remaining').map(r => r.mal_id), [2, 1, 3, 4]);
  assert.equal(remainingEpisodes(rows[2]), null);
  assert.equal(remainingEpisodes(rows[3]), null);
  assert.equal(rows[0].title, 'Bravo');
});
test('invalid query values have safe defaults and pins preserve supported anime filters', () => {
  const filter = animeFilters(new URLSearchParams('anime_status=__proto__&anime_score=-1&anime_year=bad&anime_page=1e30&anime_sort=nope'));
  assert.equal(filter.status, ''); assert.equal(filter.score, ''); assert.equal(filter.year, ''); assert.equal(filter.page, 0); assert.equal(filter.sort, 'title');
  const href = animeHref({ tab: 'library', anime_score: 9, anime_status: 'completed' }, '123');
  assert.equal(safeWorkspaceHref(href), href);
  assert.equal(new URL(href, 'https://test').searchParams.get('anime_snapshot'), '123');
});

test('metadata filters intersect without counting unstarted titles as watched', () => {
  const input = [
    { ...rows[0], metadata: { genres: ['Drama'], studios: ['Example Studio'] } },
    { ...rows[1], metadata: { genres: ['Drama'], studios: ['Example Studio'] }, status: 'plan_to_watch', episodes_watched: 0 },
    rows[2],
  ];
  const filters = animeFilters(new URLSearchParams('anime_genre=Drama&anime_studio=Example+Studio&anime_scope=watched'));
  assert.deepEqual(filterAnime(input, filters, '2026-01-01').map(row => row.mal_id), [1]);
  const href = animeHref({ tab: 'library', anime_genre: 'Drama', anime_scope: 'watched' });
  assert.equal(safeWorkspaceHref(href), href);
});

test('exact-title drilldowns cannot include another title with the same number in its name', () => {
  const input = [rows[0], { ...rows[1], title: 'Season 1' }];
  assert.deepEqual(filterAnime(input, animeFilters(new URLSearchParams('anime_id=1')), '2026-01-01').map(row => row.mal_id), [1]);
  assert.equal(safeWorkspaceHref('/anime?tab=library&anime_id=1'), '/anime?tab=library&anime_id=1');
  assert.equal(animeFilters(new URLSearchParams('anime_id=-1')).id, null);
});

test('theme and microgenre drilldowns retain their exact intersection and snapshot', () => {
  const metadata = { genres: ['Drama'], studios: [], themes: ['Coming of Age'], microgenres: ['Drama · Coming of Age'] };
  const input = [{ ...rows[0], metadata }, rows[1], { ...rows[2], metadata: { ...metadata, microgenres: [] } }];
  const href = animeHref({ tab: 'library', anime_theme: 'Coming of Age', anime_microgenre: 'Drama · Coming of Age', anime_scope: 'watched' }, '7');
  assert.equal(safeWorkspaceHref(href), href);
  assert.deepEqual(filterAnime(input, animeFilters(new URL(href, 'https://test').searchParams), '2026-01-01').map(row => row.mal_id), [1]);
});

test('monthly evidence follows the selected calendar cutoff and completion status', () => {
  const cutoff = '2025-01-02';
  const input = [rows[0], rows[1],
    { ...rows[2], started_date: '2025-01-02', finished_date: '2025-01-02' },
    { ...rows[0], mal_id: 5, started_date: '2024-12-20', finished_date: '2025-01-03' }];
  const ids = query => filterAnime(input, animeFilters(new URLSearchParams(query)), cutoff).map(r => r.mal_id);
  assert.deepEqual(ids('anime_start_month=2025-01'), [1, 3]);
  assert.deepEqual(ids('anime_finish_month=2025-01'), [1]);
  assert.deepEqual(ids('anime_year=future'), [5]);
  assert.deepEqual(ids('anime_year=undated'), [2]);
  assert.deepEqual(animeIssues(input[3], cutoff), ['future_date']);
  assert.deepEqual(animeIssues(input[3], '2025-01-03'), []);
  assert.deepEqual(input[3].issues, []);
  const invalid = animeFilters(new URLSearchParams('anime_finish_month=2025-13&anime_start_month=2025-00'));
  assert.equal(invalid.finishMonth, '');
  assert.equal(invalid.startMonth, '');
});

test('scored watched evidence matches the affinity training population', () => {
  const metadata = { genres: ['Drama'], studios: [], themes: [] };
  const input = [...rows.map(row => ({ ...row, metadata })),
    { ...rows[0], mal_id: 5, status: 'plan_to_watch', metadata }];
  const filters = animeFilters(new URLSearchParams('anime_genre=Drama&anime_scope=watched&anime_score=rated'));
  assert.deepEqual(filterAnime(input, filters, '2026-01-01').map(row => row.mal_id), [1, 3, 4]);
});

test('comparison search matches either saved title or the MAL ID and preserves the pair in pins', () => {
  const input = [
    { mal_id: 1, kind: 'changed', title: 'New title', before: { title: 'Old harbour' }, after: { title: 'New title' } },
    { mal_id: 2, kind: 'removed', title: 'Old harbour', before: { title: 'Old harbour' }, after: null },
  ];
  const href = animeHref({
    tab: 'changes', anime_before: 7, anime_after: 19, anime_change_kind: 'changed',
    anime_change_q: ' OLD ', anime_change_page: 2,
  });
  assert.equal(safeWorkspaceHref(href), href);
  const filters = animeChangeFilters(new URL(href, 'https://test').searchParams);
  assert.equal(filters.page, 2);
  assert.deepEqual(filterAnimeChanges(input, filters), [input[0]]);
  assert.deepEqual(filterAnimeChanges(input, { ...filters, q: 'new' }), [input[0]]);
  assert.deepEqual(filterAnimeChanges(input, { ...filters, kind: '', q: '2' }), [input[1]]);
  const invalid = animeChangeFilters(new URLSearchParams('anime_change_kind=bogus&anime_change_page=-1'));
  assert.equal(invalid.kind, '');
  assert.equal(invalid.page, 0);
});
