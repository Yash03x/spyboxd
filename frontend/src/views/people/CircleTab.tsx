'use client';

import React from 'react';
import { useInfiniteQuery, useQuery } from '@tanstack/react-query';

import { useAdminScope } from '../../hooks/useAdminScope';
import Panel from '../../components/terminal/Panel';
import { formatDay } from '../../components/terminal/dates';
import Bars from '../../components/terminal/bodies/Bars';
import EgoGraph from '../../components/terminal/bodies/EgoGraph';
import Notes from '../../components/terminal/bodies/Notes';
import Rows, { cell } from '../../components/terminal/bodies/Rows';
import { BarsSkeleton, panelState } from '../../components/terminal/states';
import { sectionHref } from '../../components/terminal/sections';
import { followGraphApi, memberArchiveApi } from '../../services/api';
import { commentCounterpart, followConnections } from '../../lib/followConnections';

export default function CircleTab({
  subject,
  profiles,
  subjectHref,
}: {
  subject: string;
  profiles: string[];
  subjectHref: (username: string) => string;
}) {
  const { effectiveScope, userReady } = useAdminScope();
  const [draft, setDraft] = React.useState('');
  const [search, setSearch] = React.useState('');
  const graphQuery = useInfiniteQuery({
    queryKey: ['follow-graph', subject, search],
    initialPageParam: 0,
    queryFn: ({ pageParam, signal }) => followGraphApi.getFollowGraph(subject, {
      counterpart: search, limit: 200, offset: pageParam, signal,
    }),
    getNextPageParam: (last, _, offset) => {
      const next = offset + last.edges.length;
      return last.edges.length && next < last.total ? next : undefined;
    },
    enabled: Boolean(subject),
    staleTime: 5 * 60 * 1000,
    refetchOnWindowFocus: false,
  });

  // A separate request WITH removed edges. The unfollow panel used to filter
  // `removed_at !== null` out of the graph query above — which asks for active
  // edges only, so its source was structurally empty and the panel swore "no
  // edge has disappeared yet" over any number of recorded unfollows.
  const removedQuery = useQuery({
    queryKey: ['follow-graph-removed', subject],
    queryFn: () =>
      followGraphApi.getFollowGraph(subject, {
        direction: 'both',
        onlyRemoved: true,
        limit: 10,
      }),
    enabled: Boolean(subject),
    staleTime: 5 * 60 * 1000,
    refetchOnWindowFocus: false,
  });

  const mutualsQuery = useQuery({
    queryKey: ['follow-mutuals', profiles],
    queryFn: () => followGraphApi.getMutuals(profiles),
    enabled: profiles.length > 0,
    staleTime: 5 * 60 * 1000,
    refetchOnWindowFocus: false,
  });

  const suggestionsQuery = useQuery({
    queryKey: ['follow-suggestions', 'circle', effectiveScope],
    enabled: userReady,
    queryFn: () => followGraphApi.getSuggestions({ scope: effectiveScope, limit: 10, minOverlap: 2 }),
    staleTime: 5 * 60 * 1000,
    refetchOnWindowFocus: false,
  });

  const archiveQuery = useQuery({
    queryKey: ['member-archive', subject],
    queryFn: () => memberArchiveApi.getArchive(subject),
    enabled: Boolean(subject),
    staleTime: 5 * 60 * 1000,
    refetchOnWindowFocus: false,
  });

  const edges = React.useMemo(
    () => graphQuery.data?.pages.flatMap(page => page.edges) ?? [],
    [graphQuery.data],
  );
  const leaves = React.useMemo(() => followConnections(edges, profiles), [edges, profiles]);
  const totalEdges = graphQuery.data?.pages.at(-1)?.total;
  const rollups = mutualsQuery.data?.rollups ?? {};
  const dropped = (removedQuery.data?.edges ?? []).filter((edge) => edge.removed_at !== null);

  const comments = React.useMemo(() => archiveQuery.data?.comments ?? [], [archiveQuery.data]);
  const trackedLower = React.useMemo(
    () => new Set(profiles.map((name) => name.toLowerCase())),
    [profiles],
  );

  const conversations = React.useMemo(() => {
    const counts = new Map<string, { count: number; last: string | null }>();
    comments.forEach((comment) => {
      const target = commentCounterpart(comment.target_url);
      if (!target) return;
      const entry = counts.get(target) ?? { count: 0, last: null };
      entry.count += 1;
      if (comment.commented_date && (!entry.last || comment.commented_date > entry.last)) {
        entry.last = comment.commented_date;
      }
      counts.set(target, entry);
    });
    return Array.from(counts.entries())
      .map(([username, entry]) => ({ username, ...entry, tracked: trackedLower.has(username) }))
      .sort((a, b) => b.count - a.count);
  }, [comments, trackedLower]);

  const resolvedComments = comments.filter((comment) => commentCounterpart(comment.target_url)).length;

  return (
    <>
      <Panel
        title={`FOLLOW GRAPH · @${subject.toUpperCase()} CENTRED${totalEdges == null ? '' : ` · ${totalEdges}${search ? ' MATCHING' : ''} ${totalEdges === 1 ? 'EDGE' : 'EDGES'}`}`}
        src="profile_follow_edges"
        wide
        blurb={`Following means @${subject} follows the account. A mutual connection counts as two edges. Choose a tracked account to centre the graph on it.`}
        caveat="Dashed circles mark accounts outside your current profile scope. Follow lists are snapshots and carry no follow dates."
      >
        <form role="search" aria-label="Follow graph" className="spy-ego-search" onSubmit={event => {
          event.preventDefault();
          setSearch(draft.trim().replace(/^@/, '').toLowerCase());
        }}>
          <input type="search" maxLength={51} value={draft} aria-label="Find a connection"
            onChange={event => setDraft(event.target.value)} placeholder="Username" />
          <button type="submit" className="spy-choice">Search</button>
          {search && (
            <button type="button" className="spy-choice" onClick={() => {
              setDraft('');
              setSearch('');
            }}>Clear search</button>
          )}
        </form>
        {panelState({
          isLoading: graphQuery.isLoading,
          error: graphQuery.isFetchNextPageError ? null : graphQuery.error,
          isEmpty: leaves.length === 0,
          severity: 'degraded',
          errorTitle: 'The follow network could not be loaded',
          errorBody: 'The graph endpoint is unavailable. Every other surface is unaffected.',
          onRetry: () => graphQuery.refetch(),
          empty: search ? {
            title: 'No connections match this search',
            body: 'Try part of the username or clear the search to see the full circle.',
          } : {
            title: 'No active connections to show',
            body: 'The latest import has no active followers or follows for this profile. Check which lists have been refreshed.',
            cta: { label: 'SEE THE REFRESH LEDGER', href: sectionHref('data', 'refreshes') },
          },
        }) ?? <EgoGraph key={search} centre={subject} leaves={leaves} hrefFor={subjectHref} />}
        {graphQuery.hasNextPage && (
          <div className="spy-ego-pages">
            <span role="status">{edges.length} of {totalEdges} edges loaded</span>
            {graphQuery.isFetchNextPageError && <span role="alert">Could not load more connections.</span>}
            <button type="button" className="spy-choice" disabled={graphQuery.isFetching}
              onClick={() => graphQuery.fetchNextPage()}>
              {graphQuery.isFetchingNextPage ? 'Loading…' : graphQuery.isFetchNextPageError ? 'Try again' : 'Load more connections'}
            </button>
          </div>
        )}
      </Panel>

      <Panel
        title="MUTUAL · THEY FOLLOW · FOLLOW THEM"
        src="profile_follow_edges counts"
        caveat="Counted inside the monitored set only. Somebody with a thousand followers has three here if three of them are tracked — this is the circle we can see, not their audience."
      >
        {panelState({
          isLoading: mutualsQuery.isLoading,
          error: mutualsQuery.error,
          isEmpty: Object.keys(rollups).length === 0,
          onRetry: () => mutualsQuery.refetch(),
          errorTitle: 'Mutuals could not be loaded',
          errorBody: 'Every other panel on this tab is unaffected.',
          empty: {
            title: 'No social data synced yet',
            body: 'Mutuals appear once follow lists are imported for the monitored profiles.',
          },
        }) ?? (
          <Rows
            columns="minmax(0,1fr) 56px 56px 56px"
            head={['PROFILE', ['MUTUAL', 'right'], ['FOLLOWS', 'right'], ['FOLLOWED', 'right']]}
            rows={Object.entries(rollups).map(([username, counts]) => {
              const mutual = (mutualsQuery.data?.pairs ?? []).filter(
                (pair) => pair.mutual && (pair.a === username || pair.b === username),
              ).length;
              return {
                cells: [
                  cell(`@${username}`),
                  cell(String(mutual), { align: 'right', tone: 'var(--ok)' }),
                  cell(String(counts.follows_in_group), { align: 'right', tone: 'var(--ink)' }),
                  cell(String(counts.followed_by_in_group), {
                    align: 'right',
                    tone: 'var(--muted)',
                  }),
                ],
              };
            })}
          />
        )}
      </Panel>

      <Panel
        title="MOST CONNECTED"
        src="profile_follow_edges degree"
        blurb="Degree inside the monitored set: every edge in plus every edge out."
      >
        {panelState({
          isLoading: mutualsQuery.isLoading,
          error: mutualsQuery.error,
          isEmpty: Object.keys(rollups).length === 0,
          onRetry: () => mutualsQuery.refetch(),
          errorTitle: 'Degree could not be computed',
          errorBody: 'Every other panel on this tab is unaffected.',
          empty: {
            title: 'No social data synced yet',
            body: 'Follow lists have not been imported for the monitored profiles.',
          },
          skeleton: <BarsSkeleton rows={5} />,
        }) ?? (
          <Bars
            items={Object.entries(rollups)
              .map(([username, counts]) => ({
                name: `@${username}`,
                weight: counts.follows_in_group + counts.followed_by_in_group,
                value: String(counts.follows_in_group + counts.followed_by_in_group),
                sub: `${counts.follows_in_group} out`,
              }))
              .sort((a, b) => b.weight - a.weight)}
          />
        )}
      </Panel>

      <Panel
        title="FOLLOWED AND UNFOLLOWED"
        src="profile_follow_edges.removed_at"
        blurb="An unfollow is never announced, so this is inferred from an edge disappearing between two authoritative reads."
        caveat="Up to ten recent changes, newest first. Dates show when the change was detected. Two complete reads are needed to infer a disappearance."
      >
        {panelState({
          isLoading: removedQuery.isLoading,
          error: removedQuery.error,
          isEmpty: dropped.length === 0,
          severity: 'quiet',
          onRetry: () => removedQuery.refetch(),
          errorTitle: 'Follow changes could not be loaded',
          errorBody: 'Every other panel on this tab is unaffected.',
          empty: {
            title: 'No edge has disappeared yet',
            body: 'Nothing this profile followed has stopped appearing between two reads. This fills from the second refresh onward.',
            cta: { label: 'SEE THE REFRESH LEDGER', href: sectionHref('data', 'refreshes') },
          },
        }) ?? (
          <Rows
            columns="66px minmax(0,1fr) 80px"
            head={['WHEN', 'WHAT', ['DIRECTION', 'right']]}
            rows={dropped.slice(0, 10).map((edge) => ({
              cells: [
                cell(
                  edge.removed_at
                    ? new Date(edge.removed_at).toLocaleDateString('en-GB', {
                        day: '2-digit',
                        month: 'short',
                      })
                    : '—',
                  { size: '10.5px', tone: 'var(--ink3)' },
                ),
                cell(
                  edge.direction === 'following'
                    ? `@${subject} stopped following @${edge.counterpart_username}`
                    : `@${edge.counterpart_username} stopped following @${subject}`,
                  { font: 's', size: '10.5px', wrap: true },
                ),
                cell('unfollow', { align: 'right', size: '10px', tone: 'var(--bad)' }),
              ],
            }))}
          />
        )}
      </Panel>

      <Panel
        title="FOLLOWED OUTSIDE YOUR GROUP"
        src="profile_follow_edges · active follows"
        blurb="Accounts outside your current group followed by at least two monitored profiles."
      >
        {panelState({
          isLoading: suggestionsQuery.isLoading,
          error: suggestionsQuery.error,
          isEmpty: (suggestionsQuery.data?.suggestions.length ?? 0) === 0,
          onRetry: () => suggestionsQuery.refetch(),
          errorTitle: 'Suggestions could not be loaded',
          errorBody: 'Every other panel on this tab is unaffected.',
          empty: {
            title: 'No shared follows outside the group',
            body: 'Suggestions appear once follow lists are imported and at least two profiles share a counterpart.',
          },
        }) ?? (
          <Rows
            columns="minmax(0,1fr) 74px minmax(0,1fr)"
            head={['ACCOUNT', ['FOLLOWED BY', 'right'], 'WHO FOLLOWS THEM']}
            rows={(suggestionsQuery.data?.suggestions ?? []).slice(0, 8).map((suggestion) => ({
              cells: [
                cell(`@${suggestion.username}`, { tone: 'var(--ink)' }),
                // The server counts across every monitored profile and says so in
                // monitored_profiles; dividing by the tab's own list rendered
                // "10 of 6" — the sibling of the fixed Data › Profiles bug.
                cell(
                  `${suggestion.followed_by_count} of ${suggestionsQuery.data?.monitored_profiles ?? '—'}`,
                  {
                  align: 'right',
                  tone: 'var(--accent)',
                }),
                cell(suggestion.followed_by.map((name) => `@${name}`).join(', '), {
                  font: 's',
                  size: '10px',
                  tone: 'var(--dim)',
                  wrap: true,
                }),
              ],
            }))}
          />
        )}
      </Panel>

      <Panel
        title="CONVERSATIONS"
        isNew
        src="member_comments.target_url"
        blurb="Accounts named in the links on this profile’s exported comments. The export does not show who replied."
        caveat={`Export-only: comments live in the official data export and cannot be scraped. ${comments.length.toLocaleString()} comments held for @${subject}; ${resolvedComments.toLocaleString()} carry a URL that names the counterpart, and the remaining targets could not be identified.`}
      >
        {panelState({
          isLoading: archiveQuery.isLoading,
          error: archiveQuery.error,
          isEmpty: conversations.length === 0,
          onRetry: () => archiveQuery.refetch(),
          errorTitle: 'The archive could not be loaded',
          errorBody: 'Every other panel on this tab is unaffected.',
          empty: {
            title: 'No export-only data for this profile',
            body: 'Comments come from an official account export, not from public pages. No amount of scraping reaches them.',
            cta: { label: 'HOW TO SUPPLY AN EXPORT', href: sectionHref('data', 'profiles') },
          },
        }) ?? (
          <Rows
            columns="minmax(0,1.2fr) 52px 74px minmax(0,0.8fr)"
            head={['COUNTERPART', ['N', 'right'], ['LAST', 'right'], 'IN THE GROUP']}
            rows={conversations.slice(0, 8).map((entry) => ({
              cells: [
                cell(`@${subject} → @${entry.username}`, { size: '10.5px' }),
                cell(String(entry.count), { align: 'right', tone: 'var(--accent)' }),
                cell(
                  entry.last
                    ? formatDay(entry.last, {
                        month: 'short',
                        year: 'numeric',
                      })
                    : '—',
                  { align: 'right', size: '10px', tone: 'var(--muted)' },
                ),
                cell(entry.tracked ? 'tracked' : 'outside the group', {
                  font: 's',
                  size: '10px',
                  tone: entry.tracked ? 'var(--ok)' : 'var(--dim)',
                }),
              ],
            }))}
          />
        )}
      </Panel>

      <Panel
        title="WHERE THEY TALK"
        src="member_comments (export only)"
        blurb="The comments themselves, including the ones aimed outside the group. Where somebody talks is a social edge the follow graph does not contain."
      >
        {panelState({
          isLoading: archiveQuery.isLoading,
          error: archiveQuery.error,
          isEmpty: comments.length === 0,
          onRetry: () => archiveQuery.refetch(),
          errorTitle: 'The archive could not be loaded',
          errorBody: 'Every other panel on this tab is unaffected.',
          empty: {
            title: 'No comments in the archive',
            body: 'Comments exist only in an official export. This profile has not supplied one.',
          },
        }) ?? (
          <Notes
            items={comments.slice(0, 4).map((comment) => ({
              label: `${
                commentCounterpart(comment.target_url)
                  ? `@${subject} → @${commentCounterpart(comment.target_url)}`
                  : 'No identifiable account in this link'
              }${
                comment.commented_date
                  ? ` · ${formatDay(comment.commented_date)}`
                  : ''
              }`,
              text: comment.comment_text
                ? comment.comment_text.slice(0, 320)
                : 'The export carried this comment with no body.',
            }))}
          />
        )}
      </Panel>
    </>
  );
}
