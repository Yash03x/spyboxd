'use client';

import React from 'react';
import FilmIntakePanel from './FilmIntakePanel';
import { useQuery } from '@tanstack/react-query';

import Panel from '../../components/terminal/Panel';
import Rows, { cell } from '../../components/terminal/bodies/Rows';
import { panelState } from '../../components/terminal/states';
import { dataHealthApi, insightsApi, type FeatureReadinessStatus } from '../../services/api';

const READINESS_LABEL: Record<FeatureReadinessStatus, { label: string; tone: string }> = {
  ready: { label: 'Answered in full', tone: 'var(--ok)' },
  partial: { label: 'Partial answer', tone: 'var(--accent)' },
  blocked: { label: "Can't answer yet", tone: 'var(--bad)' },
};

// Was "spy_signals", "pair_dossier", "taste_dna" — schema names in a reader's
// panel. The SRC line is where the schema is allowed to show.
const FEATURE_LABEL: Record<string, string> = {
  spy_signals: 'Overlaps › Together',
  pair_dossier: 'People › Two people',
  signal_calendar: 'Overlaps › When',
  watch_together: 'Tonight › Picks',
  list_mission: 'Tonight › Lists',
  taste_dna: 'People › Taste breakdown',
  rewatch_echoes: 'Overlaps › Echoes',
  taste_timeline: 'People › How taste changed',
  recent_changes: 'Overview › What changed',
};

