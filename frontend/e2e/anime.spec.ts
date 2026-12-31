import { expect, test } from '@playwright/test';
import { readFile } from 'node:fs/promises';
import { installApiMocks } from './fixtures/api';
import { animeFixture } from './fixtures/anime';

test.beforeEach(async ({ page }) => { await installApiMocks(page); });

test('Anime is a private parallel section with useful totals and no film scope', async ({ page }) => {
  const errors: string[] = []; page.on('pageerror', error => errors.push(error.message));
  await page.goto('/overview?profiles=alpha&profiles=bravo');
  await page.getByRole('link', { name: '07 Anime', exact: true }).click();
  await expect(page).toHaveURL(/\/anime$/);
  await expect(page.getByText('PRIVATE MAL LIST · YOUR ACCOUNT ONLY')).toBeVisible();
  await expect(page.getByText('anime_fixture · 65 titles')).toBeVisible();
  await expect(page.getByRole('region', { name: 'YOUR ANIME AT A GLANCE' })).toContainText('570');
  await expect(page.getByRole('region', { name: 'HOW YOU SCORE' })).toContainText('15');
  await expect(page.getByText('25 lack a full finish date.')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Global admin', exact: true })).toHaveCount(0);
  expect(errors).toEqual([]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(true);
});

test('status and score drilldowns survive reload, filter combinations and browser history', async ({ page }) => {
  const filmRosters: string[] = [];
  page.on('request', request => {
    const path = new URL(request.url()).pathname;
    if (path === '/profiles/' || path === '/profiles/tracked') filmRosters.push(path);
  });
  await page.goto('/anime');
  await page.getByRole('region', { name: 'YOUR LIST, BY STATUS' }).getByRole('link', { name: 'Completed', exact: true }).click();
  await expect(page.getByLabel('Status', { exact: true })).toHaveValue('completed');
  expect(filmRosters).toEqual([]);
  await expect(page.getByText('1–45 of 45 titles', { exact: true })).toBeVisible();
  await page.getByLabel('Score', { exact: true }).selectOption('10');
  await page.getByRole('button', { name: 'Apply filters' }).click();
  await expect(page.getByText('1–9 of 9 titles', { exact: true })).toBeVisible();
  await page.reload();
  await expect(page.getByLabel('Score', { exact: true })).toHaveValue('10');
  await page.getByRole('link', { name: 'Clear filters' }).click();
  await expect(page.getByText('1–50 of 65 titles', { exact: true })).toBeVisible();
  await page.goBack();
  await expect(page.getByLabel('Score', { exact: true })).toHaveValue('10');
});

test('timeline shows measured coverage and exact year evidence', async ({ page }) => {
  await page.goto('/anime?tab=timeline');
  await expect(page.getByLabel('Timeline year')).toHaveValue('2025');
  await expect(page.getByRole('region', { name: 'START TO FINISH, HONESTLY' })).toContainText('31');
  await page.getByRole('region', { name: 'COMPLETIONS THROUGH THE YEARS' }).getByRole('link', { name: '2025', exact: true }).click();
  await expect(page.getByLabel('Completion year')).toHaveValue('2025');
  await expect(page.getByText('1–20 of 20 titles', { exact: true })).toBeVisible();
  await page.getByLabel('Completion year').selectOption('undated');
  await page.getByRole('button', { name: 'Apply filters' }).click();
  await expect(page.getByText('1–25 of 25 titles', { exact: true })).toBeVisible();
});

test('monthly starts and completions open different evidence on the selected snapshot', async ({ page }) => {
  await page.goto('/anime?tab=timeline&anime_snapshot=7');
  await page.getByRole('link', { name: '30 starts in 2025-01' }).click();
  await expect(page).toHaveURL(/anime_snapshot=7.*anime_start_month=2025-01/);
  await expect(page.getByText('1–30 of 30 titles', { exact: true })).toBeVisible();
  await page.goBack();
  await page.getByRole('link', { name: '20 completions in 2025-02' }).click();
  await expect(page).toHaveURL(/anime_snapshot=7.*anime_finish_month=2025-02/);
  await page.reload();
  await expect(page.getByText('1–20 of 20 titles', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Completed in 2025-02 · Remove month' }).click();
  await expect(page.getByText('1–50 of 65 titles', { exact: true })).toBeVisible();
  expect(new URL(page.url()).searchParams.has('anime_finish_month')).toBe(false);
});

test('future completions reconcile with the library, original dates and CSV', async ({ page }) => {
  const future = '2099-01-01';
  await page.route('**/api/anime?*', route => route.fulfill({ json: {
    ...animeFixture,
    entries: animeFixture.entries.map(row => row.mal_id === 21 ?
      { ...row, finished_date: future, finish_raw: future, finish_precision: 'full' } : row),
    summary: { ...animeFixture.summary, undated_completions: 24, future_completions: 1, issues: { future_date: 1 } },
  } }));
  await page.goto('/anime?tab=timeline');
  await page.getByRole('link', { name: 'Inspect future finish dates →' }).click();
  await expect(page.getByLabel('Completion year')).toHaveValue('future');
  await expect(page.getByText('1 matching title', { exact: true })).toBeVisible();
  const table = page.getByRole('region', { name: 'Anime results table' });
  await expect(table).toContainText('MAL 21 · Future date');
  await expect(table).toContainText(future);
  const details = table.locator('summary').filter({ hasText: 'Entry details' });
  await details.focus();
  await details.press('Enter');
  await expect(table.getByText('AniList average', { exact: true })).toBeVisible();
  await expect(table.getByText('Fixture Studio', { exact: true })).toBeVisible();
  await details.press('Enter');
  await expect(details).toBeFocused();
  const downloaded = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Export matching CSV' }).click();
  const csv = await readFile((await (await downloaded).path())!, 'utf8');
  expect(csv).toContain('"future_date"');
  expect(csv).toContain('"2099-01-01"');
  expect(csv).toContain('"2026-10-03"');
});

test('library paginates, searches and exports every matching row safely', async ({ page }) => {
  await page.goto('/anime?tab=library');
  await expect(page.getByText('1–50 of 65 titles', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Next', exact: true }).click();
  await expect(page.getByText('51–65 of 65 titles', { exact: true })).toBeVisible();
  await page.reload();
  await expect(page.getByText('51–65 of 65 titles', { exact: true })).toBeVisible();
  const downloaded = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Export matching CSV' }).click();
  const download = await downloaded; const path = await download.path();
  const csv = await readFile(path!, 'utf8');
  expect(csv.split('\r\n').filter(Boolean)).toHaveLength(66);
  expect(csv).toContain('"\'=Formula, ""Anime"""');
  await expect(page.getByRole('status').filter({ hasText: 'Exported all 65' })).toBeVisible();
  await page.getByLabel('Title or MAL ID').fill('65');
  await page.getByRole('button', { name: 'Apply filters' }).click();
  await expect(page.getByText('1 matching title', { exact: true })).toBeVisible();
  expect(new URL(page.url()).searchParams.has('anime_page')).toBe(false);
  await page.getByLabel('Title or MAL ID').fill('no such title');
  await page.getByRole('button', { name: 'Apply filters' }).click();
  await expect(page.getByRole('heading', { name: 'No anime match these filters' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Export matching CSV' })).toBeDisabled();
});

test('a new private workspace can import a file and recover from a rejected one', async ({ page }) => {
  let imported = false;
  await page.route('**/api/anime?*', route => route.fulfill({ contentType: 'application/json', body: JSON.stringify(imported ? animeFixture : { snapshot: null }) }));
  await page.route('**/api/anime/import?*', async route => { imported = true; await route.fulfill({ contentType: 'application/json', body: JSON.stringify({ created: true, imported_snapshot_id: 72, message: 'Anime export imported privately.' }) }); });
  await page.goto('/anime');
  await expect(page.getByRole('heading', { name: 'Bring your anime list into focus' }).first()).toBeVisible();
  await page.getByLabel('MAL export file').setInputFiles({ name: 'wrong.txt', mimeType: 'text/plain', buffer: Buffer.from('wrong') });
  await expect(page.getByRole('alert').filter({ hasText: 'Choose a non-empty MAL' })).toBeVisible();
  await page.getByLabel('MAL export file').setInputFiles({ name: 'anime.xml.gz', mimeType: 'application/gzip', buffer: Buffer.from('synthetic upload; parser tested on backend') });
  await expect(page.getByRole('status').filter({ hasText: 'Anime export imported privately.' })).toBeVisible();
  await expect(page.getByText('anime_fixture · 65 titles')).toBeVisible();
  await page.route('**/api/anime/import?*', route => route.fulfill({ status: 400, contentType: 'application/json', body: JSON.stringify({ detail: 'Header title count does not match the export; nothing was imported.' }) }));
  await page.getByLabel('MAL export file').setInputFiles({ name: 'bad.xml', mimeType: 'application/xml', buffer: Buffer.from('<bad/>') });
  await expect(page.getByRole('alert').filter({ hasText: 'nothing was imported' })).toBeVisible();
  await expect(page.getByText('anime_fixture · 65 titles')).toBeVisible();
});

test('a full workspace keeps the selected snapshot and a duplicate returns to the latest list', async ({ page }) => {
  const file = { name: 'fixture.xml', mimeType: 'application/xml', buffer: Buffer.from('synthetic') };
  await page.goto('/anime?tab=library&anime_snapshot=7');
  await expect(page.getByText('viewing a saved snapshot', { exact: false })).toBeVisible();
  await page.route('**/api/anime/import?*', route => route.fulfill({
    status: 409, json: { detail: 'Private Anime storage limit reached. Your previous snapshots are unchanged.' },
  }), { times: 1 });
  await page.getByLabel('MAL export file').setInputFiles(file);
  await expect(page.getByRole('alert').filter({ hasText: 'storage limit reached' })).toBeVisible();
  await expect(page).toHaveURL(/anime_snapshot=7/);
  await expect(page.getByText('1–50 of 65 titles', { exact: true })).toBeVisible();

  await page.route('**/api/anime/import?*', route => route.fulfill({
    json: { created: false, imported_snapshot_id: 7, message: 'No duplicate data was added.' },
  }));
  await page.getByLabel('MAL export file').setInputFiles(file);
  await expect(page).toHaveURL(/\/anime\?tab=overview$/);
  await expect(page.getByRole('status').filter({ hasText: 'No duplicate data' })).toBeVisible();
  await expect(page.getByText('anime_fixture · 65 titles')).toBeVisible();
  await expect(page.getByText('viewing a saved snapshot', { exact: false })).toHaveCount(0);
});

test('a late XML import does not redirect a reader who left Anime', async ({ page }) => {
  const pending = Promise.withResolvers<void>();
  await page.route('**/api/anime/import?*', async route => {
    await pending.promise;
    await route.fulfill({ json: { created: true, imported_snapshot_id: 8, message: 'List imported.' } });
  });
  await page.goto('/anime?tab=library');
  const upload = page.waitForRequest('**/api/anime/import?*');
  await page.getByLabel('MAL export file').setInputFiles({
    name: 'fixture.xml', mimeType: 'application/xml', buffer: Buffer.from('synthetic'),
  });
  const response = page.waitForResponse('**/api/anime/import?*');
  try {
    await upload;
    await page.getByRole('link', { name: '01 Overview', exact: true }).click();
    await expect(page.getByRole('heading', { name: 'Overview', exact: true })).toBeVisible();
  } finally {
    pending.resolve();
  }
  await (await response).finished();
  await expect(page.getByRole('region', { name: 'Recently watched' })).toBeVisible();
  await expect(page).toHaveURL(/\/overview(?:\?|$)/);
});

test('API failures have an honest retry and invalid snapshots do not reveal other accounts', async ({ page }) => {
  await page.route('**/api/anime*', route => route.fulfill({ status: 404, contentType: 'application/json', body: JSON.stringify({ detail: 'No such snapshot in your Anime workspace.' }) }));
  await page.goto('/anime?anime_snapshot=987');
  await expect(page.getByText('No such snapshot in your Anime workspace.', { exact: true }).first()).toBeVisible();
  await expect(page.getByText('anime_fixture · 65 titles')).toHaveCount(0);
  await page.unroute('**/api/anime*');
  await page.getByRole('button', { name: 'TRY AGAIN' }).first().click();
  await expect(page.getByText('anime_fixture · 65 titles')).toBeVisible();
});

test('responsive library confines overflow to its keyboard-accessible table', async ({ page }) => {
  await page.goto('/anime?tab=library&anime_page=999999');
  await expect(page.getByText('51–65 of 65 titles', { exact: true })).toBeVisible();
  const region = page.getByRole('region', { name: 'Anime results table' });
  await expect(region).toHaveAttribute('tabindex', '0');
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(true);
  await expect(page.getByRole('tab', { name: /MY LIBRARY/ })).toHaveAttribute('aria-selected', 'true');
  await page.getByText('Import history & source fingerprint').click();
  await expect(page.getByRole('link', { name: /65 titles · viewing/ })).toBeVisible();
});

test('source evidence distinguishes API snapshots from XML imports', async ({ page }) => {
  await page.route('**/api/anime?*', route => route.fulfill({ contentType: 'application/json', body: JSON.stringify({
    ...animeFixture, snapshot: { ...animeFixture.snapshot, source: 'MAL API', filename: 'MAL API sync' },
  }) }));
  await page.goto('/anime?tab=library');
  const source = page.getByRole('region', { name: 'SOURCE & DATA QUALITY' });
  await expect(source).toContainText('Validated public MAL API snapshot');
  await expect(source).toContainText('all API pages fetched before saving');
  await expect(source).toContainText('no separate list-total reconciliation');
  await expect(source).not.toContainText('XML total');
  await page.getByText('Import history & source fingerprint').click();
  await expect(source).toContainText('SHA-256 (normalized list and predecessor snapshot)');
  await expect(source).not.toContainText('SHA-256 (decompressed XML)');
  await page.unroute('**/api/anime?*');
  await page.reload();
  await expect(source).toContainText('Validated MAL XML snapshot');
  await expect(source).toContainText('XML total and supplied status counts validated');
});

test('taste metadata drills into the exact watched subset and preserves filters', async ({ page }) => {
  await page.goto('/anime?tab=taste');
  await expect(page.getByText('Metadata: 64 / 65 titles', { exact: false })).toBeVisible();
  await expect(page.getByRole('region', { name: 'YOUR SCORES VS THE COMMUNITY' })).toContainText('These are different communities');
  await expect(page.getByRole('region', { name: 'WATCH TIME, WITH THE LIMITS VISIBLE' })).toContainText('228');
  await page.getByLabel('Minimum titles per trait').selectOption('10');
  await page.reload();
  await expect(page.getByLabel('Minimum titles per trait')).toHaveValue('10');
  await page.getByRole('region', { name: 'THE GENRES YOU GRAVITATE TO' }).getByRole('link', { name: 'Action', exact: true }).click();
  await expect(page.getByLabel('Genre', { exact: true })).toHaveValue('Action');
  await expect(page.getByLabel('List scope')).toHaveValue('watched');
  await expect(page.getByText('1–28 of 28 titles', { exact: true })).toBeVisible();
  await page.reload();
  await expect(page.getByText('1–28 of 28 titles', { exact: true })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(true);
});

test('backlog picks explain evidence, respect time filters and recover from no matches', async ({ page }) => {
  const errors: string[] = []; page.on('pageerror', error => errors.push(error.message));
  await page.goto('/anime?tab=discover');
  const panel = page.getByRole('region', { name: 'WHAT TO WATCH FROM YOUR BACKLOG' });
  await expect(panel).toContainText('25 scored examples');
  await expect(panel).toContainText('first 9 of 9 matches');
  await page.getByLabel('Estimated total time').selectOption('180');
  await page.getByRole('button', { name: 'Update picks' }).click();
  await expect(page.getByRole('heading', { name: 'No supported picks match yet' })).toBeVisible();
  await page.reload();
  await expect(page.getByLabel('Estimated total time')).toHaveValue('180');
  await page.getByRole('button', { name: 'Reset picks' }).click();
  await expect(panel).toContainText('first 9 of 9 matches');
  await expect(page.getByLabel('Estimated total time')).toHaveValue('');
  await panel.getByRole('link', { name: 'Inspect your list entry →' }).first().click();
  await expect(page).toHaveURL(/tab=library&anime_id=56/);
  await expect(page.getByText('1 matching title', { exact: true })).toBeVisible();
  await expect(page.getByText('Exact title: MAL 56.', { exact: false })).toBeVisible();
  expect(errors).toEqual([]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(true);
});

test('a backlog affinity opens its scored, watched examples with the same snapshot', async ({ page }) => {
  await page.goto('/anime?tab=discover&anime_snapshot=7');
  await page.getByRole('link', { name: '25 scored examples for Drama' }).first().click();
  await expect(page).toHaveURL(/anime_snapshot=7.*anime_genre=Drama/);
  await expect(page.getByLabel('List scope')).toHaveValue('watched');
  await expect(page.getByLabel('Score', { exact: true })).toHaveValue('rated');
  await expect(page.getByText('1–25 of 25 titles', { exact: true })).toBeVisible();
});

test('all ranked candidates are reachable and adjusting the time limit resets the page', async ({ page }) => {
  const template = animeFixture.taste!.recommendations[0];
  const recommendations = Array.from({ length: 32 }, (_, i) => ({
    ...template, mal_id: 101 + i, title: `Backlog ${i + 1}`,
  }));
  await page.route('**/api/anime?*', route => route.fulfill({ json: {
    ...animeFixture, taste: { ...animeFixture.taste, recommendations },
  } }));
  await page.goto('/anime?tab=discover');
  await page.getByRole('button', { name: 'Next picks' }).click();
  await expect(page.getByText('Showing 31–32 of 32 matches.')).toBeFocused();
  await expect(page).toHaveURL(/anime_pick_page=1/);
  await page.reload();
  await expect(page.getByRole('link', { name: /Backlog 32 on MyAnimeList/ })).toBeVisible();
  await page.getByLabel('Estimated total time').selectOption('360');
  await page.getByRole('button', { name: 'Update picks' }).click();
  await expect(page.getByText('Showing the first 30 of 32 matches.')).toBeVisible();
  expect(new URL(page.url()).searchParams.has('anime_pick_page')).toBe(false);
});

test('snapshot comparisons show exact before-after evidence, filter and export', async ({ page }) => {
  const earlier = { id: 6, imported_at: '2026-10-01T12:00:00Z', titles: 64, source: 'MAL XML export' };
  const later = { ...animeFixture.history[0], source: 'MAL API' };
  await page.route('**/api/anime?*', route => route.fulfill({ contentType: 'application/json', body: JSON.stringify({ ...animeFixture, history: [later, earlier] }) }));
  const original = animeFixture.entries[0];
  const changes = {
    before: earlier, after: later, counts: { added: 1, removed: 0, changed: 1, unchanged: 63 }, episode_balance_delta: 12,
    changes: [
      { mal_id: original.mal_id, title: original.title, kind: 'changed', fields: ['score'], before: original, after: { ...original, score: 9 } },
      { mal_id: 65, title: 'New title', kind: 'added', fields: [], before: null, after: animeFixture.entries[64] },
    ], limitations: ['List states, not a watch-event diary.'],
  };
  await page.route('**/api/anime/compare?*', route => route.fulfill({ contentType: 'application/json', body: JSON.stringify(changes) }));
  const errors: string[] = []; page.on('pageerror', error => errors.push(error.message));
  await page.goto('/anime?tab=changes');
  await expect(page.getByRole('region', { name: 'YOUR LIST, BETWEEN SNAPSHOTS' })).toContainText('Recorded episode balance: +12');
  await expect(page.getByLabel('Earlier snapshot')).toHaveValue('6');
  await expect(page.getByLabel('Later snapshot')).toHaveValue('7');
  await expect(page.getByText('6 → 9', { exact: true })).toBeVisible();
  await page.getByLabel('Change type').selectOption('changed');
  await expect(page.getByText('1 matching title change', { exact: true })).toBeVisible();
  const downloadPromise = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Export changes CSV' }).click();
  const download = await downloadPromise;
  const content = await readFile((await download.path())!, 'utf8');
  expect(content).toContain('"\'=Formula, ""Anime"""');
  expect(content).toContain('"Score / 10","6","9"');
  await page.getByLabel('Earlier snapshot').selectOption('7');
  await expect(page.getByRole('heading', { name: 'Choose an earlier and a later snapshot' }).first()).toBeVisible();
  await page.getByLabel('Earlier snapshot').selectOption('6');
  await page.reload();
  await expect(page.getByLabel('Earlier snapshot')).toHaveValue('6');
  await expect(page.getByLabel('Change type')).toHaveValue('changed');
  const evidence = page.getByRole('region', { name: 'EVERY CHANGE, WITH EVIDENCE' });
  await evidence.getByRole('link', { name: 'Earlier entry →' }).first().click();
  await expect(page).toHaveURL(/anime_snapshot=6.*anime_id=1/);
  expect(errors).toEqual([]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(true);
});

test('changes keep the exact pair, search and page through history and pins without refetching', async ({ page }) => {
  const before = { id: 6, imported_at: '2026-10-01T12:00:00Z', titles: 65 };
  const after = animeFixture.history[0];
  const history = [after, before];
  const changes = animeFixture.entries.slice(0, 31).map(row => ({
    mal_id: row.mal_id, kind: 'changed', title: row.title, fields: ['title'],
    before: { ...row, title: `Harbour ${row.mal_id}` }, after: row,
  }));
  await page.route('**/api/anime?*', route => route.fulfill({ json: {
    ...animeFixture, snapshot: { ...animeFixture.snapshot, ...history[0] }, history,
  } }));
  const requests: string[] = [];
  await page.route('**/api/anime/compare?*', route => {
    const params = new URL(route.request().url()).searchParams;
    requests.push([params.get('before'), params.get('after')].join(':'));
    return route.fulfill({ json: {
      before, after, changes, limitations: [], episode_balance_delta: 0,
      counts: { added: 0, removed: 0, changed: changes.length, unchanged: 65 - changes.length },
    } });
  });
  await page.goto('/anime?tab=changes');
  await page.getByLabel('Change type').selectOption('changed');
  await page.getByRole('button', { name: 'Next changes' }).click();
  const matches = page.getByRole('status').filter({ hasText: 'Showing 26–31' });
  await expect(matches).toBeFocused();
  await expect(page).toHaveURL(/anime_change_page=1/);
  const search = page.getByLabel('Search changes');
  await search.fill('Harbour 27');
  await expect(page.getByText('1 matching title change', { exact: true })).toBeVisible();
  await expect(page.getByText('Harbour 27 → Fixture Anime 27')).toBeVisible();
  expect(new URL(page.url()).searchParams.has('anime_change_page')).toBe(false);
  await page.goBack();
  await expect(matches).toBeVisible();
  await expect(search).toHaveValue('');
  await page.goForward();
  await expect(search).toHaveValue('Harbour 27');
  expect(requests).toEqual(['6:7']);
  await page.getByRole('button', { name: 'Pin EVERY CHANGE, WITH EVIDENCE', exact: true }).click();
  await page.locator('summary').filter({ hasText: 'Your workspace' }).click();
  const pin = page.getByRole('link', { name: 'EVERY CHANGE, WITH EVIDENCE', exact: true });
  const href = await pin.getAttribute('href');
  const saved = new URL(href!, page.url()).searchParams;
  expect(saved.get('anime_before')).toBe('6');
  expect(saved.get('anime_after')).toBe('7');
  expect(saved.get('anime_change_kind')).toBe('changed');
  expect(saved.get('anime_change_q')).toBe('Harbour 27');
  history.unshift({ ...after, id: 8 });
  await page.goto(href!);
  await page.reload();
  await expect(page.getByLabel('Earlier snapshot')).toHaveValue('6');
  await expect(page.getByLabel('Later snapshot')).toHaveValue('7');
  await expect(search).toHaveValue('Harbour 27');
  await expect(page.getByText('Harbour 27 → Fixture Anime 27')).toBeVisible();
  await page.getByRole('button', { name: 'Clear change filters' }).click();
  await expect(page.getByText('31 matching title changes', { exact: true })).toBeVisible();
  expect(requests.every(pair => pair === '6:7')).toBe(true);
});

test('saved comparison links retain older selections without listing unverified snapshots', async ({ page }) => {
  const recent = Array.from({ length: 20 }, (_, i) => ({
    id: 40 - i, imported_at: new Date(Date.UTC(2026, 9, 20 - i)).toISOString(), titles: 65,
  }));
  const before = { id: 8, imported_at: '2026-07-01T12:00:00Z', titles: 61 };
  const after = { id: 12, imported_at: '2026-08-01T12:00:00Z', titles: 62 };
  await page.route('**/api/anime?*', route => route.fulfill({ json: {
    ...animeFixture, snapshot: { ...animeFixture.snapshot, ...recent[0] }, history: recent,
  } }));
  const requests: string[] = [];
  await page.route('**/api/anime/compare?*', route => {
    const params = new URL(route.request().url()).searchParams;
    const pair = [params.get('before'), params.get('after')].join(':');
    requests.push(pair);
    if (pair !== '8:12' && pair !== '8:40') {
      return route.fulfill({ status: 404, json: { detail: 'No such snapshots in your Anime workspace.' } });
    }
    return route.fulfill({ json: {
      before, after: pair === '8:12' ? after : recent[0], changes: [], limitations: [],
      counts: { added: 0, removed: 0, changed: 0, unchanged: 61 }, episode_balance_delta: 0,
    } });
  });
  const earlier = page.getByLabel('Earlier snapshot');
  const later = page.getByLabel('Later snapshot');
  await page.goto('/anime?tab=changes&anime_before=8&anime_after=12');
  await expect(page.getByRole('link', { name: 'Open earlier list →' })).toHaveAttribute('href', /anime_snapshot=8/);
  await expect(earlier).toHaveValue('8');
  await expect(later).toHaveValue('12');
  await expect(earlier.getByRole('option')).toHaveCount(23); // placeholder + 20 recent + 2 linked
  await expect(later.getByRole('option', { name: /#12 .*62 titles/ })).toHaveCount(1);
  await later.selectOption('40');
  await expect(page.getByRole('link', { name: 'Open later list →' })).toHaveAttribute('href', /anime_snapshot=40/);
  await expect(earlier).toHaveValue('8');
  await expect(later).toHaveValue('40');
  await expect(later.getByRole('option')).toHaveCount(22);
  expect(requests).toEqual(['8:12', '8:40']);
  await page.reload();
  await expect(earlier).toHaveValue('8');
  await expect(later).toHaveValue('40');
  await page.goto('/anime?tab=changes&anime_before=8&anime_after=999');
  await expect(page.getByText('The comparison could not be loaded. Your snapshots are unchanged.').first()).toBeVisible();
  await expect(later.getByRole('option')).toHaveCount(21);
  await expect(later).toHaveValue('');
  await expect(page.getByRole('link', { name: 'Open later list →' })).toHaveCount(0);
});

test('single-snapshot workspace explains the next step without an empty comparison', async ({ page }) => {
  await page.goto('/anime?tab=changes');
  await expect(page.getByRole('heading', { name: 'One more snapshot unlocks comparisons' }).first()).toBeVisible();
  await page.getByText('MAL synchronization · setup needed', { exact: true }).click();
  await expect(page.getByRole('button', { name: 'Sync MAL now', exact: true })).toBeDisabled();
  await expect(page.getByText('MAL_CLIENT_ID', { exact: true })).toBeVisible();
});

test('a newer sync refreshes stale history once, keeps the selected list and respects cooldown', async ({ page }) => {
  const requests: string[] = [];
  const added = { id: 8, imported_at: '2026-10-04T12:00:00Z', titles: 66 };
  await page.route('**/api/anime?*', route => {
    requests.push(new URL(route.request().url()).searchParams.get('snapshot_id') ?? 'latest');
    return route.fulfill({ json: {
      ...animeFixture, history: requests.length === 1 ? animeFixture.history : [added, ...animeFixture.history],
    } });
  });
  await page.route('**/api/anime/sync', route => route.fulfill({ json: {
    configured: true, enabled: true, interval_hours: 6, running: false, username: 'anime_fixture',
    latest_snapshot_id: 8, manual_retry_at: '2099-01-01T00:10:00Z', last_attempt_at: null,
    last_success_at: null, next_sync_at: null, last_error: null,
  } }));
  await page.goto('/anime?tab=library&anime_snapshot=7');
  await page.getByText('Import history & source fingerprint').click();
  await expect(page.getByRole('link', { name: /66 titles/ })).toHaveAttribute('href', /anime_snapshot=8/);
  await expect(page.getByRole('link', { name: /65 titles · viewing/ })).toBeVisible();
  await page.getByText('MAL synchronization · automatic', { exact: true }).click();
  await expect(page.getByText('Manual checks resume at', { exact: false })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Sync MAL now' })).toBeDisabled();
  await expect(page.getByRole('button', { name: 'Pause automatic MAL sync' })).toBeEnabled();
  expect(requests).toEqual(['7', '7']);
});

test('a worker update wins over an older refresh of the latest list', async ({ page }) => {
  const status = Promise.withResolvers<void>();
  const oldRead = Promise.withResolvers<void>();
  const latest = { id: 8, imported_at: '2026-10-04T12:00:00Z', titles: 65 };
  let reads = 0;
  await page.route('**/api/anime?*', async route => {
    const read = ++reads;
    if (read === 2) await oldRead.promise;
    await route.fulfill({ json: {
      ...animeFixture,
      snapshot: read < 3 ? animeFixture.snapshot : { ...animeFixture.snapshot, id: latest.id, imported_at: latest.imported_at },
      // The history query may see a newer commit than the snapshot query.
      history: [latest, ...animeFixture.history],
    } });
  });
  await page.route('**/api/anime/sync', async route => {
    await status.promise;
    await route.fulfill({ json: { configured: true, enabled: true, latest_snapshot_id: latest.id } });
  });
  try {
    await page.goto('/anime?tab=library', { waitUntil: 'domcontentloaded' });
    await page.getByRole('button', { name: 'Refresh insights' }).click();
    await expect.poll(() => reads).toBe(2);
    status.resolve();
    await expect.poll(() => reads).toBe(3);
  } finally {
    status.resolve();
    oldRead.resolve();
  }
  await page.getByText('Import history & source fingerprint').click();
  await expect(page.getByRole('link', { name: /titles · viewing/ })).toHaveAttribute('href', /anime_snapshot=8/);
  expect(reads).toBe(3);
});

test('a sync that finishes after sign-out cannot restart a private request', async ({ page }) => {
  const pending = Promise.withResolvers<void>();
  const status = { configured: true, enabled: false, latest_snapshot_id: 7, username: 'anime_fixture' };
  const afterSignOut: string[] = [];
  await page.route('**/api/anime/sync', async route => {
    if (route.request().method() === 'POST') await pending.promise;
    await route.fulfill({ json: { ...status, created: false, message: 'List checked.' } });
  });
  await page.goto('/anime');
  await page.getByText('MAL synchronization · manual', { exact: true }).click();
  const started = page.waitForRequest(request => request.method() === 'POST' && request.url().endsWith('/api/anime/sync'));
  const response = page.waitForResponse(reply => reply.request().method() === 'POST' && reply.url().endsWith('/api/anime/sync'));
  try {
    await page.getByRole('button', { name: 'Sync MAL now', exact: true }).click();
    await started;
    await page.evaluate(() => window.dispatchEvent(new Event('fixture:session-ended')));
    await expect(page.getByRole('heading', { name: 'Your session ended' })).toBeVisible();
    page.on('request', request => {
      if (new URL(request.url()).pathname.startsWith('/api/anime')) afterSignOut.push(request.url());
    });
  } finally {
    pending.resolve();
  }
  await (await response).finished();
  await page.getByRole('link', { name: 'Sign in again' }).click();
  await expect(page.getByRole('heading', { name: 'Sign in', exact: true })).toBeVisible();
  expect(afterSignOut).toEqual([]);
});

test('MAL sync controls enable, refresh, pause and preserve errors honestly', async ({ page }) => {
  let enabled = false;
  let checked = false;
  let fail = false;
  await page.route('**/api/anime/sync', async route => {
    if (route.request().method() === 'PATCH') enabled = route.request().postDataJSON().enabled;
    if (route.request().method() === 'POST') {
      if (fail) return route.fulfill({ status: 502, contentType: 'application/json', body: JSON.stringify({ detail: 'MAL is unavailable. Previous snapshots retained.' }) });
      checked = true;
    }
    return route.fulfill({ contentType: 'application/json', body: JSON.stringify({ configured: true, enabled, interval_hours: 6, running: false, username: 'anime_fixture', last_attempt_at: checked ? '2026-10-03T12:00:00Z' : null, last_success_at: checked ? '2026-10-03T12:00:00Z' : null, next_sync_at: enabled ? '2026-10-03T18:00:00Z' : null, last_error: null, created: true, message: 'MAL list synced privately.' }) });
  });
  await page.goto('/anime');
  await page.getByText('MAL synchronization · manual', { exact: true }).click();
  await page.getByRole('button', { name: 'Enable automatic MAL sync' }).click();
  await expect(page.getByRole('button', { name: 'Pause automatic MAL sync' })).toBeVisible();
  await page.getByRole('button', { name: 'Sync MAL now', exact: true }).click();
  await expect(page.getByRole('status').filter({ hasText: 'MAL list synced privately.' })).toBeVisible();
  await expect(page.getByText('Last successful public-list check:', { exact: false })).toBeVisible();
  await page.getByRole('button', { name: 'Pause automatic MAL sync' }).click();
  await expect(page.getByRole('button', { name: 'Enable automatic MAL sync' })).toBeVisible();
  fail = true;
  await page.getByRole('button', { name: 'Sync MAL now', exact: true }).click();
  await expect(page.getByRole('alert').filter({ hasText: 'Previous snapshots retained' })).toBeVisible();
  await expect(page.getByText('anime_fixture · 65 titles')).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(true);
});
