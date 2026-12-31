'use client';

import Link from 'next/link';
import { useEffect, useRef, useState } from 'react';
import { flushSync } from 'react-dom';
import { useSearchParams, useRouter } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { ArrowRight, ChevronDown, List } from 'lucide-react';

import { count as quantity } from '../../components/terminal/plural';
import { explicitGroup, requestedProfiles } from '../../lib/profileParams';
import { useAdminScope } from '../../hooks/useAdminScope';
import { useCurrentUser } from '../../hooks/useCurrentUser';
import { useTerminalSelection } from '../../hooks/useTerminalSelection';
import SelectionBar from '../../components/terminal/SelectionBar';
import { Changes, Circle, GroupAwards, Microgenres } from './Stories';
import { getWrapped, type WrappedReport } from '../../services/wrappedApi';
import { TheYear, Rhythm, Taste, Highlights, TwinChapter, AllStats } from './Chapters';
import Story from './Story';
import { YearLead } from './YearLead';
import type { ChapterId } from './chapterStory';
import { FilmInspector } from './Evidence';
import { ExportMenu } from './ExportMenu';
import { count, date, title } from './summary';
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

function ChapterIndex({ chapters, index, href, through }: {
  chapters: ReturnType<typeof chaptersFor>;
  index: number;
  href: (changes: Record<string, string>) => string;
  through: string;
}) {
  const [expanded, setExpanded] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  function close() {
    if (!expanded) return;
    setExpanded(false);
    trigger.current?.focus({ preventScroll: true });
  }
  return <nav className={styles.chapters} aria-label="Wrapped chapters"
    onKeyDown={event => { if (event.key === 'Escape') close(); }}>
    <button ref={trigger} type="button" onClick={() => setExpanded(!expanded)} aria-expanded={expanded}
      aria-label={'Choose chapter: ' + chapters[index].label}>
      <List size={18} aria-hidden />{chapters[index].label}<ChevronDown size={18} aria-hidden />
    </button>
    <div>
      {chapters.map((c, i) => <Link key={c.id} href={href({ chapter: c.id })} scroll={false} onClick={close}
        aria-current={index === i ? 'page' : undefined}>{c.label}</Link>)}
    </div>
    <time dateTime={through}>{through}</time>
  </nav>;
}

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

function CatalogueNotice({ data }: { data: WrappedReport }) {
  const intake = Object.entries(data.catalogue?.intake ?? {});
  const review = data.catalogue?.pair_review;
  const pending = review ? review.pending + review.changed : 0;
  if (!intake.length && !pending) return <CheckpointNotice data={data} />;
  const films = new Map([...data.previous.evidence, ...data.current.evidence].map(f => [f.movie_id, f]));
  return <>
    {pending > 0 && <details className={styles.detail}>
      <summary>Excluded from tag rankings · {count(pending)} {pending === 1 ? 'film' : 'films'}</summary>
      <p>These watches count, but their themes and microgenres need review before they can rank.</p>
      <ul className={styles.list}>
        {[...films.values()].filter(f => f.pair_status === 'pending' || f.pair_status === 'changed').map(f =>
          <li key={f.movie_id}><span>{title(f)}<small>{f.pair_status === 'changed' ? 'Evidence changed'
            : f.pair_method === 'inconclusive' ? 'No clear pairing in the synopsis' : 'Awaiting review'}</small></span></li>)}
      </ul>
    </details>}
    {intake.length > 0 && <details className={styles.detail}>
      <summary>Incomplete film checks · {count(intake.length)}</summary>
      <p>Watches count even when some credits or themes are unknown. Check these titles before sharing.</p>
      <ul className={styles.list}>
        {intake.map(([id, state]) => {
          const film = films.get(Number(id));
          return film ? <li key={id}><span>{title(film)}<small>{state === 'review' ? 'Needs review' : 'Verification pending'}</small></span></li> : null;
        })}
      </ul>
    </details>}
    <CheckpointNotice data={data} />
  </>;
}

