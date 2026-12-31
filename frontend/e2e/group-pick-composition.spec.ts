import { expect, test } from '@playwright/test';

import { installApiMocks } from './fixtures/api';

/**
 * "6 ranked candidates" says nothing on its own: six films nobody has queued
 * and six on everybody's list are different answers to the same question. The
 * count is qualified by what actually makes a pick work.
 */
test.beforeEach(async ({ page }) => {
  await installApiMocks(page);
});

test('the candidate count is qualified by watchlist overlap and availability', async ({ page }) => {
  await page.goto('/tonight?tab=picks');

  const panel = page.locator('.terminal-root section', { hasText: "TONIGHT'S SHORTLIST" }).first();
  await expect(panel).toContainText('RANKED CANDIDATES');
  await expect(panel).toContainText("ON EVERYONE'S WATCHLIST");
  await expect(panel).toContainText('NOBODY HAS SEEN');
  // Subscription only, matching what Tonight › Leaving soon counts: the
  // payload also carries rent and buy offers, and calling those "streaming"
  // made the two tabs disagree about the same film.
  await expect(panel).toContainText('ON A SUBSCRIPTION IN');
  // And the count is the length of the table, not a larger set it was cut from.
  // The fixture's summary counts six candidates against two rendered, so
  // the truncation-aware branch must fire — the old copy claimed "never cut"
  // against a total that could not disagree with the table.
  await expect(panel).toContainText('6 candidates cleared the filters; the 2 below are the best fits');
});

