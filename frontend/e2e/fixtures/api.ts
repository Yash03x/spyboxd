import { discoveryFixture } from './discovery';
import type { Page, Route } from '@playwright/test';
import { researchFixture, evaluationFixture } from './research';
import { animeFixture } from './anime';
import { wrappedFixture } from './wrapped';

const PROFILE_NAMES = [
  'alpha',
  'bravo',
  'charlie',
  'delta',
  'echo',
  'foxtrot',
  'golf',
  'hotel',
  'india',
  'juliet',
];

export const MISSING_POSTER_URL = 'https://assets.spyboxd.test/missing-poster.jpg';

/**
 * A follow graph with real edges, so the network view can be driven end to end.
 *
 * Deterministic rather than random: `alpha` is deliberately the busiest node so
 * a test can assert an ordering, and every pair is spelled out so a changed
 * rollup shows up as a diff rather than as arithmetic nobody re-checks.
 */
const FOLLOW_PAIRS: Array<[string, string, boolean, boolean]> = [
  // [a, b, a_follows_b, b_follows_a]
  ['alpha', 'bravo', true, true],
  ['alpha', 'charlie', true, true],
  ['alpha', 'delta', true, false],
  ['alpha', 'echo', false, true],
  ['bravo', 'charlie', true, true],
  ['bravo', 'delta', true, false],
  ['charlie', 'echo', false, true],
  ['delta', 'echo', true, true],
];

export const followMutuals = {
  profiles: ['alpha', 'bravo', 'charlie', 'delta', 'echo'],
  pairs: FOLLOW_PAIRS.map(([a, b, aFollowsB, bFollowsA]) => ({
    a,
    b,
    a_follows_b: aFollowsB,
    b_follows_a: bFollowsA,
    mutual: aFollowsB && bFollowsA,
  })),
  rollups: FOLLOW_PAIRS.reduce<
    Record<string, { follows_in_group: number; followed_by_in_group: number }>
  >((totals, [a, b, aFollowsB, bFollowsA]) => {
    totals[a] ??= { follows_in_group: 0, followed_by_in_group: 0 };
    totals[b] ??= { follows_in_group: 0, followed_by_in_group: 0 };
    if (aFollowsB) {
      totals[a].follows_in_group += 1;
      totals[b].followed_by_in_group += 1;
    }
    if (bFollowsA) {
      totals[b].follows_in_group += 1;
      totals[a].followed_by_in_group += 1;
    }
    return totals;
  }, {}),
};

export const profiles = PROFILE_NAMES.map((username, index) => ({
  username,
  display_name: username[0].toUpperCase() + username.slice(1),
  profile_image_url: null,
  avatar_url: null,
  total_films: 1_200 - index * 37,
  rated_films: 900 - index * 29,
  liked_films: 180 - index * 7,
  avg_rating: 3.4 + (index % 4) * 0.1,
  total_reviews: 80 - index * 3,
  // Export-only in reality; most profiles have none.
  join_date: index === 0 ? '2020-01-01' : null,
  first_logged_date: '2021-03-14',
  last_scraped_at: '2026-07-29T12:00:00Z',
  scraping_status: 'completed',
  data_coverage: {
    mode: 'full_sync',
    source: 'fixture',
    is_partial: false,
    summary: 'Full public data fixture.',
    limitations: [],
    stats_label: 'Full sync',
  },
}));

const readyCoverage = {
  status: 'ready',
  score: 100,
  dated_watch_events: 2_000,
  total_watch_events: 2_000,
  blockers: [],
  warnings: [],
  last_updated: '2026-07-29T12:00:00Z',
};

const sharedMovie = {
  title: 'Shared Fixture Film',
  year: 2024,
  profile_count: 2,
  profiles: ['alpha', 'bravo'],
  rating_count: 2,
  average_rating: 4.25,
  rating_stddev: 0.25,
  max_rating_gap: 0.5,
  liked_count: 2,
  rewatch_count: 0,
};

const pair = {
  profiles: ['alpha', 'bravo'],
  shared_titles: 42,
  same_day_count: 1,
  one_day_gap_count: 0,
  tight_window_count: 1,
  within_gap_count: 1,
  rating_overlap_count: 35,
  rating_correlation: 0.82,
  average_rating_gap: 0.3,
  alignment_score: 88,
  sample_titles: [{ title: 'Shared Fixture Film', year: 2024 }],
};

const signalEvent = {
  movie_id: 28,
  title: 'Shared Fixture Film',
  year: 2024,
  start_date: '2026-07-28',
  end_date: '2026-07-28',
  profile_count: 2,
  pair_count: 1,
  profiles: ['alpha', 'bravo'],
  participants: [
    { username: 'alpha', rating: 4.5, watched_date: '2026-07-28', is_rewatch: false },
    { username: 'bravo', rating: 4, watched_date: '2026-07-28', is_rewatch: false },
  ],
  average_rating: 4.25,
  max_rating_gap: 0.5,
  rewatch_count: 0,
  day_gap: 0,
};

// The pair's social link as the event feeds annotate it: bravo already followed
// alpha when these entries landed, which is what a follow marker may say and
// the ceiling of what it may claim.
const followRelationship = {
  a: 'alpha',
  b: 'bravo',
  a_follows_b: false,
  b_follows_a: true,
  mutual: false,
  known: true,
  observed_by: ['alpha', 'bravo'],
  earlier_watcher: 'alpha',
  later_watcher: 'bravo',
  follows_earlier_watcher: true,
};

// A gap event, so the follow marker has something to attach to. The same-day
// event above deliberately carries no annotation: with no later watcher there
// is nothing to say.
const gapSignalEvent = {
  movie_id: 26,
  title: 'Echoed Fixture Film',
  year: 2022,
  start_date: '2026-07-26',
  end_date: '2026-07-27',
  profile_count: 2,
  pair_count: 1,
  profiles: ['alpha', 'bravo'],
  participants: [
    { username: 'alpha', rating: 4, watched_date: '2026-07-26', is_rewatch: false },
    { username: 'bravo', rating: 3.5, watched_date: '2026-07-27', is_rewatch: false },
  ],
  average_rating: 3.75,
  max_rating_gap: 0.5,
  rewatch_count: 0,
  day_gap: 1,
  follow_relationship: followRelationship,
  follow_relationships: [followRelationship],
  follows_earlier_watcher: true,
  follow_backed: true,
};

const groupSignals = {
  summary: {
    profiles_analyzed: profiles.length,
    profiles_with_diary_dates: profiles.length,
    shared_titles: 42,
    same_day_events: 1,
    one_day_gap_events: 1,
    same_day_pair_hits: 1,
    one_day_gap_pair_hits: 1,
    gap_days: 1,
    gap_events: 2,
    gap_pair_hits: 2,
    most_shared_title: sharedMovie,
    strongest_alignment_pair: pair,
    most_divisive_title: sharedMovie,
  },
  same_day_events: [signalEvent],
  one_day_gap_events: [gapSignalEvent],
  gap_events: [signalEvent, gapSignalEvent],
  most_shared_titles: [sharedMovie],
  consensus_hits: [sharedMovie],
  divisive_titles: [sharedMovie],
  aligned_pairs: [
    pair,
    {
      // A perfect 0.00 built on a single shared rating. Sorted raw this
      // coincidence outranks the measured 0.30 above, which is exactly the
      // bug the evidence floor exists to prevent — specs assert this pair
      // never wins "closest" and its gap prints as a dash.
      ...pair,
      profiles: ['alpha', 'delta'],
      shared_titles: 61,
      rating_overlap_count: 1,
      rating_correlation: null,
      average_rating_gap: 0,
      alignment_score: 41,
    },
  ],
  follow_paths: [
    {
      leader: 'alpha',
      follower: 'bravo',
      next_day_overlap_count: 4,
      sample_titles: [{ title: 'Shared Fixture Film', year: 2024 }],
    },
  ],
};

export const publicDashboard = {
  system_stats: {
    total_profiles: profiles.length,
    total_movies_tracked: 4_321,
    library: { films: 4_325, average_rating: 3.96, rating_distribution: { '3.5': 120, '4.0': 244, '4.5': 80 } },
    total_reviews: 680,
    global_avg_rating: 3.7,
  },
  rating_distribution: { '3.5': 120, '4.0': 240, '4.5': 80 },
  activity_data: [
    { month: '2026-05', movies_watched: 10, unique_movies: 8, average_rating: 3.7, is_partial: false },
    { month: '2026-06', movies_watched: 20, unique_movies: 16, average_rating: 3.8, is_partial: false },
    { month: '2026-07', movies_watched: 90, unique_movies: 70, average_rating: 3.9, is_partial: true },
  ],
  signal_counts: {
    profiles_analyzed: profiles.length,
    profiles_with_diary_dates: profiles.length,
    shared_titles: 42,
    same_day_events: 1,
    one_day_gap_events: 0,
    same_day_pair_hits: 1,
    one_day_gap_pair_hits: 0,
  },
  data_health: {
    feeds: { active: 10, fresh: 9, window_seconds: 2400, checked_at: '2026-07-30T12:15:00Z' },
    active_profiles: profiles.length,
    completed_profiles: profiles.length,
    last_synced_at: '2026-07-29T12:00:00Z',
  },
  timestamp: '2026-07-29T12:00:00Z',
};

export const profileAnalysis = {
  username: 'alpha',
  total_films: 1_200,
  rated_films: 900,
  liked_films: 180,
  avg_rating: 3.7,
  total_reviews: 2,
  join_date: '2020-01-01',
  last_scraped_at: '2026-07-29T12:00:00Z',
  scraping_status: 'completed',
  enhanced_metrics: {},
  data_coverage: profiles[0].data_coverage,
  profile_header: {
    username: 'alpha',
    display_name: 'Alpha Viewer',
    bio: 'Fixture bio for the profile header.',
    location: 'Chennai',
    website: 'alpha.example.com',
    website_url: 'https://alpha.example.com',
    pronoun: 'they/them',
    member_badge: 'Patron',
    avatar_url: null,
    letterboxd_url: 'https://letterboxd.com/alpha/',
    letterboxd_person_id: 998877,
    join_date: '2020-01-01',
    films_count: 1_200,
    reviews_count: 2,
    lists_count: 4,
    watchlist_count: 310,
    following_count: 88,
    followers_count: 190,
    films_this_year: 120,
    favorites: [
      {
        position: 1,
        title: 'Favourite One',
        year: 1999,
        poster_url: null,
        letterboxd_url: 'https://letterboxd.com/film/favourite-one/',
        in_library: true,
        own_rating: 5,
      },
      {
        position: 2,
        title: 'Favourite Two',
        year: 2004,
        poster_url: null,
        letterboxd_url: 'https://letterboxd.com/film/favourite-two/',
        in_library: false,
        own_rating: null,
      },
    ],
    synced_films: 1_200,
    avg_rating: 3.7,
    total_reviews: 2,
    last_scraped_at: '2026-07-29T12:00:00Z',
    metadata_synced_at: '2026-07-29T12:00:00Z',
    stats_snapshot: { hours: 2_130, directors: 640, longest_streak: 19 },
    stats_synced_at: '2026-07-29T12:00:00Z',
  },
  rating_distribution: { '3.5': 120, '4.0': 240, '4.5': 80 },
  monthly_stats: [
    { month: '2026-05', movies_watched: 10, unique_movies: 8, average_rating: 3.7, is_partial: false },
    { month: '2026-06', movies_watched: 20, unique_movies: 16, average_rating: 3.8, is_partial: false },
    { month: '2026-07', movies_watched: 90, unique_movies: 70, average_rating: 3.9, is_partial: true },
  ],
  recent_watching_trend: Array.from({ length: 8 }, (_, index) => ({
    movie_title: `Recent Watch ${index + 1}`,
    movie_year: 2026,
    watched_date: `2026-07-${String(29 - index).padStart(2, '0')}`,
    rating: 4,
    is_rewatch: false,
  })),
  recent_ratings: Array.from({ length: 12 }, (_, index) => ({
    movie_title: `Recent Rating ${index + 1}`,
    movie_year: 2026,
    watched_date: null,
    rating: 3.5 + (index % 3) * 0.5,
    is_rewatch: false,
  })),
  recent_reviews: [
    {
      movie_title: 'Short Review',
      movie_year: 2026,
      rating: 4.5,
      review_text: 'A concise fixture review.',
      contains_spoilers: true,
      published_date: '2026-07-29',
      likes_count: 0,
    },
    {
      movie_title: 'Another Review',
      movie_year: 2026,
      rating: 4,
      review_text: 'A second concise fixture review.',
      contains_spoilers: false,
      published_date: '2026-07-28',
      likes_count: 0,
    },
  ],
};