function CheckpointNotice({ data }: { data: WrappedReport }) {
  const check = data.catalogue?.checkpoint;
  if (check?.status === 'unavailable') {
    return <p role="alert" className={styles.sheet}>The catalogue checkpoint could not be verified. Review the metadata before sharing.</p>;
  }
  if (check?.status !== 'changed' || !check.changes) return null;
  const films = new Map([...data.previous.evidence, ...data.current.evidence].map(f => [f.movie_id, f]));
  return <details className={styles.detail}>
    <summary>Review catalogue changes before sharing · {count(Object.keys(check.changes).length)}</summary>
    <p>These titles are new or have changed since the saved catalogue. Current credits are shown.</p>
    <ul className={styles.list}>
      {Object.entries(check.changes).map(([id, fields]) => {
        const film = films.get(Number(id));
        if (!film) return null;
        return <li key={id}><span>{title(film)}<small>{fields[0] === 'new' ? 'New to the catalogue' : 'Changed: ' + fields.join(', ')}</small></span></li>;
      })}
    </ul>
  </details>;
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
  const { View, id, label } = chapters[index];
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
      {query.isError && (query.error as { response?: { status?: number } })?.response?.status === 503
        ? 'Wrapped is unavailable. Check the catalogue corrections before exporting.'
        : 'Couldn’t load Wrapped for this scope.'} <button onClick={() => window.location.reload()}>Retry</button>
    </p> : isLoading || user.isPending || query.isLoading ? <p role="status">Reading both years…</p>
      : group && !valid ? <p className={styles.sheet}>Select 2–50 available profiles for Group Wrapped.</p>
      : !data ? <p className={styles.sheet}>No completed profiles here. <Link href="/data?tab=profiles">Check monitored profiles</Link></p> : <>
        {data.catalogue && data.catalogue.reviews !== 'pinned' && <p role="status" className={styles.sheet}>
          {data.catalogue.reviews === 'provider_only' ? 'Provider metadata only. Local corrections are not loaded.'
            : 'Local catalogue corrections have no verified checksum.'}
        </p>}
        <CatalogueNotice data={data} />
        <div className={styles.program}>
          <ChapterIndex chapters={chapters} index={index} href={href} through={data.current.through} />
          <div className={styles.content}>
            {!!data.current.watches && <>
              {id === 'year' && <YearLead data={data} />}
              <div className={styles.actions}>
                {id !== 'year' && <h2>{label}</h2>}
                <Story key={JSON.stringify([group, scope, subject, year, effectiveScope])}
                  data={data} chapters={chapters} index={index}
                  goTo={chapter => window.history.replaceState(null, '', href({ chapter }))} />
                <Link className={styles.next} href={href({ chapter: next.id })} scroll={false}>
                  {index === chapters.length - 1 ? 'Start again' : 'Next: ' + next.label}<ArrowRight size={19} aria-hidden />
                </Link>
              </div>
            </>}
            <div className={styles.screen} key={JSON.stringify([group, scope, subject, year, index])} aria-live="polite">
              {!data.current.watches && id !== 'stats'
                ? <p className={styles.sheet}>No dated watches recorded for {group ? 'this group' : '@' + subject} in {year}. Try another year or open All stats to see {year - 1}.</p>
                : <FilmInspector data={data}><View data={data} /></FilmInspector>}
            </div>
          </div>
        </div>
        <footer className={styles.footer}>
          <div>
            <p>Diary dates · {group ? quantity(data.group.length, 'profile') : '@' + data.subject} · Jan 1 – {date(data.current.through)}, {year}. {data.current.rated} rated out of {quantity(data.current.watches, 'watch', 'watches')}.</p>
            {data.catalogue?.checkpoint?.status === 'unchanged' && <p>
              Catalogue unchanged · {quantity(data.catalogue.checkpoint.checked ?? 0, 'distinct film')} across both years. Missing credits can still exist.
            </p>}
            <p>Compared with all of {year - 1}. Undated films excluded. <Link href="/data?tab=refreshes">Check coverage</Link></p>
          </div>
        </footer>
        {printing && <div className={styles.print}>
          <p>Diary dates for {group ? quantity(data.group.length, 'profile') : '@' + data.subject} · Jan 1 – {date(data.current.through)}, {year}. Compared with all of {year - 1}. Undated films excluded.</p>
          <CatalogueNotice data={data} />
          {chapters.map(c => data.current.watches || c.id === 'stats'
            ? <div key={c.id}><h2>{c.label}</h2><c.View data={data} print /></div> : null)}
        </div>}
      </>}
  </section>;
}
