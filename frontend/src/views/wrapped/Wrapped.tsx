'use client';

import Link from 'next/link';
import { useEffect, useState } from 'react';
import { flushSync } from 'react-dom';
import { useSearchParams, useRouter } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { ArrowRight, ChevronDown } from 'lucide-react';

import { explicitGroup, requestedProfiles } from '../../lib/profileParams';
import { useAdminScope } from '../../hooks/useAdminScope';
import { useCurrentUser } from '../../hooks/useCurrentUser';
import { useTerminalSelection } from '../../hooks/useTerminalSelection';
import SelectionBar from '../../components/terminal/SelectionBar';
import { Changes, Circle, GroupAwards, Microgenres } from './Stories';
import { getWrapped, type WrappedReport } from '../../services/wrappedApi';
import { TheYear, Rhythm, Taste, Highlights, TwinChapter, AllStats } from './Chapters';
import Story from './Story';
import type { ChapterId } from './chapterStory';
import { ExportMenu } from './ExportMenu';
import { date } from './summary';
import styles from './Wrapped.module.css';

const chaptersFor = (group: boolean) => [
  { id: 'year', label: 'The year', View: TheYear },
  { id: 'rhythm', label: 'Rhythm', View: Rhythm },
  { id: 'taste', label: 'Taste', View: Taste },
  { id: 'microgenres', label: 'Microgenres', View: Microgenres },
  { id: 'highlights', label: 'Highlights', View: Highlights },
  { id: 'twin', label: group ? 'Awards' : 'LB twin', View: group ? GroupAwards : TwinChapter },
  { id: 'circle', label: 'Circle', View: Circle },
  { id: 'changes', label: 'Changes', View: Changes },
  { id: 'stats', label: 'All stats', View: AllStats },
] satisfies Array<{ id: ChapterId; label: string; View: React.ComponentType<{ data: WrappedReport }> }>;

// Mount the full report only for print, not behind every chapter. The
// browser snapshots synchronously when the user invokes its Print shortcut.
function usePrintMode() {
  const [printing, setPrinting] = useState(false);
  useEffect(() => {
    const media = window.matchMedia('print');
    const start = () => flushSync(() => setPrinting(true));
    const stop = () => setPrinting(false);
    const update = () => media.matches ? start() : stop();
    window.addEventListener('beforeprint', start);
    window.addEventListener('afterprint', stop);
    media.addEventListener('change', update);
    return () => {
      window.removeEventListener('beforeprint', start);
      window.removeEventListener('afterprint', stop);
      media.removeEventListener('change', update);
    };
  }, []);
  return printing;
}

