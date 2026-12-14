import type { WrappedYear } from '../../services/wrappedApi';
import { count, date, duration, signed } from './summary';
import styles from './Wrapped.module.css';

type Props = { y: WrappedYear; print?: boolean };

export function Calendar({ y, print }: Props) {
  const h = y.habits;
  return <div className={styles.sheet}>
    <h2>Calendar records</h2>
    {h.week && <p><strong>Best seven days:</strong> {h.week.watches} watches, {date(h.week.start)} – {date(h.week.end)}.</p>}
    {h.marathon && <p><strong>Screen marathon:</strong> {duration(h.marathon.minutes)} of known runtime on {date(h.marathon.date)}.</p>}
    {h.drought && <p><strong>Longest break:</strong> {h.drought.days} days between entries, {date(h.drought.start)} – {date(h.drought.end)}.</p>}
    {h.fastest && <p><strong>Quickest repeat:</strong> {h.fastest.film} · {h.fastest.days} days between logs by the same person ({date(h.fastest.start)} – {date(h.fastest.end)}).</p>}
    {h.swing && <p><strong>Biggest swing:</strong> {signed(h.swing.delta)} ★ in the daily mean, from {date(h.swing.start)} to the next active day, {date(h.swing.end)}.</p>}
    <p>{h.double} two-watch days · {h.triple} three-watch days · {h.week_streak} active weeks in a row. Days combine all selected diaries.</p>
    <p>Weekend: {h.weekend_mean ?? '—'} ★ ({h.weekend_rated} ratings). Weekdays: {h.weekday_mean ?? '—'} ★ ({h.weekday_rated}).</p>
    {h.season && <p>Busiest season: {h.season} · {h.seasons[h.season]} watches. Northern seasons, with December–February as winter.</p>}
    <details className={styles.detail} open={print}>
      <summary>Diary milestones · {h.milestones.length}</summary>
      {!h.milestones.length && <p>First milestone: 10 watches.</p>}
      {h.milestones.map(m => <p key={m.number}>#{m.number} · {date(m.date)} · {m.film}</p>)}
    </details>
    <details className={styles.detail} open={print}>
      <summary>By week · Monday to Sunday</summary>
      <ol className={styles.list}>{h.weeks.map(w => <li key={w.start}><span>{date(w.start)} – {date(w.end)}</span><strong>{w.watches}</strong></li>)}</ol>
    </details>
  </div>;
}

export function Discoveries({ y, print }: Props) {
  const { cinema: c, releases: r, activity: a } = y;
  return <div className={styles.sheet}>
    <h2>Highs and lows</h2>
    {y.runtime_minutes && <p>Known runtime adds up to {(y.runtime_minutes / 1440).toFixed(1)} days.</p>}
    {c.age !== null && <p>Average film age: {c.age} years ({c.age_sample} films).</p>}
    {c.delay !== null && <p>Median time from release to first log in this period: {c.delay} days ({c.delay_sample} films with valid dates).</p>}
    {c.audience !== null && <p>Of {c.audience_sample} films with Letterboxd rating counts, {c.mainstream} had at least 100,000 and {c.obscure} had fewer than 10,000. Median: {count(c.audience)}.</p>}
    {r.popular && r.obscure && <p>Most ratings: {r.popular.film} ({count(r.popular.value)}). Fewest: {r.obscure.film} ({count(r.obscure.value)}).</p>}
    {r.highest && r.lowest && <p>Highest community average: {r.highest.film} ({r.highest.value} ★). Lowest: {r.lowest.film} ({r.lowest.value} ★).</p>}
    {([c.above, c.below]).map((gap, i) => gap && <p key={i}><strong>{signed(gap.gap)} ★ vs Letterboxd:</strong> {gap.film} · {gap.rating} here, {gap.crowd} on Letterboxd.</p>)}
    <p>Community comparisons use the latest stored averages, not historical snapshots. {c.crowd_sample} films had both scores.</p>
    {([['Released in ' + y.year, r.premieres], ['Older films', r.older]] as const).map(([label, films]) =>
      <details className={styles.detail} key={label} open={print}>
        <summary>Highest rated · {label}</summary>
        {films.length ? films.map((f, i) => <p key={i}>{f.film} · {f.rating} ★</p>) : <p>No rated films with matching release years.</p>}
      </details>)}
    <details className={styles.detail} open={print}>
      <summary>By release year · {y.release_year_known} films</summary>
      <table className={styles.table}>
        <thead><tr><th>Year</th><th>Films</th><th>Rated</th><th>Avg ★</th></tr></thead>
        <tbody>{r.timeline.map(t => <tr key={t.year}><th scope="row">{t.year}</th><td>{t.films}</td><td>{t.rated}</td><td>{t.average ?? '—'}</td></tr>)}</tbody>
      </table>
    </details>
    <h3>Beyond the diary</h3>
    <p>{a.published ?? '—'} reviews published · {a.lists ?? '—'} public lists · {a.comments ?? '—'} comments.</p>
    {a.review && <p>Most liked review: {a.review.film} · {a.review.likes} likes.</p>}
    <p>{a.added ? a.watched + ' of ' + a.added + ' dated watchlist additions were logged on or after adding by the same member in this period.' : 'No dated watchlist additions recorded.'}</p>
    <small>Only imported activity with source dates counts. These records may be partial; a dash means no dated evidence.</small>
  </div>;
}
