import test from 'node:test';
import assert from 'node:assert/strict';

import {
  importState, importTier, profileImportStatus, sinceLabel,
} from '../src/components/terminal/profileState.ts';
import { duration, relative } from '../src/views/data/refreshTime.ts';

test('the RSS schedule distinguishes sub-hour retries from completed checks', () => {
  const now = Date.parse('2026-01-01T12:00:00Z');
  assert.equal(relative('2026-01-01T12:10:00Z', now), 'in 10m');
  assert.equal(relative('2026-01-01T12:00:30Z', now), 'in <1m');
  assert.equal(relative('2026-01-01T11:55:00Z', now), '5m ago');
  assert.equal(relative('2026-01-01T11:59:50Z', now), 'just now');
  assert.equal(relative('2026-01-01T12:00:00+02:00', now), '2h ago');
  assert.equal(relative(null, now), 'never');
  assert.equal(relative('unparseable', now), 'unknown');
  assert.equal(duration(183600), '2d 3h');
  assert.equal(duration(null), '—');
});

test('a skipped source leaves a full diary and a partial overall import', () => {
  const profile = {
    scraping_status: 'completed',
    data_coverage: {
      mode: 'full_html_upload',
      is_partial: true,
      diary_available: true,
      limitations: ['No lists', 'Tags not refreshed'],
    },
  };
  assert.equal(importTier(profile), 'full');
  assert.equal(importState(profile).label, 'Full diary imported');
  assert.equal(profileImportStatus(profile).label, 'partial');
  assert.equal(profileImportStatus(profile).details, 'Tags not refreshed');
});

test('partial profiles are only labeled as RSS windows when the source says so', () => {
  const imported = { scraping_status: 'completed', data_coverage: { is_partial: true } };
  assert.equal(importState(imported).label, 'Partial import');
  const recent = { ...imported, data_coverage: { mode: 'rss_incremental', is_partial: true } };
  assert.equal(importState(recent).label, 'Recent window only');
  assert.equal(profileImportStatus({ scraping_status: 'completed' }).label, 'imported');
  assert.equal(profileImportStatus({ scraping_status: 'failed' }).label, 'error');
  assert.equal(importState({ scraping_status: 'error' }).label, 'Last import failed');
});

test('SINCE only uses a valid diary year, even if the join date is known', () => {
  assert.equal(sinceLabel({ first_logged_date: '2026-01-01' }).label, '2026');
  assert.equal(sinceLabel({ first_logged_date: 'bad', join_date: '2021-04-03' }).label, 'no dates');
  assert.equal(sinceLabel({ first_logged_date: null, join_date: null }).label, 'no dates');
});
