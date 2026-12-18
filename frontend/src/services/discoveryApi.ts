import api from './api';
import type { ResearchSummary } from './researchApi';

export interface FilmArt {
  movie_id: number;
  title: string;
  year: number | null;
  poster_url: string | null;
  backdrop_url: string | null;
}

export interface DiaryWatch extends FilmArt {
  event_id: number;
  username: string;
  date: string;
  rating: number | null;
  rewatch: boolean;
}

export interface SharedFilm extends FilmArt {
  watches: number;
  viewers: number;
  rewatches: number;
  previous_viewers: number;
  last: string;
  ratings: Record<string, number>;
}

export interface DiaryDay {
  date: string;
  watches: number;
  films: number;
  examples: FilmArt[];
}

export interface Discovery {
  from: string;
  to: string;
  previous_from: string;
  previous_to: string;
  period_days: number;
  profiles: string[];
  summary: ResearchSummary;
  featured: SharedFilm | null;
  recent: DiaryWatch[];
  days: DiaryDay[];
  shared: SharedFilm[];
  rising: SharedFilm | null;
  split: SharedFilm | null;
  match: {
    left: string;
    username: string;
    shared: number;
    rated: number;
    correlation: number;
    score: number;
    same_day: number;
    exact: number;
    mean_gap: number;
    evidence: Array<{
      movie_id: number; title: string; year: number | null;
      rating: number; their_rating: number;
    }>;
  } | null;
}

export async function getDiscovery(profiles: string[], days: number, signal: AbortSignal): Promise<Discovery> {
  const params = new URLSearchParams({ days: String(days) });
  profiles.forEach(name => params.append('profiles', name));
  return (await api.get<Discovery>('/api/discovery', { params, signal })).data;
}

export function evidenceUrl(
  selection: Pick<Discovery, 'from' | 'to' | 'profiles'>,
  movieId?: number,
  date?: string,
) {
  const params = new URLSearchParams({
    tab: 'research', research_from: date ?? selection.from, research_to: date ?? selection.to,
  });
  if (movieId != null) params.set('research_movie', String(movieId));
  selection.profiles.forEach(name => params.append('profiles', name));
  return `/films?${params}#research-evidence`;
}
