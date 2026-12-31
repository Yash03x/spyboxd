import type { PublicDashboardAnalytics } from '../../services/api';

type Totals = Pick<PublicDashboardAnalytics, 'system_stats' | 'rating_distribution'>;
const buckets = Array.from({ length: 10 }, (_, i) => (5 - i * .5).toFixed(1));

export function ratingSource(stats?: Totals['system_stats']) {
  if (stats?.mixed_library) return 'profile_films · older ratings';
  return stats?.library ? 'profile_films.rating' : 'ratings.rating';
}

export function libraryTotals({ system_stats: stats, rating_distribution }: Totals) {
  const library = stats.library ?? stats.mixed_library;
  const distribution = library?.rating_distribution ?? rating_distribution;
  const rated = Object.values(distribution).reduce((sum, n) => sum + n, 0);
  const average = library ? library.average_rating : stats.global_avg_rating;
  return {
    films: library?.films ?? stats.total_movies_tracked,
    average: rated && average != null ? average.toFixed(2) : '—',
    distribution,
    rated,
  };
}

/** Both dashboards use the same current-rating denominator and half-star scale. */
export function ratingBars({ distribution, rated }: ReturnType<typeof libraryTotals>) {
  if (!rated) return [];
  return buckets.filter(key => key in distribution).map(key => {
    const stars = Number(key);
    const count = distribution[key];
    const share = count / rated * 100;
    return {
      name: '★'.repeat(Math.floor(stars)) + (stars % 1 ? '½' : ''),
      accessibleName: `${stars} ${stars === 1 ? 'star' : 'stars'}`,
      weight: count,
      value: count.toLocaleString(),
      sub: share > 0 && share < .5 ? '<1%' : `${Math.round(share)}%`,
    };
  });
}

export function LibraryNote({ data }: { data: Totals }) {
  const { system_stats: stats, rating_distribution: original } = data;
  const library = stats.library ?? stats.mixed_library;
  if (stats.mixed_library) return <p className="spy-caveat">
    These totals include older records. Films without an ID or a unique link are grouped by title and year,
    so the film count is an estimate. Each profile contributes at most one rating per film.
  </p>;
  if (!library) return <p className="spy-caveat">
    Film totals use title and year because the full set of film IDs isn’t available.
  </p>;
  const oldCount = Object.values(original).reduce((sum, n) => sum + n, 0);
  const differs = buckets.some(key => (original[key] ?? 0) !== (library.rating_distribution[key] ?? 0));
  return <details className="spy-library-note">
    <summary>How films and ratings are counted</summary>
    <p>Each film ID counts once, even on a rewatch. Two films with the same title and year can have different IDs.
      Each profile contributes at most one current rating per film. Unrated films don’t affect the average.</p>
    <p>By title and year, the original records show {stats.total_movies_tracked.toLocaleString()} films and {oldCount.toLocaleString()} ratings{oldCount ? ` (${stats.global_avg_rating.toFixed(2)} average)` : ''}.
      The library also includes films found only in diaries.</p>
    {differs && <table>
      <caption>Ratings by source</caption>
      <thead><tr><th>Stars</th><th>Library</th><th>Original</th></tr></thead>
      <tbody>{buckets.map(key => <tr key={key}>
        <th scope="row">{key}</th>
        <td>{(library.rating_distribution[key] ?? 0).toLocaleString()}</td>
        <td>{(original[key] ?? 0).toLocaleString()}</td>
      </tr>)}</tbody>
    </table>}
  </details>;
}
