import Link from 'next/link';
import type { Pair, Trait, WrappedReport, WrappedYear } from '../../services/wrappedApi';
import { Inspect } from './Evidence';
import { count, date, dimensions, pairName, signed, title, traitName } from './summary';
import styles from './Wrapped.module.css';

type Props = { data: WrappedReport; print?: boolean };

function TagList({ trait, field, rated = false }: { trait: Trait; field: 'themes' | 'microgenres'; rated?: boolean }) {
  const values = rated ? trait.highest : trait.top;
  if (!values.length) return <p className={styles.note}>{rated ? 'No tag has three rated films yet.' : 'No tags recorded.'}</p>;
  return <ol className={styles.list}>{values.map(item =>
    <li key={item.label}>
      <span><Inspect field={field} label={item.label} rated={rated}>{item.label}</Inspect>
        {!rated && <small>{trait.examples?.[item.label]?.join(' · ')}</small>}</span>
      <strong>{'average' in item ? item.average + ' ★ · ' : ''}{item.films} {item.films === 1 ? 'film' : 'films'}</strong>
    </li>)}</ol>;
}

export function Microgenres({ data, print }: Props) {
  const { current: y, previous: before, evolution } = data;
  const { themes, microgenres: tags } = y.taste;
  const lead = tags.top[0];
  const shift = evolution.traits.microgenres;
  const review = data.catalogue?.pair_review;
  const params = new URLSearchParams({ tab: 'microgenres' });
  (data.group.length ? data.group : [data.subject]).forEach(name => params.append('profiles', name));
  return <>
    <div className={styles.ticket}>
      <div>
        <h2>{lead?.films === 1 ? 'One-film combinations' : 'Most watched microgenre'}</h2>
        <p className={styles.feature}>{lead?.label ?? 'Not enough metadata'}</p>
        {lead && <p className={styles.story}>{count(lead.films)} of {count(tags.known_films)} tagged {tags.known_films === 1 ? 'film' : 'films'}.{tags.top_ties != null && tags.top_ties > 1 && ' One of ' + count(tags.top_ties) + ' tied.'}</p>}
        <p>{count(tags.distinct)} distinct {tags.distinct === 1 ? 'combination' : 'combinations'} · {count(tags.known_films)} of {count(y.films)} films tagged.</p>
        {tags.recurring != null && tags.singletons != null && tags.distinct > 0 && <p>
          <Inspect field="microgenres" frequency="recurring">{count(tags.recurring)} on multiple films</Inspect>
          {' · '}<Inspect field="microgenres" frequency="singletons">{count(tags.singletons)} on one film</Inspect>
        </p>}
        <p className={styles.note}>{review
          ? 'Only genre and theme pairs selected film by film from synopses or cited sources count here. One film can support more than one pairing.'
          : 'These are generated combinations of each genre and recorded theme, not individually reviewed pairings or official Nanocrowd genres.'}</p>
      </div>
      <div>
        <h2>Highest rated microgenre</h2>
        <p className={styles.feature}>{tags.highest[0]?.label ?? 'No qualifying tag'}</p>
        {tags.highest[0] && <p className={styles.story}>{tags.highest[0].average} ★ across {tags.highest[0].films} rated films.
          {tags.highest_ties != null && tags.highest_ties > 1 && ' One of ' + count(tags.highest_ties) + ' tied at this score.'}</p>}
        {tags.eligible != null && <p className={styles.note}>{count(tags.eligible)} {tags.eligible === 1 ? 'combination' : 'combinations'} with at least three rated films. Ties use unrounded scores.</p>}
        {shift && <p>Recorded only in {y.year}: {shift.new_count} combinations. Only in {before.year}: {shift.gone_count}.</p>}
        {!!y.cinema.rare.length && <p className={styles.note}>Rare in this diary: {y.cinema.rare.map(t => t.label + ' (' + t.films + ')').join(' / ')}</p>}
      </div>
    </div>
    <div className={styles.sheet}>
      <h2>Behind the tags</h2>
      {review && <p><strong>{count(review.reviewed)} of {count(review.reviewed + review.pending + review.changed)} distinct films reviewed</strong> across both years.
        {' '}{count(review.pairs)} pairings selected with AI assistance.
        {review.automatic ? ' ' + count(review.automatic) + (review.automatic === 1 ? ' film was' : ' films were') + ' reviewed automatically against the TMDB synopsis.' : null}
        {' '}This measures review coverage, not every possible interpretation.</p>}
      <div className={styles.tagTools}>
        <Inspect field="themes" prominent>Search {themes.distinct.toLocaleString('en-US')} themes</Inspect>
        <Inspect field="microgenres" prominent>Browse all microgenres</Inspect>
        {review && <Inspect field="themes" original prominent>Search original tags</Inspect>}
        {!print && y.films > themes.known_films && <Inspect field="themes" missing>
          {y.films - themes.known_films} {review ? 'awaiting review' : 'films without themes'}
        </Inspect>}
      </div>
      <small>Theme coverage: {count(themes.known_films)} of {count(y.films)} films in {y.year} · {count(before.taste.themes.known_films)} of {count(before.films)} in {before.year}.
        {' '}{review ? 'Original tags are kept for reference, not ranked automatically.' : 'Filtered keywords and reviewed additions can still miss a theme.'}</small>
      <p>Up to 20 per ranking and five example films per tag. Each film counts once. Averages need three rated films and use the last rating per person per film, averaged across viewers.</p>
      <TagList trait={tags} field="microgenres" />
      {([['Highest rated microgenres', tags, true], ['Most watched themes', themes, false], ['Highest rated themes', themes, true]] as const).map(([name, trait, rated]) =>
        <details key={name} className={styles.detail} open={print}>
          <summary>{name}</summary><TagList trait={trait} field={trait === tags ? 'microgenres' : 'themes'} rated={rated} />
        </details>)}
      <p><Link href={'/films?' + params}>Explore microgenres across the full library</Link>{review && ' · Includes generated combinations'}</p>
    </div>
  </>;
}

