import { expect, test, type ConsoleMessage, type Locator, type Page, type TestInfo } from '@playwright/test';

import { getSection, getTab } from '../src/components/terminal/sections';
import { installApiMocks, MISSING_POSTER_URL, profileAnalysis, publicDashboard } from './fixtures/api';

const runtimeErrors = new WeakMap<Page, string[]>();

function isExpectedMissingPosterError(message: ConsoleMessage): boolean {
  return message.text().includes('Failed to load resource: the server responded with a status of 404')
    && message.location().url === MISSING_POSTER_URL;
}

async function expectAccountControl(page: Page) {
  const signOut = page.getByRole('button', { name: 'Sign out', exact: true });
  await expect(signOut).toBeVisible();
  await expectInsideViewport(page, signOut);
  // The redesigned sections keep the account control in the status bar at
  // every width. The not-yet-migrated views still hide theirs behind the
  // mobile navigation drawer, so both shells are accepted here.
  const drawerToggle = page.getByRole('button', { name: 'Open navigation' });
  if ((page.viewportSize()?.width ?? 0) < 1024 && (await drawerToggle.count()) > 0) {
    await drawerToggle.click();
    await expect(page.getByRole('button', { name: 'Open user menu' })).toBeVisible();
    await page.getByRole('button', { name: 'Close navigation' }).click();
    return;
  }
  await expect(page.getByRole('button', { name: 'Open user menu' })).toBeVisible();
}

async function expectInsideViewport(page: Page, locator: Locator) {
  await expect.poll(async () => {
    const viewport = page.viewportSize();
    const box = await locator.boundingBox();
    if (!viewport || !box) return false;
    return box.x >= 0
      && box.y >= 0
      && box.x + box.width <= viewport.width
      && box.y + box.height <= viewport.height;
  }).toBe(true);
}

async function expectHorizontallyInsideViewport(page: Page, locator: Locator) {
  await expect.poll(async () => {
    const viewport = page.viewportSize();
    const box = await locator.boundingBox();
    if (!viewport || !box) return false;
    return box.x >= 0 && box.x + box.width <= viewport.width;
  }).toBe(true);
}

test.beforeEach(async ({ page }) => {
  const errors: string[] = [];
  runtimeErrors.set(page, errors);
  page.on('pageerror', (error) => errors.push(`pageerror: ${error.message}`));
  page.on('console', (message) => {
    if (message.type() === 'error' && !isExpectedMissingPosterError(message)) {
      errors.push(`console: ${message.text()}`);
    }
  });
  await installApiMocks(page);
});

test.afterEach(async ({ page }, testInfo: TestInfo) => {
  const errors = runtimeErrors.get(page) ?? [];
  if (errors.length > 0) {
    await testInfo.attach('runtime-errors', {
      body: errors.join('\n'),
      contentType: 'text/plain',
    });
  }
  expect(errors, 'The page must not emit console errors or uncaught exceptions').toEqual([]);
});

test('Overview renders the scoped data and links on to the rest of the product', async ({ page }) => {
  await page.goto('/overview');

  await expect(page).toHaveTitle(/Spyboxd/);
  await expect(page.getByRole('heading', { level: 1, name: 'Overview', exact: true })).toBeVisible();
  await expect(page.getByText('10 PROFILES', { exact: false }).first()).toBeVisible();
  await expect(page.getByRole('heading', { name: 'EVERYONE WE ARE WATCHING' })).toBeVisible();
  await expectAccountControl(page);

  // The rail is the way on: Data still lives at its pre-redesign path until
  // that section moves across, and the link has to resolve either way.
  const dataSection = page.getByRole('link', { name: '06 Data' });
  await expect(dataSection).toBeVisible();
  await dataSection.click();
  await expect(page).toHaveURL(/\/(data|profiles)$/);
});

