import type { WrappedReport, WrappedYear } from '../../src/services/wrappedApi';

const film = { title: 'The Last Tram', year: 2001, minutes: 117 };
const trait = (label: string, films: number) => ({ distinct: 1, known_films: films, top: [{ label, films }], highest: [{ label, films, average: 4 }], examples: { [label]: [film.title] } });

function period(year: number, months: number[], twinName: string | null, left: string, group: string[], full = false): WrappedYear {
  const watches = months.reduce((a, b) => a + b, 0);
  const films = watches - 29;
  const overlap = twinName ? { left, username: twinName, shared: 25, union: 296, same_day: 4 } : null;
  const match = overlap && { ...overlap, rated: 5, correlation: 0.91, score: 0.455, mean_gap: 0.4, exact: 3 };
  const week = { start: year + '-01-01', end: year + '-01-07', watches: 4 };
  return {
    year, through: year + (full ? '-12-31' : '-12-14'), watches, films, rated: 150,
    reviewed: 32, liked: 83, rewatches: 40, repeat_plays: 29, average_rating: 3.8, median_rating: 4,
    stars: [0, 0, 0, 0, 0, 60, 0, 60, 0, 30], timed_watches: 150, runtime_minutes: 16754,
    no_spoken_language: 1, unknown_language: 1, release_year_known: 134, new_releases: 14, median_minutes: 110,
    active_days: 164, multi_watch_days: 40, busiest_day: year + '-10-20', busiest_count: 7,
    streak: { days: 12, start: year + '-09-02', end: year + '-09-13' },
    weekdays: [26, 22, 24, 31, 33, watches - 175, 39], months,
    first: { ...film, date: year + '-01-01' }, last: { ...film, date: year + '-12-12' },
    repeat: { ...film, count: 3 }, oldest: film, newest: { ...film, year },
    longest: film, shortest: { ...film, title: 'Flash', minutes: 59 },
    top_rated: [{ ...film, rating: 5 }], most_logged: [{ ...film, count: 3 }],
    evidence: Array.from({ length: 7 }, (_, i) => ({
      ...film, movie_id: i + 1, title: i === 0 ? film.title : i === 6 ? '=Uncatalogued' : 'Tram ' + i,
      poster_url: null, letterboxd_id: null, tmdb_url: i ? null : 'https://www.themoviedb.org/movie/123',
      first: year + '-03-06', last: year + '-03-06', rating: i === 6 ? null : 4, watches: i === 0 ? 3 : 1,
      no_spoken_language: i === 0, language_source: i === 0 ? 'https://example.org/language' : null,
      contributions: i === 0
        ? { no_spoken_language: 1, 'month:3': 2, 'month:4': 1, 'star:10': 2, 'star:8': 1, rewatches: 1, shared: 1 }
        : { 'month:3': 1, solo: 1, ...(i === 6 ? { unknown_language: 1 } : {}) } as Record<string, number>,
      traits: {
        languages: i === 0 || i === 6 ? [] : ['EN'], genres: [year === 2026 ? 'Drama' : 'Comedy'], actors: ['J. Solo'], directors: ['R. Frost'],
        origins: i < 2 ? ['Canada'] : [], shared_origins: i === 2 ? ['France', 'Spain'] : [],
        coproductions: i < 2 ? ['France'] : [], countries: i < 3 ? ['France'] : [],
        themes: i < 6 ? ['island', ...(i === 0 ? ['ghost'] : i === 1 ? ['ghost writer'] : [])] : [],
        microgenres: i < 5 ? ['Drama · island', ...(i === 0 ? ['Drama · ghost'] : [])] : [],
      },
      genre_source: i === 0 ? 'https://example.org/genre' : null,
      origin_source: i === 0 ? 'https://example.org/origin' : null,
      theme_sources: i === 0 ? { ghost: { kind: 'reviewed' as const, source: 'Example review', url: 'https://example.org/review' } } : Object.create(null),
    })),
    taste: {
      origins: { ...trait('Canada', 2), locations: [{ label: 'Canada', code: 'CA', films: 2 }] },
      shared_origins: { ...trait('France', 1), distinct: 2, locations: [
        { label: 'France', code: 'FR', films: 1 }, { label: 'Spain', code: 'ES', films: 1 },
      ] },
      coproductions: { ...trait('France', 2), locations: [{ label: 'France', code: 'FR', films: 2 }] },
      genres: trait(year === 2026 ? 'Drama' : 'Comedy', 83), directors: trait('R. Frost', 6),
      languages: trait('FR', 3),
      countries: { ...trait('France', 3), locations: [{ label: 'France', code: 'FR', films: 3 }] },
      decades: trait('1990s', 36),
      actors: trait('J. Solo', 4), actor_director: trait('J. Solo / R. Frost', 3),
      cinematographers: trait('A. North', 4), composers: trait('S. Field', 4), writers: trait('J. Solo', 3),
      studios: trait('Sky Studio', 3), franchises: trait('Tram', 3), producers: trait('A. Pine', 3),
      editors: trait('L. Green', 4), designers: trait('I. Stone', 4), costumes: trait('R. Frost', 3),
      animation: trait('G. Lake', 4), sound: trait('D. Dunn', 3),
      themes: { ...trait('island', 6), distinct: 3 },
      microgenres: { ...trait('Drama · island', 5), distinct: 2, singletons: 1, recurring: 1, eligible: 1, top_ties: 1, highest_ties: 1 },
    },
    habits: {
      weeks: [week], week, week_streak: 7, milestones: [{ number: 10, date: year + '-01-13', film: film.title }],
      marathon: { date: year + '-10-20', minutes: 550 }, double: 14, triple: 8,
      weekday_mean: 3.5, weekend_mean: 4, weekday_rated: 60, weekend_rated: 90,
      swing: null, fastest: null, season: 'Spring', seasons: { Spring: 61 }, drought: null,
    },
    cinema: {
      age: 15, age_sample: 134, delay: 42, delay_sample: 80, audience: 50000, audience_sample: 33,
      mainstream: 6, obscure: 2, above: null, below: null, crowd_sample: 5, actor: null, genre: null,
      rare: [], core: ['Drama'], outside: 0, explore: 0, persona: { name: 'Drama regular', why: '83 films in this genre.' },
    },
    releases: {
      timeline: [{ year, films: 14, average: 4, rated: 12 }], premieres: [], older: [{ film: film.title, rating: 5 }],
      popular: null, obscure: null, highest: null, lowest: null,
    },
    activity: { added: 5, watched: 2, lists: null, comments: null, published: 32, review: null },
    social: {
      board: match ? [match] : [], soulmate: match, nemesis: null, split: null,
      favourite: match ? { ...film, mean: 4, range: 0, ratings: { [left]: 4, [match.username]: 4 } } : null,
      contenders: 5, clusters: match && group.length ? [[left, match.username]] : [],
      members: group.map(name => ({ name, watches: 124, films: 112, solo: 87, rated: 76, mean: 3.8 })),
      solo: 4, solo_examples: [], shared: 25, popular: 0, same_day: 4, three_same_day: 0,
      encounters: [], divisive: 0, loved: 2, leader: null, first_count: 0, first_examples: [],
      shadow: null, shadow_count: 0, echoes: [], peer_sample: 0, bias: null, distance: null,
    },
    peers: group.length || (overlap ? 9 : 0), active_peers: group.length || (overlap ? 8 : 0), overlap,
    twin: group.length ? null : overlap && {
      ...overlap, rated: 5, correlation: 0.91, score: 0.455, mean_gap: 0.4, exact: 3,
      evidence: [1, 2, 3, 4, 5].map((rating, i) => ({
        title: i ? 'Film ' + i : film.title, year: 2001, rating, their_rating: [2, 3, 3, 4, 5][i],
      })),
    },
  };
}