test('public list picks preserve the group and filters and show matching rental evidence', async ({ page }) => {
  const profiles = ['alpha', 'bravo'];
  const list = { id: 7, owner: 'alpha', name: 'Fixture ranking', movie_count: 3, is_ranked: true };
  await page.route('**/api/public-lists?*', route => route.fulfill({ json: {
    selected_profiles: profiles, summary: { available_lists: 1, total_movie_items: 3 }, lists: [list],
  } }));
  await page.route('**/api/watch-together?*', route => route.fulfill({ json: {
    selected_profiles: profiles, mode: 'list_mission', region: 'DE', selected_list: list,
    coverage: { status: 'ready', warnings: [], blockers: [] }, summary: { candidates: 1 },
    recommendations: [{
      movie: {
        movie_id: 401, title: 'Example film', year: 2022, runtime_minutes: 99, genres: ['Drama'],
        providers: [
          { id: 4, type: 'flatrate', name: 'Synthetic Stream', regions: ['DE'] },
          { id: 5, type: 'rent', name: 'Synthetic Rental', regions: ['DE'] },
        ],
      },
      on_watchlist_by: [], watched_by: ['alpha'], unseen_by: ['bravo'], liked_by: [],
      group_fit_score: 70, reasons: ['#2 on the imported public list'],
    }],
  } }));
  await page.goto('/tonight?tab=lists&profiles=alpha&profiles=bravo&region=DE&availability=rent&genre=Drama&max_runtime=120');
  const request = page.waitForRequest(req => req.url().includes('/api/watch-together?'));
  await page.getByRole('link', { name: /Fixture ranking/ }).click();
  const api = new URL((await request).url()).searchParams;
  expect(api.getAll('profiles')).toEqual(profiles);
  for (const [key, value] of Object.entries({
    region: 'DE', availability: 'rent', genre: 'Drama', max_runtime: '120', mode: 'list_mission', list_id: '7',
  })) expect(api.get(key)).toBe(value);
  await expect(page.getByLabel('Pick source')).toHaveValue('list_mission');
  const panel = page.getByRole('region', { name: "TONIGHT'S SHORTLIST", exact: true });
  await expect(panel).toContainText('Synthetic Rental (rent)');
  await expect(panel).not.toContainText('Synthetic Stream');
  await panel.getByRole('link', { name: /Example film/ }).click();
  await expect(page).toHaveURL(/pick=401#pick-reason$/);
  await expect(page.getByText(/The score uses list position/)).toBeVisible();
  await page.reload();
  await page.getByRole('link', { name: 'Change public list' }).click();
  await expect(page.getByRole('link', { name: /Fixture ranking/ })).toBeVisible();
  expect(new URL(page.url()).searchParams.getAll('profiles')).toEqual(profiles);
});

test('pick sources fix incompatible rewatch choices without changing the group', async ({ page }) => {
  await page.goto('/tonight?profiles=alpha&profiles=bravo&pick=99&genre=Drama&rewatch=unseen');
  const source = page.getByLabel('Pick source');
  const rewatch = page.getByLabel('Rewatches', { exact: true });
  for (const [mode, expected] of [['collective_blind_spots', 'allow'], ['unseen_pick', 'unseen']]) {
    const request = page.waitForRequest(req => req.url().includes('/api/watch-together?') && req.url().includes('mode=' + mode));
    await source.selectOption(mode);
    const params = new URL((await request).url()).searchParams;
    expect(params.getAll('profiles')).toEqual(['alpha', 'bravo']);
    expect(params.get('rewatch')).toBe(expected);
    expect(params.get('genre')).toBe('Drama');
    await expect(rewatch).toBeDisabled();
    await expect(rewatch).toHaveValue(expected);
    expect(new URL(page.url()).searchParams.has('pick')).toBe(false);
  }
  await page.goBack();
  await expect(source).toHaveValue('collective_blind_spots');
  await source.selectOption('watchlist_overlap');
  await expect(rewatch).toBeEnabled();
  await source.selectOption('list_mission');
  await expect(page.getByRole('heading', { name: 'WORK THROUGH A LIST' })).toBeVisible();
});

test('unavailable profiles never fall back to unrelated picks', async ({ page }) => {
  const requests: string[] = [];
  page.on('request', req => {
    if (req.url().includes('/api/watch-together?')) requests.push(req.url());
  });
  await page.goto('/tonight?profiles=outside&genre=Drama');
  await expect(page.getByLabel('Genre', { exact: true })).toBeEnabled();
  await expect(page.getByText('PROFILES · 0 selected', { exact: true })).toBeVisible();
  await page.getByRole('link', { name: 'Clear filters', exact: true }).click();
  await expect(page.getByLabel('Genre', { exact: true })).toHaveValue('');
  expect(new URL(page.url()).searchParams.getAll('profiles')).toEqual(['']);
  expect(requests).toEqual([]);
});

test('a later public list stays selectable with the full totals and current filters', async ({ page }) => {
  const profiles = ['alpha', 'bravo'];
  const lists = Array.from({ length: 103 }, (_, i) => ({
    id: i + 1, owner: 'alpha', name: `Fixture ${String(i + 1).padStart(3, '0')}`, movie_count: 2, is_ranked: false,
  }));
  const reads: URLSearchParams[] = [];
  await page.route('**/api/public-lists?*', route => {
    const params = new URL(route.request().url()).searchParams;
    reads.push(params);
    const offset = Number(params.get('offset'));
    const limit = Number(params.get('limit'));
    return route.fulfill({ json: {
      selected_profiles: profiles, offset, limit, lists: lists.slice(offset, offset + limit),
      summary: { available_lists: lists.length, total_movie_items: lists.length * 2 },
    } });
  });
  await page.goto('/tonight?tab=lists&profiles=alpha&profiles=bravo&genre=Drama&region=DE');
  const panel = page.getByRole('region', { name: 'WORK THROUGH A LIST', exact: true });
  await expect(panel).toContainText('103 public lists hold 206 entries');
  await expect(panel).toContainText('1–20 of 103 lists');
  await panel.getByRole('link', { name: 'Last public list page' }).click();
  await expect(panel).toContainText('101–103 of 103 lists');
  await panel.getByRole('link', { name: 'Previous public list page' }).click();
  await expect(panel).toContainText('81–100 of 103 lists');
  await panel.getByRole('link', { name: 'Next public list page' }).click();
  await expect(panel).toContainText('101–103 of 103 lists');
  expect(new URL(page.url()).searchParams.get('list_page')).toEqual('6');
  // An old bookmark can point past the end after a list is removed.
  const url = new URL(page.url());
  url.searchParams.set('list_page', '99');
  await page.goto(url.toString());
  await expect(panel).toContainText('101–103 of 103 lists');
  expect(new URL(page.url()).searchParams.get('list_page')).toEqual('6');
  for (const params of reads) {
    expect(params.getAll('profiles')).toEqual(profiles);
    expect(params.get('limit')).toBe('20');
  }
  const request = page.waitForRequest(req => req.url().includes('/api/watch-together?'));
  await panel.getByRole('link', { name: /Fixture 103/ }).click();
  const api = new URL((await request).url()).searchParams;
  expect(api.get('list_id')).toBe('103');
  expect(api.get('region')).toBe('DE');
  expect(api.get('genre')).toBe('Drama');
  expect(api.getAll('profiles')).toEqual(profiles);
});