test('root layout keeps route transitions immediately positioned', async ({ page }) => {
  const scrollWarnings: string[] = [];
  page.on('console', (message) => {
    if (message.type() === 'warning' && message.text().includes('data-scroll-behavior')) {
      scrollWarnings.push(message.text());
    }
  });

  await page.goto('/');
  const html = page.locator('html');
  await expect(html).toHaveCSS('scroll-behavior', 'auto');

  await page.getByRole('link', { name: 'Open My Dashboard', exact: true }).click();
  await expect(page).toHaveURL(/\/overview$/);
  await expect(page.getByRole('heading', { level: 1, name: 'Overview', exact: true })).toBeVisible();
  await expect(html).toHaveCSS('scroll-behavior', 'auto');
  expect(scrollWarnings).toEqual([]);
});

test('private workspace sign out returns to the anonymous dashboard', async ({ page }) => {
  await page.goto('/overview');

  const signOut = page.getByRole('button', { name: 'Sign out', exact: true });
  await expect(signOut).toBeVisible();
  await expectInsideViewport(page, signOut);
  await signOut.click();

  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole('link', { name: 'Sign in to monitor profiles' })).toBeVisible();
});

test('insight workspace sign out returns to the anonymous dashboard', async ({ page }) => {
  await page.goto('/compare');

  const signOut = page.getByRole('button', { name: 'Sign out', exact: true });
  await expect(signOut).toBeVisible();
  await expectInsideViewport(page, signOut);
  await signOut.click();

  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole('link', { name: 'Sign in to monitor profiles' })).toBeVisible();
});

test('signed-in public homepage remains aggregate-only', async ({ page }) => {
  const requests: string[] = [];
  page.on('request', request => {
    const url = new URL(request.url());
    if (url.port === '8000') requests.push(url.pathname);
  });
  const publicRequest = page.waitForRequest('**/api/public/dashboard');
  await page.goto('/');

  const headers = await (await publicRequest).allHeaders();
  expect(headers.authorization).toBeUndefined();
  expect(headers.cookie).toBeUndefined();
  await expect(page.getByTestId('public-dashboard')).toBeVisible();
  await expect(page.getByRole('link', { name: 'Open My Dashboard' })).toBeVisible();
  const signOut = page.getByRole('button', { name: 'Sign out', exact: true });
  await expect(signOut).toBeVisible();
  await expectInsideViewport(page, signOut);
  await expect(page.getByRole('button', { name: 'Open user menu' })).toBeVisible();
  await expect(page.getByText('@alpha', { exact: true })).toHaveCount(0);
  await expect(page.getByText('Most Active Profile', { exact: true })).toHaveCount(0);
  expect(requests).toEqual(['/api/public/dashboard']);

  await signOut.click();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole('link', { name: 'Sign in to monitor profiles' })).toBeVisible();
});

test('legacy activity preserves unknown film counts, including on a narrow phone', async ({ page }) => {
  const months = Array.from({ length: 12 }, (_, i) => ({
    month: `2026-${String(i + 1).padStart(2, '0')}`,
    movies_watched: 1200,
    unique_movies: i === 0 ? null : 800,
    average_rating: null,
    is_partial: i === 11,
  }));
  await page.route('**/api/public/dashboard', route => route.fulfill({ json: {
    ...publicDashboard, activity_data: months,
  } }));
  await page.setViewportSize({ width: 320, height: 740 });
  await page.goto('/');
  const activity = page.getByRole('region', { name: 'ACTIVITY, MONTH BY MONTH' });
  await expect(activity.getByText(/unique-film average is unavailable/)).toBeVisible();
  await expect(activity.getByText('1200.0', { exact: true })).toBeVisible();
  const january = activity.getByRole('button', { name: /January 2026.*unique films unavailable/ });
  await january.press('End');
  await expect(activity.getByRole('button', { name: /December 2026, month to date/ })).toBeFocused();
  await january.press('Enter');
  await expect(activity.getByRole('status')).toContainText('unique films unavailable');
  await activity.getByText('View monthly figures').press('Enter');
  const table = activity.getByRole('table', { name: 'Monthly activity' });
  await expect(table.getByRole('row')).toHaveCount(13);
  await expect(table.getByRole('row', { name: 'Jan 2026 1,200 — —' })).toBeVisible();
  await expect(table.getByRole('row', { name: 'Feb 2026 1,200 800 —' })).toBeVisible();
  await expectHorizontallyInsideViewport(page, table);
});

