import type { ProfileInfo } from '../../services/api';

/**
 * The three honesty tiers, in one place.
 *
 * Was "authoritative diary" / "legacy rating snapshot", which described our
 * plumbing rather than what the reader gets. Overview's roster and Overlaps ›
 * How sure both classify the same profiles, so they read the same field
 * through the same function — the two panels disagreeing about whether a
 * profile has a full diary is worse than either being wrong on its own.
 */
export type ImportTier = 'full' | 'partial' | 'none' | 'failed';

export function importTier(profile: ProfileInfo): ImportTier {
  const status = profile.scraping_status;
  if (status === 'failed' || status === 'error') return 'failed';
  const coverage = profile.data_coverage;
  // Missing lists or tags can make the overall upload partial even when
  // the complete diary was read. Older coverage records lack this flag.
  if (coverage?.diary_available === true) return 'full';
  if (coverage?.diary_available === false) return 'partial';
  if (coverage?.is_partial === false) return 'full';
  if (coverage?.is_partial === true) return 'partial';
  return profile.total_films ? 'partial' : 'none';
}

export const TIER_LABEL: Record<ImportTier, { label: string; tone: string }> = {
  full: { label: 'Full diary imported', tone: 'var(--ok)' },
  partial: { label: 'Partial import', tone: 'var(--accent)' },
  none: { label: 'Nothing imported yet', tone: 'var(--muted)' },
  failed: { label: 'Last import failed', tone: 'var(--bad)' },
};

export function importState(profile: ProfileInfo): { label: string; tone: string } {
  const tier = importTier(profile);
  if (tier === 'partial' && profile.data_coverage?.mode?.startsWith('rss_')) {
    return { label: 'Recent window only', tone: TIER_LABEL.partial.tone };
  }
  return TIER_LABEL[tier];
}

/** The profile manager reports the whole import, including non-diary sources. */
export function profileImportStatus(profile: ProfileInfo) {
  const status = profile.scraping_status;
  const coverage = profile.data_coverage;
  if (status === 'failed' || status === 'error') {
    return { label: 'error', tone: 'var(--bad)', details: 'The last import failed.' };
  }
  if (status !== 'completed') {
    return { label: 'awaiting sync', tone: 'var(--accent)', details: 'Waiting for an import.' };
  }
  if (coverage?.is_partial === true) {
    const limitations = coverage.limitations ?? [];
    const reason = limitations.find((text) => /unavailable|not refreshed/i.test(text));
    return {
      label: 'partial',
      tone: 'var(--accent)',
      details: reason || limitations[0] || coverage.summary || 'Some sources were omitted.',
    };
  }
  return {
    label: coverage?.is_partial === false ? 'full sync' : 'imported',
    tone: coverage?.is_partial === false ? 'var(--ok)' : 'var(--muted)',
    details: coverage?.summary || 'Coverage was not recorded for this import.',
  };
}

/** The roster's SINCE column is the first recorded diary date. */
export function sinceLabel(profile: ProfileInfo): { label: string; tone: string } {
  const date = profile.first_logged_date;
  if (date) {
    const year = new Date(date).getUTCFullYear();
    if (Number.isFinite(year)) return { label: String(year), tone: 'var(--muted)' };
  }
  return { label: 'no dates', tone: 'var(--dim)' };
}