export const profileStats = {
  username: 'alpha',
  coverage: {
    films_total: 1_200,
    films_enriched: 1_020,
    enrichment_ratio: 0.85,
    dated_events: 2_000,
    rated_films: 900,
    // Deliberately unequal, so the panel's "matched to a film" qualifier renders.
    reviews_total: 42,
    reviews_matched_to_films: 39,
  },
  totals: {
    films: 1_200,
    hours_watched: 2_118.5,
    runtime_coverage: 0.94,
    distinct_directors: 640,
    distinct_actors: 5_400,
    distinct_countries: 48,
    distinct_languages: 31,
    distinct_studios: 410,
    longest_streak_weeks: 17,
    multi_film_days: 88,
    rewatches: 64,
    average_rating: 3.72,
  },
  // One real sitting, plus a day the export dated in bulk that must not be
  // reported as the biggest.
  marathons: {
    count: 41,
    biggest: {
      date: '2025-10-23',
      films: 8,
      runtime_minutes: 884,
      titles: ['Fixture One', 'Fixture Two', 'Fixture Three'],
    },
    recent: [],
    import_artifact_days: 2,
  },
  // Series held, with one deliberately unrated so the null renders as blank
  // rather than 0.0.
  franchises: [
    { name: 'Harry Potter Collection', films: 8, average_rating: 4.0 },
    { name: 'The Fast and the Furious Collection', films: 11, average_rating: 2.25 },
    { name: 'X-Men Collection', films: 7, average_rating: null },
  ],
  top_producers: [{ name: 'Kevin Feige', count: 30, rated_count: 28, average_rating: 3.1 }],
  top_executive_producers: [{ name: 'Stan Lee', count: 41, rated_count: 39, average_rating: 2.9 }],
  top_writers: [{ name: 'David Koepp', count: 9, rated_count: 9, average_rating: 3.3 }],
  top_production_designers: [{ name: 'Stuart Craig', count: 12, rated_count: 12, average_rating: 3.9 }],
  top_costume_designers: [{ name: 'Colleen Atwood', count: 17, rated_count: 15, average_rating: 3.4 }],
  top_casting: [{ name: 'Sarah Halley Finn', count: 45, rated_count: 43, average_rating: 3.0 }],
  // A filmography worked through over a fortnight, not in one sitting.
  director_runs: {
    count: 4,
    biggest: {
      director: 'Steven Soderbergh',
      films: 7,
      started: '2025-04-02',
      days: 8,
      titles: ['Black Bag', 'Erin Brockovich', 'Side Effects', 'Traffic'],
    },
    recent: [
      { director: 'Steven Soderbergh', films: 7, started: '2025-04-02', days: 8, titles: ['Black Bag'] },
    ],
  },
  // Two years behind on average, with a couple of festival-dated entries.
  release_lag: {
    measured_films: 467,
    median_lag_days: 612,
    fresh_share: 0.221,
    back_catalogue_share: 0.415,
    logged_before_release: 2,
    lean: 'catching_up' as const,
  },
  // A profile that watches most on Saturdays and went quiet for six weeks.
  cadence: {
    active_days: 301,
    span_days: 1079,
    days_per_active_week: 1.95,
    weekday_counts: { Mon: 221, Tue: 123, Wed: 187, Thu: 230, Fri: 207, Sat: 273, Sun: 222 },
    busiest_weekday: 'Sat',
    longest_dry_spell_days: 41,
    dry_spell_started: '2024-05-26',
  },
  top_directors: [
    { name: 'Akira Kurosawa', count: 18, rated_count: 16, average_rating: 4.3 },
    { name: 'Agnès Varda', count: 12, rated_count: 10, average_rating: 4.1 },
    { name: 'Mani Ratnam', count: 9, rated_count: 7, average_rating: null },
  ],
  top_composers: [
    { name: 'Joe Hisaishi', count: 21, rated_count: 19, average_rating: 4.2 },
  ],
  top_cinematographers: [
    { name: 'Roger Deakins', count: 16, rated_count: 14, average_rating: 4.1 },
  ],
  top_editors: [
    { name: 'Thelma Schoonmaker', count: 11, rated_count: 9, average_rating: 4.0 },
  ],
  // Films where TMDB records no director gender are excluded from the split,
  // so measured_films is deliberately lower than the profile's film count.
  director_gender: { measured_films: 940, women: 96, men: 832, mixed: 12, women_share: 0.115 },
  top_actors: [
    { name: 'Toshiro Mifune', count: 14, rated_count: 12, average_rating: 4.2 },
    { name: 'Tilda Swinton', count: 11, rated_count: 9, average_rating: 3.9 },
  ],
  top_studios: [{ name: 'Studio Ghibli', count: 16, rated_count: 14, average_rating: 4.4 }],
  genres: [
    { label: 'Drama', count: 420, average_rating: 3.9 },
    { label: 'Comedy', count: 210, average_rating: 3.4 },
    { label: 'Horror', count: 95, average_rating: null },
  ],
  countries: [
    { label: 'United States', code: 'US', count: 520, average_rating: 3.6 },
    { label: 'Japan', code: 'JP', count: 180, average_rating: 4.1 },
    { label: 'India', code: null, count: 120, average_rating: 3.8 },
  ],
  languages: [
    { label: 'English', count: 700, average_rating: 3.6 },
    { label: 'Japanese', count: 160, average_rating: 4.1 },
  ],
  decades: [
    { label: '1970s', count: 90, average_rating: 4 },
    { label: '1980s', count: 140, average_rating: 3.8 },
    { label: '1990s', count: 260, average_rating: 3.9 },
    { label: '2000s', count: 310, average_rating: 3.6 },
  ],
  // `count` is the bucket; `rated_count` is what the average was built from.
  // They differ in real data, so the fixture makes them differ here too.
  highest_rated: {
    genre: { label: 'Documentary', count: 34, rated_count: 29, average_rating: 4.15 },
    decade: { label: '1970s', count: 90, rated_count: 71, average_rating: 4 },
    director: { name: 'Akira Kurosawa', count: 18, rated_count: 12, average_rating: 4.3 },
  },
  // Folded into the same panel. One rewatched film is unrated and one review
  // has no publication date, so both omission branches render.
  // Paired: the same person, the same film, two viewings. A much smaller set
  // than the revisit count, because both viewings have to carry a rating.
  return_journeys: {
    revisited_films: 12,
    median_days_to_return: 674,
    rated_twice: 12,
    rating_rose: 5,
    rating_fell: 1,
    rating_held: 6,
    average_change: 0.38,
  },
  rewatches: {
    total_rewatches: 64,
    films_rewatched: 41,
    rewatch_rate: 0.0341,
    most_rewatched: [
      {
        title: 'Rewatched Fixture Film',
        year: 2001,
        poster_url: null,
        letterboxd_url: 'https://letterboxd.com/film/rewatched-fixture-film/',
        watch_count: 5,
        rating: 4.5,
      },
      {
        title: 'Unrated Rewatch',
        year: null,
        poster_url: null,
        letterboxd_url: null,
        watch_count: 3,
        rating: null,
      },
    ],
    average_rating_rewatched: 4.12,
    average_rating_once: 3.65,
  },
  reviews: {
    total_reviews: 42,
    with_text: 38,
    spoiler_reviews: 6,
    median_length_chars: 640,
    longest: { title: 'Longest Fixture Review', year: 2015, length_chars: 4_210 },
    most_liked: [
      {
        title: 'Most Liked Fixture Review',
        year: 2018,
        likes_count: 96,
        published_date: '2026-03-14',
      },
      { title: 'Undated Fixture Review', year: null, likes_count: 12, published_date: null },
    ],
    // A habit that grew, plus a year whose reviews outnumber its watching --
    // reviews are dated by publication, films by viewing, so that row carries
    // no share rather than a clamped 100%.
    writing_rate_by_year: [
      { year: 2023, reviews: 27, films_watched: 61, share: 0.443 },
      { year: 2024, reviews: 93, films_watched: 138, share: 0.674 },
      { year: 2025, reviews: 110, films_watched: 165, share: 0.667 },
      { year: 2026, reviews: 88, films_watched: 40, share: null },
    ],
    reviews_by_year: [
      { year: 2024, count: 12 },
      { year: 2025, count: 18 },
      { year: 2026, count: 9 },
    ],
    average_rating_reviewed: 4.02,
    average_rating_unreviewed: 3.61,
  },
  // Deliberately overlaps our figures: `directors` agrees, `hours` and
  // `longest_streak` do not, so both comparison branches render.
  letterboxd_reported: {
    hours: 2_130,
    directors: 640,
    longest_streak: 19,
    // A key the label map does not know: the stats page's shape varies by
    // account, and an unanticipated figure is still theirs.
    highest_rated_year: 2018,
  },
};

// The unwatched watchlist ranked by the circle. One recommendation has no
// Letterboxd average and one waiting row has no added date, so both null
// branches render as omissions rather than zeros.
export const watchlistInsights = {
  username: 'alpha',
  coverage: {
    watchlist_films: 310,
    rated_by_group: 74,
    with_letterboxd_average: 268,
  },
  recommendations: [
    {
      title: 'Queued Fixture Film',
      year: 2016,
      poster_url: null,
      letterboxd_url: 'https://letterboxd.com/film/queued-fixture-film/',
      group_average: 4.42,
      group_raters: 4,
      liked_by: 3,
      letterboxd_average: 4.11,
      crowd_ceiling: 0.42,
      crowd_floor: 0.03,
      streaming_on: ['MUBI'],
      added_date: '2024-02-11',
      days_waiting: 871,
      raters: [
        { username: 'bravo', rating: 4.5 },
        { username: 'charlie', rating: 4.5 },
        { username: 'delta', rating: 4.5 },
        { username: 'echo', rating: 4 },
      ],
    },
    {
      // A gamble rather than a safe pick: a real shot at being loved and a real
      // shot at being hated, which the ceiling alone would hide.
      title: 'Divisive Queue Entry',
      year: 2021,
      poster_url: null,
      letterboxd_url: 'https://letterboxd.com/film/divisive-queue-entry/',
      group_average: 3.5,
      group_raters: 2,
      liked_by: 1,
      letterboxd_average: 3.02,
      crowd_ceiling: 0.31,
      crowd_floor: 0.22,
      streaming_on: [],
      added_date: '2025-01-05',
      days_waiting: 209,
      raters: [
        { username: 'bravo', rating: 5 },
        { username: 'charlie', rating: 2 },
      ],
    },
    {
      title: 'Undated Queue Entry',
      year: null,
      poster_url: null,
      letterboxd_url: null,
      group_average: 4.25,
      group_raters: 2,
      liked_by: 0,
      letterboxd_average: null,
      added_date: null,
      days_waiting: null,
      raters: [
        { username: 'bravo', rating: 4.5 },
        { username: 'foxtrot', rating: 4 },
      ],
    },
  ],
  longest_waiting: [
    {
      title: 'Oldest Fixture Wait',
      year: 2009,
      poster_url: null,
      letterboxd_url: 'https://letterboxd.com/film/oldest-fixture-wait/',
      added_date: '2019-05-02',
      days_waiting: 2_646,
    },
    {
      title: 'Undated Fixture Wait',
      year: 2011,
      poster_url: null,
      letterboxd_url: null,
      added_date: null,
      days_waiting: null,
    },
  ],
  genre_skew: [
    { label: 'Drama', count: 96 },
    { label: 'Documentary', count: 41 },
    { label: 'Horror', count: 22 },
  ],
  totals: {
    median_days_waiting: 412,
    oldest_days_waiting: 2_646,
  },
};