test('signed-in public header fits a 390px phone and keeps its controls usable', async ({
  page,
}, testInfo) => {
  test.skip(!testInfo.project.name.startsWith('mobile-'), 'Mobile regression');
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/');

  const dashboard = page.getByRole('link', { name: 'Open My Dashboard' });
  const signOut = page.getByRole('button', { name: 'Sign out', exact: true });
  const userMenu = page.getByRole('button', { name: 'Open user menu' });
  const theme = page.getByRole('button', { name: /^(?:LIGHT|DARK)$/ });

  for (const control of [dashboard, signOut, userMenu, theme]) {
    await expect(control).toBeVisible();
    await expectHorizontallyInsideViewport(page, control);
  }
  await expect(signOut).toBeEnabled();

  const pageWidth = await page.evaluate(() => ({
    client: document.documentElement.clientWidth,
    scroll: document.documentElement.scrollWidth,
  }));
  expect(pageWidth.scroll).toBeLessThanOrEqual(pageWidth.client);

  const initialTheme = await page.locator('html').getAttribute('data-theme');
  await theme.click();
  await expect(page.locator('html')).not.toHaveAttribute('data-theme', initialTheme ?? 'dark');

  await dashboard.click();
  await expect(page).toHaveURL(/\/overview$/);
  await expect(page.getByRole('heading', { level: 1, name: 'Overview', exact: true })).toBeVisible();
});

test('anonymous public header fits a 390px phone and keeps its controls usable', async ({
  page,
}, testInfo) => {
  test.skip(!testInfo.project.name.startsWith('mobile-'), 'Mobile regression');
  await page.context().clearCookies();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/');

  const home = page.getByRole('link', { name: 'Spyboxd public dashboard' });
  const createAccount = page.getByRole('link', { name: 'Create account' });
  const signIn = page.getByRole('link', { name: 'Sign in to monitor profiles' });
  const theme = page.getByRole('button', { name: /^(?:LIGHT|DARK)$/ });

  for (const control of [home, createAccount, signIn, theme]) {
    await expect(control).toBeVisible();
    await expectHorizontallyInsideViewport(page, control);
  }

  const pageWidth = await page.evaluate(() => ({
    client: document.documentElement.clientWidth,
    scroll: document.documentElement.scrollWidth,
  }));
  expect(pageWidth.scroll).toBeLessThanOrEqual(pageWidth.client);

  const initialTheme = await page.locator('html').getAttribute('data-theme');
  await theme.click();
  await expect(page.locator('html')).not.toHaveAttribute('data-theme', initialTheme ?? 'dark');
});

test('library totals keep the original title counts and rating distribution inspectable', async ({ page }) => {
  for (const [url, label, ratingLabel] of [
    ['/', 'THE WHOLE DATABASE, IN FOUR NUMBERS', 'HOW EVERYBODY RATES'],
    ['/overview', 'THE GROUP, IN FIVE NUMBERS', 'HOW THE GROUP RATES'],
  ]) {
    await page.goto(url);
    const summary = page.getByRole('region', { name: label });
    const details = summary.getByText('How films and ratings are counted');
    if (url === '/') {
      await expect(summary).toContainText('Latest profile import: 29 Jul 2026.');
      await expect(summary).toContainText('9 of 10 feeds checked successfully in the previous 40 minutes');
    }
    await expect(summary.getByText('4,325', { exact: true })).toBeVisible();
    await expect(summary.getByText('3.96', { exact: true })).toBeVisible();
    await expect(page.getByRole('region', { name: ratingLabel }).getByText('244', { exact: true })).toBeVisible();
    const table = summary.getByRole('table', { name: 'Ratings by source' });
    await expect(table).toBeHidden();
    await details.press('Enter');
    await expect(summary.getByText(/4,321 films and 440 ratings/)).toBeVisible();
    await expect(table.getByRole('row', { name: '4.0 244 240' })).toBeVisible();
    await expect(table.getByRole('row')).toHaveCount(11);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await details.press('Space');
    await expect(table).toBeHidden();
  }
});

