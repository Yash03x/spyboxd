import type { QueryClient } from '@tanstack/react-query';
import { useLayoutEffect, useRef } from 'react';
import type { AnimeResponse, AnimeSyncState } from '../../services/animeApi';

type AnimeSession = { ownerId: string; signal: AbortSignal };

// Capture this object when starting a write. A later sign-in, even as the
// same owner, must never revive callbacks from a previous session or view.
export function useAnimeSession(ownerId?: string | null, sessionId?: string | null) {
  const current = useRef<AnimeSession | null>(null);
  useLayoutEffect(() => {
    if (!ownerId || !sessionId) return;
    const lifetime = new AbortController();
    current.current = { ownerId, signal: lifetime.signal };
    return () => {
      lifetime.abort();
      current.current = null;
    };
  }, [ownerId, sessionId]);
  return current;
}

export function loadedSnapshotId(data: AnimeResponse | undefined, selectedId?: number) {
  if (!data) return undefined;
  if (!data.snapshot) return null;
  // History can be one commit newer than the list itself. A pinned list
  // stays pinned and only needs its history menu to catch up.
  return selectedId ? data.history[0]?.id ?? data.snapshot.id : data.snapshot.id;
}

export function refreshAnimeLists(client: QueryClient, ownerId: string) {
  // An older background request may already be reading the previous list.
  // Supersede it so its response cannot win the race with this refresh.
  return client.invalidateQueries({ queryKey: ['personal-anime', ownerId] }, { cancelRefetch: true });
}

export async function refreshAfterAnimeWrite(
  client: QueryClient,
  session: AnimeSession,
  { refreshList, status }: { refreshList: boolean; status?: AnimeSyncState },
) {
  if (session.signal.aborted) return false;
  const key = ['personal-anime-sync', session.ownerId];
  if (status) client.setQueryData(key, status);
  // Refetch active queries only. Refetching a detached observer can
  // recreate an old owner's cache using the next session's token.
  await Promise.all([
    client.invalidateQueries({ queryKey: key, exact: true }),
    refreshList && refreshAnimeLists(client, session.ownerId),
  ]);
  return !session.signal.aborted;
}
