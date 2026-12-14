'use client';

import { useState } from 'react';
import type { ActivityData } from '../../../services/api';
import { formatDay } from '../dates';

function description(entry: ActivityData) {
  const month = formatDay(`${entry.month}-01`, { month: 'long', year: 'numeric' });
  const distinct = entry.unique_movies == null ? 'unique films unavailable' : `${entry.unique_movies} unique films`;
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

  return (
    <div className="spy-months">
      <div className="spy-month-key">
        <span>Distinct films</span><span>Additional watches</span>
      </div>
      <div className="spy-plot" role="group" aria-label="Monthly watches">
        <div className="spy-scale" aria-hidden>
          {[4, 3, 2, 1, 0].map((n) => <span key={n}>{step * n}</span>)}
        </div>
        {activity.map((entry) => (
          <button type="button" key={entry.month} aria-label={description(entry)}
            aria-pressed={entry === current} onClick={() => setSelected(entry === current ? undefined : entry.month)}>
            <span className="spy-column" data-partial={entry.is_partial}
              style={{ height: `${100 * entry.movies_watched / ceiling}%` }}>
              <span className="spy-value">{entry.movies_watched}</span>
              {entry.unique_movies != null && entry.movies_watched > 0 ? (
                <span className="spy-distinct" style={{ height: `${100 * entry.unique_movies / entry.movies_watched}%` }} />
              ) : null}
            </span>
            <span className="spy-month-name">{formatDay(`${entry.month}-01`, { month: 'short' })}</span>
          </button>
        ))}
      </div>
      <p className="spy-chart-note" role="status">
        {current ? description(current) : 'Total watches per month. Stripes mark the month in progress.'}
      </p>
    </div>
  );
}