function Award({ name, award }: { name: string; award: WrappedYear['social']['favourite'] }) {
  return <div>
    <h2>{name}</h2>
    <p className={styles.feature}>{title(award) ?? 'No winner'}</p>
    {award && <>
      <p className={styles.story}>{award.mean} ★ average · {award.range} star spread</p>
      <p>{Object.entries(award.ratings).map(([person, stars]) => '@' + person + ' ' + stars + ' ★').join(' · ')}</p>
    </>}
  </div>;
}

export function GroupAwards({ data }: Props) {
  const { social: s, active_peers, overlap, peers } = data.current;
  const group = !!data.group.length;
  const minimum = (group ? peers : peers + 1) === 2 ? 2 : 3;
  return <>
    <div className={styles.ticket}>
      <Award name="Group favourite" award={s.favourite} />
      <Award name="Most divisive" award={s.split} />
    </div>
    <div className={styles.sheet}>
      <h2>Room for debate</h2>
      <p>{s.contenders} {group ? 'films' : 'films from this diary'} had at least {minimum} raters. {s.loved} received only scores of 4 ★ or more, and {s.divisive} had a gap of at least two stars.</p>
      <p>Last rating per person. Highest mean wins favourite; widest nonzero gap wins most divisive. More raters break ties.</p>
      {group && <>
        <h3>{active_peers} of {peers} members logged films</h3>
        {overlap && <p>Closest overlap: {pairName(overlap, true)} shared {overlap.shared} of {overlap.union} films in their combined diaries.</p>}
        <table className={styles.table}>
          <caption>Solo films appear in just one member’s diary. Stars are per rated film.</caption>
          <thead><tr><th>Profile</th><th>Logs</th><th>Films</th><th>Solo</th><th>Avg ★</th></tr></thead>
          <tbody>{s.members.map(m => <tr key={m.name}>
            <th scope="row">@{m.name}</th><td>{m.watches}</td><td>{m.films}</td><td>{m.solo}</td><td>{m.mean ?? '—'}</td>
          </tr>)}</tbody>
        </table>
      </>}
    </div>
  </>;
}

