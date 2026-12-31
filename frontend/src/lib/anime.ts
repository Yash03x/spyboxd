import type { AnimeChanges, AnimeEntry, AnimeStatus } from '../services/animeApi.ts';

export const ANIME_STATUSES: Record<AnimeStatus, string> = {
  watching: 'Watching', completed: 'Completed', on_hold: 'On hold', dropped: 'Dropped', plan_to_watch: 'Plan to watch',
};
export interface AnimeFilters {
  q: string; id: number | null; status: string; format: string; score: string; year: string;
  startMonth: string; finishMonth: string; issue: string; sort: string; page: number;
  genre: string; studio: string; theme: string; microgenre: string; scope: string;
}
type Params = Pick<URLSearchParams, 'get'>;

export function animePage(raw: string | null): number {
  return raw && /^\d{1,7}$/.test(raw) && Number(raw) <= 1_000_000 ? Number(raw) : 0;
}

function month(raw: string | null) {
  return raw && /^\d{4}-(0[1-9]|1[0-2])$/.test(raw) ? raw : '';
}

export function animeFilters(params: Params): AnimeFilters {
  const status = params.get('anime_status') ?? '';
  const score = params.get('anime_score') ?? '';
  const year = params.get('anime_year') ?? '';
  const sort = params.get('anime_sort') ?? 'title';
  const issue = params.get('anime_issue') ?? '';
  const id = Number(params.get('anime_id'));
  return {
    q: (params.get('anime_q') ?? '').slice(0, 200),
    id: Number.isSafeInteger(id) && id > 0 ? id : null,
    genre: (params.get('anime_genre') ?? '').slice(0, 100), studio: (params.get('anime_studio') ?? '').slice(0, 100),
    theme: (params.get('anime_theme') ?? '').slice(0, 100), microgenre: (params.get('anime_microgenre') ?? '').slice(0, 220),
    scope: params.get('anime_scope') === 'watched' ? 'watched' : '',
    status: Object.hasOwn(ANIME_STATUSES, status) ? status : '', format: (params.get('anime_format') ?? '').slice(0, 32),
    score: /^(rated|unrated|[1-9]|10)$/.test(score) ? score : '',
    year: /^(undated|future|\d{4})$/.test(year) ? year : '',
    startMonth: month(params.get('anime_start_month')), finishMonth: month(params.get('anime_finish_month')),
    issue: ['progress_exceeds_total', 'finish_before_start', 'invalid_date', 'partial_date', 'future_date'].includes(issue) ? issue : '',
    sort: ['title', 'score', 'finished', 'remaining'].includes(sort) ? sort : 'title',
    page: animePage(params.get('anime_page')),
  };
}

export function animeChangeFilters(params: Params) {
  const kind = params.get('anime_change_kind') ?? '';
  return {
    kind: ['added', 'removed', 'changed'].includes(kind) ? kind : '',
    q: (params.get('anime_change_q') ?? '').slice(0, 200),
    page: animePage(params.get('anime_change_page')),
  };
}

export function filterAnimeChanges(rows: AnimeChanges['changes'], filters: ReturnType<typeof animeChangeFilters>) {
  const q = filters.q.trim().toLocaleLowerCase();
  return rows.filter(row => (!filters.kind || row.kind === filters.kind)
    && (!q || String(row.mal_id) === q || row.title.toLocaleLowerCase().includes(q)
      || row.before?.title.toLocaleLowerCase().includes(q)));
}

export function animeIssues(row: AnimeEntry, asOf: string) {
  // The owner’s local date can change while the immutable snapshot stays put.
  return (row.started_date && row.started_date > asOf) || (row.finished_date && row.finished_date > asOf)
    ? [...row.issues, 'future_date'] : row.issues;
}
export function remainingEpisodes(row: AnimeEntry): number | null {
  return row.episodes !== null && row.episodes_watched <= row.episodes ? row.episodes - row.episodes_watched : null;
}

function matchesCompletion(row: AnimeEntry, year: string, finishMonth: string, asOf: string) {
  if (!year && !finishMonth) return true;
  if (row.status !== 'completed') return false;
  const end = row.finished_date;
  if (!end) return year === 'undated' && !finishMonth;
  if (end > asOf) return year === 'future' && !finishMonth;
  return end.startsWith(year) && end.startsWith(finishMonth);
}

function matchesScore(score: number | null, filter: string) {
  if (!filter) return true;
  if (filter === 'rated') return score !== null;
  if (filter === 'unrated') return score === null;
  return score === Number(filter);
}

export function filterAnime(entries: AnimeEntry[], filters: AnimeFilters, asOf: string): AnimeEntry[] {
  const q = filters.q.trim().toLocaleLowerCase();
  return entries.filter((row) => (!q || row.title.toLocaleLowerCase().includes(q) || String(row.mal_id) === q)
    && (filters.id === null || row.mal_id === filters.id)
    && (!filters.status || row.status === filters.status)
    && (!filters.format || row.media_type === filters.format)
    && (!filters.genre || Boolean(row.metadata?.genres.includes(filters.genre)))
    && (!filters.studio || Boolean(row.metadata?.studios.includes(filters.studio)))
    && (!filters.theme || Boolean(row.metadata?.themes.includes(filters.theme)))
    && (!filters.microgenre || Boolean(row.metadata?.microgenres?.includes(filters.microgenre)))
    && (!filters.scope || (row.status !== 'plan_to_watch' && (row.status === 'completed' || row.episodes_watched > 0)))
    && matchesScore(row.score, filters.score)
    && (!filters.startMonth || (row.started_date && row.started_date <= asOf && row.started_date.startsWith(filters.startMonth)))
    && matchesCompletion(row, filters.year, filters.finishMonth, asOf)
    && (!filters.issue || animeIssues(row, asOf).includes(filters.issue)))
    .sort((a, b) => {
      let order = 0;
      if (filters.sort === 'score') order = (b.score ?? -1) - (a.score ?? -1);
      if (filters.sort === 'finished') order = (b.finished_date ?? '').localeCompare(a.finished_date ?? '');
      if (filters.sort === 'remaining') order = (remainingEpisodes(a) ?? Infinity) - (remainingEpisodes(b) ?? Infinity);
      return (Number.isNaN(order) ? 0 : order) || a.title.localeCompare(b.title) || a.mal_id - b.mal_id;
    });
}
export function animeHref(values: Record<string, string | number | null>, snapshotId?: string | null): string {
  const params = new URLSearchParams();
  if (snapshotId) params.set('anime_snapshot', snapshotId);
  for (const [key, value] of Object.entries(values)) if (value !== null && value !== '') params.set(key, String(value));
  return `/anime?${params}`;
}

/** Keep other Anime tabs' filters when applying a control or changing pages. */
export function updateAnimeParams(values: Record<string, string>, replace = false) {
  const params = new URLSearchParams(window.location.search);
  for (const key of [...params.keys()]) {
    if (key !== 'tab' && !key.startsWith('anime_')) params.delete(key);
  }
  for (const [key, value] of Object.entries(values)) {
    if (value) params.set(key, value);
    else params.delete(key);
  }
  const url = `/anime?${params}`;
  if (window.location.pathname + window.location.search === url) return;
  if (replace) window.history.replaceState(null, '', url);
  else window.history.pushState(null, '', url);
}