export default function Wrapped() {
  const printing = usePrintMode();
  const params = useSearchParams();
  const router = useRouter();
  const user = useCurrentUser();
  const { effectiveScope } = useAdminScope();
  const group = params.get('wrapped_mode') === 'group';
  const chapters = chaptersFor(group);
  const { available, selected, isLoading, error, urlFor } = useTerminalSelection({ minSelection: 1 });
  const named = (value?: string | null) => available.find(p => p.toLowerCase() === value?.toLowerCase());
  const subject = named(params.get('subject')) ?? named(user.data?.letterboxd_username) ?? selected[0] ?? '';
  // Never replace an unavailable explicit group with the default six.
  const names = params.getAll('profiles');
  const members = names.length ? requestedProfiles(names, available) : selected;
  const scope = group ? members : available;
  const valid = group ? members.length >= 2 && members.length <= 50 : !!subject;
  const latest = new Date().getUTCFullYear();
  const requested = Number(params.get('wrapped_year'));
  const year = Number.isInteger(requested) && requested >= 1901 && requested <= latest ? requested : Math.min(latest, 2026);
  const index = Math.max(0, chapters.findIndex(c => c.id === params.get('chapter')));
  const { View } = chapters[index];
  const next = chapters[(index + 1) % chapters.length];

  // Scope is wider than the group's six default chips. A monitored admin
  // must not accidentally compare against the global library.
  const query = useQuery({
    queryKey: ['wrapped', user.data?.user_id, effectiveScope, scope, group ? null : subject, year],
    enabled: Boolean(valid && user.data && !error && !user.isError),
    queryFn: ({ signal }) => getWrapped(group ? null : subject, year, scope, signal),
    staleTime: 60_000,
    retry: false,
  });
  const data = !valid || query.isError || error || user.isError ? undefined : query.data;
  // A deliberately empty group (e.g. after changing scope) must stay
  // empty across chapter and mode changes, not become the default group.
  const keepGroup = group || params.has('profiles');
  const groupParams = explicitGroup(members);
  function href(changes: Record<string, string>) {
    return urlFor(keepGroup ? groupParams : [], {
      subject, wrapped_year: String(year), ...changes,
    });
  }

  return <section className={styles.wrap} aria-label="Film diary Wrapped">
    <div className={styles.header}>
      <h1><span>{year}</span> Wrapped</h1>
      <div className={styles.controls}>
        {!group && <label>
          <select aria-label="Wrapped profile" disabled={!available.length} value={subject}
            onChange={e => router.push(href({ subject: e.target.value }), { scroll: false })}>
            {available.map(name => <option key={name} value={name}>@{name}</option>)}
          </select>
          <ChevronDown size={18} aria-hidden />
        </label>}
        <label>
          <select aria-label="Wrapped year" value={year}
            onChange={e => router.push(href({ wrapped_year: e.target.value }), { scroll: false })}>
            {Array.from({ length: latest - 1900 }, (_, i) => <option key={i}>{latest - i}</option>)}
          </select>
          <ChevronDown size={18} aria-hidden />
        </label>
        {data && <ExportMenu key={JSON.stringify([group, scope, subject, year, effectiveScope])} data={data} />}
      </div>
    </div>
    <div className={styles.mode}>
      <nav aria-label="Wrapped mode">
        <Link aria-current={!group ? 'page' : undefined} href={href({ wrapped_mode: 'personal' })} scroll={false}>Personal</Link>
        <Link aria-current={group ? 'page' : undefined} href={urlFor(groupParams, { wrapped_mode: 'group', subject, wrapped_year: String(year) })} scroll={false}>Group</Link>
      </nav>
      {group && <details className={styles.picker} open={!valid}>
        <summary>Edit group · {members.length} selected</summary>
        <SelectionBar profiles={available} selected={members}
          isLocked={p => members.includes(p) ? members.length <= 1 : members.length >= 50}
          groupHrefFor={group => urlFor(group)}
          hrefFor={p => urlFor(members.includes(p) ? members.filter(n => n !== p) : [...members, p])} />
      </details>}
    </div>
    {error || user.isError || query.isError ? <p role="alert" className={styles.sheet}>
      Couldn’t load Wrapped for this scope. <button onClick={() => window.location.reload()}>Retry</button>
    </p> : isLoading || user.isPending || query.isLoading ? <p role="status">Reading both years…</p>
      : group && !valid ? <p className={styles.sheet}>Select 2–50 available profiles for Group Wrapped.</p>
      : !data ? <p className={styles.sheet}>No completed profiles here. <Link href="/data?tab=profiles">Check monitored profiles</Link></p> : <>
        {!!data.current.watches && <Story key={JSON.stringify([group, scope, subject, year, effectiveScope])}
          data={data} chapters={chapters} index={index}
          goTo={chapter => window.history.replaceState(null, '', href({ chapter }))} />}
        <nav className={styles.chapters} aria-label="Wrapped chapters">
          {chapters.map((c, i) => <Link key={c.id} href={href({ chapter: c.id })} scroll={false}
            aria-current={index === i ? 'page' : undefined}>{c.label}</Link>)}
        </nav>
        <div className={styles.screen} key={JSON.stringify([group, scope, subject, year, index])} aria-live="polite">
          {!data.current.watches && index !== chapters.length - 1
            ? <p className={styles.sheet}>No dated watches recorded for {group ? 'this group' : '@' + subject} in {year}. Try another year or open All stats to see {year - 1}.</p>
            : <View data={data} />}
        </div>
        <footer className={styles.footer}>
          <div>
            <p>Diary dates · {group ? data.group.length + ' profiles' : '@' + data.subject} · Jan 1 – {date(data.current.through)}, {year}. {data.current.rated} rated of {data.current.watches} watches.</p>
            <p>Compared through {date(data.previous.through)}, {year - 1}. Undated films excluded. <Link href="/data?tab=refreshes">Check coverage</Link></p>
          </div>
          <Link className={styles.next} href={href({ chapter: next.id })}>
            {index === chapters.length - 1 ? 'Start again' : 'Next: ' + next.label}<ArrowRight size={20} aria-hidden />
          </Link>
        </footer>
        {printing && <div className={styles.print}>
          <p>Diary dates for {group ? data.group.length + ' profiles' : '@' + data.subject} · Jan 1 – {date(data.current.through)}, {year}. Compared through {date(data.previous.through)}, {year - 1}. Undated films excluded.</p>
          {chapters.map(c => data.current.watches || c.id === 'stats'
            ? <div key={c.id}><h2>{c.label}</h2><c.View data={data} print /></div> : null)}
        </div>}
      </>}
  </section>;
}
