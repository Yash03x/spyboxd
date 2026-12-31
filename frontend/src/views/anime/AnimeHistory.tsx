'use client';

import { useQuery } from '@tanstack/react-query';
import { useSearchParams } from 'next/navigation';
import { useEffect, useMemo, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import Panel from '../../components/terminal/Panel';
import { count } from '../../components/terminal/plural';
import PanelCollection from '../../components/terminal/PanelCollection';
import { PanelEmpty, panelState } from '../../components/terminal/states';
import { compareAnime, type AnimeData, type AnimeEntry } from '../../services/animeApi';
import { animeChangeFilters, animeHref, ANIME_STATUSES, filterAnimeChanges, updateAnimeParams } from '../../lib/anime';
import { toCsv } from '../../lib/csv';

const CONTROL = 'min-h-10 min-w-0 max-w-full rounded border border-term-rule bg-term-bg px-2 py-2 text-t115 text-term-ink';
const BUTTON = 'min-h-10 rounded border border-term-rule px-3 py-2 text-t11 text-term-accent disabled:opacity-50';
const PAGE_SIZE = 25;
const LABELS: Record<string, string> = { status: 'List status', score: 'Score / 10', episodes_watched: 'Episode progress', start_raw: 'Start date', finish_raw: 'Finish date', is_rewatching: 'Rewatch flag', priority: 'Priority', times_watched_raw: 'Raw times watched', title: 'Title', media_type: 'Format', episodes: 'Catalogue episodes' };
function value(row: AnimeEntry | null, field: string) {
  if (!row) return 'Not on list';
  const v = row[field as keyof AnimeEntry];
  if (field === 'status') return ANIME_STATUSES[row.status];
  if (v == null || v === '' || v === '0000-00-00' || v === 'UNKNOWN') return field === 'score' ? 'Unscored' : 'Unknown';
  if (typeof v === 'boolean') return v ? 'Yes' : 'No';
  return String(v);
}

export default function AnimeHistory({ data, pending, ownerId }: { data?: AnimeData; pending: ReactNode; ownerId: string | null | undefined }) {
  const params = useSearchParams();
  const history = data?.history ?? [];
  const older = data && data.snapshot.id < history[0]?.id ? data.snapshot.id : history[1]?.id;
  const before = Number(params.get('anime_before') ?? older);
  const after = Number(params.get('anime_after') ?? history[0]?.id);
  const eligible = Number.isSafeInteger(before) && Number.isSafeInteger(after) && before > 0 && after > before;
  const query = useQuery({ queryKey: ['anime-comparison', ownerId, before, after], queryFn: () => compareAnime(before, after), enabled: Boolean(ownerId && data && eligible), staleTime: Infinity });
  const filters = useMemo(() => animeChangeFilters(params), [params]);
  const [draft, setDraft] = useState<string | null>(null);
  const [exported, setExported] = useState('');
  const range = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    const restore = () => { setDraft(null); setExported(''); };
    window.addEventListener('popstate', restore);
    return () => window.removeEventListener('popstate', restore);
  }, []);
  const changes = query.data;
  // Saved links can outlive the 20-row menu. Only the owner-scoped response
  // can confirm older snapshots; never manufacture options from URL values.
  const linked = changes && !query.isError && changes.before.id === before && changes.after.id === after
    ? [changes.after, changes.before].filter(saved => !history.some(row => row.id === saved.id))
    : [];
  const options = [...history, ...linked].sort((a, b) => b.id - a.id);
  const snapshotOptions = options.map(row => (
    <option key={row.id} value={row.id}>#{row.id} · {new Date(row.imported_at).toLocaleString()} · {count(row.titles, 'title')}</option>
  ));
  const selected = (id: number) => options.some(row => row.id === id) ? String(id) : '';
  const rows = useMemo(() => filterAnimeChanges(changes?.changes ?? [], filters), [changes, filters]);
  const currentPage = Math.min(filters.page, Math.max(0, Math.ceil(rows.length / PAGE_SIZE) - 1));
  const start = currentPage * PAGE_SIZE;
  const pair = { anime_before: selected(before), anime_after: selected(after) };
  const error = pending ?? (!eligible ? <PanelEmpty title={history.length < 2 ? 'One more snapshot unlocks comparisons' : 'Choose an earlier and a later snapshot'} body="Import another MAL export or sync your public list. Existing snapshots are kept; the app will show additions, removals and recorded changes without inventing watch dates." /> : panelState({ isLoading: query.isLoading, error: query.error, isEmpty: false, onRetry: () => query.refetch(), errorBody: 'The comparison could not be loaded. Your snapshots are unchanged.' }));
  function update(values: Record<string, string>, replace = false) {
    // Freeze both defaults together so a later import cannot change the
    // subject of a filtered comparison after a reload or a shared link.
    updateAnimeParams({
      anime_before: params.get('anime_before') ?? pair.anime_before,
      anime_after: params.get('anime_after') ?? pair.anime_after,
      anime_change_page: '', ...values,
    }, replace);
    setExported('');
  }
  function goToPage(page: number) {
    update({ anime_change_page: page ? String(page) : '' });
    range.current?.focus({ preventScroll: true });
    range.current?.scrollIntoView({ block: 'start' });
  }
  function exportChanges() {
    const csv = toCsv(['mal_id', 'title', 'change', 'field', 'before', 'after'], rows.flatMap(row => (row.fields.length ? row.fields : ['status', 'score', 'episodes_watched']).map(field => [row.mal_id, row.title, row.kind, LABELS[field] ?? field, value(row.before, field), value(row.after, field)])));
    const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8;' }));
    const anchor = document.createElement('a'); anchor.href = url; anchor.download = `spyboxd-anime-changes-${before}-${after}.csv`; anchor.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    setExported(`Exported ${count(rows.length, 'matching title change')}.`);
  }
  return <PanelCollection ready={Boolean(data) && !query.isLoading}
    pinParams={!error && changes ? pair : { anime_before: '', anime_after: '' }}>
    <Panel title="YOUR LIST, BETWEEN SNAPSHOTS" wide src="Private saved snapshots · exact MAL IDs" blurb="See what changed in your list. Snapshots record states, not the dates or reasons behind each change." stats={changes && !error ? Object.entries(changes.counts).map(([unit, big]) => ({ big: String(big), unit })) : undefined} caveat="Choose from the latest 20 snapshots and any older ones in this comparison. XML import time is not export time. Current catalogue enrichment is excluded.">
      <div className="flex flex-wrap items-end gap-3 p-3 font-term-sans">
        <label className="flex min-w-0 max-w-full flex-col gap-1 text-t11">Earlier snapshot
          <select className={CONTROL} value={pair.anime_before} onChange={event => update({ anime_before: event.target.value })}>
            <option disabled value="">Choose earlier snapshot</option>{snapshotOptions}
          </select>
        </label>
        <label className="flex min-w-0 max-w-full flex-col gap-1 text-t11">Later snapshot
          <select className={CONTROL} value={pair.anime_after} onChange={event => update({ anime_after: event.target.value })}>
            <option disabled value="">Choose later snapshot</option>{snapshotOptions}
          </select>
        </label>
      </div>
      {error ?? <div className="p-3 font-term-sans text-t115"><p>Recorded episode balance: {(changes?.episode_balance_delta ?? 0) > 0 ? '+' : ''}{changes?.episode_balance_delta}. Includes additions, removals and corrections—not episodes watched in this interval.</p><div className="flex flex-wrap gap-4 text-term-accent"><a href={animeHref({ tab: 'library' }, String(before))}>Open earlier list →</a><a href={animeHref({ tab: 'library' }, String(after))}>Open later list →</a></div></div>}
    </Panel>
    <Panel title="EVERY CHANGE, WITH EVIDENCE" wide src="Before → after · one title per row" blurb="Filter the differences and inspect either saved entry. Unknown API-only or XML-only fields do not become invented changes.">
      {error ?? <div className="p-3 font-term-sans text-t115">
        <div className="mb-3 flex flex-wrap items-end gap-3">
          <label className="flex min-w-0 flex-col gap-1">Change type
            <select className={CONTROL} value={filters.kind} onChange={event => update({ anime_change_kind: event.target.value })}>
              <option value="">All changes</option><option value="added">Added</option>
              <option value="removed">Removed</option><option value="changed">Changed</option>
            </select>
          </label>
          <label className="flex min-w-0 flex-col gap-1">Search changes
            <input type="search" maxLength={200} placeholder="Either title or MAL ID" className={CONTROL}
              value={draft ?? filters.q} onBlur={() => setDraft(null)} onChange={event => {
                // One history entry per edit, so Back undoes a whole search.
                update({ anime_change_q: event.target.value }, draft !== null);
                setDraft(event.target.value);
              }} />
          </label>
          <button className={BUTTON} disabled={!filters.q && !filters.kind}
            onClick={() => update({ anime_change_q: '', anime_change_kind: '' })}>Clear change filters</button>
          <button className={BUTTON} disabled={!rows.length} onClick={exportChanges}>Export changes CSV</button>
        </div>
        <p className="my-3 scroll-mt-36 text-term-muted" ref={range} tabIndex={-1} role="status">
          <span>{count(rows.length, 'matching title change')}</span>
          {rows.length > PAGE_SIZE ? ` · Showing ${start + 1}–${Math.min(rows.length, start + PAGE_SIZE)}` : ''}
        </p>
        {rows.length ? <ul className="m-0 list-none p-0">{rows.slice(start, start + PAGE_SIZE).map(row => <li key={row.mal_id} className="border-t border-term-rule2 py-3"><div className="flex flex-wrap items-baseline justify-between gap-2"><strong className="min-w-0 break-words text-term-ink">{row.title}</strong><span className="text-t105 uppercase text-term-muted">MAL {row.mal_id} · {row.kind}</span></div><dl className="my-2">{(row.fields.length ? row.fields : ['status', 'score', 'episodes_watched']).map(field => <div key={field} className="my-1 flex flex-wrap gap-x-3"><dt className="text-term-muted">{LABELS[field] ?? field}</dt><dd className="m-0 min-w-0 break-words">{value(row.before, field)} → {value(row.after, field)}</dd></div>)}</dl><div className="flex gap-4 text-term-accent">{row.before ? <a href={animeHref({ tab: 'library', anime_id: row.mal_id }, String(before))}>Earlier entry →</a> : null}{row.after ? <a href={animeHref({ tab: 'library', anime_id: row.mal_id }, String(after))}>Later entry →</a> : null}</div></li>)}</ul> : <PanelEmpty title={changes?.changes.length ? 'No changes match these filters' : 'No comparable list changes'} body="Clear the filters or choose a different pair of snapshots. No change is also a valid result." />}
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <button className={BUTTON} disabled={currentPage === 0} onClick={() => goToPage(currentPage - 1)}>Previous changes</button>
          <button className={BUTTON} disabled={start + PAGE_SIZE >= rows.length} onClick={() => goToPage(currentPage + 1)}>Next changes</button>
        </div>
        {exported ? <p role="status">{exported}</p> : null}
        <details className="mt-3 text-t105 text-term-muted"><summary className="cursor-pointer py-2 text-term-accent">What this comparison can—and cannot—tell you</summary><ul className="pl-4">{changes?.limitations.map(text => <li key={text} className="my-2">{text}</li>)}</ul></details>
      </div>}
    </Panel>
  </PanelCollection>;
}