test('watching activity identifies month-to-date events and excludes them from the completed-month average', async ({ page }) => {
  await page.goto('/');

  const activity = page.locator('section', { hasText: 'ACTIVITY, MONTH BY MONTH' }).first();
  await expect(activity).toBeVisible();

  // A month still in progress is not a month with less watching in it. Both
  // the exclusion and the number of months the average was taken over are
  // stated, so the figure cannot be read as covering the partial month too.
  await expect(activity.getByText(
    'July 2026 is month to date and is excluded from the completed-month average, which is taken over 2 completed months.',
    { exact: true },
  )).toBeVisible();
  await expect(activity.getByText('15.0', { exact: true })).toBeVisible();
  await expect(activity.getByText('WATCHES / MONTH', { exact: true })).toBeVisible();
  await expect(activity.getByText('12.0', { exact: true })).toBeVisible();
  await expect(activity.getByText('UNIQUE FILMS / MONTH', { exact: true })).toBeVisible();

  // Each bar carries the figures behind it, so the chart needs no legend and
  // no axis to be readable.
  await expect(
    activity.getByLabel('July 2026, month to date: 90 watch events; 70 unique films; average rating 3.9'),
  ).toBeVisible();
});
test('terminal panels are flat: no blur, no shadow, nothing slower than 120ms', async ({ page }) => {
  await page.goto('/people?tab=one&subject=alpha');

  const panels = page.locator('.terminal-root section');
  // A load event may precede the scoped profile response. Check every
  // advertised panel rather than sampling the loading shell.
  await expect(panels).toHaveCount(getTab(getSection('people'), 'one').panels);

  const styles = await panels.evaluateAll((elements) =>
    elements.map((element) => {
      const computed = window.getComputedStyle(element);
      return {
        backdropFilter: computed.backdropFilter,
        boxShadow: computed.boxShadow,
        borderRadius: computed.borderRadius,
        transitionSeconds: Math.max(
          ...computed.transitionDuration.split(',').map((value) => parseFloat(value) || 0),
        ),
      };
    }),
  );

  for (const style of styles) {
    expect(style.backdropFilter).toBe('none');
    expect(style.boxShadow).toBe('none');
    expect(style.borderRadius).toBe('12px');
    // "No transitions longer than 120ms anywhere in the product."
    expect(style.transitionSeconds).toBeLessThanOrEqual(0.12);
  }
});

test('a shared-film review keeps spoiler prose hidden until an accessible reveal', async ({ page }) => {
  await page.goto('/people?tab=two');

  const panel = page.locator('.terminal-root section').filter({ hasText: 'THE SAME FILM' }).first();
  const spoilerText = panel.getByText(
    'The identity loop changes how every earlier scene reads.',
    { exact: true },
  );
  const reveal = panel.getByRole('button', {
    name: "Reveal spoiler review for alpha's review of Predestination (2014)",
  });

  await expect(spoilerText).toBeHidden();
  await expect(reveal).toHaveAttribute('aria-expanded', 'false');

  await reveal.click();
  await expect(spoilerText).toBeVisible();
  await expect(
    panel.getByRole('button', {
      name: "Hide spoiler review for alpha's review of Predestination (2014)",
    }),
  ).toHaveAttribute('aria-expanded', 'true');
});

