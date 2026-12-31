import type { ProfileAnalysis, RecentRating, RecentReview, RecentWatchEvent } from '../services/api';

type Activity = Pick<ProfileAnalysis, 'recent_ratings' | 'recent_reviews' | 'recent_watching_trend'>;
type Source = RecentWatchEvent | RecentRating | RecentReview;
const rank = { review: 3, rewatch: 2, rating: 1, watch: 0 };

/** One row per film and calendar day. Keep the most informative label and
 * carry a star across streams when a review doesn't include one. */
export function recentActivity(activity?: Activity) {
  type Entry = { kind: keyof typeof rank; what: string; when: string; star: number | null };
  const best = new Map<string, Entry>();
  function add(source: Source, kind: Entry['kind'], when: string | null) {
    if (!when) return;
    // Older analysis responses only supplied title and release year.
    const film = source.movie_id != null
      ? `movie:${source.movie_id}`
      : `legacy:${source.movie_title.trim().toLowerCase()}:${source.movie_year ?? ''}`;
    const key = `${film}@${when}`;
    const held = best.get(key);
    if (!held || rank[kind] > rank[held.kind]) {
      best.set(key, { kind, what: source.movie_title, when, star: source.rating ?? held?.star ?? null });
    } else if (held.star == null && source.rating != null) {
      held.star = source.rating;
    }
  }
  for (const watch of activity?.recent_watching_trend ?? []) {
    add(watch, watch.is_rewatch ? 'rewatch' : 'watch', watch.watched_date);
  }
  for (const review of activity?.recent_reviews ?? []) add(review, 'review', review.published_date);
  for (const rating of activity?.recent_ratings ?? []) {
    if (rating.rating != null) add(rating, 'rating', rating.watched_date);
  }
  return [...best.values()].sort((a, b) => b.when.localeCompare(a.when)).slice(0, 10);
}
