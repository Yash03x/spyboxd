import assert from 'node:assert/strict';
import test from 'node:test';
import { QueryClient, QueryObserver } from '@tanstack/react-query';
import { loadedSnapshotId, refreshAfterAnimeWrite, refreshAnimeLists } from '../src/views/anime/animeUpdates.ts';

const list = ['personal-anime', 'first', 'latest'];
const status = ['personal-anime-sync', 'first'];
const snapshot = (id, newest = id) => ({ snapshot: { id }, history: [{ id: newest }] });

function makeClient(t) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
  t.after(() => client.clear());
  return client;
}

function observe(t, client, queryKey, initialData, queryFn) {
  const observer = new QueryObserver(client, { queryKey, initialData, queryFn });
  t.after(observer.subscribe(() => {}));
  return observer;
}

test('the latest view tracks its actual snapshot and a pinned view tracks its history', () => {
  const overlappingRead = snapshot(7, 8);
  assert.equal(loadedSnapshotId(overlappingRead), 7);
  assert.equal(loadedSnapshotId(overlappingRead, 7), 8);
  assert.equal(loadedSnapshotId({ snapshot: null }), null);
  assert.equal(loadedSnapshotId(undefined), undefined);
});

test('worker refresh supersedes a stale list request and leaves other owners alone', async t => {
  const client = makeClient(t);
  const older = Promise.withResolvers();
  let calls = 0;
  const observer = observe(t, client, list, snapshot(7), () => ++calls === 1 ? older.promise : snapshot(8));
  const other = ['personal-anime', 'second', 'latest'];
  client.setQueryData(other, snapshot(12));
  const background = observer.refetch();
  const refresh = refreshAnimeLists(client, 'first');
  older.resolve(snapshot(7));
  await Promise.all([background, refresh]);
  assert.equal(calls, 2);
  assert.equal(loadedSnapshotId(observer.getCurrentResult().data), 8);
  assert.equal(client.getQueryState(other).isInvalidated, false);
});

test('a failed background refresh leaves an older ID for the next status check', async t => {
  const client = makeClient(t);
  let reads = 0;
  const observer = observe(t, client, list, snapshot(7), async () => {
    if (++reads === 1) throw new Error('Temporary fixture failure');
    return snapshot(8);
  });
  await refreshAnimeLists(client, 'first');
  assert.equal(observer.getCurrentResult().isError, true);
  assert.equal(loadedSnapshotId(observer.getCurrentResult().data), 7);
  await refreshAnimeLists(client, 'first');
  assert.equal(loadedSnapshotId(observer.getCurrentResult().data), 8);
  assert.equal(reads, 2);
});

test('a detached write cannot repopulate cleared data or refresh a replacement session', async t => {
  const client = makeClient(t);
  const lifetime = new AbortController();
  const first = { ownerId: 'first', signal: lifetime.signal };
  client.setQueryData(status, { username: 'before' });
  lifetime.abort();
  client.clear();
  const result = { username: 'late', latest_snapshot_id: 9 };
  assert.equal(await refreshAfterAnimeWrite(client, first, { refreshList: true, status: result }), false);
  assert.equal(client.getQueryData(status), undefined);

  // Even logging back into the same account does not revive old callbacks.
  let requests = 0;
  observe(t, client, status, { username: 'current' }, () => { requests++; return {}; });
  observe(t, client, list, snapshot(11), () => { requests++; return snapshot(9); });
  assert.equal(await refreshAfterAnimeWrite(client, first, { refreshList: false, status: result }), false);
  assert.equal(await refreshAfterAnimeWrite(client, first, { refreshList: true }), false);
  assert.equal(requests, 0);
  assert.equal(client.getQueryData(status).username, 'current');
  assert.equal(loadedSnapshotId(client.getQueryData(list)), 11);
});

test('an upload finishing its refresh after navigation cannot redirect the new view', async t => {
  const client = makeClient(t);
  const lifetime = new AbortController();
  const first = { ownerId: 'first', signal: lifetime.signal };
  const reading = Promise.withResolvers();
  observe(t, client, list, snapshot(7), () => reading.promise);
  const refresh = refreshAfterAnimeWrite(client, first, { refreshList: true });
  assert.equal(client.isFetching({ queryKey: list }), 1);
  lifetime.abort();
  reading.resolve(snapshot(8));
  assert.equal(await refresh, false);
});

test('current-session settings refresh status only, and a sync refreshes both queries', async t => {
  const client = makeClient(t);
  const first = { ownerId: 'first', signal: new AbortController().signal };
  let reads = 0;
  observe(t, client, status, { enabled: false }, () => ({ enabled: true, reads: ++reads }));
  observe(t, client, list, snapshot(7), () => snapshot(8));
  assert.equal(await refreshAfterAnimeWrite(client, first, { refreshList: false, status: { enabled: true } }), true);
  assert.equal(client.getQueryData(status).reads, 1);
  assert.equal(loadedSnapshotId(client.getQueryData(list)), 7);
  assert.equal(await refreshAfterAnimeWrite(client, first, { refreshList: true }), true);
  assert.equal(client.getQueryData(status).reads, 2);
  assert.equal(loadedSnapshotId(client.getQueryData(list)), 8);
});
