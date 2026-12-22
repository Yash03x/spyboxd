import Link from 'next/link';
import { ArrowUpRight, ChevronRight, Search, X } from 'lucide-react';
import { createContext, useContext, useId, useMemo, useRef, useState, type ReactNode } from 'react';
import { Poster } from '../../components/cinema/Artwork';
import { openDialog } from '../../lib/openDialog';
import { evidenceUrl } from '../../services/discoveryApi';
import type { FilmEvidence, TraitKey, WrappedReport, WrappedYear } from '../../services/wrappedApi';
import { count, credits, date, dimensions, periods, title, traitName, unknownOrigins, type InspectTarget as Target } from './summary';
import styles from './Evidence.module.css';

const Context = createContext<((target: Target, button: HTMLButtonElement) => void) | null>(null);
const categories = [...dimensions, ...credits];
const pageSize = 24;

// One dialog per report. The print tree is deliberately outside this provider.
export function FilmInspector({ data, children }: { data: WrappedReport; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const [target, setTarget] = useState<Target | null>(null);
  function open(next: Target, trigger: HTMLButtonElement) {
    setTarget(next);
    openDialog(ref.current, trigger);
  }
  return <Context.Provider value={open}>
    {children}
    <dialog aria-labelledby={titleId} ref={ref} className={styles.dialog}
      onClose={() => setTarget(null)}>
      <header>
        <h2 id={titleId}>Films behind the numbers</h2>
        <button type="button" aria-label="Close film list" onClick={() => ref.current?.close()}><X size={20} /></button>
      </header>
      {target && <Explorer data={data} initial={target} />}
    </dialog>
  </Context.Provider>;
}

export function Inspect({ children, prominent, ...target }: Target & { children: ReactNode; prominent?: boolean }) {
  const open = useContext(Context);
  if (!open) return prominent ? null : <>{children}</>;
  return <button type="button" className={prominent ? styles.browse : styles.inspect}
    aria-haspopup="dialog" onClick={e => open(target, e.currentTarget)}>
    {prominent && <Search size={16} aria-hidden />}{children}
    {!prominent && <ChevronRight size={14} aria-hidden />}
  </button>;
}

function labelsFor(film: FilmEvidence, field: TraitKey, original?: boolean) {
  const tags = film.catalogue_tags;
  if (original && tags) {
    if (field === 'themes') return [...new Set([...tags.themes, ...tags.keywords])];
    if (field === 'microgenres') return tags.microgenres;
  }
  return film.traits[field];
}

function matching(y: WrappedYear, other: WrappedYear, query: Target) {
  // Cross-year membership belongs to the comparison, not either year's record.
  const ratedBoth = query.contribution === 'rated_both_years';
  const shared = ratedBoth || query.contribution === 'returning_films'
    ? new Set(other.evidence.filter(f => !ratedBoth || f.rating !== null).map(f => f.movie_id)) : null;
  return y.evidence.filter(film => {
    if (query.rated && film.rating === null) return false;
    if (shared) return shared.has(film.movie_id) && (!ratedBoth || film.rating !== null);
    if (query.field === 'films') return !query.contribution || !!film.contributions?.[query.contribution];
    const values = labelsFor(film, query.field, query.original);
    if (query.all) return !!values?.length;
    if (query.missing && query.field === 'languages') return !values?.length && !film.no_spoken_language;
    if (query.missing && query.field === 'origins') return !values?.length && !film.traits.shared_origins?.length;
    if (query.missing) return !values?.length;
    return !!values?.includes(query.label ?? '');
  });
}

function choices(data: WrappedReport, field: TraitKey, original?: boolean) {
  const labels = new Map<string, number[]>();
  periods(data).forEach((y, index) => {
    for (const film of y.evidence) {
      for (const name of labelsFor(film, field, original) ?? []) {
        const counts = labels.get(name) ?? [0, 0];
        counts[index]++;
        labels.set(name, counts);
      }
    }
  });
  return [...labels].sort((a, b) => b[1][0] - a[1][0] || b[1][1] - a[1][1] || a[0].localeCompare(b[0]));
}

function Explorer({ data, initial }: { data: WrappedReport; initial: Target }) {
  const [target, setTarget] = useState(initial);
  const [search, setSearch] = useState('');
  const [limit, setLimit] = useState(pageSize);
  const scroll = useRef<HTMLDivElement>(null);
  const selected = !!(target.label || target.missing || target.all || target.field === 'films');
  const years = periods(data);
  const all = useMemo(() => selected || target.field === 'films' ? [] : choices(data, target.field, target.original),
    [data, selected, target.field, target.original]);
  const tags = target.field === 'themes' || target.field === 'microgenres';
  const reviewed = tags && !!data.catalogue?.pair_review;
  const term = search.trim().toLowerCase();
  const labels = all.filter(([name, counts]) => {
    const n = counts[target.past ? 1 : 0];
    if (target.frequency === 'recurring' && n < 2) return false;
    if (target.frequency === 'singletons' && n !== 1) return false;
    return !term || name.toLowerCase().includes(term);
  });
  const samples = selected ? years.map((y, i) => matching(y, years[1 - i], target)) : [[], []];
  const index = target.past ? 1 : 0;
  const year = years[index];
  const films = samples[index].filter(f => !term || title(f)?.toLowerCase().includes(term));
  const metric = target.byWatch ? target.contribution : undefined;
  const matchingWatches = metric ? films.reduce((sum, film) => sum + film.contributions[metric], 0) : 0;
  const size = selected ? films.length : labels.length;
  const missing = (y: WrappedYear) => target.field === 'films' ? 0
    : target.original ? y.evidence.filter(f => !labelsFor(f, target.field as TraitKey, true)?.length).length
    : target.field === 'origins' ? unknownOrigins(y)
    : target.field === 'languages' ? y.unknown_language : y.films - y.taste[target.field].known_films;
  const gap = reviewed && !target.original ? 'Awaiting pairing review'
    : target.field === 'origins' ? 'Unknown origin'
    : target.field === 'languages' ? 'Language unknown' : 'No recorded label';
  function reset(next: Target) {
    setSearch('');
    setLimit(pageSize);
    setTarget(next);
    scroll.current?.scrollTo(0, 0);
    scroll.current?.closest('dialog')?.scrollTo(0, 0);
  }
  return <>
    <div className={styles.tools}>
      <select value={target.field} aria-label="Film statistic" onChange={e => {
        const field = e.target.value as Target['field'];
        reset({ field, original: target.original && (field === 'themes' || field === 'microgenres') });
      }}>
        <option value="films">{target.metric ? 'Diary' : 'All diary films'}</option>
        {categories.map(key => <option value={key} key={key}>{traitName(key)}</option>)}
      </select>
      <label>
        <Search size={16} aria-hidden />
        <input type="search" value={search} onChange={e => {
          setSearch(e.target.value); setLimit(pageSize); scroll.current?.scrollTo(0, 0);
        }} aria-label={selected ? 'Search contributing films' : 'Find a label'}
          placeholder={selected ? 'Search contributing films' : 'Find a label'} />
      </label>
    </div>
    {reviewed && <div className={styles.years} role="group" aria-label="Tag source">
      <button type="button" aria-pressed={!target.original}
        onClick={() => reset({ field: target.field })}>Ranked in Wrapped</button>
      <button type="button" aria-pressed={!!target.original}
        onClick={() => reset({ field: target.field, original: true })}>Original tags</button>
    </div>}
    {!selected && target.frequency && <div className={styles.selected}>
      <div className={styles.years}>
        {years.map((y, i) => <button key={y.year} type="button" aria-pressed={i === index}
          onClick={() => reset({ ...target, past: i === 1 })}>
          {y.year} · {target.frequency === 'recurring' ? 'Multiple films' : 'One film'}
        </button>)}
      </div>
      <button type="button" onClick={() => reset({ field: target.field })}>Show all labels</button>
    </div>}
    {selected ? <div className={styles.selected}>
      {target.field !== 'films' && <button type="button" onClick={() => reset({ field: target.field, original: target.original })}>‹ All labels</button>}
      {target.contribution && <button type="button" onClick={() => reset({ field: 'films', past: target.past })}>‹ All diary films</button>}
      <h3>{target.field === 'films' ? target.metric ?? 'All diary films' : target.missing ? gap
        : target.all ? 'Films with ' + traitName(target.field) : target.label}</h3>
      <div className={styles.years}>
        {years.map((y, i) => <button key={y.year} type="button" aria-pressed={i === index}
          onClick={() => reset({ ...target, past: i === 1 })}>
          {y.year} · {count(samples[i].length)} {target.rated && 'rated '}{samples[i].length === 1 ? 'film' : 'films'}
        </button>)}
      </div>
      {target.rated && <button type="button" onClick={() => reset({ ...target, rated: false })}>Include unrated films</button>}
    </div> : <div className={styles.legend}><strong>{count(labels.length)} labels</strong>
      <span>{data.current.year}</span><span>{data.previous.year}</span></div>}
    <div ref={scroll} className={styles.results} aria-live="polite">
      {selected ? <>
        {metric && !!films.length && <p className={styles.help}>
          {count(matchingWatches)} matching {matchingWatches === 1 ? 'watch' : 'watches'} across {count(films.length)} {films.length === 1 ? 'film' : 'films'}.
          {' '}Dates below cover the whole year.
        </p>}
        {tags && <p className={styles.help}>
          {count(year.films - missing(year))} of {count(year.films)} films have at least one {target.field === 'themes' ? 'theme' : 'microgenre'}.
          {' '}{target.original ? 'Source keywords and catalogue combinations are shown for reference, not ranked.'
            : reviewed ? 'Only selected pairings count. Other themes may also apply.' : 'Individual tags can still be missing.'}
        </p>}
        {films.slice(0, limit).map(film => <FilmRow key={film.movie_id} {...{ data, year, film, target }} />)}
        {!films.length && <p className={styles.help}>{term ? 'No matching titles.' : 'No films recorded for this selection.'}</p>}
      </> : <>
        {labels.slice(0, limit).map(([label, counts]) => <button className={styles.option} key={label} type="button"
          onClick={() => reset({ field: target.field, original: target.original, label, past: target.frequency ? target.past : !counts[0] })}>
          <span>{label}</span><b>{counts[0]}</b><span>{counts[1]}</span>
        </button>)}
        {!labels.length && <p className={styles.help}>No matching labels. Some films have incomplete metadata.</p>}
        {!term && target.field === 'languages' && years.some(y => y.no_spoken_language > 0) &&
          <button className={styles.option} type="button" onClick={() => reset({
            field: 'films', metric: 'No spoken language', contribution: 'no_spoken_language', past: !data.current.no_spoken_language,
          })}>
            <span>No spoken language</span><b>{data.current.no_spoken_language}</b><span>{data.previous.no_spoken_language}</span>
          </button>}
        {!term && !['shared_origins', 'coproductions'].includes(target.field) &&
          years.some(missing) && <button className={styles.option} type="button"
            onClick={() => reset({ field: target.field, original: target.original, missing: true, past: !missing(data.current) })}>
            <span>{gap}</span><b>{missing(data.current)}</b><span>{missing(data.previous)}</span>
          </button>}
      </>}
      {size > limit && <button type="button" className={styles.more} onClick={() => setLimit(limit + pageSize)}>
        Show more · {count(size - limit)} remaining</button>}
    </div>
  </>;
}

function FilmRow({ data, year, film, target }: {
  data: WrappedReport; year: WrappedYear; film: FilmEvidence; target: Target;
}) {
  const { traits, rating, first, last } = film;
  const url = evidenceUrl({ from: year.year + '-01-01', to: year.through,
    profiles: data.group.length ? data.group : [data.subject] }, film.movie_id);
  const key = target.field === 'microgenres' ? target.label?.split(' · ').slice(1).join(' · ')
    : target.field === 'themes' ? target.label : null;
  const notes = film.credit_notes;
  const sources = target.original ? film.catalogue_tags?.theme_sources : film.theme_sources;
  const source = key && sources && Object.hasOwn(sources, key) ? sources[key] : null;
  const origin = traits.origins?.length ? 'Origin: ' + traits.origins.join(', ')
    : traits.shared_origins?.length ? 'Shared origin: ' + traits.shared_origins.join(', ') : 'Origin unknown';
  const sourceLinks = [
    { href: film.origin_source, label: 'Origin source' },
    { href: film.genre_source, label: 'Genre source' },
    { href: film.runtime_source, label: film.runtime_basis ?? 'Runtime source' },
    { href: film.language_source, label: 'Language source' },
    { href: film.tmdb_url, label: key && !source ? 'TMDB keyword' : 'TMDB credits' },
  ].filter(({ href }) => href && href !== source?.url);
  const productionOnly = !traits.coproductions?.length && traits.countries?.some(country =>
    !traits.origins?.includes(country) && !traits.shared_origins?.includes(country));
  return <article className={styles.film}>
    <Poster title={film.title} year={film.year} src={film.poster_url} />
    <div>
      <Link prefetch={false} href={url}>{title(film)} <ArrowUpRight size={14} aria-hidden /></Link>
      <p>{target.byWatch && target.contribution && <strong>{film.contributions[target.contribution]} of {film.watches} matched · </strong>}
        {date(first)}{first !== last && ' – ' + date(last)} · {film.watches === 1 ? '1 watch' : film.watches + ' watches'}
        {!target.contribution?.startsWith('star:') && rating != null &&
          ' · ' + (data.group.length ? 'Group mean ' : 'Latest rating ') + Number(rating.toFixed(2)) + ' ★'}
        {film.minutes && ' · ' + film.minutes + ' min'}</p>
      <p>{film.no_spoken_language ? 'No spoken language' : traits.languages?.length
        ? 'Primary language: ' + traits.languages.join(', ') : 'Language unknown'} · {origin}{!!traits.coproductions?.length && ' · Co-production: ' + traits.coproductions.join(', ')}
        {productionOnly && ' · Production: ' + traits.countries?.join(', ')}</p>
      {notes?.origin && <p>Origin follows the classification record. Another source lists{' '}
        <a href={notes.origin.url} target="_blank" rel="noreferrer">{notes.origin.codes.join(', ')}</a> instead.</p>}
      {notes?.runtime && <p>{film.runtime_basis} used as a reference. An{' '}
        <a href={notes.runtime.url} target="_blank" rel="noreferrer">alternate cut runs {notes.runtime.minutes} min</a>.
        The diary does not identify the cut.</p>}
      {notes?.episode_seconds && <p>Season 1 · {notes.episode_seconds.length} episodes, rounded after summing:{' '}
        {notes.episode_seconds.map(n => Math.floor(n / 60) + ':' + String(n % 60).padStart(2, '0')).join(' + ')}.</p>}
      {film.pair_status && (film.pair_status === 'reviewed'
        ? <p><strong>Ranked:</strong> {traits.microgenres?.join(' / ')}
          {film.pair_method === 'automatic' && ' · AI-reviewed against the TMDB synopsis'}</p>
        : <p>{film.pair_status === 'changed' ? 'Evidence changed.' : film.pair_method === 'inconclusive'
          ? 'Automatic review found no clear pairing.' : 'Awaiting review.'} Not ranked; the watch still counts.</p>)}
      <p>{source && (source.kind === 'reviewed' ? 'Reviewed theme · ' : source.kind === 'alias' ? 'Also tagged as ' : 'From tag: ')}
        {source?.url ? <a href={source.url} target="_blank" rel="noreferrer">{source.source}</a> : source?.source}
        {sourceLinks.map(({ href, label }, i) => <span key={label}>
          {(source || i > 0) && ' · '}<a href={href ?? undefined} target="_blank" rel="noreferrer">{label}</a>
        </span>)}
      </p>
      {film.catalogue_tags && <details className={styles.evidence}>
        <summary>Pairing sources and original tags</summary>
        {traits.microgenres?.map(pair => {
          const proof = film.theme_sources[pair.split(' · ')[1]];
          return <p key={pair}>{pair}{proof?.url && <> · <a target="_blank" rel="noreferrer" href={proof.url}>{proof.source}</a></>}</p>;
        })}
        <p>Catalogue genres: {traits.genres?.join(', ') || 'None'}</p>
        <p>Provider keywords: {film.catalogue_tags.keywords.join(', ') || 'None'}</p>
        <p>Catalogue themes: {film.catalogue_tags.themes.join(', ') || 'None'}</p>
      </details>}
    </div>
  </article>;
}
