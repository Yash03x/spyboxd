'use client';

import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { ArrowRight, ArrowUpRight } from 'lucide-react';

import { Avatar, Backdrop, Poster, Stars } from '../../components/cinema/Artwork';
import { count, dayLabel } from '../../components/cinema/format';
import { ScopeSwitch } from '../../components/terminal/StatusBar';
import { explicitGroup } from '../../lib/profileParams';
import { useDiscovery } from '../../hooks/useDiscovery';
import { useTerminalSelection } from '../../hooks/useTerminalSelection';
import { useScopedProfiles } from '../../hooks/useScopedProfiles';
import { evidenceUrl, type Discovery } from '../../services/discoveryApi';
import DiaryFilters from './DiaryFilters';
import Rhythm from './Rhythm';
import SharedStories from './SharedStories';

function personUrl(profiles: string[], subject: string) {
  const params = new URLSearchParams({ tab: 'one', subject });
  profiles.forEach(name => params.append('profiles', name));
  return `/people?${params}`;
}

export function RecentShelf({ data }: { data: Discovery }) {
  const profiles = useScopedProfiles();
  if (!data.recent.length) return null;
  return <div className="cinema-block" role="region" aria-label="Recently watched">
    <div className="cinema-heading">
      <h2>Recently watched</h2>
      <Link href={evidenceUrl(data)} prefetch={false}>View diary <ArrowRight aria-hidden /></Link>
    </div>
    <div className="cinema-shelf">
      {data.recent.map(item => {
        const profile = profiles.data?.find(p => p.username === item.username);
        const description = `${item.title} · @${item.username} · ${dayLabel(item.date, true)}${item.rewatch ? ' · Rewatch' : ''}`;
        return <div className="cinema-slide" key={item.event_id}>
          <Link className="cinema-cover" aria-label={description} prefetch={false}
            href={evidenceUrl({ ...data, profiles: [item.username] }, item.movie_id, item.date)}>
            <Poster src={item.poster_url} title={item.title} year={item.year} />
            <span className="cinema-caption">{item.title} · {dayLabel(item.date)}{item.rewatch ? ' · Rewatch' : ''}</span>
          </Link>
          <div className="cinema-byline">
            <Link href={personUrl(data.profiles, item.username)} prefetch={false}
              title={`Profile: @${item.username}`}>
              <Avatar name={item.username} src={profile?.profile_image_url || profile?.avatar_url} />
              <span className="truncate">@{item.username}</span>
            </Link>
            <Stars rating={item.rating} />
          </div>
        </div>;
      })}
    </div>
  </div>;
}

export default function DiscoveryFeature() {
  const params = useSearchParams();
  const requested = params.getAll('profiles').flatMap(value => value.split(','));
  const selection = useTerminalSelection({ minSelection: 1, maxSelection: 50, defaultCount: requested.length ? 0 : 50 });
  const { available, selected } = selection;
  const profiles = useScopedProfiles();
  const period = Number(params.get('days'));
  const days = [7, 30, 90].includes(period) ? period : 30;
  const query = useDiscovery(selected, days);
  const data = query.data;
  const feature = data?.featured;
  const year = new Date().getUTCFullYear();
  const wrapped = selection.urlFor(requested.length ? explicitGroup(selected) : selected, {
    tab: 'wrapped', wrapped_year: String(year), wrapped_mode: 'personal', chapter: null,
  });
  const loading = selection.isLoading || !selection.isInitialized || query.isLoading;
  const unavailable = requested.some(name => !selected.some(p => p.toLowerCase() === name.trim().toLowerCase()));
  function apply(names: string[], nextDays: number) {
    window.history.pushState(null, '', selection.urlFor(names, { days: String(nextDays) }));
  }

  return <div className="cinema" role="region" aria-label="Diary highlights">
    <div className="cinema-hero">
      <Backdrop src={feature ? feature.backdrop_url || feature.poster_url : '/marquee.webp'} />
      <div className="cinema-controls">
        <DiaryFilters profiles={selected} available={available} days={days} apply={apply} />
        <Link href={wrapped}>{year} Wrapped <ArrowUpRight aria-hidden /></Link>
      </div>
      <ScopeSwitch />
      <div className="cinema-story" aria-live="polite">
        {feature && data ? <>
          <h2 className="cinema-title" data-long={feature.title.length > 27}>{feature.title}</h2>
          <p>{count(feature.viewers, 'person', 'people')} watched <i>·</i> {count(feature.watches, 'diary entry', 'diary entries')} <i>·</i> {count(feature.rewatches, 'rewatch', 'rewatches')}</p>
          <Link className="cinema-cta" href={evidenceUrl(data, feature.movie_id)} prefetch={false}>See the watches <ArrowRight aria-hidden /></Link>
          <p className="cinema-note">{feature.viewers > 1 ? 'Shared film, not necessarily watched together.' : `Last watched ${dayLabel(feature.last, true)}.`}</p>
        </> : selection.error || query.isError ? <>
          <h2>Couldn’t load the diary</h2>
          <button type="button" className="cinema-cta" onClick={() => selection.error ? profiles.refetch() : query.refetch()}>Try again</button>
        </> : loading ? <p role="status">Loading the diary…</p> : <>
          <h2>{selected.length ? 'No entries in this period' : 'Choose an imported profile'}</h2>
          <p>{selected.length ? 'Try another group or a longer period. Only dated watches are included.' : available.length ? 'Select an available profile to see their diary.' : 'The diary needs at least one completed import.'}</p>
          <Link href="/data?tab=refreshes" className="cinema-cta">Check imports <ArrowRight aria-hidden /></Link>
        </>}
        {data && query.isError ? <p>Showing the last loaded diary. <button onClick={() => query.refetch()}>Retry</button></p> : null}
        {!loading && (unavailable || (!requested.length && available.length > 50)) ?
          <p className="cinema-note">{unavailable ? 'Some selected profiles are unavailable or outside the 50-profile limit.' : 'Showing the first 50 imported profiles.'}</p> : null}
      </div>
    </div>
    {data && <>
      <RecentShelf data={data} />
      <Rhythm data={data} available={available} apply={apply} key={data.from + data.to + data.profiles.join(',')} />
      <SharedStories data={data} />
    </>}
    <div className="cinema-coverage">
      <Link href="/data?tab=refreshes">Check diary coverage <ArrowUpRight size={16} aria-hidden /></Link>
      <a href="#main-content">All overview panels <ArrowRight size={16} aria-hidden /></a>
    </div>
  </div>;
}
