import assert from 'node:assert/strict';
import test from 'node:test';
import { QueryClient, QueryObserver } from '@tanstack/react-query';
import { refreshProfileSurfaces } from '../src/lib/profileCache.ts';

test('a new import refreshes open film data and clears older comparisons without evicting Anime', async t => {
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: 300_000 } } });
  t.after(() => client.clear());
  const cache = ['profile-analysis', 'profile-stats', 'discovery', 'research', 'wrapped', 'follow-mutuals'];
  const independent = ['personal-anime', 'personal-anime-sync', 'anime-comparison'];
  for (const key of [...cache, ...independent]) client.setQueryData([key, 'alpha'], 'before');

  const queryKey = ['profiles', 'tracked'];
  client.setQueryData(queryKey, 'before');
  const observer = new QueryObserver(client, { queryKey, queryFn: async () => 'after' });
  const unsubscribe = observer.subscribe(() => {});
  t.after(unsubscribe);
  await refreshProfileSurfaces(client);

  assert.equal(observer.getCurrentResult().data, 'after');
  for (const key of cache) assert.equal(client.getQueryData([key, 'alpha']), undefined, key);
  for (const key of independent) {
    assert.equal(client.getQueryData([key, 'alpha']), 'before', key);
    assert.equal(client.getQueryState([key, 'alpha']).isInvalidated, false, key);
  }
});

test('a pending profile read cannot repopulate the cache after untracking', async t => {
  const client = new QueryClient();
  t.after(() => client.clear());
  const queryKey = ['profile-analysis', 'alpha'];
  const { promise, resolve } = Promise.withResolvers();
  const reading = client.prefetchQuery({ queryKey, queryFn: () => promise });
  await refreshProfileSurfaces(client);
  resolve('stale');
  await reading;
  assert.equal(client.getQueryData(queryKey), undefined);
});
