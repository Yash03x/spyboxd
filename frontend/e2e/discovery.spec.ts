import { expect, test } from '@playwright/test';
import { installApiMocks } from './fixtures/api';
import { discoveryFixture } from './fixtures/discovery';

test.beforeEach(async ({ page }) => {
  await installApiMocks(page, { isAdmin: false });
});

test('open one exact film, preserve the date range and profiles, then clear the film', async ({ page }) => {
  await page.goto('/overview?profiles=alpha&profiles=bravo');
  await expect(page.getByText('2 people watched', { exact: false })).toBeVisible();
  await page.locator('.cinema-story').getByRole('link', { name: 'See the watches' }).click();
  await expect(page).toHaveURL(/research_movie=2/);
  const params = new URL(page.url()).searchParams;
  expect(params.get('research_from')).toBe('2026-07-01');
  expect(params.get('research_to')).toBe('2026-07-30');
  expect(params.getAll('profiles')).toEqual(['alpha', 'bravo']);
  await expect(page.getByRole('group', { name: 'Matching diary entries' })).toBeFocused();
  await expect(page.getByRole('button', { name: 'Export all 1 matching watches (CSV)' })).toBeVisible();
  await page.getByRole('button', { name: 'Clear film filter' }).click();
  await expect(page.getByRole('button', { name: 'Export all 60 matching watches (CSV)' })).toBeVisible();
});

test('the diary group is deliberate and changes survive reload and Back', async ({ page }) => {
  await page.goto('/overview?profiles=alpha&profiles=bravo');
  await page.getByText('Compare all 5 rated films').click();
  await expect(page.getByRole('region', { name: 'Group highlights' }).getByRole('row')).toHaveCount(6);
  const chooser = page.getByRole('button', { name: 'Choose diary profiles' });
  await chooser.click();
  const dialog = page.getByRole('dialog');
  await dialog.getByLabel('@bravo', { exact: true }).uncheck();
  await dialog.getByRole('button', { name: 'Apply 1 profile' }).click();
  await expect(page.getByRole('region', { name: 'Group highlights' })).toHaveCount(0);
  await page.getByLabel('Diary period').selectOption('7');
  await expect(page.locator('.cinema-plot button')).toHaveCount(7);
  await page.reload();
  await expect(page.locator('.cinema-plot button')).toHaveCount(7);
  await page.goBack();
  await expect(page.locator('.cinema-plot button')).toHaveCount(30);
  await expect(chooser).toHaveText('1 profile');
});

test('expanded daily chart shares selection with the inline plot and returns keyboard focus', async ({ page }) => {
  await page.goto('/overview?profiles=alpha&days=90');
  const expand = page.getByRole('button', { name: 'Expand watching rhythm' });
  await expect(page.locator('.cinema-plot button')).toHaveCount(90);
  await expand.click();
  const dialog = page.getByRole('dialog', { name: 'Watching rhythm' });
  await dialog.getByRole('button', { name: 'Choose diary profiles' }).click();
  const chooser = page.getByRole('dialog', { name: 'Choose diary profiles' });
  await chooser.getByRole('button', { name: 'Close profiles' }).click();
  await expect(chooser).toBeHidden();
  await expect(dialog.getByRole('button', { name: 'Choose diary profiles' })).toBeFocused();
  await expect(dialog.getByRole('button', { name: 'Exit watching rhythm' })).toBeVisible();
  const selected = dialog.locator('button[aria-pressed=true]');
  await selected.press('End');
  await expect(selected).toHaveAccessibleName(/Jul 30, 2026/);
  await selected.press('ArrowLeft');
  await expect(selected).toHaveAccessibleName(/Jul 29, 2026/);
  await dialog.getByRole('button', { name: 'Previous day' }).click();
  await expect(selected).toHaveAccessibleName(/Jul 28, 2026/);
  await page.keyboard.press('Escape');
  await expect(expand).toBeFocused();
  await expect(dialog).toBeHidden();
  await expect(page.getByRole('button', { pressed: true, name: /Jul 28/ })).toHaveAccessibleName(/Jul 28, 2026/);
});

