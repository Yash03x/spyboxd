import Link from 'next/link';
import { Poster, Stars } from '../../components/cinema/Artwork';
import { evidenceUrl } from '../../services/discoveryApi';
import type { WrappedReport } from '../../services/wrappedApi';
import { count, date, headline, title } from './summary';
import styles from './Wrapped.module.css';

export function HighestRated({ data }: { data: WrappedReport }) {
  const { current: y } = data;
  const films = y.top_rated;
  if (!films.length) return <div className={styles.bookends}>
    <h3>First watch · {date(y.first?.date ?? null)}</h3>
    <p>{title(y.first)}</p>
    {y.watches > 1 && <><h3>Latest watch · {date(y.last?.date ?? null)}</h3><p>{title(y.last)}</p></>}
    <small>No star ratings recorded.</small>
  </div>;

  const selection = {
    from: y.year + '-01-01', to: y.through,
    profiles: data.group.length ? data.group : [data.subject],
  };
  // Group ratings are means, not necessarily half stars.
  const rating = films[0].rating;
  const same = films.every(f => f.rating === rating);
  return <section className={styles.billing} aria-label="Highest rated films">
    <h3>Highest rated {same && (Number.isInteger(2 * rating)
      ? <Stars rating={rating} /> : <span>{rating} ★</span>)}</h3>
    <div className={styles.reel}>
      {films.map((f, index) => {
        const cover = <><Poster src={f.poster_url} title={f.title} year={f.year} />
          {!same && <small>{f.rating} ★</small>}</>;
        const label = `${title(f)} · ${f.rating} stars`;
        return f.movie_id
          ? <Link key={f.movie_id} aria-label={label} href={evidenceUrl(selection, f.movie_id)} prefetch={false}>{cover}</Link>
          : <span aria-label={label} role="img" key={index}>{cover}</span>;
      })}
    </div>
  </section>;
}

export function YearLead({ data }: { data: WrappedReport }) {
  const y = data.current;
  return <div className={styles.lead}>
    <div className={styles.title}>
      <h2>{data.group.length ? 'Our' : 'Your'} year <span>in film</span></h2>
      <p className={styles.tally}><strong>{count(y.watches)}</strong> {y.watches === 1 ? 'diary watch' : 'diary watches'}</p>
      <p className={styles.sample}>{count(y.films)} {y.films === 1 ? 'film' : 'films'} <span>·</span> {y.active_days} active {y.active_days === 1 ? 'day' : 'days'}</p>
      <p className={styles.comparison}>{headline(data)}</p>
      <p className={styles.through}>Through {date(y.through)}</p>
    </div>
    <HighestRated data={data} />
  </div>;
}
