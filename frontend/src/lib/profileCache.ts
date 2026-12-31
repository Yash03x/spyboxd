import type { Query, QueryClient } from '@tanstack/react-query';

const independent = new Set(['personal-anime', 'personal-anime-sync', 'anime-comparison']);

function usesProfiles(query: Query) {
  return !independent.has(String(query.queryKey[0]));
}

/** A changed import can affect any film comparison, even for an identical
 * roster. Cancel older reads first so a late response can't revive them. */
export async function refreshProfileSurfaces(client: QueryClient) {
  await client.cancelQueries({ predicate: usesProfiles });
  // Pages no longer mounted must not briefly display revoked profiles or
  // pre-import counts on the next visit. Keep open panels during refetch.
  client.removeQueries({ predicate: query => usesProfiles(query) && !query.getObserversCount() });
  await client.invalidateQueries({ predicate: usesProfiles });
}
