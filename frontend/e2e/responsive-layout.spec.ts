import { expect, test, type Page } from '@playwright/test';
import { installApiMocks, profiles } from './fixtures/api';

const group = 'profiles=alpha&profiles=bravo';
const phone = { width: 320, height: 680 };
const desktop = { width: 1440, height: 900 };

async function fitsPage(page: Page) {
  await page.evaluate(() => document.fonts.ready);
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(1);
}

test('compact overlap controls fit, retain both people and keep search separate', async ({ page }) => {
  await installApiMocks(page);
  await page.setViewportSize(phone);
  const expanded = [...profiles, ...profiles.map((profile, i) => ({ ...profile, username: 'film_viewer_10' + i }))];
  await page.route(/\/profiles(?:\/tracked)?(?:\?.*)?$/, route => route.fulfill({ json: { profiles: expanded } }));
  await page.goto('/overlaps?tab=together&' + group);
  const choices = page.getByRole('group', { name: 'How close' });
  await expect(choices.getByRole('link')).toHaveCount(4);
  const search = page.getByRole('searchbox', { name: 'Find a profile to select' });
  await expect(search).toHaveAttribute('placeholder', 'Find in 20 profiles');
  await fitsPage(page);
  expect(await choices.getByRole('link').evaluateAll(links => links.every(link => {
    const { x, right, width, height } = link.getBoundingClientRect();
    return x >= 0 && right <= innerWidth && width >= 44 && height >= 44;
  }))).toBe(true);
  await search.fill('@film_viewer_109');
  await expect(page.getByRole('link', { name: '@film_viewer_109', exact: true })).toBeVisible();
  await expect(page.getByText('1 matching profiles.', { exact: false })).toBeVisible();
  expect(new URL(page.url()).searchParams.getAll('profiles')).toEqual(['alpha', 'bravo']);
  await choices.getByRole('link', { name: 'WITHIN THREE' }).click();
  await expect(page).toHaveURL(/close=3/);
  await page.getByRole('tab', { name: /WHEN/ }).click();
  await expect(page).toHaveURL(/tab=when/);
  await expect(choices.getByRole('link', { name: 'WITHIN THREE' })).toHaveAttribute('aria-current', 'true');
  await fitsPage(page);
  expect(new URL(page.url()).searchParams.getAll('profiles')).toEqual(['alpha', 'bravo']);
});

test('keyboard tabs reveal focus, activate deliberately and retain a group after resizing', async ({ page }) => {
  await installApiMocks(page);
  await page.setViewportSize(desktop);
  await page.goto('/films?tab=research&' + group);
  const research = page.getByRole('tab', { name: /RESEARCH/ });
  await expect(research).toHaveAttribute('aria-selected', 'true');
  await page.setViewportSize(phone);
  await expect(research).toBeInViewport({ ratio: 1 });
  await research.focus();
  await page.keyboard.press('End');
  const last = page.getByRole('tab', { name: /GAPS/ });
  await expect(last).toBeFocused();
  await page.keyboard.press('ArrowRight');
  const first = page.getByRole('tab', { name: /THE LIBRARY/ });
  await expect(first).toBeFocused();
  await expect(first).toBeInViewport({ ratio: 1 });
  await page.keyboard.press('ArrowLeft');
  await expect(last).toBeFocused();
  await page.keyboard.press('Home');
  await expect(first).toBeFocused();
  await expect(page).toHaveURL(/tab=research/);
  await page.keyboard.press('Space');
  await expect(first).toHaveAttribute('aria-selected', 'true');
  await expect(page).toHaveURL(/tab=library/);
  expect(new URL(page.url()).searchParams.getAll('profiles')).toEqual(['alpha', 'bravo']);
});

