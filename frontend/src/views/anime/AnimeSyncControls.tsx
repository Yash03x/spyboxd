'use client';

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';
import { getAnimeSync, setAnimeSync, syncAnime } from '../../services/animeApi';
import { refreshAfterAnimeWrite, refreshAnimeLists, useAnimeSession } from './animeUpdates';

const BUTTON = 'min-h-10 rounded border border-term-rule px-3 py-2 text-t11 text-term-accent disabled:opacity-50';
function statusInterval(retryAt?: string | null) {
  const remaining = retryAt ? Date.parse(retryAt) - Date.now() : 0;
  return remaining > 0 ? Math.min(60_000, remaining + 500) : 60_000;
}

export default function AnimeSyncControls({ ownerId, sessionId, latestLoaded }: {
  ownerId: string | null | undefined;
  sessionId: string | null | undefined;
  latestLoaded: number | null | undefined;
}) {
  const session = useAnimeSession(ownerId, sessionId);
  const client = useQueryClient();
  const key = ['personal-anime-sync', ownerId];
  const query = useQuery({
    queryKey: key, queryFn: getAnimeSync, enabled: Boolean(ownerId), staleTime: 30_000,
    refetchInterval: query => statusInterval(query.state.data?.manual_retry_at),
  });
  const state = query.data;
  const newest = state?.latest_snapshot_id;
  const hasSnapshot = Boolean(latestLoaded || newest);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const statusUpdatedAt = query.dataUpdatedAt;
  const attemptedAt = useRef<number | null>(null);
  useEffect(() => {
    // Try once per status check. If a stale read still comes back, the next
    // poll can retry without a tight loop or treating a request as a success.
    if (busy || !ownerId || !newest || latestLoaded === undefined ||
        newest <= (latestLoaded ?? 0) || attemptedAt.current === statusUpdatedAt) return;
    attemptedAt.current = statusUpdatedAt;
    void refreshAnimeLists(client, ownerId);
  }, [busy, client, latestLoaded, newest, ownerId, statusUpdatedAt]);
  async function act(action: 'sync' | 'toggle') {
    const origin = session.current;
    if (!origin) return;
    setBusy(true); setNotice(''); setError('');
    try {
      if (action === 'sync') {
        const result = await syncAnime();
        if (origin.signal.aborted) return;
        setNotice(result.message);
        await refreshAfterAnimeWrite(client, origin, { refreshList: true, status: result });
      } else {
        const result = await setAnimeSync(!query.data?.enabled);
        if (origin.signal.aborted) return;
        setNotice(result.enabled ? 'Automatic sync enabled: your public MAL list will be checked every six hours while this Mac is awake and online.' : 'Automatic MAL sync paused. Saved snapshots are retained.');
        await refreshAfterAnimeWrite(client, origin, { refreshList: false, status: result });
      }
    } catch (e) {
      if (origin.signal.aborted) return;
      setError(e instanceof Error ? e.message : 'Sync failed. Existing snapshots are unchanged.');
      await refreshAfterAnimeWrite(client, origin, { refreshList: false });
    } finally {
      if (!origin.signal.aborted) setBusy(false);
    }
  }
  return <details className="mt-2 border-t border-term-rule2 pt-1 text-t105 text-term-muted">
    <summary className="cursor-pointer py-2 text-term-accent">MAL synchronization · {state ? state.configured ? state.enabled ? 'automatic' : 'manual' : 'setup needed' : query.isError ? 'status unavailable' : 'checking'}</summary>
    <p>Read-only access to your public MAL list. Complete successful checks preserve a new private snapshot only when list data changes. No MAL password, client secret or write permission is needed. Automatic checks require the local worker and an awake, online Mac.</p>
    {query.isError ? <p>Sync status could not be loaded. <button className={BUTTON} onClick={() => query.refetch()}>Retry sync status</button></p> : null}
    {state && !state.configured ? <p>Add <code>MAL_CLIENT_ID</code> from <a className="text-term-accent" href="https://myanimelist.net/apiconfig" target="_blank" rel="noopener noreferrer">MAL API settings ↗</a> to the server’s local environment and restart the API and anime worker. Do not paste the client secret into this app. XML imports work without it.</p> : null}
    {state ? <>
      {state.username ? <p className="break-all">Public list to check · {state.username}</p> : null}
      {state.last_success_at ? <p>Last successful public-list check: {new Date(state.last_success_at).toLocaleString()}.</p>
        : <p>No successful MAL API check yet. An XML import timestamp is not source freshness.</p>}
      {state.enabled && state.next_sync_at ? <p>Next scheduled check · {new Date(state.next_sync_at).toLocaleString()}</p> : null}
      {!state.running && state.manual_retry_at ? <p role="status">Manual checks resume at {new Date(state.manual_retry_at).toLocaleTimeString()}.</p> : null}
    </> : null}
    {state?.last_error ? <p className="text-term-bad">{state.last_error}</p> : null}
    <div className="flex flex-wrap gap-3">
      <button className={BUTTON} disabled={!hasSnapshot || !state?.configured || busy || state.running || Boolean(state.manual_retry_at)}
        onClick={() => void act('sync')}>{busy ? 'Working…' : state?.running ? 'Sync in progress…' : 'Sync MAL now'}</button>
      <button className={BUTTON} disabled={!state || (!state.enabled && (!hasSnapshot || !state.configured)) || busy}
        onClick={() => void act('toggle')}>{state?.enabled ? 'Pause automatic MAL sync' : 'Enable automatic MAL sync'}</button>
    </div>
    {latestLoaded === null && !newest ? <p>Import your MAL export first so the app knows which account to sync.</p> : null}
    {notice ? <p role="status" className="text-term-accent">{notice}</p> : null}
    {error ? <p role="alert" className="text-term-bad">{error}</p> : null}
  </details>;
}