test('unavailable profiles do not expand the private diary to a fallback group', async ({ page }) => {
  const requests: string[] = [];
  page.on('request', request => {
    if (/\/api\/(discovery|research)\?/.test(request.url())) requests.push(request.url());
  });
  await page.goto('/overview?profiles=not_in_scope');
  await expect(page.getByText('Choose an imported profile')).toBeVisible();
  await expect(page.getByLabel('Diary period')).toBeDisabled();
  await expect(page.getByRole('region', { name: 'Diary highlights' }).getByRole('link', { name: /Wrapped/ })).toHaveAttribute('href', /profiles=&/);
  await page.goto('/films?tab=research&profiles=not_in_scope&research_movie=2');
  await expect(page.getByText('Choose a profile or group').first()).toBeVisible();
  expect(requests).toEqual([]);
});

test('same-day overlaps exclude the independent next-day feed and link to the exact date', async ({ page }) => {
  await page.goto('/overlaps?profiles=alpha&profiles=bravo');
  const feed = page.getByRole('region', { name: 'WHAT OVERLAPPED' });
  await expect(feed).toContainText('Echoed Fixture Film');
  await page.getByRole('link', { name: 'SAME DAY', exact: true }).click();
  await expect(feed).toContainText('Shared Fixture Film');
  await expect(feed).not.toContainText('Echoed Fixture Film');
  const shelf = page.getByRole('region', { name: 'Recent overlaps' });
  await expect(shelf.getByRole('link')).toHaveCount(1);
  await shelf.getByRole('link').click();
  await expect(page).toHaveURL(/research_from=2026-07-28&research_to=2026-07-28&research_movie=28/);
});

test('profile cover, shortcuts, comparison and Wrapped follow the selected person', async ({ page }) => {
  await page.goto('/people?tab=one&subject=alpha&profiles=alpha&profiles=bravo');
  await page.getByLabel('View profile', { exact: true }).selectOption('bravo');
  const snapshot = page.getByRole('region', { name: 'Profile snapshot' });
  await expect(snapshot.getByRole('link', { name: 'Compare' })).toHaveAttribute('href', /profiles=bravo&profiles=alpha/);
  await expect(snapshot.getByRole('link', { name: /Wrapped/ })).toHaveAttribute('href', /subject=bravo/);
  for (const name of ['Taste', 'Timeline', 'Ratings', 'All panels']) {
    const target = snapshot.getByRole('link', { name, exact: true });
    const hash = await target.getAttribute('href');
    await target.click();
    await expect(page.locator(hash!)).toBeInViewport();
  }
});

test('a profile recap keeps the selected group when switching to Group Wrapped', async ({ page }) => {
  await page.goto('/people?tab=one&subject=bravo&profiles=bravo&profiles=ALPHA,bravo&profiles=unavailable');
  const snapshot = page.getByRole('region', { name: 'Profile snapshot' });
  await snapshot.getByRole('link', { name: /Wrapped/ }).click();
  await expect(page.getByLabel('Wrapped profile')).toHaveValue('bravo');
  expect(new URL(page.url()).searchParams.getAll('profiles')).toEqual(['bravo', 'alpha']);
  await page.getByRole('link', { name: 'Group', exact: true }).click();
  await expect(page.getByText('Edit group · 2 selected')).toBeVisible();
  expect(new URL(page.url()).searchParams.getAll('profiles')).toEqual(['bravo', 'alpha']);
});