// Audience size across the rated library. `crowd_position` is populated here,
// but the panel omits that section entirely when the backfill has not run.
export const obscurity = {
  username: 'alpha',
  coverage: {
    rated_films: 900,
    films_with_rating_count: 742,
  },
  index: {
    median_rating_count: 12_480,
    mean_rating_count: 240_115,
    percentile_vs_group: 78.5,
    lean: 'obscure',
  },
  most_obscure: [
    {
      title: 'Obscure Fixture Film',
      year: 1978,
      poster_url: null,
      letterboxd_url: 'https://letterboxd.com/film/obscure-fixture-film/',
      rating_count: 205,
      profile_rating: 4,
    },
    {
      title: 'Second Obscure Fixture',
      year: 1985,
      poster_url: null,
      letterboxd_url: null,
      rating_count: 613,
      profile_rating: 3.5,
    },
  ],
  most_mainstream: [
    {
      title: 'Mainstream Fixture Film',
      year: 2014,
      poster_url: null,
      letterboxd_url: 'https://letterboxd.com/film/mainstream-fixture-film/',
      rating_count: 6_110_855,
      profile_rating: 4.5,
    },
  ],
  // Where they usually land, plus the opposite tail: somebody can be out on a
  // limb in both directions at once.
  crowd_percentile: { measured_films: 706, typical_share: 0.653, lean: 'generous' },
  // Leans toward films the site splits over: 86 contested against 47 agreed-on.
  contested_taste: {
    measured_films: 706,
    contested_films: 86,
    agreed_films: 47,
    median_spread: 0.863,
    lean_ratio: 1.83,
    most_contested: [
      {
        title: 'Divisive Fixture Film',
        year: 2023,
        poster_url: null,
        letterboxd_url: 'https://letterboxd.com/film/divisive-fixture-film/',
        rating_count: 367_241,
        profile_rating: 3.0,
      },
    ],
  },
  crowd_position_below: [
    {
      title: 'Adored By Everyone Else',
      year: 2018,
      poster_url: null,
      letterboxd_url: 'https://letterboxd.com/film/adored-by-everyone-else/',
      profile_rating: 5,
      share_at_or_below: 0.9714,
      crowd_average: 3.11,
    },
  ],
  crowd_position: [
    {
      title: 'Contrarian Fixture Film',
      year: 2019,
      poster_url: null,
      letterboxd_url: 'https://letterboxd.com/film/contrarian-fixture-film/',
      profile_rating: 2,
      share_at_or_below: 0.0412,
      crowd_average: 4.03,
    },
    {
      title: 'Unaveraged Crowd Fixture',
      year: 2020,
      poster_url: null,
      letterboxd_url: null,
      profile_rating: 5,
      share_at_or_below: 0.9821,
      crowd_average: null,
    },
  ],
};

// Ratings against the rest of the tracked circle. Deliberately mixed: one
// champion without a Letterboxd crowd average and one divisive film this
// profile never rated, so both omission branches render.
export const ratingComparison = {
  username: 'alpha',
  coverage: {
    rated_films: 900,
    compared_films: 312,
    min_raters: 2,
    letterboxd_average_films: 268,
  },
  summary: {
    group_delta: 0.31,
    letterboxd_delta: -0.12,
    lean: 'generous',
    agreement: 0.62,
  },
  most_generous: [
    {
      title: 'Champion Fixture Film',
      year: 2019,
      poster_url: null,
      letterboxd_url: 'https://letterboxd.com/film/champion-fixture-film/',
      profile_rating: 4.5,
      group_average: 2.75,
      delta: 1.75,
      rater_count: 4,
      letterboxd_average: 3.21,
      crowd_ceiling: 0.42,
      crowd_floor: 0.03,
      streaming_on: ['MUBI'],
    },
    {
      title: 'Unenriched Champion',
      year: null,
      poster_url: null,
      letterboxd_url: null,
      profile_rating: 5,
      group_average: 3.5,
      delta: 1.5,
      rater_count: 3,
      letterboxd_average: null,
    },
  ],
  most_harsh: [
    {
      title: 'Panned Fixture Film',
      year: 2021,
      poster_url: null,
      letterboxd_url: 'https://letterboxd.com/film/panned-fixture-film/',
      profile_rating: 1.5,
      group_average: 3.83,
      delta: -2.33,
      rater_count: 5,
      letterboxd_average: 3.94,
      crowd_ceiling: 0.42,
      crowd_floor: 0.03,
      streaming_on: ['MUBI'],
    },
  ],
  most_divisive: [
    {
      title: 'Divisive Fixture Film',
      year: 2017,
      poster_url: null,
      letterboxd_url: 'https://letterboxd.com/film/divisive-fixture-film/',
      rating_spread: 3,
      rater_count: 6,
      group_rater_count: 5,
      crowd_consensus: 0.41,
      group_average: 3.08,
      profile_rating: 4.5,
    },
    {
      title: 'Unrated Divisive Fixture',
      year: 2013,
      poster_url: null,
      letterboxd_url: null,
      rating_spread: 2.5,
      rater_count: 4,
      group_rater_count: 3,
      crowd_consensus: 0.41,
      group_average: 2.88,
      profile_rating: null,
    },
  ],
};

const dataCoverage = {
  generated_at: '2026-07-29T12:00:00Z',
  overall_score: 100,
  profiles: profiles.slice(0, 8).map((profile) => ({
    profile: {
      username: profile.username,
      display_name: profile.display_name,
      avatar_url: null,
      total_films: profile.total_films,
    },
    overall_score: 100,
    // Real surfaces, so the three honesty tiers on Overlaps › How sure have
    // something to classify. `status` is deliberately never "complete" here:
    // it cannot be while any watch is undated, which is exactly why the tier
    // must be read from the profile's own coverage rather than from this field.
    surfaces: [
      {
        surface: 'watch_events',
        status: 'partial',
        captured: Math.round(profile.total_films * 0.8),
        expected: profile.total_films,
        ratio: 0.8,
        last_updated: '2026-07-29T12:00:00Z',
        warnings: [],
      },
      {
        surface: 'ratings',
        status: 'complete',
        captured: profile.rated_films,
        expected: profile.rated_films,
        ratio: 1,
        last_updated: '2026-07-29T12:00:00Z',
        warnings: [],
      },
    ],
  })),
  feature_readiness: [
    'spy_signals',
    'pair_dossier',
    'signal_calendar',
    'watch_together',
    'list_mission',
    'taste_dna',
    'rewatch_echoes',
    'taste_timeline',
    'recent_changes',
  ].map((feature) => ({ feature, status: 'ready', score: 100, blockers: [], warnings: [] })),
};

const pairDossier = {
  selected_profiles: ['alpha', 'bravo'],
  coverage: readyCoverage,
  summary: {
    shared_titles: 42,
    rated_overlap: 35,
    same_day_events: 1,
    within_gap_events: 1,
    alignment_score: 88,
    rating_correlation: 0.82,
    average_rating_gap: 0.3,
    directional_leader: 'alpha',
    // Leads well beyond what volume predicts: first on 64% of the films they
    // both dated, on 24% of the pair's watching.
    lead: {
      leader: 'alpha',
      decided_films: 50,
      leader_films: 32,
      lead_share: 0.64,
      expected_share: 0.242,
      beats_volume: true,
    },
    date_coverage_ratio: 1,
  },
  co_watches: [signalEvent],
  influence_paths: [],
  agreements: [
    {
      movie: {
        movie_id: 147_509,
        tmdb_id: 206_487,
        letterboxd_slug: 'predestination',
        letterboxd_url: 'https://letterboxd.com/film/predestination/',
        title: 'Predestination',
        year: 2014,
        poster_url: null,
      },
      observations: [
        {
          username: 'alpha',
          rating: 5,
          watched_dates: ['2023-06-19'],
          liked: true,
          rewatch_count: 0,
          review_text: 'The identity loop changes how every earlier scene reads.',
          review_date: '2023-06-19',
          contains_spoilers: true,
        },
        {
          username: 'bravo',
          rating: 5,
          watched_dates: ['2023-06-19'],
          liked: false,
          rewatch_count: 0,
          review_text: null,
          review_date: null,
          contains_spoilers: false,
        },
      ],
      rating_gap: 0,
      minimum_watch_gap_days: 0,
    },
  ],
  disagreements: [],
  monthly_alignment: [],
};

const watchTogether = {
  selected_profiles: profiles.slice(0, 4).map((profile) => profile.username),
  mode: 'unseen_pick',
  region: 'ALL',
  coverage: readyCoverage,
  summary: {
    candidates: 6,
    on_every_watchlist: 2,
    unseen_by_everyone: 1,
    available_in_region: 3,
  },
  recommendations: [
    {
      movie: {
        movie_id: 99,
        tmdb_id: 550,
        letterboxd_slug: 'fallback-fixture',
        letterboxd_url: 'https://example.com/film/not-the-fixture/',
        title: 'Fallback Fixture',
        year: 2024,
        poster_url: MISSING_POSTER_URL,
        runtime_minutes: 101,
        genres: ['Drama'],
        certification: 'PG-13',
        providers: [
          { id: 8, name: 'Fixture Stream', logo_url: null, type: 'flatrate', regions: ['DE', 'GB'] },
        ],
      },
      on_watchlist_by: ['alpha', 'bravo'],
      watched_by: [],
      unseen_by: ['alpha', 'bravo', 'charlie', 'delta'],
      liked_by: [],
      group_fit_score: 91,
      reasons: ['On 2 selected watchlists', 'Unseen by everyone selected'],
      blind_spot_source: null,
      list_context: null,
    },
    {
      // Seen and liked by part of the group, so "already watched 1" has a name
      // behind it and the row can say who it would still be new to.
      movie: {
        movie_id: 9_402,
        title: 'Seen By One Fixture',
        year: 2019,
        poster_url: null,
        runtime_minutes: 118,
        genres: ['Drama', 'Mystery'],
        certification: null,
        providers: [],
      },
      on_watchlist_by: ['bravo'],
      watched_by: ['charlie'],
      unseen_by: ['alpha', 'bravo'],
      liked_by: ['charlie'],
      group_fit_score: 74,
      reasons: ['Seen by one of the group'],
      blind_spot_source: null,
      list_context: null,
    },
  ],
};


/**
 * The Taste Through Time panel had no fixture at all, so every run 404'd it and
 * the panel rendered its error state. `bravo` deliberately rates far fewer
 * films than they watch: the period average rests on the rated ones, and the
 * watch count beside it is not its denominator.
 */