test('one written review is a spotlight, not a dropped face-off', async ({ page }) => {
  await page.goto('/people?tab=two');

  // The pair fixture has prose on one side only. Showing nothing would lose the
  // review entirely; showing it as a face-off would claim a second one exists.
  await expect(page.getByText('▸ THE SAME FILM, ONE REVIEW', { exact: false })).toBeVisible();
  const panel = page.locator('.terminal-root section').filter({ hasText: 'THE SAME FILM' }).first();
  // The side that wrote nothing is labelled as such rather than left blank.
  await expect(panel.getByText('@bravo · 5.0★ · no written review', { exact: true })).toBeVisible();
  await expect(panel.getByText('No written review', { exact: true })).toBeVisible();
});

test('the coverage panel states a clean import instead of vanishing', async ({ page }) => {
  let limitations: string[] = [];
  await page.route(/^http:\/\/(?:127\.0\.0\.1|localhost):8000\/profiles\/[^/]+\/analysis$/, (route) => (
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        ...profileAnalysis,
        data_coverage: {
          ...profileAnalysis.data_coverage,
          summary: 'RSS-only partial coverage.',
          limitations,
        },
      }),
    })
  ));

  await page.goto('/people?tab=one&subject=alpha');

  // This panel used to disappear entirely for a clean import, which made
  // "nothing was skipped" indistinguishable from the panel not existing — and
  // left the tab holding one more panel for some subjects than its own badge
  // advertised. It renders for everyone now, and a clean import says so.
  const heading = page.getByText('▸ WHAT THIS IMPORT COULD NOT REACH', { exact: false });
  await expect(heading).toBeVisible();
  await expect(
    page
      .locator('.terminal-root section')
      .filter({ hasText: 'WHAT THIS IMPORT COULD NOT REACH' })
      .first(),
  ).toContainText('Nothing declared out of reach');

  limitations = [
    'RSS-only data can omit older diary entries.',
    'This partial import does not include the watchlist.',
  ];
  await page.reload();

  await expect(heading).toBeVisible();
  const panel = page
    .locator('.terminal-root section')
    .filter({ hasText: 'WHAT THIS IMPORT COULD NOT REACH' })
    .first();
  await expect(panel).toContainText('RSS-only data can omit older diary entries.');
  await expect(panel).toContainText('This partial import does not include the watchlist.');
});

test('Two people changes a profile and recomputes the pair', async ({ page }) => {
  await page.goto('/people?tab=two');

  await expect(page.getByRole('heading', { level: 1, name: 'People', exact: true })).toBeVisible();
  await expectAccountControl(page);

  await page.getByRole('link', { name: '@charlie', exact: true }).click();

  await expect(page).toHaveURL(/profiles=charlie/);
  await expect(page.getByText('▸ HEAD TO HEAD', { exact: false })).toBeVisible();
  // Lead share without its volume baseline is a number that means nothing.
  await expect(page.getByText('Gets there first', { exact: true })).toBeVisible();
});

test('the Overlaps profile chips stay visible and rescan on click', async ({ page }) => {
  await page.goto('/overlaps');

  await expect(page.getByRole('heading', { level: 1, name: 'Overlaps', exact: true })).toBeVisible();

  // The selection is a permanently visible row rather than a dialog: it is the
  // input to every panel below it, so hiding it behind a click made the tab's
  // most important control the least reachable one.
  const juliet = page.getByRole('link', { name: '@juliet', exact: true });
  await expect(juliet).toBeVisible();
  await juliet.click();

  // Selection lives in the URL so the tab is linkable and survives a reload.
  await expect(page).toHaveURL(/profiles=juliet/);
  await expect(page.getByText('Shared Fixture Film').first()).toBeVisible();
});

