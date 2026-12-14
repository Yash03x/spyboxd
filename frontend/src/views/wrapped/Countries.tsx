import type { WrappedYear } from '../../services/wrappedApi';
import paths from './countries.json';
import styles from './Wrapped.module.css';

// Natural Earth v5.1.2, 1:110m admin 0, Equal Earth projected at build time.
// The list remains authoritative: small islands and uncoded places can be absent.
export function Countries({ y, print }: { y: WrappedYear; print?: boolean }) {
  const { locations, known_films } = y.taste.countries;
  const seen = new Set(locations.map(c => c.code).filter(Boolean));
  const mapped = locations.filter(c => c.code && Object.hasOwn(paths, c.code));
  return <div className={styles.sheet}>
    <h2>Production countries</h2>
    <p>{locations.length} {locations.length === 1 ? 'country' : 'countries'} across {known_films} of {y.films} films. Co-productions count once in each country.</p>
    {!!mapped.length && <figure className={styles.atlas}>
      <svg viewBox="0 0 2000 900" role="img" aria-label={'Production countries · ' + mapped.length + ' highlighted'}>
        {Object.entries(paths).map(([code, d]) => <path key={code} d={d} fillRule="evenodd"
          fill={seen.has(code) ? 'var(--accent)' : 'var(--rule3)'} stroke="var(--panel)" strokeWidth="1.5" />)}
      </svg>
      <figcaption>Highlight = at least one film, not volume. Mapped: {mapped.length} of {locations.length}. Natural Earth · Equal Earth projection.</figcaption>
    </figure>}
    {!!locations.length && <details className={styles.detail} open={print}>
      <summary>All production countries · {locations.length}</summary>
      <ol className={styles.list}>{locations.map(c => <li key={c.label}><span>{c.label}</span><strong>{c.films}</strong></li>)}</ol>
    </details>}
  </div>;
}