function boardKey(p: Pair) { return p.left + ':' + p.username; }

function Leaderboard({ data, print }: Props) {
  const { current: { social: s }, previous, group } = data;
  const ranks = new Map(previous.social.board.filter(p => p.score !== null).map((p, i) => [boardKey(p), i + 1]));
  return <details className={styles.detail} open={print}>
    <summary>Compatibility leaderboard · {s.board.length} pairs</summary>
    <p>Ranked by Pearson r × n / (n + {data.minimum_shared}), using each person’s last rating per film. A rank needs {data.minimum_shared} shared ratings with variation on both sides. A higher correlation means similar ups and downs, not necessarily equal scores.</p>
    <table className={styles.table}>
      <caption>{data.current.year} vs {previous.year} rank · raw correlation · identical / shared ratings</caption>
      <thead><tr><th>Match</th><th>Now</th><th>Prior</th><th>r</th><th>Exact</th></tr></thead>
      <tbody>{s.board.map((p, i) => <tr key={boardKey(p)}>
        <th scope="row">{pairName(p, !!group.length)}</th>
        <td>{p.score === null ? '—' : i + 1}</td><td>{ranks.get(boardKey(p)) ?? '—'}</td>
        <td>{p.correlation?.toFixed(2) ?? '—'}</td><td>{p.exact}/{p.rated}</td>
      </tr>)}</tbody>
    </table>
  </details>;
}

export function Circle({ data, print }: Props) {
  const { current: { social: s, active_peers }, evolution: { friendship } } = data;
  const group = !!data.group.length;
  const match = (p: Pair) => pairName(p, group);
  const best = s.board[0];
  if (!s.board.length || active_peers < (group ? 2 : 1)) return <div className={styles.sheet}>
    <h2>Circle</h2><p>Two active diaries are needed for connections in this period.</p>
  </div>;
  return <>
    <div className={styles.ticket}>
      <div>
        <h2>Movie soulmate</h2>
        <p className={styles.feature}>{s.soulmate ? match(s.soulmate) : 'No match yet'}</p>
        <p className={styles.story}>{s.soulmate ? s.soulmate.exact + ' identical scores out of ' + s.soulmate.rated + ' shared ratings.' : 'Needs at least five shared ratings and one exact match.'}</p>
        {s.nemesis && <p>Rating nemesis: {match(s.nemesis)} · r = {s.nemesis.correlation} across {s.nemesis.rated} films.</p>}
        {group && (best?.score ?? 0) > 0 && <p>Closest tastes: {match(best)} · r = {best.correlation} on {best.rated} films.</p>}
      </div>
      <div>
        <h2>Same film, same date</h2>
        <p className={styles.feature}>{s.same_day} {s.same_day === 1 ? 'film' : 'films'}</p>
        <p className={styles.story}>{s.shared} shared overall · {s.solo} logged by one person only.</p>
        {s.encounters.map(e => <p key={e.date + e.film}>{date(e.date)} · {e.film} · {e.viewers} people</p>)}
        <p className={styles.note}>Matching diary dates don’t establish joint viewing.</p>
      </div>
    </div>
    <div className={styles.sheet}>
      <h2>Connections</h2>
      {friendship && <p><strong>Unexpected friendship:</strong> {match(friendship.pair)} went from r = {friendship.before.correlation} to {friendship.pair.correlation}. Different samples: {friendship.before.rated} and {friendship.pair.rated} films.</p>}
      {s.shadow && <p><strong>Diary shadow:</strong> @{s.shadow} first logged {s.shadow_count} of the same films 1–7 days later. {s.echoes.map(e => e.film + ' (+' + e.days + 'd)').join(' · ')}</p>}
      {s.first_count > 0 && <p><strong>First to log:</strong> @{s.leader} was first, without a tie, on {s.first_count} of {s.popular} films logged by at least three people. {s.first_examples.join(' · ')}</p>}
      {s.solo_examples.length > 0 && <p><strong>Lone wolf picks:</strong> {s.solo_examples.join(' · ')}</p>}
      {s.bias !== null && <p>Across {s.peer_sample} films rated by both this profile and peers, scores averaged {signed(s.bias)} ★ versus the others’ mean. Mean absolute gap: {s.distance} ★.</p>}
      {group && <><h3>Taste clusters</h3>
        {s.clusters.map(names => <p key={names[0]}>@{names.join(' · @')}</p>)}
        <p>{!s.clusters.length && 'No qualifying clusters. '}A link needs an adjusted correlation of at least 0.35. Members can be connected through someone else.</p>
      </>}
      <Leaderboard data={data} print={print} />
    </div>
    {!group && <GroupAwards data={data} />}
  </>;
}

