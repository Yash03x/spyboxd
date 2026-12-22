import { expect, test } from '@playwright/test';

import { installApiMocks } from './fixtures/api';
import { researchFixture } from './fixtures/research';

const numeric = '/film/film:12345/';
const external = 'https://other.invalid/film/second/';
const canonical = 'https://letterboxd.com' + numeric;

test.beforeEach(async ({ page }) => { await installApiMocks(page); });

test('favourites keep trusted links and rejected titles still lead to the local detail', async ({ page }) => {
  await page.route('**/api/people/alpha/favourites*', route => route.fulfill({ json: {
    username: 'alpha',
    favourites: [
      { title: 'First film', year: 2001, letterboxd_url: numeric, position: 1, rating: 5 },
      { title: 'Second film', year: 2002, letterboxd_url: external, position: 2, rating: 4 },
    ],
    changes: [], caveat: '',
  } }));
  await page.goto('/people?tab=one&subject=alpha');
  const shelf = page.getByRole('region', { name: 'Profile snapshot' });
  await expect(shelf.getByRole('link', { name: /First film/ })).toHaveAttribute('href', canonical);
  const fallback = shelf.getByRole('link', { name: /Second film/ });
  await expect(fallback).toHaveAttribute('href', '#insight-their-four-favourites-1');
  await fallback.click();
  const detail = page.locator('#insight-their-four-favourites-1');
  await expect(detail.getByRole('link', { name: /First film/ })).toHaveAttribute('href', canonical);
  await expect(detail.getByText('Second film (2002)', { exact: true })).toBeVisible();
  await expect(detail.getByRole('link', { name: /Second film/ })).toHaveCount(0);
});

test('diary evidence keeps titles readable without linking outside the film catalogue', async ({ page }) => {
  await page.route('**/api/research?*', route => {
    const data = researchFixture(new URL(route.request().url()));
    data.evidence.rows[1] = { ...data.evidence.rows[1], title: 'Numeric link', film_url: numeric };
    data.evidence.rows[2] = { ...data.evidence.rows[2], title: 'Unlinked film', film_url: external };
    return route.fulfill({ json: data });
  });
  await page.goto('/films?tab=research&profiles=alpha&research_from=2026-07-01&research_to=2026-07-31');
  await expect(page.getByRole('link', { name: /Numeric link/ })).toHaveAttribute('href', canonical);
  await expect(page.getByText('Unlinked film (2024)', { exact: true })).toBeVisible();
  await expect(page.getByRole('link', { name: /Unlinked film/ })).toHaveCount(0);
});