test('a failed diary can recover without a reload, even with missing artwork or ratings', async ({ page }) => {
  let denied = true;
  await page.route('**/api/discovery?**', route => {
    if (denied) return route.fulfill({ status: 403, json: { detail: 'Denied' } });
    const data = discoveryFixture(new URL(route.request().url()));
    data.featured!.title = 'A rather long title with a single ' + 'word'.repeat(18);
    data.recent[0].poster_url = '/missing-poster.webp';
    return route.fulfill({ json: data });
  });
  await page.route('**/missing-poster.webp', route => route.fulfill({ status: 404 }));
  await page.goto('/overview?profiles=alpha&profiles=bravo');
  const diary = page.getByRole('region', { name: 'Diary highlights' });
  await expect(diary.getByText('Couldn’t load the diary')).toBeVisible();
  await expect(diary.getByText('Recently watched')).toHaveCount(0);
  denied = false;
  await diary.getByRole('button', { name: 'Try again' }).click();
  await expect(diary.getByRole('heading', { name: /A rather long title/ })).toBeVisible();
  const shelf = diary.getByRole('region', { name: 'Recently watched' });
  await expect(shelf.getByRole('img', { name: 'Salt (2024)' })).toBeVisible();
  await expect(shelf.getByText('Unrated')).toBeVisible();
  await expect(shelf.getByRole('img', { name: '4.5 out of 5' }).first()).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1);
  await shelf.getByRole('link', { name: '@bravo', exact: true }).first().click();
  await expect(page.getByLabel('View profile', { exact: true })).toHaveValue('bravo');
  expect(new URL(page.url()).searchParams.getAll('profiles')).toEqual(['alpha', 'bravo']);
});

test('a poster keeps its title until artwork loads and after a failed request', async ({ page }) => {
  let release!: () => void;
  const pending = new Promise<void>(resolve => { release = resolve; });
  await page.route('**/api/discovery?**', route => {
    const data = discoveryFixture(new URL(route.request().url()));
    data.recent[0].poster_url = '/slow-cover.webp';
    data.recent[1].poster_url = '/lost-cover.webp';
    return route.fulfill({ json: data });
  });
  await page.route('**/slow-cover.webp', async route => {
    await pending;
    await route.fulfill({ path: 'public/marquee.webp', contentType: 'image/webp' });
  });
  await page.route('**/lost-cover.webp', async route => {
    await pending;
    await route.fulfill({ status: 404 });
  });
  await page.goto('/overview?profiles=alpha&profiles=bravo', { waitUntil: 'domcontentloaded' });
  const shelf = page.getByRole('region', { name: 'Recently watched' });
  const salt = shelf.getByRole('img', { name: 'Salt (2024)' });
  const climb = shelf.getByRole('img', { name: 'The Climb (2024)' });
  try {
    await expect(salt.locator('img')).toHaveCount(1);
    await expect(climb.locator('img')).toHaveCount(1);
    await expect(salt.getByText('Salt')).toBeVisible();
    await expect(climb.getByText('The Climb')).toBeVisible();
  } finally {
    release();
  }
  await expect(salt.locator('img')).toBeVisible();
  await expect(salt.getByText('Salt')).toBeHidden();
  await expect(climb.locator('img')).toHaveCount(0);
  await expect(climb.getByText('The Climb')).toBeVisible();
});

test('a Tonight poster opens the matching explanation without losing the group', async ({ page }) => {
  await page.goto('/tonight?profiles=alpha&profiles=bravo&profiles=charlie');
  const poster = page.getByRole('link', { name: 'Explain pick 2: Seen By One Fixture' });
  await poster.click();
  await expect(page).toHaveURL(/pick=9402#pick-reason/);
  const reason = page.getByRole('region', { name: 'WHY SEEN BY ONE FIXTURE FITS' });
  await expect(reason).toBeInViewport();
  await expect(reason).toContainText('New to @alpha, @bravo');
  await expect(poster).toHaveAttribute('aria-current', 'true');
  expect(new URL(page.url()).searchParams.getAll('profiles')).toEqual(['alpha', 'bravo', 'charlie']);
});