export function Changes({ data, print }: Props) {
  const { current: y, previous: p, evolution: e } = data;
  if (!p.watches) return <p className={styles.sheet}>No dated watches recorded in {p.year}.</p>;
  return <>
    <div className={styles.ticket}>
      <div>
        <h2>Outside the top three genres</h2>
        <p className={styles.feature}>{y.cinema.explore !== null ? y.cinema.explore + '%' : 'Unknown'}</p>
        {y.cinema.core.length > 0 && <p>{y.cinema.outside} of {y.taste.genres.known_films} tagged films had none of these: {y.cinema.core.join(', ')}.</p>}
        {e.explore !== null && <p className={styles.note}>{signed(e.explore)} percentage points vs {p.year}, using each year’s own top three.</p>}
      </div>
      <div>
        <h2>Change since {p.year}</h2>
        <p className={styles.feature}>{signed(y.watches - p.watches)} watches</p>
        {e.rating !== null && <p>Mean diary rating: {signed(e.rating)} ★ ({p.rated} → {y.rated} ratings).</p>}
        {e.distance !== null && <p>Absolute gap to peers: {signed(e.distance)} ★ ({p.social.peer_sample} → {y.social.peer_sample} films).</p>}
        {e.length !== null && <p>Median runtime: {signed(e.length)} minutes.</p>}
        {e.age !== null && <p>Average film age: {signed(e.age)} years.</p>}
      </div>
    </div>
    <div className={styles.sheet}>
      <h2>What changed in the diary</h2>
      <p><strong>{y.year} vs {p.year}</strong></p>
      <small>Up to 10 examples per year, ranked by distinct films. “Only” means recorded in one year. Missing tags don’t prove a theme disappeared.</small>
      {dimensions.map(key => {
        const shift = e.traits[key];
        return <details key={key} className={styles.detail} open>
          <summary>{traitName(key)} · {shift ? shift.new_count + ' only in ' + y.year + ' / ' + shift.gone_count + ' only in ' + p.year : 'not recorded in both years'}</summary>
          {(key === 'themes' || key === 'microgenres') && <small>
            {data.catalogue?.pair_review ? 'Reviewed films' : 'Films tagged'}: {y.taste[key].known_films}/{y.films} in {y.year} · {p.taste[key].known_films}/{p.films} in {p.year}.
          </small>}
          {shift && [shift.new, shift.gone].map((labels, side) =>
            <div key={side} className={styles.shifts}>
              <strong>Only in {side ? p.year : y.year}</strong>
              {!labels.length ? 'None recorded' : print ? labels.join(' · ') : labels.map(name => <Inspect key={name} field={key} label={name} past={!!side}>{name}</Inspect>)}
            </div>)}
          <Inspect field={key} prominent>Compare all {traitName(key)}</Inspect>
        </details>;
      })}
    </div>
  </>;
}
