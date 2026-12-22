import { expect, test, type Page } from '@playwright/test';

import { installApiMocks } from './fixtures/api';

const routePattern = '**/api/data-health/film-intake**';

async function setup(page: Page) {
  await installApiMocks(page, { isAdmin: true });
  let retried = false;
  await page.route(routePattern, async (route) => {
    const url = new URL(route.request().url());
    expect(route.request().headers().authorization).toBe('Bearer e2e-token');
    const chosen = url.searchParams.getAll('profiles');
    expect(chosen).toHaveLength(1);
    if (route.request().method() === 'POST') {
      expect(url.pathname).toBe('/api/data-health/film-intake/81/retry');
      expect(chosen).toEqual(['alpha']);
      retried = true;
      return route.fulfill({ status: 202, json: { status: 'queued' } });
    }
    const selected = chosen[0] === 'alpha';
    const films = selected ? [
      { id: 81, title: 'The Other Shore', year: 2026, status: retried ? 'queued' : 'review',
        source: 'https://letterboxd.com/film/film:12345/', checked_at: null, retry_at: null,
        issues: retried ? [] : ['director_conflict'], can_retry: !retried, metadata: null },
      { id: 82, title: 'Paper Night', year: 2026, status: 'verified', issues: [], can_retry: false,
        source: 'https://letterboxd.com/film/film:12346/', checked_at: null, retry_at: null,
        metadata: { origins: ['India'], coproductions: ['United Kingdom'], directors: ['Lee Grey'],
          tmdb_url: 'https://www.themoviedb.org/movie/83', languages: ['TE'], runtime: 98, genres: ['Drama'],
          themes: ['ghost', 'ghost story'], microgenres: ['Drama · ghost', 'Drama · ghost story'] } },
    ] : [];
    const state = url.searchParams.get('state');
    return route.fulfill({ json: {
      configuration: 'enabled',
      counts: { pending: Number(selected && retried), review: Number(selected && !retried), verified: Number(selected) },
      films: films.filter((film) => state === 'all' || film.status === state || (state === 'pending' && film.status === 'queued')),
    } });
  });
}

test('admin can trace credits, filter, requeue without approving, and change selection', async ({ page }) => {
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await setup(page);
  await page.goto('/data?tab=missing&profiles=alpha');
  const panel = page.locator('section.spy-panel', { has: page.getByRole('heading', { name: 'NEW FILM CHECKS' }) });
  await expect(panel).toBeVisible();
  await expect(panel).toContainText('The directors disagree');
  const night = panel.locator('summary').filter({ hasText: 'Paper Night' });
  await night.focus();
  await page.keyboard.press('Enter');
  await expect(panel.getByText('India', { exact: true })).toBeVisible();
  await expect(panel.getByText('United Kingdom')).toBeVisible();
  await expect(panel.getByRole('link', { name: /TMDB/ })).toHaveAttribute('href', 'https://www.themoviedb.org/movie/83');
  await panel.getByText('2 microgenres from genres and themes').click();
  await expect(panel.getByText('Drama · ghost', { exact: true })).toBeVisible();
  expect(await panel.evaluate((node) => node.scrollWidth <= node.clientWidth + 1)).toBe(true);
  await panel.getByRole('button', { name: /Needs review/ }).click();
  await expect(night).toHaveCount(0);
  await panel.locator('summary').filter({ hasText: 'The Other Shore' }).click();
  await expect(panel).toContainText('No metadata applied');
  await panel.getByRole('button', { name: 'Queue another check' }).click();
  await expect(panel.getByText('No films in this filter.')).toBeVisible();
  await panel.getByRole('button', { name: /In progress/ }).click();
  await expect(panel).toContainText('Queued');
  await page.goto('/data?tab=missing&profiles=bravo');
  await expect(panel).toContainText('No new films for these profiles');
  await expect(panel).not.toContainText('The Other Shore');
  await expect(page.locator('nextjs-portal [data-nextjs-dialog-overlay]')).toHaveCount(0);
  expect(errors).toEqual([]);
});

test('ordinary members never fetch the admin queue', async ({ page }) => {
  let reads = 0;
  await installApiMocks(page, { isAdmin: false });
  await page.route(routePattern, (route) => { reads++; return route.fallback(); });
  await page.goto('/data?tab=missing');
  await expect(page.getByRole('heading', { name: 'THEIR NUMBERS AGAINST OURS' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'NEW FILM CHECKS' })).toHaveCount(0);
  expect(reads).toBe(0);
});
