'use client';

import { useEffect } from 'react';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { useAdminScope } from '../../hooks/useAdminScope';

import Panel from '../../components/terminal/Panel';
import Bars from '../../components/terminal/bodies/Bars';
import Posters from '../../components/terminal/bodies/Posters';
import Rows, { cell } from '../../components/terminal/bodies/Rows';
import { BarsSkeleton, panelState } from '../../components/terminal/states';
import { insightsApi, tonightApi } from '../../services/api';

const PAGE_SIZE = 20;

export default function ListsTab({ profiles, listHref }: { profiles: string[]; listHref: (id: number) => string }) {
  const { effectiveScope } = useAdminScope();
  const search = useSearchParams();
  const requested = Number(search.get('list_page'));
  const page = Number.isInteger(requested) && requested >= 1 && (requested - 1) * PAGE_SIZE <= 2_147_483_647
    ? requested : 1;
  const offset = (page - 1) * PAGE_SIZE;
  const enabled = profiles.length > 0;
  const options = { enabled, staleTime: 5 * 60 * 1000, refetchOnWindowFocus: false };

  const listsQuery = useQuery({
    queryKey: ['public-lists', effectiveScope, profiles, offset, PAGE_SIZE],
    queryFn: ({ signal }) => insightsApi.getPublicLists(profiles, { offset, limit: PAGE_SIZE, signal }),
    ...options,
  });
  const progressQuery = useQuery({
    queryKey: ['tonight-list-progress', effectiveScope, profiles],
    queryFn: () => tonightApi.getListProgress(profiles),
    ...options,
  });
  const listOnlyQuery = useQuery({
    queryKey: ['tonight-list-only', effectiveScope, profiles],
    queryFn: () => tonightApi.getListOnlyFilms(profiles),
    ...options,
  });
  const cadenceQuery = useQuery({
    queryKey: ['tonight-list-cadence', effectiveScope, profiles],
    queryFn: () => tonightApi.getListCadence(profiles),
    ...options,
  });

  const lists = listsQuery.data?.lists ?? [];
  const total = listsQuery.data?.summary.available_lists ?? 0;
  const last = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const adjusting = listsQuery.isSuccess && page > last;
  useEffect(() => {
    // A different profile selection or a removed list can shorten the
    // catalogue. Repair the current entry without adding a Back-button loop.
    if (!adjusting) return;
    const url = new URL(window.location.href);
    if (Number(url.searchParams.get('list_page')) !== page) return;
    if (last === 1) url.searchParams.delete('list_page');
    else url.searchParams.set('list_page', String(last));
    window.history.replaceState(null, '', url);
  }, [adjusting, last, page]);

  function pageLink(target: number, label: string) {
    const params = new URLSearchParams(search.toString());
    params.delete('profiles');
    profiles.forEach(name => params.append('profiles', name));
    if (target === 1) params.delete('list_page');
    else params.set('list_page', String(target));
    return <Link href={`/tonight?${params}`} prefetch={false} scroll={false}
      aria-label={`${label} public list page`} className="inline-flex min-h-11 min-w-11 items-center justify-center text-term-accent">
      {label}
    </Link>;
  }

  const canRank = profiles.length >= 2;
  return (
    <>
      <Panel
        title="WORK THROUGH A LIST"
        src="public lists · imported film counts"
        blurb={canRank
          ? 'Choose a public list to rank films that at least one group member has yet to log.'
          : 'Select at least two members above to rank the remaining films in a public list.'}
        caveat={
          listsQuery.data
            ? `${total.toLocaleString()} public ${total === 1 ? 'list holds' : 'lists hold'} ${listsQuery.data.summary.total_movie_items.toLocaleString()} entries. Private lists are excluded.`
            : undefined
        }
      >
        {panelState({
          isLoading: listsQuery.isLoading || adjusting,
          error: listsQuery.error,
          isEmpty: (listsQuery.data?.lists.length ?? 0) === 0,
          severity: 'quiet',
          onRetry: () => listsQuery.refetch(),
          errorTitle: 'Public lists could not be loaded',
          errorBody: 'The other Tonight modes are still available; only this panel is affected.',
          empty: {
            title: 'No readable list',
            body: 'Nobody in the selection has a public list we have imported.',
          },
        }) ?? (<>
          {last > 1 && <nav aria-label="Public list pages" className="flex flex-wrap items-center gap-x-3 px-3 font-term-sans text-sm">
            <span className="mr-auto" role="status">{offset + 1}–{offset + lists.length} of {total} lists</span>
            {page > 2 && pageLink(1, 'First')}
            {page > 1 && pageLink(page - 1, 'Previous')}
            {page < last && pageLink(page + 1, 'Next')}
            {page + 1 < last && pageLink(last, 'Last')}
          </nav>}
          <Rows
            columns="minmax(0,1.3fr) 70px 62px minmax(0,0.7fr)"
            // ORDER, because a ranked list is a different object from a bag of
            // films: its first entry is an argument, and working through it in
            // any other order misreads the owner.
            head={['LIST', ['FILMS', 'right'], ['ORDER', 'right'], 'OWNER']}
            rows={lists.map((list) => ({
              href: canRank ? listHref(list.id) : undefined,
              cells: [
                cell(list.name, { font: 's', size: '11px', tone: canRank ? 'var(--accent)' : 'var(--ink)', wrap: true }),
                cell(list.movie_count.toLocaleString(), { align: 'right', tone: 'var(--ink)' }),
                cell(list.is_ranked ? 'ranked' : 'unordered', {
                  align: 'right',
                  size: '10px',
                  tone: list.is_ranked ? 'var(--accent)' : 'var(--dim)',
                }),
                cell(`@${list.owner}`, { size: '10px', tone: 'var(--muted)' }),
              ],
            }))}
          />
        </>)}
      </Panel>

      <Panel
        title="HOW FAR THE GROUP HAS GOT"
        src="list items · film state · active diary"
        blurb="One watch from any selected member counts a film toward progress. Repeat plays and additional viewers still count once."
        caveat={progressQuery.data?.caveat}
      >
        {panelState({
          isLoading: progressQuery.isLoading,
          error: progressQuery.error,
          isEmpty: (progressQuery.data?.lists.length ?? 0) === 0,
          onRetry: () => progressQuery.refetch(),
          errorTitle: 'List progress could not be computed',
          errorBody: 'Every other panel on this tab is unaffected.',
          empty: {
            title: 'No readable list to measure',
            body: 'A private list cannot be counted, so there is nothing to be part-way through.',
          },
          skeleton: <BarsSkeleton rows={5} />,
        }) ?? (
          <Bars
            items={(progressQuery.data?.lists ?? []).map((list) => ({
              name: list.name,
              weight: list.share ?? 0,
              value: list.share === null ? '—' : `${Math.round(list.share * 100)}%`,
              sub: `${list.seen} of ${list.total} · ${list.contributors} ${list.contributors === 1 ? 'person' : 'people'}`,
            }))}
            max={1}
          />
        )}
      </Panel>

      <Panel
        title="ON MULTIPLE LISTS, UNWATCHED BY THE GROUP"
        src="list items · film state · active diary"
        blurb="Films on at least two of the selected members’ public lists with no recorded watch by anyone selected."
        caveat={listOnlyQuery.data?.caveat}
      >
        {panelState({
          isLoading: listOnlyQuery.isLoading,
          error: listOnlyQuery.error,
          isEmpty: (listOnlyQuery.data?.films.length ?? 0) === 0,
          onRetry: () => listOnlyQuery.refetch(),
          errorTitle: 'List-only films could not be computed',
          errorBody: 'Every other panel on this tab is unaffected.',
          empty: {
            title: 'No canonical blind spot',
            // Two different absences, and the old copy asserted the second
            // whichever one was true.
            body:
              (listsQuery.data?.summary.available_lists ?? 0) < 2
                ? 'A canonical blind spot needs a film on two of the selection’s own public lists, and there are fewer than two to cross. Nothing has been watched or missed here yet.'
                : 'Everything on two or more of those lists has been watched by somebody in the selection.',
          },
        }) ?? (
          <Posters
            items={(listOnlyQuery.data?.films ?? []).slice(0, 6).map((film) => ({
              title: film.year ? `${film.title} (${film.year})` : film.title,
              posterUrl: film.poster_url,
              href: film.letterboxd_url ?? undefined,
              sub: `on ${film.lists} lists · 0 watches${film.queued ? ' · queued by somebody' : ''}`,
              right: `${film.lists} lists`,
              tone: film.lists >= 3 ? 'var(--accent)' : 'var(--ink3)',
              rightCaption: 'blind spot',
            }))}
          />
        )}
      </Panel>

      <Panel
        title="WHO KEEPS THEIR LISTS ALIVE"
        src="lists.updated_date"
        blurb="The latest edit date reported by the source, across public and private lists. A recent import alone cannot establish when someone edited a list."
        caveat={cadenceQuery.data?.caveat}
      >
        {panelState({
          isLoading: cadenceQuery.isLoading,
          error: cadenceQuery.error,
          isEmpty: (cadenceQuery.data?.profiles.length ?? 0) === 0,
          onRetry: () => cadenceQuery.refetch(),
          errorTitle: 'List cadence could not be computed',
          errorBody: 'Every other panel on this tab is unaffected.',
          empty: { title: 'No profiles selected', body: 'Choose at least one profile above.' },
        }) ?? (
          <Rows
            columns="minmax(0,1fr) 52px 62px 80px minmax(0,1fr)"
            // SHOWN is the count the other three panels on this tab work from.
            // Without it a profile reading "16 lists" here beside "1 readable
            // list" above looks like one of the two is broken.
            head={['PROFILE', ['LISTS', 'right'], ['SHOWN', 'right'], ['LAST EDIT', 'right'], 'READ']}
            rows={(cadenceQuery.data?.profiles ?? []).map((entry) => {
              const tone =
                entry.lists === 0
                  ? 'var(--muted)'
                  : entry.last_edit_days === null
                    ? 'var(--dim)'
                    : entry.last_edit_days <= 30
                      ? 'var(--ok)'
                      : entry.last_edit_days <= 180
                        ? 'var(--accent)'
                        : 'var(--bad)';
              return {
                cells: [
                  cell(`@${entry.username}`),
                  cell(String(entry.lists), { align: 'right', tone: 'var(--ink)' }),
                  cell(String(entry.public_lists), {
                    align: 'right',
                    size: '10px',
                    tone: entry.public_lists < entry.lists ? 'var(--accent)' : 'var(--muted)',
                  }),
                  cell(
                    entry.last_edit_days === null ? '—' : `${entry.last_edit_days}d ago`,
                    { align: 'right', size: '10px', tone: 'var(--muted)' },
                  ),
                  cell(entry.read, { font: 's', size: '10px', tone, wrap: true }),
                ],
              };
            })}
          />
        )}
      </Panel>
    </>
  );
}
