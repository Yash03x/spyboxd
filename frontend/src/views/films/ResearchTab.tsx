'use client';

import { useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import Panel from '../../components/terminal/Panel';
import Rows, { cell } from '../../components/terminal/bodies/Rows';
import { panelState } from '../../components/terminal/states';
import { getResearch, type ResearchOptions, type ResearchResponse, type ResearchRow } from '../../services/researchApi';
import { useAdminScope } from '../../hooks/useAdminScope';
import { toCsv } from '../../lib/csv';
import { canonicalLetterboxdFilmUrl } from '../../lib/letterboxd';
import { explicitGroup, requestedProfiles } from '../../lib/profileParams';

const CONTROL = 'min-w-0 max-w-full rounded-lg border border-term-rule bg-term-bg px-2 py-2 text-sm text-term-ink';
const BUTTON = 'min-h-11 rounded-lg border border-term-rule px-3 py-2 text-sm text-term-accent disabled:opacity-50';
const rating = (value: number | null) => value === null ? '—' : `${value.toFixed(2)}★`;
const signed = (value: number) => `${value > 0 ? '+' : ''}${value}`;
const PAGE_SIZE = 50;
type Filters = Record<string, string | string[] | null>;

function researchFilmLink(row: ResearchRow) {
  const label = `${row.title} (${row.year ?? '—'})`;
  const href = canonicalLetterboxdFilmUrl(row.film_url);
  return href
    ? <a className="text-term-accent" href={href} target="_blank" rel="noreferrer">{label}</a>
    : label;
}

function ComparisonProfiles({ available, value, onChange }: { available: string[]; value: string[]; onChange: (profiles: string[]) => void }) {
  // Controlled inputs must acknowledge a click in the same React update.
  // Native history notifies useSearchParams asynchronously; using that value
  // directly briefly restored the old checkbox state after every click.
  const [selected, setSelected] = useState(value);
  useEffect(() => {
    // Back can arrive before Next commits the preceding search-param update.
    // Read the restored URL even when the parent key never changed meanwhile.
    const restore = () => setSelected(requestedProfiles(
      new URLSearchParams(window.location.search).getAll('compare_profiles'), available,
    ));
    window.addEventListener('popstate', restore);
    return () => window.removeEventListener('popstate', restore);
  }, [available]);
  return <div className="flex flex-wrap gap-3">{available.map(name => <label key={name} className="flex min-h-11 items-center gap-2 text-sm"><input type="checkbox" aria-label={`Compare @${name}`} checked={selected.includes(name)} onChange={event => {
    const current = new Set(requestedProfiles(new URLSearchParams(window.location.search).getAll('compare_profiles'), available));
    if (event.target.checked) current.add(name); else current.delete(name);
    const next = [...current];
    setSelected(next);
    onChange(next);
  }} />@{name}</label>)}</div>;
}

function EvidenceExport({ profiles, options, evidence }: {
  profiles: string[]; options: ResearchOptions; evidence?: ResearchResponse['evidence'];
}) {
  const [exporting, setExporting] = useState(false);
  const [message, setMessage] = useState('');
  const request = useRef<AbortController | null>(null);
  // A different account, group, filter or dataset remounts this control.
  // Do not finish an old group's download after that change.
  useEffect(() => () => request.current?.abort(), []);

  async function exportEvidence() {
    if (!evidence?.total || request.current) return;
    const controller = new AbortController();
    request.current = controller;
    setExporting(true);
    setMessage('Preparing every matching row…');
    try {
      const rows: ResearchRow[] = [];
      const seen = new Set<number>();
      const changed = 'The data changed during export. Refresh the view and try again.';
      while (rows.length < evidence.total) {
        const { evidence: batch } = await getResearch(
          profiles, { ...options, offset: rows.length, limit: 10000 }, controller.signal,
        );
        if (controller.signal.aborted) return;
        if (batch.total !== evidence.total || batch.revision !== evidence.revision ||
            batch.offset !== rows.length || !batch.rows.length) throw new Error(changed);
        for (const row of batch.rows) {
          if (seen.has(row.event_id)) throw new Error(changed);
          seen.add(row.event_id);
          rows.push(row);
        }
        setMessage(`Prepared ${rows.length} of ${evidence.total} matching watches…`);
      }
      if (rows.length !== evidence.total) throw new Error(changed);
      const csv = toCsv(
        ['event_id', 'movie_id', 'title', 'year', 'profile', 'groups', 'analysis_date', 'watched_date',
          'logged_date', 'rating_0_5_to_5', 'rewatch', 'source_kind', 'date_basis', 'watch_date_fallback'],
        rows.map(row => [
          row.event_id, row.movie_id, row.title, row.year, row.username, row.groups.join(' / '), row.date,
          row.watched_date, row.logged_date, row.rating, row.rewatch, row.source_kind, options.basis,
          options.basis === 'logged' && !row.logged_date,
        ]),
      );
      const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8;' }));
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = `spyboxd-watches-${options.from}-${options.to}.csv`;
      anchor.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      setMessage(`Exported ${rows.length} matching watch events. The CSV uses the current filters and date basis.`);
    } catch (error) {
      if (!controller.signal.aborted) setMessage(error instanceof Error ? error.message : 'Export failed. Please try again.');
    } finally {
      request.current = null;
      if (!controller.signal.aborted) setExporting(false);
    }
  }

  return <>
    <button className={BUTTON} disabled={exporting || !evidence?.total} onClick={exportEvidence}>
      {exporting ? 'Preparing export…' : `Export all ${evidence?.total ?? 0} matching watches (CSV)`}
    </button>
    <span role="status">{message}</span>
  </>;
}

export default function ResearchTab({ profiles, available }: { profiles: string[]; available: string[] }) {
  const params = useSearchParams();
  const { effectiveScope } = useAdminScope();
  const today = new Date().toISOString().slice(0, 10);
  const through = params.get('research_to') || today;
  const requestedPage = Number(params.get('research_page'));
  const page = Number.isSafeInteger(requestedPage) && requestedPage >= 0 && requestedPage <= 1_000_000 ? requestedPage : 0;
  const requestedPeers = params.getAll('compare_profiles');
  const options: ResearchOptions = {
    from: params.get('research_from') || `${through.slice(0, 4)}-01-01`,
    to: through,
    basis: params.get('research_basis') ?? 'watched',
    dimension: params.get('research_dimension') ?? 'genre',
    trait: params.get('research_trait') ?? '', q: params.get('research_q') ?? '',
    movie_id: params.get('research_movie') || undefined,
    sort: params.get('research_sort') ?? 'newest',
    compareProfiles: requestedProfiles(requestedPeers, available), offset: page * PAGE_SIZE, limit: PAGE_SIZE,
  };
  const query = useQuery({
    queryKey: ['research', effectiveScope, profiles, options], queryFn: ({ signal }) => getResearch(profiles, options, signal),
    enabled: profiles.length > 0, staleTime: 60_000,
  });
  const lastPage = query.data ? Math.max(0, Math.ceil(query.data.evidence.total / PAGE_SIZE) - 1) : page;
  const adjusting = page > lastPage && !query.isError;
  const data = adjusting || query.isError ? undefined : query.data;
  const first = data?.evidence.rows[0];
  useEffect(() => {
    // An old bookmark can outlive its final page. Replace the broken entry
    // so Back leaves the view in one step and no empty table claims a row.
    if (!adjusting) return;
    const url = new URL(window.location.href);
    if (Number(url.searchParams.get('research_page')) !== page) return;
    if (lastPage) url.searchParams.set('research_page', String(lastPage));
    else url.searchParams.delete('research_page');
    window.history.replaceState(null, '', url);
  }, [adjusting, lastPage, page]);
  useEffect(() => {
    if (data && window.location.hash === '#research-evidence') {
      document.getElementById('research-evidence')?.focus();
    }
  }, [data]);
  function href(search: string, values: Filters) {
    const next = new URLSearchParams(search);
    next.delete('research_page');
    // Freeze the actual group in shareable links and discard inaccessible
    // peers. Never replace a pending catalogue's selection with defaults.
    const groups: Filters = available.length ? {
      profiles: explicitGroup(profiles),
      compare_profiles: requestedProfiles(next.getAll('compare_profiles'), available),
    } : {};
    Object.entries({ ...groups, ...values }).forEach(([key, value]) => {
      next.delete(key);
      if (Array.isArray(value)) value.forEach((item) => next.append(key, item));
      else if (value) next.set(key, value);
    });
    return `/films?${next}`;
  }
  function update(values: Filters) {
    window.history.pushState(null, '', href(window.location.search, values));
  }
  const pending = panelState({ isLoading: query.isLoading || adjusting, error: query.error, isEmpty: !data, onRetry: () => query.refetch(), empty: { title: 'Choose a profile or group', body: 'Select at least one imported profile above to start a research view.' } });
  return <>
    <div className="col-span-full font-term-sans">
      {available.length > 0 && requestedPeers.length !== options.compareProfiles.length &&
        <p className="mb-3 text-t13" role="status">Only available profiles are included in the comparison group.</p>}
      {options.movie_id && (
        <p className="mb-3 text-t13">
          Exact film: <strong>{first ? `${first.title} (${first.year ?? '—'})` : `#${options.movie_id}`}</strong>{' '}
          <button type="button" className={BUTTON} onClick={() => update({ research_movie: null })}>Clear film filter</button>
        </p>
      )}
      <form key={JSON.stringify([options.from, options.to, options.basis, options.dimension, options.q, options.sort])}
        className="spy-filter-grid spy-research-filters" onSubmit={(event) => {
        event.preventDefault();
        const form = new FormData(event.currentTarget);
        const values = Object.fromEntries(['from', 'to', 'basis', 'dimension', 'q', 'sort'].map((key) => [`research_${key}`, String(form.get(key) ?? '')]));
        update({ ...values, research_trait: values.research_dimension !== options.dimension ? null : options.trait });
      }}>
        <label className="grid min-w-0 gap-1 text-sm text-term-ink3">From<input className={CONTROL} aria-label="Research from" type="date" name="from" min="1900-01-01" max={today} defaultValue={options.from} required /></label>
        <label className="grid min-w-0 gap-1 text-sm text-term-ink3">Through (UTC today or earlier)<input className={CONTROL} aria-label="Research through" type="date" name="to" min="1900-01-01" max={today} defaultValue={options.to} required /></label>
        <label className="grid min-w-0 gap-1 text-sm text-term-ink3">Date basis<select className={CONTROL} name="basis" aria-label="Research date basis" defaultValue={options.basis}><option value="watched">Watch date</option><option value="logged">Log date, watch-date fallback</option></select></label>
        <label className="grid min-w-0 gap-1 text-sm text-term-ink3">Break down by<select className={CONTROL} name="dimension" aria-label="Research dimension" defaultValue={options.dimension}>{['genre', 'director', 'language', 'country', 'decade'].map((value) => <option key={value} value={value}>{value}</option>)}</select></label>
        <label className="grid min-w-0 gap-1 text-sm text-term-ink3">Find film or profile<input className={CONTROL} name="q" aria-label="Search research evidence" type="search" maxLength={200} defaultValue={options.q} /></label>
        <label className="grid min-w-0 gap-1 text-sm text-term-ink3">Order evidence<select className={CONTROL} name="sort" aria-label="Order research evidence" defaultValue={options.sort}><option value="newest">Newest first</option><option value="oldest">Oldest first</option><option value="title">Film title</option><option value="rating">Highest rating</option></select></label>
        <button className={BUTTON} type="submit">Apply research filters</button>
      </form>
      <details className="mt-3 border-y border-term-rule">
        <summary className="min-h-11 cursor-pointer py-3 text-sm text-term-accent">Compare a second group · {options.compareProfiles.length} selected</summary>
        <p className="text-t11 text-term-muted">Group A is the profile selection above. Group B uses the same dates and filters; shared members are labelled, not treated as independent evidence.</p>
        <ComparisonProfiles key={options.compareProfiles.join(',')} available={available} value={options.compareProfiles} onChange={members => update({ compare_profiles: members })} />
        <button className={`${BUTTON} mt-3`} type="button" onClick={() => update({ compare_profiles: [] })}>Clear comparison group</button>
      </details>
      {options.trait ? <p className="text-t115">Filtering all summaries and evidence to {options.dimension}: <strong>{options.trait}</strong>. <button className={BUTTON} onClick={() => update({ research_trait: null })}>Clear trait filter</button></p> : null}
    </div>
    <Panel title="COMPARE PERIODS AND GROUPS" src="active watch_events · identical filters" wide blurb="Compare equal-length periods, then check a second group without confusing group size with watching intensity." caveat={data?.method}>
      {pending ?? <div className="grid grid-cols-1 gap-4 p-3 md:grid-cols-2">{data?.groups.map((group) => <div key={group.label} className="min-w-0">
        <h3 className="m-0 font-term-sans text-t13">Group {group.label} · {group.profiles.length} {group.profiles.length === 1 ? 'member' : 'members'}</h3>
        <p className="break-words font-term-sans text-t11 text-term-muted">{group.profiles.map((name) => `@${name}`).join(', ')}</p>
        <p className="font-term-sans text-t11">{data.period.from}–{data.period.to} vs {data.period.previous_from}–{data.period.previous_to} ({data.period.days} days each)</p>
        <Rows columns="minmax(0,1fr) 78px 78px" head={['MEASURE', 'CURRENT', 'PREVIOUS']} rows={[
          { cells: [cell('Recorded watches', { wrap: true }), cell(group.current.watches), cell(group.previous.watches)] },
          { cells: [cell('Unique films', { wrap: true }), cell(group.current.films), cell(group.previous.films)] },
          { cells: [cell('Rated events / average', { wrap: true }), cell(`${group.current.rated} / ${rating(group.current.average_rating)}`, { wrap: true }), cell(`${group.previous.rated} / ${rating(group.previous.average_rating)}`, { wrap: true })] },
          { cells: [cell('Watches / member / 30d', { wrap: true }), cell(group.current.watches_per_member_30_days.toFixed(2)), cell(group.previous.watches_per_member_30_days.toFixed(2))] },
          { cells: [cell('Rewatches'), cell(group.current.rewatches), cell(group.previous.rewatches)] },
        ]} />
        <p className="font-term-sans text-t11">Watch change {signed(group.change.watches)} · {group.change.watches_percent === null ? 'No previous watches to calculate a percentage' : `${signed(group.change.watches_percent)}%`}. Active members {group.current.active_members} of {group.current.members}. Rates include every selected member.</p>
        {data.period.basis === 'logged' && <p className="font-term-sans text-t11 text-term-muted">
          {group.current.watch_date_fallbacks ?? 'Unknown'} of {group.current.watches} current watches used a watch date because the log date was missing.
          {' '}Previous period {group.previous.watch_date_fallbacks ?? 'unknown'} of {group.previous.watches}.
        </p>}
        {group.monthly.length > 0 && <details className="border-t border-term-rule font-term-sans text-t11">
          <summary className="min-h-11 cursor-pointer py-3 text-term-accent">Monthly evidence for group {group.label}</summary>
          <p className="text-term-muted">Only months with matching watches appear. Rates use the selected days in that month. Choose a month to narrow both groups.</p>
          {group.monthly.map(month => <Link
            key={month.month}
            className="flex min-h-11 flex-wrap items-center justify-between gap-x-2 border-t border-term-rule2 py-2"
            href={href(params.toString(), { research_from: month.from, research_to: month.to }) + '#research-evidence'}
            prefetch={false}
          >
            <span className="text-term-accent">{month.month}{month.partial ? ` · partial · ${month.days} days` : ''}</span>
            <span>{month.watches} watches · {month.watches_per_member_30_days.toFixed(2)} / member / 30d</span>
          </Link>)}
        </details>}
      </div>)}</div>}
      {data?.coverage.warnings.length ? <details className="m-3 font-term-sans text-t11" open><summary className="text-term-accent">Coverage and interpretation limits</summary><ul>{data.coverage.warnings.map((warning) => <li key={warning}>{warning}</li>)}</ul></details> : null}
    </Panel>
    <Panel title="INDIVIDUAL CONTRIBUTIONS" src="same filtered diary events" blurb="Who contributes to each group total? A missing rating is not a zero-star opinion.">
      {pending ?? <Rows columns="45px minmax(110px,1fr) 65px 100px" head={['GROUP', 'PROFILE', 'WATCHES', 'RATED / AVG']} rows={data?.groups.flatMap((group) => group.per_profile.map((person) => ({ cells: [cell(group.label), cell(`@${person.username}`, { wrap: true }), cell(person.watches), cell(`${person.rated} / ${rating(person.average_rating)}`, { wrap: true })] }))) ?? []} />}
    </Panel>
    <Panel title="WHAT DRIVES THIS TREND" src="dated events × film metadata" blurb="Select a trait to inspect its exact films and apply it to both periods and groups." caveat="Up to 50 traits per group. Samples are watch events, not unique films. Films can have multiple traits, so counts overlap. Unmatched metadata is not assigned a made-up category.">
      {pending ?? <div className="space-y-3 p-3">{data?.groups.map((group) => <div key={group.label}><h3 className="font-term-sans text-t115">Group {group.label}</h3>{group.traits.length ? <div className="flex flex-wrap gap-2">{group.traits.map((item) => <button key={item.label} className={BUTTON} aria-label={`Inspect ${item.label} in group ${group.label}`} onClick={() => update({ research_trait: item.label })}>{item.label} · {item.watches} watches · {item.rated} rated · {rating(item.average_rating)}</button>)}</div> : <p className="font-term-sans text-t11 text-term-muted">No matching trait evidence.</p>}</div>)}</div>}
    </Panel>
    <Panel title="THE EXACT WATCHES BEHIND THE NUMBERS" src="one row per active watch event" wide blurb="Filter or sort above, follow a film to its public page, or export every matching row—not just this page." caveat="A shared member's event appears once, labelled A / B. Source kind identifies the import surface. Dates and ratings are recorded observations, not proof people watched together.">
      <div id="research-evidence" tabIndex={-1} aria-label="Matching diary entries" role="group" className="flex scroll-mt-32 flex-wrap items-center gap-3 p-3 font-term-sans text-t11">
        <EvidenceExport key={JSON.stringify([effectiveScope, profiles, options, data?.evidence.revision])}
          profiles={profiles} options={options} evidence={data?.evidence} />
      </div>
      {pending ?? (data?.evidence.total ? <>
        <Rows columns="105px 45px minmax(170px,2fr) minmax(120px,1fr) 58px 65px 110px"
          head={['DATE USED', 'GROUP', 'FILM', 'PROFILE', 'RATING', 'REWATCH', 'SOURCE']}
          rows={data.evidence.rows.map(row => ({ cells: [
            cell(<><time dateTime={row.date}>{row.date}</time>
              {data.period.basis === 'logged' && !row.logged_date && <span className="block font-term-sans text-t11 text-term-muted">Watch fallback</span>}</>),
            cell(row.groups.join('/')), cell(researchFilmLink(row), { wrap: true }), cell(`@${row.username}`, { wrap: true }),
            cell(rating(row.rating)), cell(row.rewatch ? 'Yes' : 'No'), cell(row.source_kind, { wrap: true }),
          ] }))} />
        <div className="flex flex-wrap items-center gap-3 p-3 font-term-sans text-t11">
          <button className={BUTTON} disabled={!page} onClick={() => update({ research_page: page > 1 ? String(page - 1) : null })}>Previous evidence page</button>
          <span>{data.evidence.offset + 1}–{data.evidence.offset + data.evidence.rows.length} of {data.evidence.total} events</span>
          <button className={BUTTON} disabled={page >= lastPage} onClick={() => update({ research_page: String(page + 1) })}>Next evidence page</button>
        </div>
      </> : <p className="p-3 font-term-sans text-t115">No diary events match these filters. Try a wider date range or clear the title/trait filter; this does not prove the profiles were inactive.</p>)}
    </Panel>
  </>;
}
