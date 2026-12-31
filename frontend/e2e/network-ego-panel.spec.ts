import { expect, test } from '@playwright/test';

import { installApiMocks } from './fixtures/api';

/**
 * The circle answers two questions at once: what one person's ring looks like,
 * and how the whole group ranks. The redesign keeps both on the same tab rather
 * than swapping one for the other, so centring somebody no longer costs you the
 * group view.
 */
test.beforeEach(async ({ page }) => {
  await installApiMocks(page);
});

test('the leaderboard answers the whole-group view', async ({ page }) => {
  await page.goto('/people?tab=circle&subject=alpha');

  await expect(page.getByText('▸ MOST CONNECTED', { exact: false })).toBeVisible();
});

test('centring a profile shows that profile\'s own connections', async ({ page }) => {
  await page.goto('/people?tab=circle&subject=alpha');

  const graph = page.locator('section', { hasText: 'FOLLOW GRAPH' }).first();
  await graph.getByRole('link', { name: '@bravo', exact: true }).first().click();

  await expect(page.getByText('▸ FOLLOW GRAPH · @BRAVO', { exact: false })).toBeVisible();
  // The group leaderboard stays: re-centring is a change of subject, not a
  // change of what the tab is for.
  await expect(page.getByText('▸ MOST CONNECTED', { exact: false })).toBeVisible();
});

test('the three edge kinds are named rather than counted by eye', async ({ page }) => {
  await page.goto('/people?tab=circle&subject=alpha');

  const graph = page.locator('section', { hasText: 'FOLLOW GRAPH' }).first();
  await expect(graph.getByText('MUTUAL', { exact: true })).toBeVisible();
  await expect(graph.getByText('ONE WAY', { exact: true })).toBeVisible();
  // An account the group orbits that we hold no data for is a third state, and
  // drawing it like a one-way follow would claim data we do not have.
  await expect(graph.getByText('NOT TRACKED', { exact: true })).toBeVisible();
});

test('connections keep keyboard links, directions and search in a narrow panel', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 700 });
  await page.goto('/people?tab=circle&subject=alpha');
  const panel = page.getByRole('region', { name: /FOLLOW GRAPH · @ALPHA/ });
  const graph = panel.getByRole('group', { name: 'Follow graph centred on @alpha' });
  const bravo = graph.getByRole('link', { name: '@bravo', exact: true });
  await expect(bravo).toHaveAccessibleDescription(/Mutual/);
  await expect(graph.getByRole('link', { name: '@delta' })).toHaveAccessibleDescription(/Following/);
  await expect(graph.getByRole('link', { name: '@echo' })).toHaveAccessibleDescription(/Follower/);
  await expect(graph.getByText('@filmnoirfan', { exact: true })).toBeVisible();
  await expect(graph.getByRole('link', { name: '@filmnoirfan' })).toHaveCount(0);
  expect(await graph.evaluate(element => element.scrollWidth <= element.clientWidth + 1)).toBe(true);
  const search = panel.getByRole('searchbox');
  await search.fill('@brAv');
  await search.press('Enter');
  await expect(panel.getByText('1 connection', { exact: true })).toBeVisible();
  await expect(bravo).toHaveAccessibleDescription(/Mutual/);
  await search.fill('missing');
  await search.press('Enter');
  await expect(panel.getByText('No connections match this search')).toBeVisible();
  await panel.getByRole('button', { name: 'Clear search' }).click();
  await expect(panel.getByText('5 connections', { exact: true })).toBeVisible();
  await bravo.focus();
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(/subject=bravo/);
});

test('edge pages preserve mutual status, scope profile links and recover on retry', async ({ page }) => {
  let offline = true;
  await page.route('**/api/profiles/alpha/follow-graph*', async route => {
    const params = new URL(route.request().url()).searchParams;
    if (params.get('only_removed') === 'true') return route.fallback();
    const offset = Number(params.get('offset'));
    if (offset && offline) return route.fulfill({ status: 503, json: { detail: 'Unavailable' } });
    const edges = offset
      ? [{ counterpart_username: 'bravo', direction: 'following', removed_at: null },
         { counterpart_username: 'zzfinal', direction: 'following', removed_at: null }]
      : Array.from({ length: 9 }, (_, i) => ({
        counterpart_username: i ? `outside_member_with_a_long_handle_${i}` : 'bravo',
        direction: 'follower', is_mutual: !i, is_imported_profile: true, removed_at: null,
      }));
    await route.fulfill({ json: { username: 'alpha', total: 11, edges } });
  });
  await page.goto('/people?tab=circle&subject=alpha');
  const panel = page.getByRole('region', { name: /FOLLOW GRAPH · @ALPHA/ });
  await expect(panel.getByRole('link', { name: '@bravo' })).toHaveAccessibleDescription(/Mutual/);
  await expect(panel.getByRole('link', { name: /^@outside/ })).toHaveCount(0);
  await expect(panel.getByText('1–8 of 9 connections')).toBeVisible();
  await panel.getByRole('button', { name: 'Load more connections' }).click();
  await expect(panel.getByRole('alert')).toHaveText('Could not load more connections.');
  await expect(panel.getByRole('link', { name: '@bravo' })).toBeVisible();
  offline = false;
  await panel.getByRole('button', { name: 'Try again' }).click();
  await expect(panel.getByText('1–8 of 10 connections')).toBeVisible();
  await panel.getByRole('button', { name: 'Next' }).click();
  await expect(panel.getByText('@zzfinal', { exact: true })).toBeVisible();
  await panel.getByRole('button', { name: 'Previous' }).click();
  await expect(panel.getByRole('link', { name: '@bravo' })).toHaveAccessibleDescription(/Mutual/);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(true);
});