test('trend panels share the row on a wide screen and keep wide evidence inside the table on phones', async ({ page }) => {
  await installApiMocks(page);
  await page.setViewportSize(desktop);
  await page.goto('/films?tab=trends&' + group);
  const contributors = page.getByRole('region', { name: /WHO CONTRIBUTES/ });
  const traits = page.getByRole('region', { name: /THE GROUP'S TASTE/ });
  await expect(traits.getByText('WHO WATCHED', { exact: true })).toBeVisible();
  const left = await contributors.boundingBox();
  const right = await traits.boundingBox();
  expect(left!.y).toBeCloseTo(right!.y, 0);
  expect(right!.width).toBeGreaterThan(left!.width);
  await page.setViewportSize(phone);
  await fitsPage(page);
  const table = traits.getByRole('group', { name: /Scrollable columns: TRAIT/ });
  await expect(table).toBeVisible();
  await table.focus();
  await table.press('ArrowRight');
  await expect.poll(() => table.evaluate(node => node.scrollLeft)).toBeGreaterThan(0);
  expect(await page.evaluate(() => window.scrollX)).toBe(0);
  const largeType = await page.addStyleTag({ content: 'html { font-size: 200% !important }' });
  const order = traits.getByRole('combobox', { name: 'Order traits' });
  await order.selectOption('alignment');
  await expect(page).toHaveURL(/trait_order=alignment/);
  expect(await order.evaluate(el => {
    const panel = el.closest('section')!.getBoundingClientRect();
    const box = el.getBoundingClientRect();
    return box.left >= panel.left && box.right <= panel.right;
  })).toBe(true);
  await largeType.evaluate(node => node.parentNode?.removeChild(node));
  await page.setViewportSize(desktop);
  await expect(table).toHaveCount(0);
  await expect(traits.getByText('WHO WATCHED', { exact: true })).toBeVisible();
});

test('shortcuts stay clear of sticky navigation and admin requests show the full username', async ({ page }) => {
  await installApiMocks(page, { isAdmin: true });
  await page.setViewportSize(phone);
  await page.goto('/overview');
  const skip = page.getByRole('link', { name: 'Skip to insights' });
  await skip.focus();
  await expect(skip).toBeInViewport();
  await skip.press('Enter');
  await expect(page.locator('#feature')).toBeFocused();
  await page.locator('summary').filter({ hasText: 'Jump to a statistic' }).click();
  await page.getByRole('navigation', { name: 'Statistics on this page' })
    .getByRole('link', { name: 'THE LAST TWELVE MONTHS', exact: true }).click();
  const heading = page.getByRole('heading', { name: 'THE LAST TWELVE MONTHS', exact: true });
  await expect(heading).toBeInViewport();
  await expect.poll(async () => {
    const tabs = await page.getByRole('tablist').boundingBox();
    const target = await heading.boundingBox();
    return target!.y - (tabs!.y + tabs!.height);
  }).toBeGreaterThanOrEqual(0);
  await page.goto('/data?tab=profiles');
  const request = page.getByRole('region', { name: 'ADMIN · REQUEST QUEUE' }).getByText('@queuedprofile', { exact: true });
  await expect(request).toBeVisible();
  expect(await request.evaluate(el => el.clientWidth > 0 && el.scrollWidth <= el.clientWidth + 1)).toBe(true);
  const library = page.getByRole('region', { name: /THE LIBRARY'S STATE/ });
  const pending = library.getByRole('link', { name: /awaiting sync/i });
  await expect(pending).toBeVisible();
  expect((await pending.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  await pending.click();
  await expect(page).toHaveURL(/state=pending/);
  await expect(pending).toHaveAttribute('aria-current', 'true');
  await expect(library.getByRole('searchbox', { name: 'Search the library' })).toBeVisible();
  await fitsPage(page);
});

test('Overview adapts to a busy feed and hidden panels without changing bookmarks', async ({ page }) => {
  await installApiMocks(page);
  await page.setViewportSize(desktop);
  await page.route('**/api/recent-changes**', route => route.fulfill({ json: {
    scope: 'latest_sync',
    changes: Array.from({ length: 8 }, (_, i) => ({
      id: i + 1, change_type: 'review_added', entity_type: 'review',
      detected_at: '2026-07-29T11:00:00Z', source_date: '2026-07-28',
      username: 'alpha', movie: { id: i + 1, title: 'Example ' + i, year: 2024 },
    })),
  } }));
  await page.goto('/overview');
  const feed = page.getByRole('region', { name: 'THE LATEST CHANGES WE DETECTED' });
  const months = page.getByRole('region', { name: 'THE LAST TWELVE MONTHS' });
  await expect(feed.getByRole('link')).toHaveCount(8);
  expect((await feed.boundingBox())!.y).toBeCloseTo((await months.boundingBox())!.y, 0);
  const bookmark = await months.getAttribute('id');
  await page.locator('summary').filter({ hasText: 'Customise your overview' }).click();
  await page.getByLabel('Show THE LATEST CHANGES WE DETECTED').uncheck();
  await page.getByLabel('Show HOW THE GROUP RATES').uncheck();
  await expect(feed).toHaveCount(0);
  await expect(months).toHaveAttribute('id', bookmark!);
  expect((await months.boundingBox())!.width).toBeGreaterThan(desktop.width * 0.9);
});

test('enlarged type keeps the dashboard and toolbar actions reachable', async ({ page }) => {
  await installApiMocks(page);
  await page.setViewportSize(phone);
  await page.goto('/');
  await page.addStyleTag({ content: 'html { font-size: 200% !important }' });
  const dashboard = page.getByRole('link', { name: 'Open My Dashboard' });
  await expect(dashboard).toBeInViewport({ ratio: 1 });
  await expect(page.getByRole('button', { name: 'Open user menu' })).toBeInViewport({ ratio: 1 });
  await expect(page.locator('.spy-public-access .spy-icon-button')).toBeInViewport({ ratio: 1 });
  await fitsPage(page);
  expect(await dashboard.evaluate(link => link.scrollWidth <= link.clientWidth)).toBe(true);
  await dashboard.click();
  await expect(page.getByRole('region', { name: 'Recently watched' })).toBeVisible();
  await page.addStyleTag({ content: 'html { font-size: 200% !important }' });
  for (const width of [320, 390, 980, 1200]) {
    await page.setViewportSize({ width, height: 800 });
    await expect(page.getByRole('button', { name: 'Sign out' })).toBeInViewport({ ratio: 1 });
    await fitsPage(page);
  }
});

test('a profile snapshot fits a phone, links to the same person and handles missing profiles', async ({ page }) => {
  await installApiMocks(page);
  await page.setViewportSize(phone);
  await page.goto('/u/alpha');
  await expect(page.getByRole('heading', { name: '@alpha' })).toBeVisible();
  await expect(page.getByText('No public bio on the profile.')).toBeVisible();
  await fitsPage(page);
  await page.getByRole('link', { name: 'People › One person' }).click();
  await expect(page).toHaveURL(/people\?tab=one&subject=alpha/);
  await page.goto('/u/not_available');
  await expect(page.getByText('This profile is unavailable')).toBeVisible();
  await fitsPage(page);
});

test('recently watched can be paged without leaving the diary', async ({ page, isMobile }) => {
  await installApiMocks(page);
  await page.setViewportSize({ width: 820, height: 900 });
  await page.goto('/overview?' + group);
  const recent = page.getByRole('region', { name: 'Recently watched' });
  const strip = recent.locator('.cinema-shelf');
  const next = recent.getByRole('button', { name: /Next films/ });
  await expect(strip).toBeVisible();
  const startUrl = page.url();
  if (isMobile) {
    await strip.getByRole('link').last().focus();
    await expect.poll(() => strip.evaluate(el => el.scrollLeft)).toBeGreaterThan(0);
  } else {
    await expect(next).toBeEnabled();
    await next.click();
    await expect.poll(() => strip.evaluate(el => el.scrollLeft)).toBeGreaterThan(0);
    await recent.getByRole('button', { name: /Previous films/ }).click();
    await expect.poll(() => strip.evaluate(el => el.scrollLeft)).toBeLessThanOrEqual(1);
    await page.setViewportSize(desktop);
    await expect(next).toHaveCount(0);
  }
  expect(page.url()).toBe(startUrl);
});