const tasteTimeline = {
  selected_profiles: ['alpha', 'bravo'],
  coverage: readyCoverage,
  filters: { dimensions: ['genre'], from_year: null, to_year: null, trait_limit: 6, year_limit: 5 },
  summary: {
    first_year: 2025,
    last_year: 2026,
    years: 2,
    returned_years: 2,
    truncated_years: 0,
    dated_watch_events: 240,
    total_known_watches: 260,
    undated_known_watches: 20,
    date_basis: 'watched',
    logged_date_events: 0,
    date_coverage_ratio: 0.92,
    rated_dated_events: 96,
    rating_coverage_ratio: 0.8,
    trait_metadata_coverage_ratio: 0.95,
  },
  yearly: [
    {
      key: '2026',
      label: '2026',
      year: 2026,
      season: null,
      watch_events: 120,
      unique_films: 118,
      rated_events: 96,
      average_rating: 3.6,
      rewatch_count: 2,
      liked_count: 14,
      top_traits: [],
      per_profile: [
        {
          username: 'alpha',
          watch_events: 80,
          unique_films: 79,
          rated_events: 80,
          average_rating: 3.7,
          rewatch_count: 1,
          liked_count: 9,
        },
        {
          username: 'bravo',
          watch_events: 40,
          unique_films: 39,
          rated_events: 16,
          average_rating: 3.4,
          rewatch_count: 1,
          liked_count: 5,
        },
      ],
    },
  ],
  seasonal: [],
};

function json(route: Route, body: unknown) {
  return route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify(body),
  });
}

interface ApiFixtureState {
  profiles: typeof profiles;
  currentUser: {
    user_id: string;
    is_admin: boolean;
    letterboxd_username: string | null;
    primary_profile_status: 'tracked' | 'pending' | 'approved' | 'rejected' | 'available' | 'unlinked' | 'unconfigured';
  };
  requests: Array<{
    id: number;
    requester_user_id: string;
    requester_letterboxd_username: string | null;
    requested_username: string;
    status: 'pending' | 'approved' | 'rejected' | 'fulfilled';
    note: string | null;
    requested_at: string;
    updated_at: string;
    resolved_at: string | null;
    resolved_by_user_id: string | null;
    profile: null;
  }>;
}

