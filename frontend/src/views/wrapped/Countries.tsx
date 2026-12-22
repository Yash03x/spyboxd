import { useState } from 'react';
import type { CountryKey, WrappedYear } from '../../services/wrappedApi';
import paths from './countries.json';
import { Inspect } from './Evidence';
import { countryCount, countryKeys, count, unknownOrigins } from './summary';
import styles from './Wrapped.module.css';

const modes = {
  origins: ['Primary origin', 'One explicit country of origin. Films with multiple origins are counted separately.'],
  shared_origins: ['Shared origins', 'Two or more recorded origins. Each country is shown equally, without choosing a primary.'],
  coproductions: ['Co-productions', 'Additional production countries when an origin is also credited.'],
  countries: ['All production', 'Every country in the production credits, including origins when credited.'],
} satisfies Record<CountryKey, [string, string]>;

const label = (n: number | null) => n === null ? 'Not recorded' : n === 1 ? '1 country' : count(n) + ' countries';

// Natural Earth v5.1.2, 1:110m admin 0, Equal Earth projected at build time.
// The list remains authoritative: small islands and uncoded places can be absent.
export function Countries({ y, previous, print }: { y: WrappedYear; previous: WrappedYear; print?: boolean }) {
  const [key, setKey] = useState<CountryKey>(y.taste.origins.known_films ? 'origins'
    : y.taste.shared_origins.known_films ? 'shared_origins' : 'countries');
  const { locations, known_films: known } = y.taste[key];
  const seen = new Set(locations.map(c => c.code).filter(Boolean));
  const mapped = locations.filter(c => c.code && Object.hasOwn(paths, c.code));
  const unknown = unknownOrigins(y);
  return <div className={styles.sheet}>
    <h2>Where your films came from</h2>
    {!print && <div role="group" aria-label="Country breakdown" className={styles.mapTabs}>
      {countryKeys.map(k => <button key={k} type="button" aria-pressed={key === k} onClick={() => setKey(k)}>
        {modes[k][0]}</button>)}
    </div>}
    <div className={styles.atlasGrid}>
      <div>
        <h3>{modes[key][0]}</h3>
        <p className={styles.feature}>{label(countryCount(y, key))}</p>
        <p>{count(known)} of {count(y.films)} films · {label(countryCount(previous, key))} in {previous.year}</p>
        <small>{modes[key][1]}</small>
        {!!(known || previous.taste[key].known_films) && <Inspect prominent field={key}>Browse films by country</Inspect>}
      </div>
      {mapped.length ? <figure className={styles.atlas}>
        <svg viewBox="0 0 2000 900" role="img" aria-label={modes[key][0] + ' · ' + mapped.length + ' highlighted'}>
          {Object.entries(paths).map(([code, d]) => <path key={code} d={d} fillRule="evenodd"
            fill={seen.has(code) ? 'var(--accent)' : 'var(--rule3)'} stroke="var(--panel)" strokeWidth="1.5" />)}
        </svg>
        <figcaption>At least one film · {mapped.length} of {locations.length} mapped · Natural Earth</figcaption>
      </figure> : <p>No mappable credits for this category.</p>}
    </div>
    <p>{count(y.taste.origins.known_films)} films with one origin · {count(y.taste.shared_origins.known_films)} with shared origins · {' '}
      {unknown ? <Inspect field="origins" missing>{count(unknown)} unknown</Inspect> : '0 unknown'}.</p>
    <small>TMDB credits and linked origin sources, not shooting locations. Co-production means an additional credit, not a legal designation.</small>
    {countryKeys.map(k => {
      const current = y.taste[k].locations;
      const before = previous.taste[k].locations;
      const names = new Set([...current, ...before].map(c => c.label));
      if (!names.size && !print) return null;
      return <details key={k + ':' + key} className={styles.detail} open={print || key === k}>
        <summary>{k === 'countries' ? 'All production countries' : modes[k][0]} · {current.length}</summary>
        <p>{modes[k][1]}</p>
        <div className={styles.places}>
          <div><span>Films by country</span><strong>{y.year}</strong><span>{previous.year}</span></div>
          <ol>{[...names].map(name => {
            const now = current.find(c => c.label === name)?.films ?? 0;
            const past = before.find(c => c.label === name)?.films ?? 0;
            return <li key={name}><span><Inspect field={k} label={name} past={!now}>{name}</Inspect></span>
              <strong>{now || '—'}</strong><span>{past || '—'}</span></li>;
          })}</ol>
        </div>
      </details>;
    })}
  </div>;
}
