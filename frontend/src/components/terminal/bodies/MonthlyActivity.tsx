'use client';

import { useState } from 'react';
import type { ActivityData } from '../../../services/api';
import { formatDay } from '../dates';

// Older snapshots only have watches. Zero watches implies zero films, but a
// nonempty month without distinct IDs cannot supply a film count.
function distinctCount(entry: ActivityData) {
  if (!entry.movies_watched) return 0;
  const count = entry.unique_movies;
  return count != null && count > 0 && count <= entry.movies_watched ? count : null;
}

export function completedAverages(activity: ActivityData[]) {
  const complete = activity.filter(entry => !entry.is_partial);
  const months = complete.length;
  if (!months) return null;
  const films = complete.map(distinctCount);
  return {
    months,
    watchAverage: complete.reduce((total, entry) => total + entry.movies_watched, 0) / months,
    uniqueAverage: films.every(value => value != null)
      ? films.reduce((total, value) => total + value, 0) / months
      : null,
  };
}

function description(entry: ActivityData) {
  const month = formatDay(`${entry.month}-01`, { month: 'long', year: 'numeric' });
  const films = distinctCount(entry);
  const distinct = films == null ? 'unique films unavailable' : `${films} unique films`;
  return `${month}${entry.is_partial ? ', month to date' : ''}: ${entry.movies_watched} watch events; ${distinct}${entry.average_rating == null ? '' : `; average rating ${entry.average_rating}`}`;
}

/** One column = dated watches; its lower segment counts distinct movie IDs
 * in that month. Multiple people seeing one film do not imply a rewatch. */
export default function MonthlyActivity({ activity }: { activity: ActivityData[] }) {
  const [selected, setSelected] = useState<string>();
  const current = activity.find((entry) => entry.month === selected);
  const peak = Math.max(1, ...activity.map((entry) => entry.movies_watched));
  const step = Math.max(1, Math.ceil(peak / 4 / (peak > 40 ? 10 : 1)) * (peak > 40 ? 10 : 1));
  const ceiling = step * 4;
  if (!activity.length) return <p className="spy-blurb">No dated watches in this period.</p>;
  const hasSplit = activity.every(entry => distinctCount(entry) != null);

  return (
    <div className="spy-months">
      <div className="spy-month-key">
        {hasSplit ? <><span>Distinct films</span><span>Additional watches</span></> : <span>Total watches</span>}
      </div>
      <div className="spy-plot" role="group" aria-label="Monthly watches"
        style={{ marginLeft: `max(32px, ${String(ceiling).length + 1}ch)` }}>
        <div className="spy-scale" aria-hidden>
          {[4, 3, 2, 1, 0].map((n) => <span key={n}>{step * n}</span>)}
        </div>
        {activity.map((entry, index) => (
          <button type="button" key={entry.month} aria-label={description(entry)}
            onKeyDown={event => {
              const target = { ArrowLeft: index - 1, ArrowRight: index + 1, Home: 0, End: activity.length - 1 }[event.key];
              if (target == null) return;
              event.preventDefault();
              event.currentTarget.parentElement?.querySelectorAll('button')[target]?.focus();
            }}
            aria-pressed={entry === current} onClick={() => setSelected(entry === current ? undefined : entry.month)}>
            <span className="spy-column" data-partial={entry.is_partial} data-total={!hasSplit}
              style={{ height: `${100 * entry.movies_watched / ceiling}%` }}>
              <span className="spy-value" data-long={entry.movies_watched >= 1000}>{entry.movies_watched}</span>
              {hasSplit && entry.unique_movies != null && entry.movies_watched > 0 ? (
                <span className="spy-distinct" style={{ height: `${100 * entry.unique_movies / entry.movies_watched}%` }} />
              ) : null}
            </span>
            <span className="spy-month-name" aria-hidden>
              <span>{formatDay(`${entry.month}-01`, { month: 'short' })}</span>
              <span>{formatDay(`${entry.month}-01`, { month: 'narrow' })}</span>
            </span>
          </button>
        ))}
      </div>
      <p className="spy-chart-note" role="status">
        {current ? description(current) : 'Select a month for details. Stripes mark the month in progress.'}
      </p>
      <details className="spy-library-note">
        <summary>View monthly figures</summary>
        <table>
          <caption>Monthly activity</caption>
          <thead><tr><th>Month</th><th>Watches</th><th>Films</th><th>Avg. stars</th></tr></thead>
          <tbody>{activity.map(entry => (
            <tr key={entry.month}>
              <th scope="row">
                {formatDay(`${entry.month}-01`, { month: 'short', year: 'numeric' })}
                {entry.is_partial && ' to date'}
              </th>
              <td>{entry.movies_watched.toLocaleString()}</td>
              <td>{distinctCount(entry)?.toLocaleString() ?? '—'}</td>
              <td>{entry.average_rating?.toFixed(2) ?? '—'}</td>
            </tr>
          ))}</tbody>
        </table>
        <p>Films count once per month, even across profiles. A dash means the figure is unavailable.</p>
      </details>
    </div>
  );
}