export default function MissingTab({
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

  const countsQuery = useQuery({
    queryKey: ['data-counts', profiles],
    queryFn: () => dataHealthApi.getCounts(profiles),
    ...options,
  });
  const privateQuery = useQuery({
    queryKey: ['data-private', profiles],
    queryFn: () => dataHealthApi.getPrivate(profiles),
    ...options,
  });
  const coverageQuery = useQuery({
    queryKey: ['data-coverage', profiles],
    queryFn: () => insightsApi.getDataCoverage(profiles),
    ...options,
  });
  const removedQuery = useQuery({
    queryKey: ['data-removed', profiles],
    queryFn: () => dataHealthApi.getRemoved(profiles),
    ...options,
  });

  return (
    <>
      <Panel
        title="THEIR NUMBERS AGAINST OURS"
        src="profiles.reported_total_films vs profile_films"
        blurb="Compare the latest reported film total with the active films in each profile. A positive gap means we hold fewer films than Letterboxd reports."
        caveat={countsQuery.data?.caveat}
      >
        {panelState({
          isLoading: countsQuery.isLoading || (selectionLoading && !enabled),
          error: countsQuery.error,
          isEmpty: (countsQuery.data?.profiles.length ?? 0) === 0,
          onRetry: () => countsQuery.refetch(),
          errorTitle: 'Counts could not be compared',
          errorBody: 'Every other panel on this tab is unaffected.',
          empty: { title: 'No profiles selected', body: 'Choose at least one profile above.' },
        }) ?? (
          <Rows
            columns="minmax(0,1fr) 66px 66px 60px"
            head={['PROFILE', ['THEIRS', 'right'], ['OURS', 'right'], ['GAP', 'right']]}
            rows={(countsQuery.data?.profiles ?? []).map((entry) => {
              const tone =
                entry.gap === null
                  ? 'var(--muted)'
                  : entry.gap <= 0
                    ? 'var(--ok)'
                    : entry.gap < 100
                      ? 'var(--accent)'
                      : 'var(--bad)';
              return {
                cells: [
                  cell(`@${entry.username}`),
                  // Never read is not zero, and printing 0 here would claim we
                  // had checked and found nothing.
                  cell(entry.theirs === null ? 'not read' : entry.theirs.toLocaleString(), {
                    align: 'right',
                    size: '10.5px',
                    tone: entry.theirs === null ? 'var(--dim)' : 'var(--muted)',
                  }),
                  cell(entry.ours.toLocaleString(), { align: 'right', tone: 'var(--ink)' }),
                  cell(entry.gap === null ? '—' : entry.gap.toLocaleString(), {
                    align: 'right',
                    tone,
                  }),
                ],
              };
            })}
          />
        )}
      </Panel>

      <Panel
        title="PRIVATE SURFACES WE CAN SEE BUT NOT READ"
        src="profiles.reported_* vs what we hold"
        blurb="Reported totals can reveal missing watchlist entries, lists and reviews. Privacy settings are one possible cause."
        caveat={privateQuery.data?.caveat}
      >
        {panelState({
          isLoading: privateQuery.isLoading || (selectionLoading && !enabled),
          error: privateQuery.error,
          isEmpty: (privateQuery.data?.profiles.length ?? 0) === 0,
          onRetry: () => privateQuery.refetch(),
          errorTitle: 'Private surfaces could not be inferred',
          errorBody: 'Every other panel on this tab is unaffected.',
          empty: {
            title: 'No shortfall detected',
            body: 'We can only check sources with a reported total.',
          },
        }) ?? (
          <Rows
            columns="minmax(0,0.8fr) minmax(0,1.6fr)"
            head={['PROFILE', 'MISSING FROM IMPORT']}
            rows={(privateQuery.data?.profiles ?? []).map((entry) => ({
              cells: [
                cell(`@${entry.username}`),
                cell(entry.hidden.join(' · '), {
                  font: 's',
                  size: '10px',
                  tone: 'var(--ink3)',
                  wrap: true,
                }),
              ],
            }))}
          />
        )}
      </Panel>

      <Panel
        title="WHAT EACH VIEW IS WAITING FOR"
        src="feature readiness"
        blurb="Check which views the selected profiles can support and what data is missing."
        caveat="Each blocked view lists the information it needs before it can show a result."
      >
        {panelState({
          isLoading: coverageQuery.isLoading || (selectionLoading && !enabled),
          error: coverageQuery.error,
          isEmpty: (coverageQuery.data?.feature_readiness.length ?? 0) === 0,
          onRetry: () => coverageQuery.refetch(),
          errorTitle: 'Readiness could not be read',
          errorBody: 'Every other panel on this tab is unaffected.',
          empty: { title: 'No readiness reported', body: 'Nothing has been computed for this selection yet.' },
        }) ?? (
          <Rows
            columns="minmax(0,1.1fr) 100px minmax(0,1.3fr)"
            head={['PANEL', ['STATE', 'right'], 'NEEDS']}
            rows={(coverageQuery.data?.feature_readiness ?? []).map((entry) => {
              const state = READINESS_LABEL[entry.status];
              const blockers = entry.blockers.length ? entry.blockers : entry.warnings;
              return {
                cells: [
                  cell(FEATURE_LABEL[entry.feature] ?? entry.feature, {
                    font: 's',
                    size: '11px',
                    tone: 'var(--ink)',
                  }),
                  cell(state.label, { align: 'right', size: '10px', tone: state.tone }),
                  // Repeating "answered in full" beside a state that already
                  // says so is nine lines of noise down the column.
                  cell(blockers.length ? blockers.join(' ') : '—', {
                    font: 's',
                    size: '10px',
                    tone: 'var(--dim)',
                    wrap: true,
                  }),
                ],
              };
            })}
          />
        )}
      </Panel>

      <Panel
        title="GONE SINCE THE LAST CHECK"
        src="removed_at"
        blurb="These records disappeared from a later import. Lost &amp; found separately tracks deleted and orphaned history from account exports."
        caveat={removedQuery.data?.caveat}
      >
        {panelState({
          isLoading: removedQuery.isLoading || (selectionLoading && !enabled),
          error: removedQuery.error,
          isEmpty: (removedQuery.data?.removed.length ?? 0) === 0,
          severity: 'quiet',
          onRetry: () => removedQuery.refetch(),
          errorTitle: 'Removals could not be read',
          errorBody: 'Every other panel on this tab is unaffected.',
          empty: {
            title: 'No recorded removals',
            body: 'We can only detect a removal after a later import checks the same source again.',
          },
        }) ?? (
          <Rows
            columns="minmax(0,1fr) 84px 70px 80px"
            head={['PROFILE', ['KIND', 'right'], ['ROWS', 'right'], ['NOTICED', 'right']]}
            rows={(removedQuery.data?.removed ?? []).map((entry) => ({
              cells: [
                cell(`@${entry.username}`),
                cell(entry.kind, { align: 'right', size: '9.5px', tone: 'var(--muted)' }),
                cell(entry.rows.toLocaleString(), { align: 'right', tone: 'var(--accent)' }),
                cell(
                  entry.noticed_at
                    ? new Date(entry.noticed_at).toLocaleDateString('en-GB', {
                        day: '2-digit',
                        month: 'short',
                      })
                    : '—',
                  { align: 'right', size: '10px', tone: 'var(--ink3)' },
                ),
              ],
            }))}
          />
        )}
      </Panel>
      <FilmIntakePanel profiles={profiles} selectionLoading={selectionLoading} />
    </>
  );
}
