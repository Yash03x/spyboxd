import Link from 'next/link';
import type { WrappedReport, WrappedYear } from '../../services/wrappedApi';
import { Calendar, Discoveries } from './DeepDive';
import { Countries } from './Countries';
import { count, credits, date, traitName, days, dimensions, duration, headings, headline, months, peak, stats, title } from './summary';
import styles from './Wrapped.module.css';

function Bars({ labels, values }: { labels: string[]; values: Array<number | null> }) {
  const max = Math.max(1, ...values.map(value => value ?? 0));
  return <ol className={styles.bars}>
    {values.map((n, i) => <li key={labels[i]}>
      <span className="sr-only">{labels[i]}: {n ?? 'outside this period'}</span>
      <span aria-hidden style={{ height: Math.max(0, (n ?? 0) * 100 / max) + '%' }}>
        <b>{n ?? '–'}</b>
      </span>
      <small aria-hidden>{labels[i].slice(0, labels.length > 7 ? 1 : 3)}</small>
    </li>)}
  </ol>;
}

function Strip({ items }: { items: [string, string | number][] }) {
  return <dl className={styles.strip}>
    {items.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
  </dl>;
}

export function TheYear({ data }: { data: WrappedReport }) {
  const y = data.current;
  const i = peak(y.months);
  const partial = y.through.slice(5) !== '12-31';
  return <div className={styles.ticket}>
    <div>
      <h2>Diary watches</h2>
      <p className={styles.number}>{count(y.watches)}<span aria-hidden>.</span></p>
      <p className={styles.story}>{headline(data)}</p>
      {y.cinema.persona && <p className={styles.note}><strong>{y.cinema.persona.name}.</strong> {y.cinema.persona.why}</p>}
      <Strip items={[
        ['Unique films', count(y.films)], ['Active days', y.active_days],
        ['Avg rating', y.average_rating?.toFixed(2) ?? '—'],
      ]} />
    </div>
    <div>
      <h2>Month by month</h2>
      <p className={styles.feature}>{months[i]}</p>
      <p className={styles.mono}>{y.months[i]} {y.months[i] === 1 ? 'watch' : 'watches'} · {y.months.filter(n => n === y.months[i]).length > 1 ? 'joint peak' : 'busiest month'}</p>
      <Bars labels={months} values={y.months} />
      {partial && <small>Through {date(y.through)}.{y.months.includes(null) && ' Dashes mark future months.'}</small>}
    </div>
  </div>;
}

export function Rhythm({ data: { current: y, previous: before }, print }: { data: WrappedReport; print?: boolean }) {
  const i = peak(y.weekdays);
  const last = peak(before.weekdays);
  const shift = before.watches >= 20 && y.watches >= 20 && i !== last &&
    [before, y].every(year => year.weekdays.filter(n => n === year.weekdays[peak(year.weekdays)]).length === 1);
  return <><div className={styles.ticket}>
    <div>
      <h2>Longest streak</h2>
      <p className={styles.feature}>{y.streak.days} {y.streak.days === 1 ? 'day' : 'days'}</p>
      <p className={styles.mono}>{date(y.streak.start)}{y.streak.days > 1 && ' – ' + date(y.streak.end)}</p>
      <p className={styles.story}>{y.busiest_count > 1
        ? <>On {date(y.busiest_day)} alone, the diary clocked {y.busiest_count} watches.</>
        : 'No double features this year.'}</p>
      <Strip items={[['Multi-watch days', y.multi_watch_days], ['Weekend watches', y.weekdays[5] + y.weekdays[6]], ['Rewatches', y.rewatches]]} />
    </div>
    <div>
      <h2>Most watches by weekday</h2>
      <p className={styles.feature}>{days[i]}</p>
      <p className={styles.story}>{shift ? <>Last year’s favourite was {days[last]}.</> :
        <>{y.weekdays[i]} of {count(y.watches)} watches{y.weekdays.filter(n => n === y.weekdays[i]).length > 1 ? ' · joint peak' : ''}</>}</p>
      <Bars labels={days} values={y.weekdays} />
    </div>
  </div><Calendar y={y} print={print} /></>;
}

export function Taste({ data: { current: y, previous: before }, print }: { data: WrappedReport; print?: boolean }) {
  const genre = y.taste.genres;
  const [lead, second] = genre.top;
  const [old, runner] = before.taste.genres.top;
  const changed = lead && old && old.label !== lead.label && lead.films >= 5 && old.films >= 5 &&
    lead.films !== second?.films && old.films !== runner?.films;
  return <>
    <Countries y={y} print={print} />
    <div className={styles.ticket}>
    <div>
      <h2>Most watched genre</h2>
      <p className={styles.feature}>{lead?.label ?? 'Not recorded'}</p>
      {lead && <p className={styles.story}>{lead.films} of {genre.known_films} films with genres.
        {lead.films === second?.films ? ' Tied at the top.' : changed ? ' Last year, ' + old.label + ' led the way.' : ''}</p>}
      {y.cinema.genre && <p>Highest rated: {y.cinema.genre.label} · {y.cinema.genre.average} ★ from {y.cinema.genre.films} films.</p>}
      {y.taste.actors.top[0] && <><h3>Most watched actor</h3><p className={styles.story}>{y.taste.actors.top[0].label} · {y.taste.actors.top[0].films} films</p></>}
      {y.cinema.actor && <p>Highest rated: {y.cinema.actor.label} · {y.cinema.actor.average} ★ from {y.cinema.actor.films} films.</p>}
      <p className={styles.note}>Each distinct film counts once per label. A film can have several. Cast uses the first eight billed actors. Studio and franchise counts describe watched films, not collection completion.</p>
    </div>
    <div>
      <h2>Explore the rankings</h2>
      <p className={styles.note}>Most watched and highest rated. Averages need three rated films and use the latest rating per viewer per film.</p>
      {[...dimensions, ...credits].map(key => {
        const { top, highest, known_films, distinct } = y.taste[key];
        return <details key={key} className={styles.detail} open={print}>
          <summary>{traitName(key)} · {distinct || '—'}{top.length ? ' / ' + top[0].label : ''}</summary>
          <p>{known_films} of {y.films} films have {traitName(key)}.</p>
          {top.slice(0, 5).map(t => <p key={t.label}>{t.label} · {t.films}</p>)}
          {!!highest.length && <h3>Highest rated</h3>}
          {highest.slice(0, 5).map(t => <p key={t.label}>{t.label} · {t.average} ★ ({t.films} films)</p>)}
        </details>;
      })}
    </div>
  </div></>;
}

export function Highlights({ data: { current: y, previous: before, encore, group, unseen }, print }: { data: WrappedReport; print?: boolean }) {
  const swing = encore.change_of_heart;
  const change = y.average_rating !== null && before.average_rating !== null && y.rated >= 20 && before.rated >= 20
    ? y.average_rating - before.average_rating : 0;
  return <><div className={styles.ticket}>
    <div>
      <h2>Recorded screen time</h2>
      <p className={styles.feature}>{y.runtime_minutes ? duration(y.runtime_minutes) : 'Unknown'}</p>
      <p className={styles.mono}>Runtime known for {y.timed_watches} of {y.watches} watches</p>
      {y.longest && <p className={styles.story}>Longest film: {title(y.longest)} · {duration(y.longest.minutes!)}.</p>}
      {y.repeat && <p className={styles.story}>{title(y.repeat)} made {y.repeat.count} appearances.</p>}
      {!!y.most_logged.length && <details className={styles.detail} open={print}>
        <summary>Most logged films · up to ten</summary>
        {y.most_logged.map((f, i) => <p key={i}>{title(f)} · {f.count} watches</p>)}
      </details>}
      {swing ? <p><strong>{group.length ? 'Biggest group rating shift:' : 'Biggest change of heart:'}</strong> {title(swing)} went from {swing.before} ★ in {before.year} to {swing.after} ★ in {y.year}. {group.length ? 'Viewer means' : 'Last rating per film'} across {encore.rated_both_years} rated in both periods.</p>
        : encore.returning_films > 0 && <p>{encore.returning_films} {encore.returning_films === 1 ? 'film appears' : 'films appear'} in both years’ diaries through {date(y.through)}.</p>}
      <p className={styles.note}>First: {title(y.first)} · {date(y.first?.date ?? null)}<br />Latest: {title(y.last)} · {date(y.last?.date ?? null)}</p>
    </div>
    <div>
      <h2>Highest rated</h2>
      {y.rated ? <>
        <ol className={styles.list}>{y.top_rated.map((film, i) =>
          <li key={i}><span>{title(film)}</span><strong>{film.rating} ★</strong></li>)}</ol>
        <p className={styles.note}>{group.length ? 'Mean of each viewer’s last rating per film' : 'Last diary rating per film'} in {y.year}. Ties sorted by title.</p>
        <p className={styles.story}>{y.stars[9]} five-star {y.stars[9] === 1 ? 'entry' : 'entries'} out of {y.rated} rated watches.</p>
        {Math.abs(change) >= 0.25 && <p>The average moved {change > 0 ? 'up' : 'down'} {Math.abs(change).toFixed(2)} stars from {before.year}.</p>}
      </> : <p>No rated entries in this period.</p>}
    </div>
  </div><Discoveries y={y} print={print} />
    <div className={styles.sheet}>
      <h2>Still to see from {y.year}</h2>
      <p>Current watchlists · no recorded watch by anyone selected · at least 3.5 ★ on Letterboxd.</p>
      {unseen.length ? <ol className={styles.list}>{unseen.map((f, i) => <li key={i}>
        <span>{title(f)}{f.ratings && <small>{count(f.ratings)} ratings</small>}</span><strong>{f.rating} ★</strong>
      </li>)}</ol> : <p>No qualifying titles found in the imported watchlists.</p>}
    </div>
  </>;
}

export function TwinChapter({ data, print }: { data: WrappedReport; print?: boolean }) {
  const { current: y, previous, minimum_shared: min } = data;
  const { twin, overlap } = y;
  return <div className={styles.ticket}>
    <div>
      <h2>Letterboxd twin</h2>
      <p className={styles.feature}>{twin ? '@' + twin.username : 'No clear twin'}</p>
      {twin ? <>
        <p className={styles.story}>Pearson r = {twin.correlation} across {twin.rated} films both profiles rated in {y.year}.</p>
        <p className={styles.note}>{twin.exact} identical scores · {twin.mean_gap} star mean gap · {twin.same_day} shared films on matching dates.</p>
        {previous.twin && <p>{previous.twin.username === twin.username
          ? 'A repeat match from ' + previous.year + '!'
          : 'Last year’s twin was @' + previous.twin.username + '.'}</p>}
      </> : <p className={styles.story}>{!y.active_peers ? 'No other profiles with diary entries in this period.' :
        'No positive correlation with at least ' + min + ' shared ratings and variation on both sides.'}</p>}
      <details className={styles.detail} open={print}>
        <summary>How the twin is picked</summary>
        <p>{y.active_peers} of {y.peers} other profiles in scope recorded watches. We compare the latest rated diary entry for each common film in this period. Same-day ties use the last record ID.</p>
        <p>At least {min} films, varying ratings and positive Pearson r are required. Rank by r × n / (n + {min}) to discount small samples, then more shared ratings, then username. A high r means similar ups and downs, not identical stars. Small samples can mislead.</p>
      </details>
    </div>
    <div>
      <h2>Closest film overlap</h2>
      {overlap ? <>
        <p className={styles.feature}>@{overlap.username}</p>
        <p className={styles.story}>{overlap.shared} shared films out of {overlap.union} distinct films between both diaries.</p>
        <p className={styles.note}>Highest shared fraction, including unrated films. Matching dates don’t prove a joint watch.</p>
      </> : <p>No shared films in this period.</p>}
      {twin && <details className={styles.detail} open={print}>
        <summary>Compare all {twin.rated} ratings</summary>
        <table className={styles.table}>
          <caption>Largest differences first</caption>
          <thead><tr><th>Film</th><th>@{data.subject}</th><th>@{twin.username}</th></tr></thead>
          <tbody>{twin.evidence.map((film, i) => <tr key={i}>
            <th scope="row">{title(film)}</th><td>{film.rating}</td><td>{film.their_rating}</td>
          </tr>)}</tbody>
        </table>
      </details>}
    </div>
  </div>;
}

function research(data: WrappedReport, period: WrappedYear) {
  const params = new URLSearchParams({
    tab: 'research', research_from: period.year + '-01-01', research_to: period.through,
  });
  (data.group.length ? data.group : [data.subject]).forEach(name => params.append('profiles', name));
  return '/films?' + params;
}

export function AllStats({ data }: { data: WrappedReport }) {
  const lists = new URLSearchParams({ tab: 'lists' });
  (data.group.length ? data.group : [data.subject]).forEach(name => lists.append('profiles', name));
  return <div className={styles.sheet}>
    <h2>All stats</h2>
    <p>Diary counts include repeat watches. Marked rewatches can refer to an earlier year. Taste counts use distinct films. A dash means not available or outside the period.</p>
    <p>Inspect diary entries: <Link href={research(data, data.current)}>{data.current.year}</Link> · <Link href={research(data, data.previous_full ?? data.previous)}>{data.previous.year}</Link></p>
    <p><Link href={'/tonight?' + lists}>Check all-time progress on imported public lists</Link></p>
    <table className={styles.table}>
      <caption>Calendar periods for {data.group.length ? data.group.length + ' profiles' : '@' + data.subject}, starting January 1</caption>
      <thead><tr>{headings(data).map(label => <th key={label} scope="col">{label}</th>)}</tr></thead>
      <tbody>{stats(data).map(([label, ...cells]) => <tr key={label}>
        <th scope="row">{label}</th>{cells.map((cell, i) => <td key={i}>{cell ?? '—'}</td>)}
      </tr>)}</tbody>
    </table>
  </div>;
}