async function handleApiRoute(route: Route, state: ApiFixtureState, isAdmin: boolean) {
  const url = new URL(route.request().url());
  const path = url.pathname.replace(/\/$/, '') || '/';
  const method = route.request().method();

  if (path === '/api/public/dashboard' && method === 'GET') {
    return json(route, publicDashboard);
  }

  if (route.request().headers().authorization !== 'Bearer e2e-token') {
    return route.fulfill({
      status: 401,
      contentType: 'application/json',
      body: JSON.stringify({ detail: 'Missing fixture bearer token' }),
    });
  }

  if (path === '/api/me') return json(route, state.currentUser);
  if (path === '/api/anime') return json(route, animeFixture);
  if (path === '/api/anime/sync') return json(route, { configured: false, enabled: false, interval_hours: 6, running: false, username: 'anime_fixture', last_attempt_at: null, last_success_at: null, next_sync_at: null, last_error: null });
  if (path === '/api/anime/import') return json(route, { created: true, imported_snapshot_id: 72, message: 'Anime export imported privately.' });
  if (path === '/api/discovery') return json(route, discoveryFixture(url));
  if (path === '/api/research') return json(route, researchFixture(url));
  if (path === '/api/wrapped') return json(route, wrappedFixture(url));
  if (path === '/api/recommendation-evaluation') return json(route, evaluationFixture(url.searchParams.getAll('profiles')));
  if (path === '/upload' && method === 'POST') {
    return json(route, {
      loaded_profiles: ['alpha', 'bravo'],
      imports: [
        { username: 'alpha', source_kind: 'full_html_upload', movies_loaded: 1_200 },
        { username: 'bravo', source_kind: 'full_html_upload', movies_loaded: 1_163 },
      ],
      errors: [],
    });
  }
  if (path === '/profiles' && method === 'GET') return json(route, { profiles: state.profiles });
  const snapshotMatch = path.match(/^\/public\/profile\/([^/]+)$/);
  if (snapshotMatch && method === 'GET') {
    const profile = state.profiles.find(row => row.username === snapshotMatch[1]);
    return profile ? json(route, profile) : route.fulfill({ status: 404, body: '' });
  }
  if (path === '/profiles/tracked' && method === 'GET') return json(route, { profiles: state.profiles });
  const analysisMatch = path.match(/^\/profiles\/([^/]+)\/analysis$/);
  if (analysisMatch && method === 'GET') {
    return json(route, {
      ...profileAnalysis,
      username: decodeURIComponent(analysisMatch[1]),
    });
  }
  if (path === '/profiles/catalog' && method === 'GET') {
    const search = (url.searchParams.get('search') ?? '').trim().toLowerCase();
    const limit = Number(url.searchParams.get('limit') ?? 100);
    const offset = Number(url.searchParams.get('offset') ?? 0);
    const matchingProfiles = profiles
      .map((profile, index) => ({ profile, id: index + 1 }))
      .filter(({ profile }) => !search
        || profile.username.toLowerCase().includes(search)
        || (profile.display_name ?? '').toLowerCase().includes(search));
    return json(route, {
      profiles: matchingProfiles.slice(offset, offset + limit).map(({ profile, id }) => ({
        id,
        username: profile.username,
        display_name: profile.display_name,
        profile_image_url: profile.profile_image_url,
        total_films: profile.total_films,
        is_tracked: state.profiles.some((tracked) => tracked.username === profile.username),
      })),
      total: matchingProfiles.length,
      limit,
      offset,
    });
  }
  const trackMatch = path.match(/^\/profiles\/(\d+)\/tracking$/);
  if (trackMatch && method === 'POST') {
    const profile = profiles[Number(trackMatch[1]) - 1];
    if (!profile) return route.fulfill({ status: 404, body: '' });
    if (!state.profiles.some((tracked) => tracked.username === profile.username)) {
      state.profiles.push({ ...profile });
    }
    return json(route, {
      message: `${profile.username} is now monitored.`,
      status: 'tracked',
      profile: { ...profile, id: Number(trackMatch[1]), is_active: true },
    });
  }
  if (path === '/profiles/requests' && method === 'GET') return json(route, { requests: state.requests });
  if (path === '/profiles/requests' && method === 'POST') {
    const payload = route.request().postDataJSON() as { username: string };
    const username = payload.username.toLowerCase();
    const existing = state.profiles.find((profile) => profile.username === username);
    if (existing) {
      return json(route, {
        message: 'Profile added to your tracked profiles.',
        status: 'tracked',
        profile: { ...existing, id: 1, is_active: true },
        request: null,
      });
    }
    const request = {
      id: state.requests.length + 1,
      requester_user_id: 'user_e2e',
      requester_letterboxd_username: null,
      requested_username: username,
      status: 'pending' as const,
      note: null,
      requested_at: '2026-07-30T12:00:00Z',
      updated_at: '2026-07-30T12:00:00Z',
      resolved_at: null,
      resolved_by_user_id: null,
      profile: null,
    };
    state.requests.unshift(request);
    return json(route, {
      message: 'Profile request submitted.',
      status: 'pending',
      profile: null,
      request,
    });
  }
  const untrackMatch = path.match(/^\/profiles\/([^/]+)\/tracking$/);
  if (untrackMatch && method === 'DELETE') {
    const username = decodeURIComponent(untrackMatch[1]);
    state.profiles = state.profiles.filter((profile) => profile.username !== username);
    return json(route, { message: 'Profile removed from your tracked profiles.', status: 'untracked', username });
  }
  const deleteProfileMatch = path.match(/^\/profiles\/([^/]+)$/);
  if (deleteProfileMatch && method === 'DELETE') {
    return json(route, { message: `${decodeURIComponent(deleteProfileMatch[1])} deleted.` });
  }
  if (path === '/admin/profile-requests' && method === 'GET') return json(route, { requests: isAdmin ? state.requests : [] });
  if (path === '/api/dashboard/analytics') {
    return json(route, {
      system_stats: {
        total_profiles: profiles.length,
        total_movies_tracked: 4_321,
        library: { films: 4_325, average_rating: 3.96, rating_distribution: { '3.5': 120, '4.0': 244, '4.5': 80 } },
        total_reviews: 680,
        global_avg_rating: 3.7,
        last_updated: '2026-07-29T12:00:00Z',
      },
      top_rated_movies: [],
      rating_distribution: { '3.5': 120, '4.0': 240, '4.5': 80 },
      activity_data: [
        { month: '2026-05', movies_watched: 10, unique_movies: 8, average_rating: 3.7, is_partial: false },
        { month: '2026-06', movies_watched: 20, unique_movies: 16, average_rating: 3.8, is_partial: false },
        { month: '2026-07', movies_watched: 90, unique_movies: 70, average_rating: 3.9, is_partial: true },
      ],
      group_signals: groupSignals,
      timestamp: '2026-07-29T12:00:00Z',
    });
  }
  if (path === '/api/recent-changes') {
    // Carries entries: an empty list disables the Investigate control, so the
    // hand-off it performs was never exercised.
    return json(route, {
      generated_at: '2026-07-29T12:00:00Z',
      scope: 'latest_sync',
      changes: [
        {
          id: 1,
          change_type: 'review_added',
          entity_type: 'review',
          detected_at: '2026-07-29T11:00:00Z',
          source_date: '2026-07-28',
          source_kind: 'full_html_upload',
          source_dataset: 'reviews',
          username: profiles[1].username,
          movie: { id: 501, title: 'Fixture Film', year: 2024, poster_url: null },
          list: null,
          before: null,
          after: null,
        },
      ],
    });
  }
  {
    const peopleMatch = path.match(/^\/api\/people\/([^/]+)\/(unrated|silent-fives|rewatch-shifts|favourites|member-card)$/);
    if (peopleMatch) {
      const username = decodeURIComponent(peopleMatch[1]);
      const kind = peopleMatch[2];
      if (kind === 'unrated') {
        return json(route, {
          username,
          unrated: 318,
          library: 2_184,
          share: 0.1456,
          films: [
            {
              title: 'Unrated Fixture', year: 2024, poster_url: null, letterboxd_url: null,
              watch_count: 1, first_watched_date: '2026-01-04', latest_watched_date: '2026-01-04',
              has_review: false,
            },
            {
              title: 'Second Unrated', year: 2023, poster_url: null, letterboxd_url: null,
              watch_count: 2, first_watched_date: '2025-08-02', latest_watched_date: '2026-02-02',
              has_review: true,
            },
          ],
          caveat: '318 of 2,184 films in their library carry no rating. Every star comparison in the product skips these rather than treating an absent rating as a low one.',
        });
      }
      if (kind === 'silent-fives') {
        return json(route, {
          username,
          silent: 61,
          top_rated: 1_104,
          films: [
            { title: 'Silent Fixture', year: 2000, poster_url: null, letterboxd_url: null, rating: 5, watch_count: 3 },
          ],
          caveat: '61 of their 1,104 five-star ratings carry no review. Against a 19% review rate overall, silence at the top of the scale is the pattern rather than the exception.',
        });
      }
      if (kind === 'rewatch-shifts') {
        return json(route, {
          username,
          shifts: [
            { title: 'Changed Fixture', year: 2017, poster_url: null, before: 3.5, after: 4.5, shift: 1, detected_at: '2026-07-29T11:00:00Z' },
            { title: 'Cooled Fixture', year: 2014, poster_url: null, before: 5, after: 4, shift: -1, detected_at: '2026-07-20T11:00:00Z' },
          ],
          count: 2, rose: 1, fell: 1,
          caveat: '2 ratings changed between reads — 1 up, 1 down.',
        });
      }
      if (kind === 'favourites') {
        return json(route, {
          username,
          favourites: [
            { title: 'Favourite One', year: 2000, poster_url: null, letterboxd_url: null, position: 1, rating: 5, first_seen: '2019-03-01T00:00:00Z' },
            { title: 'Favourite Two', year: 1979, poster_url: null, letterboxd_url: null, position: 2, rating: 5, first_seen: '2019-03-01T00:00:00Z' },
          ],
          changes: [
            { change_type: 'favorite_removed', title: 'Whiplash', year: 2014, detected_at: '2026-01-14T00:00:00Z', before: {}, after: {} },
          ],
          caveat: 'Four slots, chosen deliberately and changed rarely. A swap is only visible as the difference between two authoritative reads — Letterboxd publishes no history for it — so the list of changes starts empty and fills from the second refresh onward.',
        });
      }
      return json(route, {
        username,
        display_name: 'Fixture Member',
        badge: 'Patron',
        pronoun: null,
        location: 'Mumbai, India',
        bio: 'Watching everything, ranking nothing.',
        join_date: null,
        first_logged_date: '2019-03-04',
        external_links: [
          { label: 'letterboxd.com/alpha', url: 'https://letterboxd.com/alpha/' },
          // No label: the importer falls the label back to the URL, and the
          // panel must print something either way.
          { url: 'https://alpha.example/blog' },
        ],
        followers_count: 741,
        following_count: 268,
        caveat: 'Pronouns and location come from an official export only. Where a profile has not supplied one, the row is absent rather than filled with a guess — and Letterboxd publishes no join date on a public page at all.',
      });
    }
  }
  if (path === '/api/people/quiet') {
    const selected = url.searchParams.getAll('profiles');
    const chosen = selected.length ? selected : [profiles[0].username];
    return json(route, {
      profiles: chosen.map((username, index) => ({
        username,
        silent_days: 2 + index * 12,
        usual_gap_days: 2,
        multiple: Number((((2 + index * 12) / 2)).toFixed(2)),
        read: index === 0 ? 'Normal' : 'Nearly seven times their normal gap — watch this one',
      })),
      caveat: "Silence is measured against each profile's own median gap, not a global threshold, and only once at least 5 gaps exist. A profile whose feed is failing looks identical here to one that stopped watching — the refresh ledger in Data tells those two apart.",
    });
  }
  if (path === '/api/people/reviews-per-watch') {
    const selected = url.searchParams.getAll('profiles');
    const chosen = selected.length ? selected : profiles.slice(0, 2).map((p) => p.username);
    return json(route, {
      profiles: chosen.map((username, index) => ({
        username, reviews: 412 - index * 170, films: 2_184 - index * 280,
        ratio: Number(((412 - index * 170) / (2_184 - index * 280)).toFixed(4)),
      })),
      caveat: 'Reviews divided by films held. A review that never resolved to a film in the library still counts in the numerator, so a profile whose reviews outrun its diary can exceed one — that is a coverage gap, not a reading habit.',
    });
  }
  if (path === '/api/people/tag-overlap') {
    const selected = url.searchParams.getAll('profiles');
    const chosen = selected.length ? selected : profiles.slice(0, 2).map((p) => p.username);
    return json(route, {
      tags: [
        { tag: 'rewatch', profiles: chosen.slice(0, 2), counts: { [chosen[0]]: 84, [chosen[1] ?? chosen[0]]: 72 }, total: 156 },
        { tag: 'theatre', profiles: chosen.slice(0, 2), counts: { [chosen[0]]: 61, [chosen[1] ?? chosen[0]]: 48 }, total: 109 },
      ],
      count: 2,
      profiles_with_tags: chosen.slice(0, 2),
      profiles_selected: chosen.length,
      caveat: `${Math.min(2, chosen.length)} of ${chosen.length} selected profiles carry any tags at all. Tags are read from the diary surface, so a profile last read by an older importer shows none — which is not the same as using none.`,
    });
  }
  if (path === '/api/people/decade-drift') {
    const selected = url.searchParams.getAll('profiles');
    const chosen = selected.length ? selected : profiles.slice(0, 2).map((p) => p.username);
    const series: Record<string, Array<{ year: number; average_release_year: number; films: number }>> = {};
    chosen.forEach((username, index) => {
      series[username] = [2024, 2025, 2026].map((year, offset) => ({
        year,
        average_release_year: 2005 - index * offset * 3,
        films: 300 - offset * 40,
      }));
    });
    return json(route, {
      profiles: series,
      caveat: 'Average release year of what was watched, by year of watching. Films with no release year are excluded rather than dated to the present, so a year with few enriched films carries a thin average.',
    });
  }
  if (path === '/api/people/pair-blind-spots') {
    return json(route, {
      films: [
        { title: 'Blind Spot Fixture', year: 1997, poster_url: null, letterboxd_url: null, raters: ['charlie', 'delta'], rater_count: 2, average_rating: 4.4 },
      ],
      count: 1,
      caveat: 'Rated at least 4.0 by 2 or more of the other tracked profiles, and logged by neither of the pair. 1 qualify.',
    });
  }
  if (path === '/api/people/reach') {
    const selected = url.searchParams.getAll('profiles');
    const chosen = selected.length ? selected : profiles.slice(0, 3).map((p) => p.username);
    return json(route, {
      profiles: chosen.map((username, index) => ({
        username, followers: 1_284 - index * 400, following: 312 - index * 40,
        ratio: Number(((1_284 - index * 400) / (312 - index * 40)).toFixed(3)),
      })),
      caveat: `${chosen.length} of ${chosen.length} selected profiles have had their header read. Both counts are Letterboxd's own and cover the whole site, not the monitored set — a profile with no reading has null on both, which is not the same as zero.`,
    });
  }
  if (path === '/api/people/rename-resilience') {
    const selected = url.searchParams.getAll('profiles');
    const chosen = selected.length ? selected : profiles.slice(0, 3).map((p) => p.username);
    return json(route, {
      profiles: chosen.map((username, index) => ({
        username,
        member_id: index === chosen.length - 1 ? null : 1_000_000 + index,
        survives_rename: index !== chosen.length - 1,
      })),
      resilient: chosen.slice(0, -1),
      fragile: chosen.slice(-1),
      caveat: `${chosen.length - 1} of ${chosen.length} selected profiles carry the member id a rename can preserve for identity validation after an explicit trusted rename. The previous username is not retained: the row is updated, not versioned, so this panel reports rename resilience rather than listing renames nobody recorded.`,
    });
  }
  if (path.startsWith('/api/films/') || path.startsWith('/api/tonight/') || path.startsWith('/api/data-health/')) {
    const coverage = { films: 4_187, enriched: 3_643, ratio: 0.8701 };
    const cap =
      'Read over the 3,643 of 4,187 distinct films that carry TMDB metadata (87%). Unmatched films are excluded rather than counted as an empty value.';
    const selected = url.searchParams.getAll('profiles');
    const chosen = selected.length ? selected : profiles.slice(0, 3).map((p) => p.username);

    switch (path) {
      case '/api/films/keywords':
        return json(route, {
          keywords: [
            { keyword: 'grief', films: 172, share: 0.041 },
            { keyword: 'one location', films: 143, share: 0.034 },
            { keyword: 'unreliable narrator', films: 121, share: 0.029 },
          ],
          coverage,
          caveat: `${cap} Share is against the enriched library, so anything above roughly 4% is a real preference rather than a long tail.`,
        });
      case '/api/films/runtime':
        return json(route, {
          bands: [
            { label: 'under 90', watched: 412, queued: 96, ratio: 4.29 },
            { label: '90–110', watched: 1_486, queued: 341, ratio: 4.36 },
            { label: '110–130', watched: 1_204, queued: 388, ratio: 3.1 },
            { label: '130–150', watched: 618, queued: 297, ratio: 2.08 },
            // Nothing queued over 150, so there is no ratio rather than a
            // ratio of zero.
            { label: 'over 150', watched: 219, queued: 0, ratio: null },
          ],
          coverage,
          caveat: cap,
        });
      case '/api/films/atlas':
        return json(route, {
          countries: [
            { country: 'United States', films: 1_842 },
            { country: 'United Kingdom', films: 486 },
            { country: 'France', films: 361 },
          ],
          distinct_countries: 48,
          subtitled_share: 0.31,
          coverage,
          caveat: cap,
        });
      case '/api/films/filmographies':
        return json(route, {
          directors: [
            { director: 'Hirokazu Kore-eda', films: 11, titles: ['Shoplifters', 'Still Walking'], average_rating: 4.2 },
            { director: 'Chantal Akerman', films: 4, titles: ['Jeanne Dielman'], average_rating: null },
          ],
          count: 2,
          coverage,
          caveat: `${cap} Films held, never a percentage of a filmography: TMDB does not give a director's total in the film payload, so a denominator would be a guess.`,
        });
      case '/api/films/collections':
        return json(route, {
          series: [
            { name: 'Before trilogy', films: 3, average_rating: 4.5 },
            { name: 'Apu trilogy', films: 2, average_rating: null },
          ],
          count: 2,
          coverage,
          caveat: `${cap} A count of films held, not a completion score: TMDB's collection size is not in the film payload. Singles are excluded.`,
        });
      case '/api/films/liked-vs-rated':
        return json(route, {
          quadrants: [
            { tag: 'HEART + HIGH SCORE', films: 1_284, share: 0.31, note: 'Agreement between the two instruments. The unremarkable corner.' },
            { tag: 'HEART, NO HIGH SCORE', films: 196, share: 0.05, note: 'Loved it, would not rank it. Comfort watches and childhood films.' },
            { tag: 'HIGH SCORE, NO HEART', films: 612, share: 0.15, note: 'Admired, not loved. The most revealing corner in the panel.' },
            { tag: 'NEITHER', films: 2_095, share: 0.49, note: 'Watched and moved on.' },
          ],
          total: 4_187,
          caveat:
            'A high score is four stars or more. An unrated film has no score, so it lands in "neither" alongside films that were actually rated low — the two are not the same, and People › Watched but never rated separates them.',
        });
      case '/api/films/decade-divergence':
        return json(route, {
          decades: [
            { decade: '1970s', delta: -0.58, films: 196 },
            { decade: '1990s', delta: 0.09, films: 388 },
            { decade: '2010s', delta: 0.31, films: 1_184 },
          ],
          measured: 1_768,
          caveat:
            'Measured over 1,768 rated films that carry Letterboxd\'s own crowd average. Decades with fewer than five such films are dropped rather than shown as a lean built from two opinions.',
        });
      case '/api/films/queue-age':
        return json(route, {
          films: [
            { title: 'Sátántangó', year: 1994, poster_url: null, username: chosen[0], added_date: '2019-03-04' },
            { title: 'Shoah', year: 1985, poster_url: null, username: chosen[0], added_date: '2019-08-02' },
          ],
          dated: 1_204,
          total: 1_619,
          distinct_queued: 1_402,
          rated_by_selection: 655,
          profiles_with_added_dates: chosen.slice(0, 2),
          caveat:
            '2 of 3 selected profiles carry an added date, so 1,204 of 1,619 queued entries can be aged at all. The rest are excluded rather than guessed at.',
        });
      case '/api/films/language-ladder':
        return json(route, {
          years: [
            { year: 2023, watches: 400, non_english: 136, share: 0.34 },
            { year: 2024, watches: 420, non_english: 164, share: 0.39 },
            { year: 2025, watches: 380, non_english: 163, share: 0.43 },
          ],
          caveat:
            'Measured over 1,200 dated watches whose film carries an original language. Years with fewer than ten such watches are dropped rather than shown as a share built from a handful.',
        });
      case '/api/films/metadata-gaps':
        return json(route, {
          films: [
            { title: 'Sinners', year: 2025, poster_url: null, profiles: 4, missing: ['poster', 'runtime', 'genres'] },
            { title: 'La Chimera', year: 2023, poster_url: null, profiles: 3, missing: ['poster'] },
          ],
          count: 544,
          coverage,
          caveat:
            '544 distinct films carry no enrichment at all. Ordered by how many profiles hold each one rather than alphabetically, because that is what decides how often a blank appears on screen.',
        });
      case '/api/films/match-rate':
        return json(route, {
          films: 4_187,
          enriched: 3_643,
          with_tmdb_id: 3_755,
          ratio: 0.8701,
          reasons: [
            { reason: 'Matched to a TMDB id and enriched', films: 3_643 },
            { reason: 'Matched to a TMDB id, enrichment not fetched yet', films: 112 },
            { reason: 'No confident title and year match', films: 432 },
          ],
          caveat:
            'Taste breakdown, runtime appetite, countries, keywords and availability all read the enrichment cache. Whatever this number is, it is their maximum — and every one of those panels states it rather than presenting a partial answer as a whole one.',
        });

      case '/api/tonight/blind-spot-favourites':
        return json(route, {
          films: [
            { title: 'Yi Yi', year: 2000, poster_url: null, letterboxd_url: null, username: chosen[0], rating: 5, unseen_by: 2 },
          ],
          count: 1,
          caveat:
            '1 films rated 4.5 or higher by exactly one of the 3 selected profiles and logged by none of the others. An unrated film cannot qualify, however much somebody liked it.',
        });
      case '/api/tonight/list-progress':
        return json(route, {
          lists: [
            { name: 'Letterboxd Top 250', total: 250, seen: 184, share: 0.736, contributors: 3 },
            { name: 'Every Kore-eda', total: 16, seen: 11, share: 0.6875, contributors: 2 },
          ],
          count: 2,
          caveat:
            '2 lists are readable for this selection. A private list cannot be counted at all, so an absent list is not a list nobody has started.',
        });
      case '/api/tonight/list-only-films':
        return json(route, {
          films: [
            { title: 'Jeanne Dielman', year: 1975, poster_url: null, letterboxd_url: null, lists: 4, queued: true },
          ],
          count: 1,
          caveat:
            'On 2 or more readable lists and logged by nobody in the selection. A film on one list is not yet a canonical blind spot, so it is left out.',
        });
      case '/api/tonight/list-cadence':
        return json(route, {
          profiles: chosen.map((username, index) => {
            const lists = index === 2 ? 0 : Math.max(14 - index * 5, 1);
            return {
              username,
              lists,
              // The first profile holds private lists from an export, which is
              // the case that made this panel contradict the three above it.
              public_lists: index === 0 ? lists - 2 : lists,
              last_edit_days: index === 2 ? null : 3 + index * 120,
              read: index === 2 ? 'Never made one' : index === 0 ? 'Actively curating' : 'Collector, not curator',
            };
          }),
          private_lists: 2,
          caveat:
            'Edit dates come from the list surface, which is read on its own schedule. A list we have never re-read looks stale here even if it changed yesterday. 2 of these are private and appear in no other panel on this tab: an account export carries them, a public page never would.',
        });
      case '/api/tonight/availability':
        return json(route, {
          films: [
            {
              title: 'Drive My Car', year: 2021, poster_url: null, letterboxd_url: null,
              usernames: chosen.slice(0, 2), wanted_by: 2, providers: ['MUBI'],
              checked_at: '2026-08-03T12:00:00Z',
            },
          ],
          region: url.searchParams.get('region') ?? 'IN',
          region_read: true,
          regions: [
            { region: 'IN', films: 800, checked_at: '2026-08-03T12:00:00Z', days_ago: 0, stale: false },
            { region: 'GB', films: 90, checked_at: '2026-07-15T12:00:00Z', days_ago: 19, stale: true },
          ],
          caveat:
            '1 queued films are carried by a subscription service in IN as of the last reading. There is no countdown here on purpose: the provider feed publishes what carries a film today and nothing about when that stops, so a "days left" figure would be invented rather than read.',
        });

      case '/api/data-health/film-intake':
        return json(route, { configuration: 'enabled', counts: { pending: 0, review: 0, verified: 0 }, films: [] });
      case '/api/data-health/ledger':
        return json(route, {
          surfaces: [
            { surface: 'Diary', dataset: 'films', profiles_covered: 3, profiles_selected: 3, rows: 19_043, authoritative_profiles: 3, last_run: '2026-08-03T08:00:00Z', result: 'Complete for 3 of 3' },
            { surface: 'Likes · comments', dataset: 'likes', profiles_covered: 0, profiles_selected: 3, rows: 0, authoritative_profiles: 0, last_run: null, result: 'Never read for any selected profile' },
          ],
          caveat:
            'Each surface reports the most recent completed run that carried it, which is not always the profile’s latest run — a refresh that skips a surface does not unread it. A surface with no row was never read for anybody in this selection, which is different from being read and coming back empty, and the two must not look alike.',
        });
      case '/api/data-health/feeds':
        return json(route, {
          feeds: [
            { username: chosen[0], next_poll_at: '2026-08-03T20:00:00Z', last_success_at: '2026-08-03T08:00:00Z', consecutive_failures: 4, last_http_status: 429, requires_full_sync: false, why: '4 consecutive failures — backing off after HTTP 429', tone: 'bad' },
            { username: chosen[1] ?? chosen[0], next_poll_at: '2026-08-04T02:00:00Z', last_success_at: '2026-08-03T08:00:00Z', consecutive_failures: 0, last_http_status: 200, requires_full_sync: false, why: 'Nothing wrong — normal schedule', tone: 'ok' },
          ],
          without_feed: [],
          caveat: '2 of 3 selected profiles have an incremental feed. The rest are refreshed on demand only, so they have no backoff state rather than a healthy one.',
        });
      case '/api/data-health/importers':
        return json(route, {
          profiles: chosen.map((username, index) => ({
            username,
            importer_version: index === 2 ? 'v3' : 'v5',
            is_current: index !== 2,
            missing: index === 2 ? 'Read by an older importer — fields it never collected are marked, not faked' : 'Up to date',
          })),
          current_version: 'v5',
          caveat: 'Current importer: v5. A profile read by an older one is not wrong, it is thinner — and the panels that depend on what it skipped say so rather than showing a zero.',
        });
      case '/api/data-health/counts':
        return json(route, {
          profiles: [
            { username: chosen[0], theirs: 2_184, ours: 2_184, gap: 0 },
            { username: chosen[1] ?? 'bravo', theirs: 1_412, ours: 1_268, gap: 144 },
            // Never read is not zero: printing 0 would claim we had checked.
            { username: chosen[2] ?? 'charlie', theirs: null, ours: 904, gap: null },
          ],
          total_gap: 144,
          caveat:
            '144 films across the selection that Letterboxd reports and we do not hold. Mostly private diary entries and pages that stopped answering mid-read. A profile whose header was never fetched has no stated total, which is not a gap of zero.',
        });
      case '/api/data-health/private':
        return json(route, {
          profiles: [
            { username: chosen[1] ?? 'bravo', hidden: ['Watchlist is private — Letterboxd reports 512 entries we cannot read'] },
          ],
          caveat:
            "Inferred by comparing Letterboxd's own stated totals against what we hold. A surface with no stated total cannot be checked this way at all, so an absence here is not a guarantee that everything is public.",
        });
      case '/api/data-health/removed':
        return json(route, {
          removed: [
            { username: chosen[0], kind: 'film', rows: 14, noticed_at: '2026-08-02T00:00:00Z' },
            { username: chosen[1] ?? 'bravo', kind: 'review', rows: 3, noticed_at: '2026-08-02T00:00:00Z' },
          ],
          count: 2,
          caveat:
            'A row that stops appearing is marked with the date we noticed, never deleted. Two authoritative reads are needed before anything can appear here at all — a first import has nothing to compare against.',
        });
      case '/api/data-health/request-latency':
        return json(route, {
          runs: 30,
          median_seconds: 1_080,
          worst_seconds: 9_660,
          caveat:
            'Median of the last 30 completed runs, so the estimate is measured rather than promised. A large diary dominates: the worst case is a big profile read at a rate that does not trip the feed.',
        });
      case '/api/data-health/freshness':
        return json(route, {
          profiles: chosen.map((username, index) => ({
            username,
            last_read_at: '2026-08-03T08:00:00Z',
            hours_ago: 6 + index * 30,
            watch_events: 2_184 - index * 300,
            // One profile whose header has never been read: the panel used to
            // print a confident 0 for it, beside its own watch count.
            films_held: index === 1 ? null : 1_200 - index * 37,
          })),
          caveat:
            "Read time comes from the latest completed sync, falling back to the profile's own last-scraped stamp. A profile with neither has never been read at all. 1 of these carry no film total: that figure comes from the profile header, and a header nobody has read holds no number rather than a zero.",
        });
      case '/api/data-health/lost':
        return json(route, {
          entries: [
            { entry_type: 'diary', lost_kind: 'deleted', rows: 284, oldest: '2016-03-01', profiles: chosen.slice(0, 2) },
            { entry_type: 'review', lost_kind: 'orphaned', rows: 61, oldest: '2017-08-01', profiles: chosen.slice(0, 1) },
          ],
          profiles_with_exports: chosen.slice(0, 2),
          profiles_selected: chosen.length,
          caveat:
            'Held for 2 of 3 selected profiles. This is the only part of the product that can show somebody their own deleted past, and it exists solely because they handed over an export.',
        });
      case '/api/data-health/lost-lists':
        return json(route, {
          films: [
            { title: 'Kaili Blues', year: 2015, poster_url: null, list_name: '2023 ranked', username: chosen[0], position: 3, removed_at: '2026-07-01T00:00:00Z' },
          ],
          count: 1,
          caveat:
            '1 films held from lists that have since disappeared. The list is gone from Letterboxd; the ordering it carried is not, because nothing here is deleted.',
        });
      default:
        break;
    }
  }
  if (path === '/api/activity/marathons') {
    // Two real marathon days plus one day set aside as an import artifact, so
    // the caveat has something honest to report rather than a fixed sentence.
    return json(route, {
      marathons: [
        {
          date: '2026-07-26',
          username: profiles[1].username,
          films: 4,
          runtime_minutes: 431,
          titles: ['Fixture Film', 'Second Fixture', 'Third Fixture', 'Fourth Fixture'],
        },
        {
          date: '2026-07-12',
          username: profiles[0].username,
          films: 3,
          runtime_minutes: 322,
          titles: ['Dekalog One', 'Dekalog Two', 'Dekalog Three'],
        },
      ],
      count: 2,
      import_artifact_days: 1,
      caveat:
        '2 days across the selection with 3 or more films logged by one person. 1 further day held more film than a day holds and was set aside as an import artifact rather than counted.',
    });
  }
  if (path === '/api/activity/weekday') {
    const counts = [1_642, 1_518, 1_721, 1_893, 3_104, 4_812, 4_353];
    const total = counts.reduce((sum, value) => sum + value, 0);
    return json(route, {
      days: ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'].map(
        (label, index) => ({
          label,
          watches: counts[index],
          share: Number((counts[index] / total).toFixed(4)),
        }),
      ),
      total,
      undated: 116,
      caveat:
        'Diary entries carry a date but no clock, so weekday is as fine-grained as time gets. 116 undated entries are excluded rather than placed on a guessed day.',
    });
  }
  if (path === '/api/activity/season') {
    const counts = [1_418, 1_284, 1_861, 1_642, 1_391, 1_204, 1_338, 1_241, 1_587, 2_094, 1_512, 981];
    const labels = ['J', 'F', 'M', 'A', 'M', 'J', 'J', 'A', 'S', 'O', 'N', 'D'];
    const names = [
      'January', 'February', 'March', 'April', 'May', 'June',
      'July', 'August', 'September', 'October', 'November', 'December',
    ];
    const total = counts.reduce((sum, value) => sum + value, 0);
    return json(route, {
      months: counts.map((watches, index) => ({
        label: labels[index],
        name: names[index],
        watches,
        share: Number((watches / total).toFixed(4)),
      })),
      total,
      years_covered: 8,
      busiest: 'October',
      quietest: 'December',
      caveat:
        'Folded from 8 years of dated watches. A month that looks quiet here is a habit, not a bad month — the years are stacked.',
    });
  }
  if (path === '/api/activity/logging-lag') {
    const buckets = [
      { label: 'Same day', events: 8_412 },
      { label: 'Next day', events: 3_184 },
      { label: '2–7 days', events: 2_461 },
      { label: '1–4 weeks', events: 1_204 },
      { label: 'Over a month', events: 618 },
    ];
    const measured = buckets.reduce((sum, bucket) => sum + bucket.events, 0);
    return json(route, {
      buckets: buckets.map((bucket) => ({
        ...bucket,
        share: Number((bucket.events / measured).toFixed(4)),
      })),
      measured,
      total: 19_043,
      caveat:
        '15,879 of 19,043 dated watches carry a log date. Log dates come from the official export only — public pages never publish one, so scraped-only profiles cannot appear here at all.',
    });
  }
  if (path === '/api/insights/first-watch-order') {
    const selected = url.searchParams.getAll('profiles');
    const chosen = selected.length ? selected : profiles.slice(0, 5).map((p) => p.username);
    return json(route, {
      profiles: chosen.map((username, index) => ({
        username,
        firsts: 147 - index * 24,
        comparable: 241 - index * 20,
        share: Number(((147 - index * 24) / (241 - index * 20)).toFixed(4)),
      })),
      undated_pairs: 312,
      caveat:
        '312 shared-film pairings have no first-watch date on one or both sides and are excluded rather than assumed late. That is why the shares below do not sum to anything meaningful.',
    });
  }
  if (path === '/api/insights/shared-firsts') {
    const selected = url.searchParams.getAll('profiles');
    const chosen = selected.length ? selected : profiles.slice(0, 2).map((p) => p.username);
    return json(route, {
      shared_firsts: [
        {
          title: 'Fixture Film',
          year: 2024,
          poster_url: null,
          date: '2026-03-14',
          usernames: chosen.slice(0, 2),
        },
        {
          title: 'Second Fixture',
          year: 2023,
          poster_url: null,
          date: '2025-11-02',
          usernames: chosen.slice(0, 2),
        },
      ],
      count: 2,
      profiles_with_first_watch_dates: chosen.slice(0, 3),
      profiles_selected: chosen.length,
      caveat: `Needs a first-watch date on both sides, so this only fires for the ${Math.min(3, chosen.length)} of ${chosen.length} selected profiles that have one. 2 qualifying films in total.`,
    });
  }
  if (path === '/api/spy-signals') {
    const selected = url.searchParams.getAll('profiles');
    return json(route, {
      selected_profiles: selected.length > 0 ? selected : profiles.map((profile) => profile.username),
      gap_days: Number(url.searchParams.get('gap_days') ?? 1),
      group_signals: groupSignals,
    });
  }
  if (path === '/api/rewatch-echoes') {
    return json(route, {
      selected_profiles: url.searchParams.getAll('profiles'),
      gap_days: Number(url.searchParams.get('gap_days') ?? 1),
      coverage: readyCoverage,
      summary: {
        echoes: 1,
        movies: 1,
        same_day: 0,
        within_gap: 1,
        first_known_plus_rewatch: 1,
        rewatch_plus_rewatch: 0,
        date_coverage_ratio: 1,
      },
      follow_graph: {
        gap_events: 3,
        follow_backed_gap_events: 1,
        coincidental_gap_events: 1,
        undetermined_gap_events: 1,
        same_day_events: 0,
        profiles_with_social_sync: ['alpha'],
        social_sync_coverage_ratio: 0.5,
        warnings: [
          'A follow edge is an observed social link, not evidence that one member\'s watch caused another\'s.',
          '1 of 2 selected profiles have an authoritative following/followers import; pairs without one stay undetermined rather than counting as unconnected.',
        ],
      },
      echoes: [
        {
          echo_id: 'echo0000fixture1',
          movie: {
            movie_id: 4_242,
            tmdb_id: null,
            letterboxd_slug: 'echoed-fixture-film',
            letterboxd_url: 'https://letterboxd.com/film/echoed-fixture-film/',
            title: 'Echoed Fixture Film',
            year: 2022,
            poster_url: null,
          },
          pattern: 'first_known_plus_rewatch',
          timing: 'within_gap',
          start_date: '2026-07-26',
          end_date: '2026-07-27',
          day_gap: 1,
          participants: [
            {
              username: 'alpha',
              rating: 4,
              watched_date: '2026-07-26',
              is_rewatch: true,
              liked: true,
              watch_kind: 'rewatch',
              classification_basis: 'letterboxd_rewatch_flag',
              timing_role: 'leader',
            },
            {
              username: 'bravo',
              rating: 3.5,
              watched_date: '2026-07-27',
              is_rewatch: false,
              liked: false,
              watch_kind: 'first_known_watch',
              classification_basis: 'earliest_observed_unmarked_event',
              timing_role: 'follower',
            },
          ],
          follow_relationship: followRelationship,
          follows_earlier_watcher: true,
          follow_backed: true,
        },
      ],
    });
  }
  if (path === '/api/public-lists') {
    const selected = url.searchParams.getAll('profiles');
    const chosen = selected.length ? selected : profiles.slice(0, 2).map((p) => p.username);
    return json(route, {
      selected_profiles: chosen,
      summary: { available_lists: 2, total_movie_items: 266 },
      lists: [
        { id: 1, name: 'Letterboxd Top 250', owner: chosen[0], movie_count: 250, is_ranked: true },
        { id: 2, name: 'Every Kore-eda', owner: chosen[1] ?? chosen[0], movie_count: 16, is_ranked: false },
      ],
    });
  }
  if (path === '/api/data-coverage') return json(route, dataCoverage);
  if (path === '/api/pair-dossier') return json(route, pairDossier);
  if (path === '/api/watch-provider-regions') {
    return json(route, {
      default_region: 'ALL',
      worldwide_region: 'ALL',
      regions: [
        { code: 'DE', movie_count: 100 },
        { code: 'GB', movie_count: 90 },
        { code: 'IN', movie_count: 80 },
        { code: 'US', movie_count: 110 },
      ],
    });
  }
  if (path === '/api/watch-together') return json(route, watchTogether);

  // Single-profile taste panel on Analysis; contract-shaped so the page
  // renders without console noise.
  if (path === '/api/taste-dna') {
    return json(route, {
      selected_profiles: [profiles[0].username],
      dimensions: {
        genre: [
          {
            id: 'genre:drama',
            label: 'Drama',
            dimension: 'genre',
            group_score: 78,
            sample_size: 42,
            average_rating: 3.9,
            like_rate: 0.3,
            watch_share: 1,
            per_profile: [
              // `sample_size` is films watched, `rated_sample_size` films rated; they
              // differ in real data and the score is built from the latter.
              { username: profiles[0].username, score: 78, sample_size: 42, rated_sample_size: 35, average_rating: 3.9 },
            ],
            top_movies: [],
          },
        ],
      },
      // The real endpoint always returns this block, and the panel reads
      // `summary.similarity_score` unguarded. Omitting it here threw
      // "Cannot read properties of undefined" and took the whole tab down,
      // which is why nothing under it was ever exercised.
      summary: {
        similarity_score: 72.5,
        // Most of that 72.5 is agreement with Letterboxd, not with each other.
        crowd_adjusted_similarity: 52.5,
        crowd_adjusted_films: 454,
        shared_rated_titles: 35,
        metadata_coverage_ratio: 0.92,
        tmdb_status: 'connected',
      },
      shared_signature: [
        {
          id: 'genre:music',
          label: 'Music',
          dimension: 'genre' as const,
          group_score: 77,
          sample_size: 57,
          average_rating: 3.46,
          like_rate: 0.333,
          watch_share: 1,
          per_profile: [],
          top_movies: [],
        },
        {
          id: 'genre:animation',
          label: 'Animation',
          dimension: 'genre' as const,
          group_score: 74,
          sample_size: 312,
          average_rating: 3.44,
          like_rate: 0.131,
          watch_share: 1,
          per_profile: [],
          top_movies: [],
        },
      ],
      contrasts: [],
      // Carries entries on purpose. The backend returned a hard-coded empty
      // list from the first commit, and because the fixture omitted the field
      // too, nothing ever noticed the panel was permanently blank.
      semantic_neighbors: [
        {
          movie: { movie_id: 501, title: 'Decision to Leave', release_year: 2022, poster_url: null },
          reason: 'Both watched a Park Chan-wook film',
          watched_by: [profiles[0].username, profiles[1].username],
          day_gap: 2,
        },
        {
          movie: { movie_id: 502, title: 'Fallen Angels', release_year: 1995, poster_url: null },
          reason: 'Both watched a Wong Kar-Wai film',
          watched_by: [profiles[1].username, profiles[0].username],
          day_gap: 3,
        },
      ],
      coverage: { status: 'ready', score: 100, blockers: [], warnings: [] },
    });
  }

  // Social graph. The mutuals fixture carries real edges: an empty graph
  // renders "no follow connections" and leaves every node, the ego view and the
  // deep-dive hand-off untestable, which is how a blank-on-back regression
  // reached production unnoticed.
  if (path === '/api/follow-graph/suggestions') {
    return json(route, { suggestions: [], monitored_profiles: profiles.length });
  }
  if (path === '/api/follow-graph/mutuals') {
    return json(route, followMutuals);
  }
  {
    // Patron-only stats, computed for everyone. Contract-shaped so the
    // Analysis panel renders (and its Letterboxd comparison fires) without
    // console noise from an unmocked request.
    const statsMatch = path.match(/^\/api\/profiles\/([^/]+)\/stats$/);
    if (statsMatch) {
      return json(route, { ...profileStats, username: decodeURIComponent(statsMatch[1]) });
    }
  }
  {
    // Rating comparison against the tracked circle. Contract-shaped so the
    // Analysis panel renders instead of 404-ing into a console error.
    const comparisonMatch = path.match(/^\/api\/profiles\/([^/]+)\/rating-comparison$/);
    if (comparisonMatch) {
      return json(route, {
        ...ratingComparison,
        username: decodeURIComponent(comparisonMatch[1]),
      });
    }
  }
  {
    // The unwatched watchlist ranked by the circle, and how mainstream the
    // rated library is. Both are Analysis panels, so an unmocked request would
    // 404 into the smoke suite's console-error assertion.
    const watchlistMatch = path.match(/^\/api\/profiles\/([^/]+)\/watchlist-insights$/);
    if (watchlistMatch) {
      return json(route, {
        ...watchlistInsights,
        username: decodeURIComponent(watchlistMatch[1]),
      });
    }
    const obscurityMatch = path.match(/^\/api\/profiles\/([^/]+)\/obscurity$/);
    if (obscurityMatch) {
      return json(route, { ...obscurity, username: decodeURIComponent(obscurityMatch[1]) });
    }
  }
  {
    const archiveMatch = path.match(/^\/api\/profiles\/([^/]+)\/archive$/);
    if (archiveMatch) {
      return json(route, {
        username: decodeURIComponent(archiveMatch[1]),
        liked_reviews: [
          {
            // watched is the SERVER's verdict against the whole library —
            // false here so the liked-but-unseen panel stays exercised.
            target_url: 'https://letterboxd.com/carol/film/liked-fixture-film/',
            liked_date: '2026-06-10',
            author: 'carol',
            film_slug: 'liked-fixture-film',
            watched: false,
          },
          {
            target_url: 'https://letterboxd.com/carol/film/watched-fixture-film/',
            liked_date: '2026-06-11',
            author: 'carol',
            film_slug: 'watched-fixture-film',
            watched: true,
          },
        ],
        liked_lists: [],
        // One author resolved and one like that never resolved: the panel must
        // rank the first and say the second was left out rather than pooled.
        liked_authors: [{ username: 'carol', likes: 2, unresolved_likes: 1 }],
        comments: [],
        lost_entries: [
          {
            lost_kind: 'deleted',
            entry_type: 'review',
            title: 'A Film Letterboxd Forgot',
            release_year: 1998,
            source_url: null,
            entry_date: '2019-04-02',
            watched_date: '2019-04-01',
            rating: 4,
            body_text: 'The projector broke twice and it was still the best night of that year.',
          },
          // A deleted diary row carries no text; the panel must say so rather
          // than render an empty cell that reads as text we failed to keep.
          {
            lost_kind: 'orphaned',
            entry_type: 'diary',
            title: 'An Orphaned Entry',
            release_year: null,
            source_url: null,
            entry_date: '2020-01-05',
            watched_date: null,
            rating: null,
            body_text: null,
          },
        ],
        totals: { liked_reviews: 2, liked_lists: 0, comments: 0, lost_entries: 2 },
        truncated: { liked_reviews: false, liked_lists: false, comments: false, lost_entries: false },
      });
    }
  }
  {
    const followGraphMatch = path.match(/^\/api\/profiles\/([^/]+)\/follow-graph$/);
    if (followGraphMatch) {
      const subject = decodeURIComponent(followGraphMatch[1]).toLowerCase();
      const tracked = new Set(profiles.map((profile) => profile.username.toLowerCase()));
      const edges: Array<Record<string, unknown>> = [];
      let position = 0;
      FOLLOW_PAIRS.forEach(([a, b, aFollowsB, bFollowsA]) => {
        const push = (counterpart: string, direction: 'following' | 'follower') => {
          position += 1;
          edges.push({
            direction,
            counterpart_username: counterpart,
            counterpart_display_name: null,
            counterpart_avatar_url: null,
            counterpart_profile_url: `https://letterboxd.com/${counterpart}/`,
            position,
            is_imported_profile: tracked.has(counterpart),
            counterpart_profile_id: tracked.has(counterpart) ? position : null,
            removed_at: null,
          });
        };
        if (a === subject && aFollowsB) push(b, 'following');
        if (a === subject && bFollowsA) push(b, 'follower');
        if (b === subject && bFollowsA) push(a, 'following');
        if (b === subject && aFollowsB) push(a, 'follower');
      });
      // One account the group orbits that was never synced, and one edge that
      // disappeared between reads -- both are states the panels must render.
      edges.push({
        direction: 'following',
        counterpart_username: 'filmnoirfan',
        counterpart_display_name: null,
        counterpart_avatar_url: null,
        counterpart_profile_url: 'https://letterboxd.com/filmnoirfan/',
        position: position + 1,
        is_imported_profile: false,
        counterpart_profile_id: null,
        removed_at: null,
      });
      edges.push({
        direction: 'following',
        counterpart_username: 'oldaccount',
        counterpart_display_name: null,
        counterpart_avatar_url: null,
        counterpart_profile_url: 'https://letterboxd.com/oldaccount/',
        position: position + 2,
        is_imported_profile: false,
        counterpart_profile_id: null,
        removed_at: '2026-08-02T00:00:00Z',
      });
      const search = (url.searchParams.get('counterpart') ?? '').toLowerCase();
      const removed = url.searchParams.get('only_removed') === 'true';
      const matching = edges.filter(edge => Boolean(edge.removed_at) === removed
        && String(edge.counterpart_username).toLowerCase().includes(search));
      const offset = Number(url.searchParams.get('offset') ?? 0);
      const limit = Number(url.searchParams.get('limit') ?? 100);
      return json(route, {
        username: decodeURIComponent(followGraphMatch[1]),
        following_count: 268,
        followers_count: 741,
        edges: matching.slice(offset, offset + limit),
        total: matching.length,
      });
    }
  }

  if (path === '/api/taste-timeline') {
    return json(route, tasteTimeline);
  }

  if (path === '/api/signal-calendar') {
    // The window ends on the pair's own most recent overlap, not on today —
    // the grid is anchored to `to`, so a fixed past date here is what proves
    // the panel is not silently drawing eight empty weeks up to now.
    const buckets = [
      { date: '2026-07-04', signal_count: 2 },
      { date: '2026-07-05', signal_count: 4 },
      { date: '2026-07-11', signal_count: 1 },
      { date: '2026-07-18', signal_count: 3 },
      { date: '2026-07-19', signal_count: 5 },
      { date: '2026-07-26', signal_count: 2 },
    ].map((bucket) => ({
      ...bucket,
      pair_hits: bucket.signal_count,
      distinct_profiles: 2,
      intensity: bucket.signal_count / 5,
    }));
    return json(route, {
      selected_profiles: url.searchParams.getAll('profiles'),
      gap_days: Number(url.searchParams.get('gap_days') ?? 1),
      from: '2026-06-01',
      to: '2026-07-26',
      coverage: { status: 'ready', score: 92, blockers: [], warnings: [] },
      buckets,
      events: [],
      monthly_summary: [
        { month: '2026-06', signal_count: 4, pair_hits: 4 },
        { month: '2026-07', signal_count: 13, pair_hits: 13 },
      ],
    });
  }

  return route.fulfill({
    status: 404,
    contentType: 'application/json',
    body: JSON.stringify({ detail: `No e2e fixture for ${path}` }),
  });
}

