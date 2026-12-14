import { defineConfig, devices } from '@playwright/test';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const isCI = Boolean(process.env.CI);
// CI downloads the frontend gate's exact .next output; direct invocations still build it.
const reuseCiBuild = process.env.PLAYWRIGHT_REUSE_BUILD === '1';
const localBaseUrl = process.env.PLAYWRIGHT_BASE_URL ?? 'http://localhost:3000';
const baseURL = isCI ? 'http://localhost:3100' : localBaseUrl;
const testClerkKey = 'Y2xlcmsuZXhhbXBsZS50ZXN0JA==';
const artifactRoot = process.env.RUNNER_TEMP ?? tmpdir();

export default defineConfig({
  testDir: './e2e',
  fullyParallel: true,
  forbidOnly: isCI,
  retries: isCI ? 2 : 0,
  workers: isCI ? 2 : undefined,
  timeout: 30_000,
  expect: { timeout: 8_000 },
  reporter: isCI ? 'github' : 'list',
  outputDir: join(artifactRoot, 'spyboxd-playwright-results'),
  use: {
    baseURL,
    screenshot: 'only-on-failure',
    trace: 'retain-on-failure',
    video: 'retain-on-failure',
  },
  webServer: {
    command: isCI
      ? `${reuseCiBuild ? '' : 'npm run build && '}npm run start -- --hostname localhost --port 3100`
      : 'npm run dev -- --hostname localhost --port 3000',
    url: baseURL,
    reuseExistingServer: !isCI,
    timeout: 120_000,
    env: {
      ...process.env,
      NEXT_PUBLIC_API_BASE_URL: 'http://127.0.0.1:8000',
      SPYBOXD_E2E_AUTH_BYPASS: '1',
      // A direct fixture build must not replace the local live .next. CI's
      // reuse job instead downloads an already-built .next artifact.
      ...(isCI ? { SPYBOXD_E2E_BUILD: process.env.SPYBOXD_E2E_BUILD ?? (reuseCiBuild ? '0' : '1') } : {}),
      ...(isCI ? {
        NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY: `pk_live_${testClerkKey}`,
        CLERK_SECRET_KEY: `sk_live_${testClerkKey}`,
        // Match the CI build in a clean checkout. Otherwise anonymous requests
        // leave localhost for the placeholder Clerk account portal.
        NEXT_PUBLIC_CLERK_SIGN_IN_URL: '/sign-in',
        NEXT_PUBLIC_CLERK_SIGN_UP_URL: '/sign-up',
        NEXT_PUBLIC_CLERK_SIGN_IN_FALLBACK_REDIRECT_URL: '/',
        NEXT_PUBLIC_CLERK_SIGN_UP_FALLBACK_REDIRECT_URL: '/',
      } : {}),
    },
  },
  projects: [
    {
      name: 'desktop-chromium',
      use: { ...devices['Desktop Chrome'] },
    },
    {
      name: 'mobile-chromium',
      use: { ...devices['Pixel 7'] },
    },
  ],
});
