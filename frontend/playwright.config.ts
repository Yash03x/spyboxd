import { defineConfig, devices } from '@playwright/test';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const isCI = Boolean(process.env.CI);
// Fixture auth always gets its own loopback server, including plain npm runs.
// Only CI may reuse the frontend gate's prebuilt .next artifact.
const reuseBuild = process.env.PLAYWRIGHT_REUSE_BUILD === '1';
const useCiArtifact = isCI && reuseBuild && process.env.SPYBOXD_E2E_BUILD !== '1';
const baseURL = 'http://localhost:3100';
if (process.env.PLAYWRIGHT_BASE_URL && new URL(process.env.PLAYWRIGHT_BASE_URL).origin !== baseURL) {
  throw new Error('Spyboxd browser fixtures run only on http://localhost:3100');
}
const testClerkKey = 'Y2xlcmsuZXhhbXBsZS50ZXN0JA==';
const artifactRoot = process.env.RUNNER_TEMP ?? tmpdir();

export default defineConfig({
  testDir: './e2e',
  fullyParallel: true,
  forbidOnly: isCI,
  retries: isCI ? 2 : 0,
  workers: 2,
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
    command: `${reuseBuild ? '' : 'npm run build && '}npm run start -- --hostname localhost --port 3100`,
    url: baseURL,
    reuseExistingServer: false,
    timeout: 300_000,
    env: {
      ...process.env,
      NEXT_PUBLIC_API_BASE_URL: 'http://127.0.0.1:8000',
      SPYBOXD_E2E_AUTH_BYPASS: '1',
      SPYBOXD_E2E_BUILD: useCiArtifact ? '0' : '1',
      NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY: `pk_live_${testClerkKey}`,
      CLERK_SECRET_KEY: `sk_live_${testClerkKey}`,
      // Anonymous requests stay on a local route instead of a hosted portal.
      NEXT_PUBLIC_CLERK_SIGN_IN_URL: '/sign-in',
      NEXT_PUBLIC_CLERK_SIGN_UP_URL: '/sign-up',
      NEXT_PUBLIC_CLERK_SIGN_IN_FALLBACK_REDIRECT_URL: '/',
      NEXT_PUBLIC_CLERK_SIGN_UP_FALLBACK_REDIRECT_URL: '/',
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