test('Tonight keeps its selection in the viewport and never paints a broken poster', async ({
  page,
}) => {
  await page.goto('/tonight?tab=picks');

  await expect(page.getByRole('heading', { level: 1, name: 'Tonight', exact: true })).toBeVisible();

  // The selection is a permanently visible row rather than a dialog, so the
  // "does it fit on screen" question is about the row itself.
  const juliet = page.getByRole('link', { name: '@juliet', exact: true });
  await expect(juliet).toBeVisible();
  const box = await juliet.boundingBox();
  const viewport = page.viewportSize();
  expect(box).not.toBeNull();
  expect(viewport).not.toBeNull();
  expect(box!.x).toBeGreaterThanOrEqual(0);
  expect(box!.x + box!.width).toBeLessThanOrEqual(viewport!.width + 1);

  // The URL changes before the new shortlist arrives. An empty shelf during
  // the change must not count as a successful fallback.
  const updated = page.waitForResponse(response => {
    const url = new URL(response.url());
    return url.pathname === '/api/watch-together' && url.searchParams.getAll('profiles').includes('juliet');
  });
  await juliet.click();
  await expect(page).toHaveURL(/profiles=juliet/);
  expect((await updated).ok()).toBe(true);
  await expect(page.getByText('2 of 7 queued it', { exact: false })).toBeVisible();
  const poster = page.getByRole('img', { name: 'Fallback Fixture (2024)' });
  await expect(poster.getByText('Fallback Fixture')).toBeVisible();
  await expect(page.locator('img[src*="missing-poster"]')).toHaveCount(0);
  const backdrop = page.locator('.cinema-backdrop img');
  await expect(backdrop).toBeVisible();
  await expect.poll(() => backdrop.evaluate(image => (
    image instanceof HTMLImageElement && image.naturalWidth > 0 && new URL(image.src).pathname
  ))).toBe('/marquee.webp');
  await expect.poll(() => page.locator('img').evaluateAll(images =>
    images.filter(image => image instanceof HTMLImageElement && image.complete && image.naturalWidth === 0).length,
  )).toBe(0);
});

test('Tonight offers Worldwide and every supported availability country', async ({ page }) => {
  const countries = ['AT', 'AU', 'CA', 'DE', 'GB', 'IN', 'US', 'ZA'];
  await page.route(/^http:\/\/(?:127\.0\.0\.1|localhost):8000\/api\/watch-provider-regions\?scope=tracked$/, (route) => (
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        default_region: 'ALL',
        worldwide_region: 'ALL',
        regions: countries.map((code) => ({ code, movie_count: 1 })),
      }),
    })
  ));

  await page.goto('/tonight?tab=picks');

  const country = page.getByLabel('Availability country');
  await expect(country).toHaveValue('ALL');
  await expect(country.locator('option')).toHaveCount(countries.length + 1);
  await expect(country.locator('option').first()).toHaveText(
    'Worldwide (any supported country)',
  );
  await expect(country.locator('option[value="US"]')).toHaveCount(1);
  await expect(country.locator('option[value="ZA"]')).toHaveCount(1);

  await country.selectOption('ZA');
  await expect(page).toHaveURL(/region=ZA/);
  await expect(country).toHaveValue('ZA');
  await expect(
    page.getByText('ON A SUBSCRIPTION IN ZA', { exact: true }),
  ).toBeVisible();
});

test('the public dashboard uses one reconciled vote per profile and film in a mixed library', async ({ page }) => {
  await page.route('**/api/public/dashboard', route => route.fulfill({ json: {
    ...publicDashboard,
    system_stats: {
      ...publicDashboard.system_stats,
      total_movies_tracked: 1,
      global_avg_rating: 3,
      library: null,
      mixed_library: { films: 2, average_rating: 4, rating_distribution: { '3.0': 1, '5.0': 1 } },
    },
    rating_distribution: { '3.0': 1 },
  } }));
  await page.goto('/');
  const totals = page.getByRole('region', { name: 'THE WHOLE DATABASE, IN FOUR NUMBERS' });
  await expect(totals.getByText('2', { exact: true })).toBeVisible();
  await expect(totals.getByText('4.00', { exact: true })).toBeVisible();
  await expect(totals).toContainText('the film count is an estimate');
  const ratings = page.getByRole('region', { name: 'HOW EVERYBODY RATES' });
  await expect(ratings).toContainText('Share of 2 ratings');
  await expect(ratings.getByText('50%', { exact: true })).toHaveCount(2);
});
