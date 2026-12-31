'use client';

import React from 'react';
import { useQuery } from '@tanstack/react-query';

import Panel from '../../components/terminal/Panel';
import Notes from '../../components/terminal/bodies/Notes';
import Rows, { cell } from '../../components/terminal/bodies/Rows';
import { panelState } from '../../components/terminal/states';
import { dataHealthApi } from '../../services/api';

import { duration, relative } from './refreshTime';

function timestamp(iso: string | null, now?: number) {
  if (!iso) return 'never';
  if (!Number.isFinite(Date.parse(iso))) return 'unknown';
  return (
    <time dateTime={iso} title={new Date(iso).toLocaleString()}>
      {relative(iso, now)}
    </time>
  );
}

export default function RefreshesTab({
  profiles,
  selectionLoading = false,
}: {
  profiles: string[];
  /** The profile list is still on the wire; an empty selection is not
   *  yet a fact, so a disabled query must not report an absence. */
  selectionLoading?: boolean;
}) {
  const enabled = profiles.length > 0;
  const options = { enabled, staleTime: 60 * 1000, refetchOnWindowFocus: false };

  const ledgerQuery = useQuery({
    queryKey: ['data-ledger', profiles],
    queryFn: () => dataHealthApi.getLedger(profiles),
    ...options,
  });
  const feedsQuery = useQuery({
    queryKey: ['data-feeds', profiles],
    queryFn: () => dataHealthApi.getFeeds(profiles),
    ...options,
    refetchOnWindowFocus: true,
    refetchInterval: 60_000,
  });
  const importersQuery = useQuery({
    queryKey: ['data-importers', profiles],
    queryFn: () => dataHealthApi.getImporters(profiles),
    ...options,
  });
  const latencyQuery = useQuery({
    queryKey: ['data-latency', profiles],
    queryFn: () => dataHealthApi.getRequestLatency(profiles),
    ...options,
  });

  const feeds = feedsQuery.data?.feeds ?? [];
  const withoutFeed = feedsQuery.data?.without_feed ?? [];
  const now = feedsQuery.dataUpdatedAt || undefined;

  return (
    <>
      <Panel
        title="PER-SURFACE REFRESH LEDGER"
        src="profile_syncs · sync_datasets"
        wide
        blurb="Compare the last read for each source with the number of selected profiles it covers. A dash means the source has never been read. Zero means it came back empty."
        caveat={ledgerQuery.data?.caveat}
      >
        {panelState({
          isLoading: ledgerQuery.isLoading || (selectionLoading && !enabled),
          error: ledgerQuery.error,
          isEmpty: (ledgerQuery.data?.surfaces.length ?? 0) === 0,
          onRetry: () => ledgerQuery.refetch(),
          errorTitle: 'The ledger could not be read',
          errorBody: 'Every other panel on this tab is unaffected.',
          empty: {
            title: 'No completed sync yet',
            body: 'Nothing has been read for this selection, so there is no ledger to show.',
          },
        }) ?? (
          <Rows
            columns="minmax(0,0.9fr) 76px 76px 68px minmax(0,1.1fr)"
            head={[
              'SURFACE',
              ['LAST RUN', 'right'],
              ['ROWS', 'right'],
              ['PROFILES', 'right'],
              'RESULT',
            ]}
            rows={(ledgerQuery.data?.surfaces ?? []).map((surface) => ({
              cells: [
                cell(surface.surface, { font: 's' }),
                cell(timestamp(surface.last_run), {
                  align: 'right',
                  size: '10px',
                  tone: 'var(--muted)',
                }),
                cell(surface.profiles_covered ? surface.rows.toLocaleString() : '—', {
                  align: 'right',
                  tone: surface.profiles_covered ? 'var(--ink)' : 'var(--muted)',
                }),
                cell(`${surface.profiles_covered} / ${surface.profiles_selected}`, {
                  align: 'right',
                  size: '10px',
                  tone: 'var(--accent)',
                }),
                cell(surface.result, {
                  font: 's',
                  size: '10px',
                  tone:
                    surface.authoritative_profiles === surface.profiles_selected &&
                    !surface.count_mismatches
                      ? 'var(--ok)'
                      : surface.profiles_covered
                        ? 'var(--accent)'
                        : 'var(--muted)',
                  wrap: true,
                }),
              ],
            }))}
          />
        )}
      </Panel>

      <Panel
        title="FEED HEALTH AND BACKOFF"
        src="profile_feed_states.next_poll_at"
        blurb="Compare the last successful RSS check with the next scheduled attempt. A feed on hold needs a full import before polling can resume."
        caveat={feedsQuery.data?.caveat}
      >
        {panelState({
          isLoading: feedsQuery.isLoading || (selectionLoading && !enabled),
          error: feedsQuery.error,
          isEmpty: feeds.length + withoutFeed.length === 0,
          onRetry: () => feedsQuery.refetch(),
          errorTitle: 'Feed health could not be read',
          errorBody: 'Every other panel on this tab is unaffected.',
          empty: {
            title: 'No incremental feed for this selection',
            body: 'Choose a profile to see its RSS schedule and last successful check.',
          },
        }) ?? (
          <Rows
            columns="minmax(100px,1fr) 78px 74px minmax(130px,1.4fr)"
            head={['PROFILE', ['LAST OK', 'right'], ['NEXT TRY', 'right'], 'STATUS']}
            rows={[
              ...feeds.map((feed) => ({
                cells: [
                  cell(`@${feed.username}`),
                  cell(timestamp(feed.last_success_at, now), { align: 'right', tone: 'var(--muted)' }),
                  cell(
                    feed.requires_full_sync
                      ? 'on hold'
                      : feed.next_poll_at ? timestamp(feed.next_poll_at, now) : '—',
                    {
                      align: 'right',
                      tone:
                        feed.tone === 'bad'
                          ? 'var(--bad)'
                          : feed.tone === 'warn'
                            ? 'var(--accent)'
                            : 'var(--ok)',
                    },
                  ),
                  cell(feed.why, { font: 's', tone: 'var(--dim)', wrap: true }),
                ],
              })),
              ...withoutFeed.map((username) => ({
                cells: [
                  cell(`@${username}`),
                  cell('never', { align: 'right', tone: 'var(--muted)' }),
                  cell('—', { align: 'right', tone: 'var(--muted)' }),
                  cell('No RSS feed configured', { font: 's', tone: 'var(--muted)', wrap: true }),
                ],
              })),
            ]}
          />
        )}
      </Panel>

      <Panel
        title="READ BY AN OLD IMPORTER"
        src="profile_syncs.importer_version"
        blurb="Check the version used for the last successful import and whether a newer attempt failed."
        caveat={importersQuery.data?.caveat}
      >
        {panelState({
          isLoading: importersQuery.isLoading || (selectionLoading && !enabled),
          error: importersQuery.error,
          isEmpty: (importersQuery.data?.profiles.length ?? 0) === 0,
          onRetry: () => importersQuery.refetch(),
          errorTitle: 'Importer versions could not be read',
          errorBody: 'Every other panel on this tab is unaffected.',
          empty: { title: 'No profiles selected', body: 'Choose at least one profile above.' },
        }) ?? (
          <Rows
            columns="minmax(0,1fr) 70px minmax(0,1.2fr)"
            head={['PROFILE', ['VER', 'right'], 'IMPORT STATUS']}
            rows={(importersQuery.data?.profiles ?? []).map((entry) => ({
              cells: [
                cell(`@${entry.username}`),
                cell(entry.importer_version ?? 'never', {
                  align: 'right',
                  size: '10px',
                  tone: entry.is_current ? 'var(--ok)' : 'var(--accent)',
                }),
                cell(entry.missing, {
                  font: 's',
                  size: '10px',
                  tone: entry.is_current ? 'var(--dim)' : 'var(--accent)',
                  wrap: true,
                }),
              ],
            }))}
          />
        )}
      </Panel>

      <Panel
        title="FULL REFRESH · OWNER EXPORT"
        src="profile_access_requests · exports"
        stats={
          latencyQuery.data && latencyQuery.data.runs
            ? [
                {
                  big: duration(latencyQuery.data.median_seconds),
                  unit: 'MEDIAN',
                  tone: 'var(--accent)',
                },
                { big: duration(latencyQuery.data.worst_seconds), unit: 'WORST CASE' },
              ]
            : undefined
        }
        caveat={latencyQuery.data?.caveat}
      >
        <Notes
          items={[
            {
              label: 'Full refresh',
              text: 'Reconciles the public history, watchlist, lists and follows captured in a new profile snapshot.',
            },
            {
              label: 'Skipped sources',
              text: 'A private or skipped source keeps its last imported records. An explicitly empty source can clear those records.',
            },
            {
              label: 'Owner export',
              text: 'With the owner’s permission, an official Letterboxd export can add log dates, comments, pronouns and deleted history.',
            },
          ]}
        />
      </Panel>
    </>
  );
}