export async function installApiMocks(
  page: Page,
  options: {
    authenticated?: boolean;
    isAdmin?: boolean;
    profileCount?: number;
    letterboxdUsername?: string | null;
    primaryProfileStatus?: ApiFixtureState['currentUser']['primary_profile_status'];
  } = {},
) {
  const authenticated = options.authenticated ?? true;
  const isAdmin = options.isAdmin ?? false;
  const letterboxdUsername = options.letterboxdUsername === undefined
    ? 'letterboxd_user'
    : options.letterboxdUsername;

  if (authenticated) {
    await page.context().addCookies([{
      name: 'spyboxd-e2e-auth',
      value: '1',
      domain: 'localhost',
      path: '/',
    }]);
  }

  await page.addInitScript(({ signedIn, username }) => {
    const effectiveSignedIn = signedIn && document.cookie.split(';').some((cookie) => (
      cookie.trim() === 'spyboxd-e2e-auth=1'
    ));
    const user = effectiveSignedIn ? {
      id: 'user_e2e',
      firstName: 'E2E',
      lastName: 'User',
      fullName: 'E2E User',
      username,
      imageUrl: '',
      hasImage: false,
      organizationMemberships: [],
    } : null;
    const session = effectiveSignedIn ? {
      id: 'sess_e2e',
      status: 'active',
      user,
      factorVerificationAge: null,
      actor: null,
      lastActiveToken: { jwt: { claims: { sub: 'user_e2e', sid: 'sess_e2e', letterboxd_username: username } } },
      getToken: async () => 'e2e-token',
    } : null;
    const resources = {
      client: { sessions: session ? [session] : [] },
      session,
      user,
      organization: null,
    };
    const statusListeners = new Set<(status: string) => void>();
    const listeners = new Set<(state: typeof resources) => void>();
    const clerk = {
      loaded: true,
      status: 'ready',
      isSignedIn: effectiveSignedIn,
      client: resources.client,
      session: resources.session,
      user: resources.user,
      organization: resources.organization,
      __internal_lastEmittedResources: resources,
      __internal_updateProps: async () => undefined,
      addListener(listener: (state: typeof resources) => void, options?: { skipInitialEmit?: boolean }) {
        listeners.add(listener);
        if (!options?.skipInitialEmit) listener(clerk.__internal_lastEmittedResources);
        return () => { listeners.delete(listener); };
      },
      on(event: string, listener: (value: string) => void, options?: { notify?: boolean }) {
        if (event === 'status') {
          statusListeners.add(listener);
          if (options?.notify) queueMicrotask(() => listener('ready'));
        }
        return () => statusListeners.delete(listener);
      },
      off(event: string, listener: (value: string) => void) {
        if (event === 'status') statusListeners.delete(listener);
      },
      buildSignInUrl: () => '/sign-in',
      buildSignUpUrl: () => '/sign-up',
      buildAfterSignOutUrl: () => '/',
      openSignIn: () => undefined,
      load: async () => undefined,
      signOut: async (options?: { redirectUrl?: string }) => {
        document.cookie = 'spyboxd-e2e-auth=; Max-Age=0; Path=/; SameSite=Lax';
        document.cookie = 'spyboxd-e2e-auth=; Max-Age=0; Path=/; Domain=localhost; SameSite=Lax';
        window.location.assign(options?.redirectUrl ?? '/');
      },
      mountUserButton(node: HTMLElement) {
        const button = document.createElement('button');
        button.type = 'button';
        button.setAttribute('aria-label', 'Open user menu');
        button.textContent = 'EU';
        button.style.width = '36px';
        button.style.height = '36px';
        button.style.borderRadius = '9999px';
        button.style.background = '#ac4000';
        button.style.color = 'white';
        node.replaceChildren(button);
      },
      unmountUserButton(node: HTMLElement) {
        node.replaceChildren();
      },
      mountSignIn(node: HTMLElement) {
        const heading = document.createElement('h1');
        heading.textContent = 'Sign in';
        node.replaceChildren(heading);
      },
      unmountSignIn(node: HTMLElement) {
        node.replaceChildren();
      },
      mountSignUp(node: HTMLElement, mountProps?: { forceRedirectUrl?: string }) {
        if (mountProps?.forceRedirectUrl) {
          node.dataset.forceRedirectUrl = mountProps.forceRedirectUrl;
        }
        const wrapper = document.createElement('div');
        const heading = document.createElement('h2');
        heading.textContent = 'Create your account';
        const label = document.createElement('label');
        label.textContent = 'Letterboxd username';
        const input = document.createElement('input');
        input.name = 'username';
        input.required = true;
        input.minLength = 2;
        input.maxLength = 15;
        input.pattern = '[A-Za-z0-9_]{2,15}';
        label.append(input);
        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = 'Continue';
        wrapper.append(heading, label, button);
        node.replaceChildren(wrapper);
      },
      unmountSignUp(node: HTMLElement) {
        node.replaceChildren();
      },
    };
    // Another tab can end the session without a full page navigation.
    window.addEventListener('fixture:session-ended', () => {
      const signedOut = { client: { sessions: [] }, session: null, user: null, organization: null };
      Object.assign(clerk, signedOut, { isSignedIn: false, __internal_lastEmittedResources: signedOut });
      document.cookie = 'spyboxd-e2e-auth=; Max-Age=0; Path=/; SameSite=Lax';
      for (const listener of listeners) listener(signedOut);
    });
    Object.assign(globalThis, { Clerk: clerk });
  }, { signedIn: authenticated, username: letterboxdUsername ?? 'legacy_user' });

  const state: ApiFixtureState = {
    profiles: profiles.slice(0, options.profileCount ?? profiles.length).map((profile) => ({ ...profile })),
    currentUser: {
      user_id: 'user_e2e',
      is_admin: isAdmin,
      letterboxd_username: letterboxdUsername,
      primary_profile_status: options.primaryProfileStatus ?? (letterboxdUsername ? 'pending' : 'unconfigured'),
    },
    requests: [{
      id: 1,
      requester_user_id: 'user_e2e',
      requester_letterboxd_username: 'e2erequester',
      requested_username: 'queuedprofile',
      status: 'approved',
      note: 'Accepted for the next sync.',
      requested_at: '2026-07-29T10:00:00Z',
      updated_at: '2026-07-29T11:00:00Z',
      resolved_at: '2026-07-29T11:00:00Z',
      resolved_by_user_id: 'admin_e2e',
      profile: null,
    }],
  };
  await page.route('https://clerk.example.test/**', (route) => route.fulfill({ status: 204 }));
  await page.route(/^http:\/\/(?:127\.0\.0\.1|localhost):8000\/.*/, (route) => handleApiRoute(route, state, isAdmin));
  await page.route(MISSING_POSTER_URL, (route) => (
    route.fulfill({ status: 404, contentType: 'image/jpeg', body: '' })
  ));
  await page.route('https://www.themoviedb.org/**', (route) => (
    route.fulfill({
      status: 200,
      contentType: 'image/svg+xml',
      body: '<svg xmlns="http://www.w3.org/2000/svg" width="8" height="8"/>',
    })
  ));
}
