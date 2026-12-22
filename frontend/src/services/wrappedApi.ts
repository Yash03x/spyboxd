import api from './api';

export type Film = { title: string; year: number | null };
type Extremes = Film & { minutes: number | null };
export type Trait = {
  known_films: number;
  distinct: number;
  singletons?: number; recurring?: number; eligible?: number; top_ties?: number; highest_ties?: number;
  highest: Leader[];
  examples?: Record<string, string[]>;
  top: Array<{ label: string; films: number }>;
};
export type Match = {
  left: string; username: string; shared: number; union: number; same_day: number;
};
export type Twin = Match & {
  rated: number; correlation: number; score: number; exact: number; mean_gap: number;
  evidence: Array<Film & { rating: number; their_rating: number }>;
};

type Leader = { label: string; films: number; average: number };
export type Pair = Match & {
  rated: number; correlation: number | null; score: number | null; exact: number; mean_gap: number | null;
};
type Award = Film & { mean: number; range: number; ratings: Record<string, number> };
type Span = { start: string; end: string };
type Week = Span & { watches: number };
type Extreme = { film: string; value: number };
type Gap = { film: string; rating: number; crowd: number; gap: number };
type Ranking = { film: string; rating: number }[];
type Shifts = { new: string[]; gone: string[]; new_count: number; gone_count: number };
export type CountryKey = 'origins' | 'shared_origins' | 'coproductions' | 'countries';
type Dimension = 'genres' | 'directors' | CountryKey | 'languages' | 'decades' | 'themes' | 'microgenres';
type Credit = 'actors' | 'actor_director' | 'cinematographers' | 'composers' | 'writers' | 'studios' | 'franchises'
  | 'producers' | 'editors' | 'designers' | 'costumes' | 'sound' | 'animation';

export type TraitKey = Dimension | Credit;
type ThemeSources = Record<string, { kind: 'alias' | 'subtype' | 'reviewed'; source: string; url?: string }>;
export type FilmEvidence = Film & {
  movie_id: number; letterboxd_id: string | null; tmdb_url: string | null;
  poster_url: string | null; minutes: number | null;
  watches: number; rating: number | null; first: string; last: string;
  contributions: Record<string, number>;
  traits: Partial<Record<TraitKey, string[]>>;
  runtime_basis?: string | null; runtime_source?: string | null; language_source?: string | null; no_spoken_language?: boolean;
  origin_source?: string | null; genre_source?: string | null;
  theme_sources: ThemeSources;
  pair_status?: 'reviewed' | 'pending' | 'changed';
  pair_method?: 'automatic' | 'inconclusive';
  catalogue_tags?: { themes: string[]; microgenres: string[]; theme_sources: ThemeSources; keywords: string[] };
  credit_notes?: {
    origin?: { codes: string[]; url: string };
    runtime?: { minutes: number; url: string };
    episode_seconds?: number[];
  };
};

export interface WrappedYear {
  evidence: FilmEvidence[];
  year: number;
  through: string;
  watches: number;
  films: number;
  rewatches: number;
  repeat_plays: number;
  reviewed: number;
  liked: number;
  rated: number;
  average_rating: number | null;
  median_rating: number | null;
  stars: number[];
  runtime_minutes: number | null;
  timed_watches: number;
  median_minutes: number | null;
  release_year_known: number;
  no_spoken_language: number;
  unknown_language: number;
  new_releases: number;
  active_days: number;
  multi_watch_days: number;
  streak: { days: number; start: string | null; end: string | null };
  busiest_day: string | null;
  busiest_count: number;
  weekdays: number[];
  months: Array<number | null>;
  first: (Film & { date: string }) | null;
  last: (Film & { date: string }) | null;
  repeat: (Film & { count: number }) | null;
  most_logged: (Film & { count: number })[];
  oldest: Extremes | null;
  newest: Extremes | null;
  longest: Extremes | null;
  shortest: Extremes | null;
  top_rated: Array<Film & { rating: number; movie_id?: number; poster_url?: string | null; backdrop_url?: string | null }>;
  taste: Record<TraitKey, Trait> & Record<CountryKey, Trait & {
    locations: { label: string; code: string | null; films: number }[];
  }>;
  activity: {
    added: number | null; watched: number | null; lists: number | null; comments: number | null;
    published: number | null; review: { film: string; likes: number } | null;
  };
  releases: {
    timeline: { year: number; films: number; rated: number; average: number | null }[];
    premieres: Ranking; older: Ranking;
    popular: Extreme | null; obscure: Extreme | null; highest: Extreme | null; lowest: Extreme | null;
  };
  habits: {
    drought: (Span & { days: number }) | null; week: Week | null; weeks: Week[]; week_streak: number;
    milestones: { number: number; film: string; date: string }[];
    marathon: { date: string; minutes: number } | null; double: number; triple: number;
    weekend_mean: number | null; weekday_mean: number | null; weekend_rated: number; weekday_rated: number;
    swing: (Span & { delta: number }) | null; fastest: (Span & { film: string; days: number }) | null;
    season: string | null; seasons: Record<string, number>;
  };
  cinema: {
    age: number | null; age_sample: number; delay: number | null; delay_sample: number;
    audience: number | null; audience_sample: number; mainstream: number; obscure: number;
    above: Gap | null; below: Gap | null; crowd_sample: number; actor: Leader | null; genre: Leader | null;
    rare: Trait['top']; core: string[]; outside: number; explore: number | null;
    persona: { name: string; why: string } | null;
  };
  social: {
    board: Pair[]; nemesis: Pair | null; soulmate: Pair | null; favourite: Award | null; split: Award | null;
    contenders: number; clusters: string[][];
    members: { name: string; watches: number; films: number; solo: number; rated: number; mean: number | null }[];
    solo: number | null; solo_examples: string[]; shared: number; popular: number; same_day: number;
    three_same_day: number; encounters: { film: string; date: string; viewers: number }[];
    divisive: number; loved: number; leader: string | null; first_count: number; first_examples: string[];
    shadow: string | null; shadow_count: number; echoes: { film: string; days: number }[];
    peer_sample: number; bias: number | null; distance: number | null;
  };
  peers: number;
  active_peers: number;
  twin: Twin | null;
  overlap: Match | null;
}

export interface WrappedReport {
  catalogue?: {
    rules: string; reviews: 'pinned' | 'provider_only' | 'unverified';
    pair_review?: { rules: string; reviewed: number; automatic?: number; pending: number; changed: number; pairs: number };
    intake?: Record<string, 'pending' | 'review'>;
    checkpoint?: { status: 'not_configured' | 'unavailable' | 'changed' | 'unchanged';
      checked?: number; changes?: Record<string, string[]> };
  };
  subject: string;
  unseen: Array<Film & { rating: number; ratings: number | null }>;
  group: string[];
  evolution: {
    traits: Record<Dimension, Shifts | null>;
    friendship: { pair: Pair; before: Pair; delta: number } | null;
    distance: number | null; explore: number | null; age: number | null; length: number | null; rating: number | null;
  };
  minimum_shared: number;
  encore: {
    returning_films: number;
    rated_both_years: number;
    change_of_heart: (Film & { before: number; after: number }) | null;
  };
  current: WrappedYear;
  previous: WrappedYear;
  previous_full: null;
}

export async function getWrapped(subject: string | null, year: number, profiles: string[], signal: AbortSignal) {
  const params = new URLSearchParams({ year: String(year) });
  if (subject === null) params.set('group', 'true');
  else params.set('subject', subject);
  profiles.forEach(name => params.append('profiles', name));
  return (await api.get<WrappedReport>('/api/wrapped', { params, signal })).data;
}
