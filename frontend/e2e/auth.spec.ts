import { expect, test, type Page } from '@playwright/test';

import { installApiMocks, publicDashboard } from './fixtures/api';

const publicDashboardUrl = /^http:\/\/(?:127\.0\.0\.1|localhost):8000\/api\/public\/dashboard$/;

async function expectPublicAuthControl(page: Page, authenticated: boolean) {
  if (authenticated) {
    await expect(page.getByRole('button', { name: 'Sign out', exact: true })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Open user menu' })).toBeVisible();
    return;
  }
  await expect(page.getByRole('link', { name: 'Create account' })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Sign in to monitor profiles' })).toBeVisible();
}

test('the aggregate dashboard is the anonymous landing page', async ({ page }) => {
  await installApiMocks(page, { authenticated: false });

  const apiRequests: Array<{ path: string; authorization?: string }> = [];
  page.on('request', (request) => {
    const url = new URL(request.url());
    if (url.protocol === 'http:' && url.port === '8000' && ['127.0.0.1', 'localhost'].includes(url.hostname)) {
      apiRequests.push({
        path: url.pathname,
        authorization: request.headers().authorization,
      });
    }
  });

  await page.goto('/');

  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByTestId('public-dashboard')).toBeVisible();
  await expect(page.getByRole('heading', { name: /without exposing anyone's profile/i })).toBeVisible();
  const backdrop = page.locator('.spy-welcome .cinema-backdrop');
  const heading = page.locator('#activity h2').first();
  await expect.poll(async () => {
    const art = await backdrop.boundingBox();
    const text = await heading.boundingBox();
    return !!art && !!text && art.y + art.height <= text.y;
  }).toBe(true);
  const signInLink = page.getByRole('link', { name: 'Sign in to monitor profiles' });
  const createAccountLink = page.getByRole('link', { name: 'Create account' });
  await expect(createAccountLink).toHaveAttribute('href', '/sign-up');
  await expect(signInLink).toBeVisible();
  await expect(signInLink).toHaveAttribute('href', '/sign-in?redirect_url=%2Fdata%3Ftab%3Dprofiles');
  await expect(page.getByRole('link', { name: 'Sign in for private tools' }))
    .toHaveAttribute('href', '/sign-in?redirect_url=%2Fdata%3Ftab%3Dprofiles');
  await expect(page.getByText('@alpha', { exact: true })).toHaveCount(0);
  expect(apiRequests.length).toBeGreaterThanOrEqual(1);
  expect(apiRequests.every(({ path }) => path === '/api/public/dashboard')).toBe(true);
  expect(apiRequests.every(({ authorization }) => authorization === undefined)).toBe(true);

  await signInLink.click();
  await expect(page).toHaveURL(/\/sign-in(?:\/|\?|$)/);
  await expect(page.getByRole('heading', { name: 'Sign in', exact: true })).toBeVisible();
  // The auth pages follow the product theme rather than being pinned to dark,
  // so the contract is that `color-scheme` is declared and agrees with the
  // theme -- an undeclared one leaves Clerk's inputs at the browser default and
  // renders light controls on a dark card.
  const theme = await page.evaluate(() => document.documentElement.dataset.theme);
  expect(theme === 'dark' || theme === 'light').toBe(true);
  await expect.poll(() => page.evaluate(() => getComputedStyle(document.documentElement).colorScheme))
    .toContain(theme);
});

test('the public dashboard remains usable when the sign-in service never loads', async ({ page }) => {
  // Omit the fixture that normally injects a ready Clerk session.
  await page.route('https://clerk.example.test/**', route => route.fulfill({ status: 204 }));
  await page.route(publicDashboardUrl, route => route.fulfill({ json: publicDashboard }));
  await page.goto('/');
  await expect(page.getByText('4,325', { exact: true })).toBeVisible();
  await page.getByRole('link', { name: 'Explore activity' }).click();
  await expect(page).toHaveURL(/\/#activity$/);
  await expect(page.locator('#activity')).toBeInViewport();
  await page.goto('/overview');
  await expect(page).toHaveURL(/\/sign-in(?:\/|\?|$)/);
  await expect(page.getByRole('heading', { name: 'Overview', exact: true })).toHaveCount(0);
});

test('the first completed import replaces the public empty state on refresh', async ({ page }) => {
  await installApiMocks(page, { authenticated: false });
  await page.route(publicDashboardUrl, route => route.fulfill({ json: {
    ...publicDashboard,
    system_stats: { ...publicDashboard.system_stats, total_profiles: 0 },
    data_health: { active_profiles: 1, completed_profiles: 0, last_synced_at: null },
    activity_data: [],
  } }), { times: 1 });
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Waiting for the first import' })).toBeVisible();
  await expect(page.getByText(/none has a completed import/)).toBeVisible();
  await expect(page.getByText('4,325', { exact: true })).toHaveCount(0);
  await page.getByRole('button', { name: 'Check for updates' }).click();
  await expect(page.getByText('4,325', { exact: true })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Waiting for the first import' })).toHaveCount(0);
});

test('sign-up uses one required Letterboxd username as the Spyboxd identity', async ({ page }) => {
  await installApiMocks(page, { authenticated: false });

  await page.goto('/sign-up');

  await expect(page.getByRole('heading', {
    level: 1,
    name: 'Your Letterboxd username is your Spyboxd username.',
  })).toBeVisible();
  await expect(page.getByText(/automatically monitor it if it is already synced/i)).toBeVisible();
  const usernameInput = page.getByRole('textbox', { name: 'Letterboxd username' });
  await expect(usernameInput).toBeVisible();
  await expect(usernameInput).toHaveAttribute('required', '');
  await expect(usernameInput).toHaveAttribute('minlength', '2');
  await expect(usernameInput).toHaveAttribute('maxlength', '15');
  await expect(usernameInput).toHaveAttribute('pattern', '[A-Za-z0-9_]{2,15}');
  await expect(page.locator('[data-force-redirect-url="/profiles?onboarding=1"]')).toBeAttached();
});

for (const authenticated of [false, true]) {
  const authState = authenticated ? 'signed-in' : 'anonymous';

  test(`the ${authState} public auth header remains available while aggregate data loads`, async ({ page }) => {
    await installApiMocks(page, { authenticated });
    let releaseRequest!: () => void;
    const requestGate = new Promise<void>((resolve) => {
      releaseRequest = resolve;
    });
    await page.route(publicDashboardUrl, async (route) => {
      await requestGate;
      await route.fallback();
    });

    await page.goto('/');

    await expectPublicAuthControl(page, authenticated);
    // Skeletons matching the panel's own row geometry, never a spinner: the
    // shape of what is coming is visible while it loads, and nothing jumps
    // when it arrives.
    await expect(page.locator('.terminal-skeleton').first()).toBeVisible();

    releaseRequest();
    await expect(page.getByRole('heading', { name: /without exposing anyone's profile/i })).toBeVisible();
  });

  test(`the ${authState} public auth header remains available when aggregate data fails`, async ({ page }) => {
    await installApiMocks(page, { authenticated });
    await page.route(publicDashboardUrl, (route) => (
      route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ detail: 'Unavailable' }) })
    ));

    await page.goto('/');

    await expectPublicAuthControl(page, authenticated);
    await expect(page.getByText('The public dashboard could not be loaded.')).toBeVisible();
    await page.unroute(publicDashboardUrl);
    await page.getByRole('button', { name: 'RELOAD' }).click();
    await expect(page.getByText('4,325', { exact: true })).toBeVisible();
  });
}

for (const path of ['/dashboard', '/profiles', '/analysis', '/compare', '/spy-signals', '/watch-together', '/u/alpha']) {
  test(`an anonymous visitor cannot bypass auth with ${path}`, async ({ page }) => {
    await installApiMocks(page, { authenticated: false });

    await page.goto(path);

    await expect(page).toHaveURL(/\/sign-in(?:\/|\?|$)/);
  });
}

test('signing out in another tab hides the workspace without an anonymous retry', async ({ page }) => {
  await installApiMocks(page);
  const unauthenticated: string[] = [];
  page.on('request', request => {
    const { port, pathname } = new URL(request.url());
    if (port === '8000' && !request.headers().authorization && pathname !== '/api/public/dashboard') {
      unauthenticated.push(pathname);
    }
  });
  await page.goto('/overview');
  await expect(page.getByRole('button', { name: 'Sign out', exact: true })).toBeVisible();
  await page.evaluate(() => window.dispatchEvent(new Event('fixture:session-ended')));
  await expect(page.getByRole('heading', { name: 'Your session ended' })).toBeVisible();
  await expect(page.locator('.spy-shell')).toHaveCount(0);
  await page.getByRole('link', { name: 'Sign in again' }).click();
  await expect(page.getByRole('heading', { name: 'Sign in', exact: true })).toBeVisible();
  expect(unauthenticated).toEqual([]);
});
