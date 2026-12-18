import type { PublicDashboardAnalytics } from '../../services/api';

type Totals = Pick<PublicDashboardAnalytics, 'system_stats' | 'rating_distribution'>;

export function libraryTotals({ system_stats: stats, rating_distribution }: Totals) {
  const library = stats.library;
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

export function LibraryNote({ data }: { data: Totals }) {
  const { system_stats: stats, rating_distribution: original } = data;
  const { library } = stats;
  if (!library) return <p className="spy-caveat">
    Film totals use title and year because the full set of film IDs isn’t available.
  </p>;
  const oldCount = Object.values(original).reduce((sum, n) => sum + n, 0);
  const buckets = Array.from({ length: 10 }, (_, i) => (5 - i * .5).toFixed(1));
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