export function wrappedFixture(url: URL): WrappedReport {
  const year = Number(url.searchParams.get('year'));
  const group = url.searchParams.has('group') ? url.searchParams.getAll('profiles') : [];
  const subject = url.searchParams.get('subject') ?? group[0];
  const twin = url.searchParams.getAll('profiles').find(name => name !== subject) ?? null;
  const before = [12, 14, 17, 15, 21, 19, 17, 18, 19, 25, 21, 20];
  return {
    subject: group.length ? 'Group' : subject, group, minimum_shared: 5,
    unseen: [{ title: 'The First Train', year, rating: 4.2, ratings: 2100 }],
    evolution: {
      traits: { origins: null, shared_origins: null, coproductions: null, countries: null, languages: null, themes: null, decades: null, directors: null,
        genres: { new: ['Drama'], gone: ['Comedy'], new_count: 1, gone_count: 1 }, microgenres: null },
      friendship: null, distance: null, explore: 0, age: 0, length: 0, rating: 0,
    },
    encore: { returning_films: 4, rated_both_years: 3, change_of_heart: { ...film, before: 3, after: 5 } },
    current: period(year, [14, 18, 21, 16, 24, 22, 17, 19, 26, 31, 23, 17], twin, subject, group, year < 2026),
    previous: period(year - 1, before, twin, subject, group, true),
    previous_full: null,
  };
}
