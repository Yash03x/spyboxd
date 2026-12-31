import assert from 'node:assert/strict';
import test from 'node:test';
import { isPublicRoute } from '../src/app/publicOnly.ts';

test('only the homepage and Clerk account flows can render signed out', () => {
  for (const path of ['/', '/sign-in', '/sign-in/factor-one', '/sign-up/verify-email-address']) {
    assert.equal(isPublicRoute(path), true, path);
  }
  for (const path of ['/overview', '/u/alpha', '/anime', '/sign-ins', '/sign-updated', '/api/me']) {
    assert.equal(isPublicRoute(path), false, path);
  }
});

test('a missing publishable key enables public-only development, never production', async t => {
  const key = 'NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY';
  const original = { NODE_ENV: process.env.NODE_ENV, [key]: process.env[key] };
  t.after(() => {
    for (const [name, value] of Object.entries(original)) {
      if (value === undefined) delete process.env[name];
      else process.env[name] = value;
    }
  });
  delete process.env[key];
  process.env.NODE_ENV = 'production';
  assert.equal((await import('../src/app/publicOnly.ts?production')).publicOnly, false);
  process.env.NODE_ENV = 'development';
  assert.equal((await import('../src/app/publicOnly.ts?development')).publicOnly, true);
  process.env[key] = 'configured';
  assert.equal((await import('../src/app/publicOnly.ts?configured')).publicOnly, false);
});
