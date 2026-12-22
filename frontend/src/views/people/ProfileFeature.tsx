'use client';

import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { ArrowRight, ArrowUpRight, ChevronDown } from 'lucide-react';

import { Avatar, Backdrop, Poster, Stars } from '../../components/cinema/Artwork';
import FilmShelf from '../../components/cinema/FilmShelf';
import { count, dayLabel } from '../../components/cinema/format';
import { ScopeSwitch } from '../../components/terminal/StatusBar';
import { useDiscovery } from '../../hooks/useDiscovery';
import { useScopedProfiles } from '../../hooks/useScopedProfiles';
import { explicitGroup, requestedProfiles } from '../../lib/profileParams';
import { canonicalLetterboxdFilmUrl } from '../../lib/letterboxd';
import { peopleApi, profileStatsApi } from '../../services/api';
import { evidenceUrl } from '../../services/discoveryApi';

interface Props {
  subject: string;
  available: string[];
  subjectHref: (name: string) => string;
  compareHref: string | null;
}

export default function ProfileFeature({ subject, available, subjectHref, compareHref }: Props) {
  const router = useRouter();
  const profile = useScopedProfiles().data?.find(p => p.username === subject);
  // Same keys and freshness as the panels below: mounting the portrait never
  // duplicates a stats or favourites request, even on a slow first visit.
  const stats = useQuery({
    queryKey: ['profile-stats', subject], queryFn: () => profileStatsApi.getStats(subject),
    enabled: !!subject, staleTime: 300_000, refetchOnWindowFocus: false,
  });
  const favourites = useQuery({
    queryKey: ['people-favourites', subject], queryFn: () => peopleApi.getFavourites(subject),
    enabled: !!subject, staleTime: 300_000, refetchOnWindowFocus: false,
  });
  const diary = useDiscovery(subject ? [subject] : [], 90);
  const films = favourites.data?.favourites.slice(0, 4) ?? [];
  const genres = stats.data?.genres.slice(0, 6) ?? [];
  const max = Math.max(1, ...genres.map(g => g.count));
  const recent = diary.data?.recent ?? [];
  const backdrop = films.find(f => f.backdrop_url)?.backdrop_url || recent.find(f => f.backdrop_url)?.backdrop_url
    || films.find(f => f.poster_url)?.poster_url || '/marquee.webp';
  const year = new Date().getUTCFullYear();
  // A person is the subject of Personal, not a replacement for the group.
  const requested = useSearchParams().getAll('profiles');
  const wrapped = new URLSearchParams({ tab: 'wrapped', subject, wrapped_year: String(year) });
  if (requested.length) {
    for (const name of explicitGroup(requestedProfiles(requested, available))) wrapped.append('profiles', name);
  }
  const title = subject ? `@${subject}` : 'People';

  return <div className="cinema cinema-profile" role="region" aria-label="Profile snapshot">
    <div className="cinema-hero">
      <Backdrop src={backdrop} />
      <ScopeSwitch />
      {subject ? <div className="cinema-person">
        <Avatar src={profile?.profile_image_url || profile?.avatar_url} name={subject} />
        <div className="min-w-0">
          <label className="cinema-name">
            <span>{title}</span> <ChevronDown aria-hidden />
            <select aria-label="View profile" value={subject}
              onChange={event => router.push(subjectHref(event.currentTarget.value), { scroll: false })}>
              {available.map(name => <option key={name} value={name}>@{name}</option>)}
            </select>
          </label>
          {stats.data && <p>
            {count(stats.data.totals.films, 'film')} · {stats.data.coverage.rated_films.toLocaleString()} rated
            {stats.data.totals.average_rating != null &&
              <> · {stats.data.totals.average_rating.toFixed(1)} <span className="text-[#ffc46b]">★</span> average</>}
          </p>}
          <div className="cinema-person-actions">
            {compareHref && <Link prefetch={false} href={compareHref}>Compare <ArrowRight aria-hidden /></Link>}
            <Link prefetch={false} href={`/overview?${wrapped}`}>
              {year} Wrapped <ArrowUpRight aria-hidden />
            </Link>
          </div>
        </div>
      </div> : <h2>{available.length ? 'Select a profile' : 'Profile snapshot'}</h2>}
    </div>
    {subject && <>
      <div className="cinema-favourites">
        <FilmShelf title={films.length === 4 ? 'Four favourites' : 'Favourites'} empty={
          <p>{favourites.isLoading ? 'Loading favourites…' : favourites.isError ?
            <button onClick={() => favourites.refetch()}>Retry favourites</button> : 'No favourites recorded for this profile.'}</p>
        }>
          {films.map(f => {
            const cover = <Poster src={f.poster_url} title={f.title} year={f.year} />;
            const href = canonicalLetterboxdFilmUrl(f.letterboxd_url);
            return href
              ? <a key={f.position} href={href} target="_blank" rel="noreferrer">{cover}</a>
              : <a key={f.position} href="#insight-their-four-favourites-1">{cover}</a>;
          })}
        </FilmShelf>
      </div>
      <nav className="cinema-links" aria-label="Profile shortcuts">
        <a href="#snapshot">Snapshot</a>
        <a href="#insight-genres-decades-countries-credits-11">Taste</a>
        <a href="#insight-their-year-month-by-month-5">Timeline</a>
        <a href="#insight-getting-harsher-or-softer-13">Ratings</a>
        <a href="#main-content">All panels</a>
      </nav>
      <div id="snapshot" className="cinema-snapshot" tabIndex={-1}>
        <div>
          <h2>Taste fingerprint</h2>
          {genres.length ? <>
            {genres.map(g => <div key={g.label} className="cinema-genre">
              <span>{g.label}</span> <span>{g.count}</span>
              <span><span style={{ width: `${100 * g.count / max}%` }} /></span>
            </div>)}
            <p className="cinema-method">Films by genre · {stats.data?.coverage.films_enriched} of {stats.data?.coverage.films_total} films with metadata. Genres can overlap.</p>
          </> : <p>{stats.isLoading ? 'Loading genres…' : stats.isError ?
            <button onClick={() => stats.refetch()}>Retry genres</button> : 'No genre metadata yet.'}</p>}
        </div>
        <div>
          <h2>Recent watches</h2>
          {diary.data && recent.length ? recent.slice(0, 4).map(f => <Link className="cinema-latest" key={f.event_id}
            href={evidenceUrl(diary.data!, f.movie_id, f.date)} prefetch={false}>
            <span className="cinema-still"><Backdrop src={f.backdrop_url || f.poster_url} /></span>
            <span>{f.title}<small>{dayLabel(f.date, true)}{f.rewatch ? ' · Rewatch' : ''}</small></span>
            <Stars rating={f.rating} />
          </Link>) : <p>{diary.isLoading ? 'Loading watches…' : diary.isError ?
            <button onClick={() => diary.refetch()}>Retry diary</button> : 'No dated watches in the last 90 days.'}</p>}
        </div>
      </div>
    </>}
  </div>;
}
