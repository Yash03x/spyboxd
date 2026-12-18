'use client';

import Link from 'next/link';
import { ArrowRight } from 'lucide-react';

import { Poster } from '../../components/cinema/Artwork';
import { count, dayLabel } from '../../components/cinema/format';
import { evidenceUrl, type Discovery } from '../../services/discoveryApi';

export default function SharedStories({ data }: { data: Discovery }) {
  const { match, shared, split, rising, profiles } = data;
  if (profiles.length < 2) return null;
  const ratings = Object.entries(split?.ratings ?? {}).sort((a, b) => b[1] - a[1]);
  const trends = new URLSearchParams({ tab: 'trends' });
  profiles.forEach(p => trends.append('profiles', p));
  return <div className="cinema-block" role="region" aria-label="Group highlights">
    <div className="cinema-heading">
      <h2>Shared obsessions</h2>
      <Link href={`/films?${trends}`}>Group trends <ArrowRight aria-hidden /></Link>
    </div>
    {shared.length ? <div className="cinema-shelf">
      {shared.map(f => <Link className="cinema-slide" href={evidenceUrl(data, f.movie_id)} key={f.movie_id} prefetch={false}>
        <Poster src={f.poster_url} title={f.title} year={f.year} />
        <strong>{f.title}</strong>
        <span className="cinema-method">{f.viewers} people · {count(f.watches, 'watch', 'watches')}</span>
      </Link>)}
    </div> : <p className="cinema-method">No film appears in two selected diaries in this period. Try a longer window or a different group.</p>}
    <div className="cinema-highlights">
      {rising && <div>
        <h3>Gaining ground</h3>
        <Link href={evidenceUrl(data, rising.movie_id)}>{rising.title} <ArrowRight aria-hidden /></Link>
        <p>{rising.viewers} viewers, up from {rising.previous_viewers} in the previous {data.period_days} days ({dayLabel(data.previous_from)} – {dayLabel(data.previous_to)}).</p>
      </div>}
      {split && <div>
        <h3>Biggest split</h3>
        <Link href={evidenceUrl(data, split.movie_id)}>{split.title} <ArrowRight aria-hidden /></Link>
        <p>@{ratings[0][0]} rated it {ratings[0][1]}★. @{ratings.at(-1)?.[0]} gave it {ratings.at(-1)?.[1]}★. Latest rated entry per viewer.</p>
      </div>}
      <div>
        <h3>Taste twins</h3>
        {match ? <>
          <Link href={`/people?tab=two&profiles=${encodeURIComponent(match.left)}&profiles=${encodeURIComponent(match.username)}`}>
            @{match.left} &amp; @{match.username} <ArrowRight aria-hidden />
          </Link>
          <p>Rating correlation {match.correlation.toFixed(2)} across {match.rated} films. {match.exact} exact matches.</p>
        </> : <p>No positive match yet. Both people need to rate at least five of the same films and give more than one score.</p>}
      </div>
    </div>
    {match && <details className="cinema-evidence">
      <summary>Compare all {match.rated} rated films</summary>
      <p>Latest rated entry per person and film in this period. We rank positive Pearson correlations by r × n / (n + 5), giving less weight to small samples. Adjusted score: {match.score.toFixed(3)}.</p>
      <table>
        <thead><tr><th>Film</th><th>@{match.left}</th><th>@{match.username}</th></tr></thead>
        <tbody>{match.evidence.map(row => <tr key={row.movie_id}>
          <td><Link prefetch={false} href={evidenceUrl({ ...data, profiles: [match.left, match.username] }, row.movie_id)}>
            {row.title}{row.year ? ` (${row.year})` : ''}
          </Link></td>
          <td>{row.rating}★</td><td>{row.their_rating}★</td>
        </tr>)}</tbody>
      </table>
    </details>}
  </div>;
}
