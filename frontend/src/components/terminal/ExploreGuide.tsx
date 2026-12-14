'use client';

import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { useEffect, useRef, useState } from 'react';
import { ArrowUpRight, Search, UserRound, X } from 'lucide-react';
import type { ProfileInfo } from '../../services/api';

export const INSIGHT_DESTINATIONS = [
  { section: 'overview', tab: 'wrapped', title: '2026 Wrapped', description: 'Your year in films, your Letterboxd twin and what changed since last year.', keywords: 'annual recap personal stats diary review lb twin correlation export' },
  { section: 'anime', tab: 'overview', title: 'Explore my anime insights', description: 'A private MAL export workspace for scores, episode progress, timelines and searchable title evidence.', keywords: 'anime myanimelist mal personal export manga' },
  { section: 'films', tab: 'research', title: 'Research periods and compare groups', description: 'Custom date ranges, period changes, exact watch evidence, sortable results and CSV exports.', keywords: 'deep dive statistical research trends group comparison export download csv period dates' },
  { section: 'people', tab: 'one', title: 'Explore one person', description: 'Watching history, rating habits, favourite genres, directors and activity.', keywords: 'individual profile stats statistics streak runtime' },
  { section: 'overlaps', tab: 'together', title: 'Find shared watches', description: 'Which people logged the same films close in time, with evidence and confidence.', keywords: 'group spy spying same day overlap together' },
  { section: 'overlaps', tab: 'echoes', title: 'Discover patterns between people', description: 'Rewatches, recurring sequences and related films across your selected group.', keywords: 'trends influence patterns echoes' },
  { section: 'overlaps', tab: 'when', title: 'See when the group watches', description: 'Calendar patterns and the timing of shared activity.', keywords: 'timeline time dates weekly monthly calendar' },
  { section: 'people', tab: 'two', title: 'Compare two people', description: 'Shared films, rating differences and taste alignment.', keywords: 'pair comparison match similarity ratings' },
  { section: 'films', tab: 'trends', title: 'Explore group trends and taste', description: 'Yearly activity, individual contributions, genres, languages and countries across a chosen group.', keywords: 'group trends stats statistics taste map genre directors language country decades' },
  { section: 'films', tab: 'library', title: 'Explore the film library', description: 'Recurring subjects, runtimes, countries, filmography runs and collections.', keywords: 'movies film library runtime keyword' },
  { section: 'tonight', tab: 'picks', title: 'Find a film for your group', description: 'A shared shortlist with runtime, genre, streaming and rewatch preferences.', keywords: 'recommendations tonight group pick best movie watchlist' },
  { section: 'tonight', tab: 'lists', title: 'Explore lists and unfinished films', description: 'List progress and films your group still has to discover.', keywords: 'list completion progress mission' },
  { section: 'tonight', tab: 'leaving', title: 'Check streaming availability', description: 'Recorded subscription offers and when they were last checked.', keywords: 'where watch provider stream rent availability' },
  { section: 'people', tab: 'circle', title: 'Explore profile connections', description: 'Following relationships and the surrounding public-profile network.', keywords: 'friends follows followers network graph' },
  { section: 'people', tab: 'reach', title: 'Explore reviews and reactions', description: 'Reviews, likes and engagement recorded for a person.', keywords: 'review comments likes popular reach' },
  { section: 'overlaps', tab: 'sure', title: 'Check how strong a pattern is', description: 'Confidence, date coverage and limits behind apparent connections.', keywords: 'confidence evidence statistical bias sample certainty' },
  { section: 'data', tab: 'profiles', title: 'Choose profiles to monitor', description: 'Manage your monitored profiles or request a new public profile.', keywords: 'add track tracking monitor people onboarding' },
  { section: 'data', tab: 'refreshes', title: 'Check data freshness', description: 'Full-sync coverage, recent feed health and incomplete sources.', keywords: 'refresh stale update rss full sync data freshness' },
  { section: 'data', tab: 'missing', title: 'Understand missing data', description: 'What was not captured and which insights that affects.', keywords: 'coverage missing gaps empty unavailable' },
];

export default function ExploreGuide({ profiles, privateList }: { profiles: ProfileInfo[]; privateList: boolean }) {
  const [query, setQuery] = useState('');
  const dialog = useRef<HTMLDialogElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const params = useSearchParams();
  const words = query.toLowerCase().trim().split(/\s+/).filter(Boolean);
  const phrase = words.join(' ');
  const matches = INSIGHT_DESTINATIONS.filter((item) =>
    words.every((word) => `${item.title} ${item.description} ${item.keywords}`.toLowerCase().includes(word)))
    .sort((a, b) => Number(b.title.toLowerCase().includes(phrase)) - Number(a.title.toLowerCase().includes(phrase)));
  const people = words.length ? profiles.filter((profile) =>
    words.every((word) => `@${profile.username} ${profile.display_name ?? ''}`.toLowerCase().includes(word))) : [];

  function open() {
    dialog.current?.showModal();
    input.current?.focus();
  }

  useEffect(() => {
    function keydown(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k' && !event.altKey && !event.isComposing) {
        event.preventDefault();
        open();
      }
    }
    window.addEventListener('keydown', keydown);
    return () => window.removeEventListener('keydown', keydown);
  }, []);

  function destination(section: string, tab: string, subject?: string) {
    // Never propagate a private snapshot id into a film URL, or vice versa.
    const next = new URLSearchParams(privateList === (section === 'anime') ? params.toString() : '');
    next.set('tab', tab);
    next.delete('pick');
    if (subject) next.set('subject', subject);
    return `/${section}?${next}`;
  }

  return <>
    <button ref={trigger} className="spy-search-trigger" onClick={open} aria-haspopup="dialog" aria-keyshortcuts="Meta+k Control+k">
      <Search size={18} aria-hidden />
      <span className="truncate">Find a stat, profile or group trend</span>
      <kbd aria-hidden>⌘ K</kbd>
    </button>
    <dialog
      className="spy-finder" ref={dialog} aria-label="Search Spyboxd"
      onClose={() => setQuery('')}
      onClick={(event) => { if (event.target === event.currentTarget) dialog.current?.close(); }}
      onKeyDown={(event) => {
        if (event.nativeEvent.isComposing || event.altKey || event.ctrlKey || event.metaKey) return;
        // A nonempty search field otherwise consumes Escape to clear its
        // text instead of dismissing the modal and restoring focus.
        if (event.key === 'Escape') {
          event.preventDefault();
          event.currentTarget.close();
          trigger.current?.focus();
          return;
        }
        const results = Array.from(event.currentTarget.querySelectorAll<HTMLAnchorElement>('nav a'));
        const index = results.findIndex((link) => link === event.target);
        if (event.key === 'Enter' && event.target === input.current) {
          event.preventDefault();
          results[0]?.click();
        } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
          event.preventDefault();
          const target = index + (event.key === 'ArrowDown' ? 1 : -1);
          (results[target] ?? input.current)?.focus();
        }
      }}
    >
      <div className="spy-finder-body">
        <div className="flex items-center gap-3 border-b border-term-rule px-4 py-2">
          <Search size={19} aria-hidden />
          <label htmlFor="insight-search" className="sr-only">What would you like to explore?</label>
          <input ref={input} id="insight-search" type="search" value={query} onChange={(event) => setQuery(event.target.value)}
            placeholder="Search profiles, genres, ratings…" className="min-w-0 flex-1 bg-transparent py-2 text-base text-term-ink" />
          <button type="button" className="spy-icon-button" aria-label="Close search" onClick={() => dialog.current?.close()}><X size={19} /></button>
        </div>
        <p role="status" className="px-5 py-2 text-xs text-term-muted">
          {people.length || matches.length ? `${people.length} profiles · ${matches.length} destinations` : 'No matches. Try a username, “ratings” or “group trends”.'}
        </p>
        <nav aria-label="Insight guide" onClick={(event) => {
          if (event.target instanceof Element && event.target.closest('a')) dialog.current?.close();
        }}>
          {people.map((profile) => (
            <Link prefetch={false} key={profile.username} href={destination('people', 'one', profile.username)}>
              <UserRound size={17} aria-hidden /> @{profile.username}
              <span className="truncate font-normal text-term-muted">{profile.display_name}</span>
            </Link>
          ))}
          {matches.map((item) => (
            <Link prefetch={false} key={item.section + item.tab} href={destination(item.section, item.tab)}>
              <span>{item.title}<span className="mt-1 block text-[13px] font-normal text-term-muted">{item.description}</span></span>
              <ArrowUpRight size={17} aria-hidden className="ml-auto shrink-0" />
            </Link>
          ))}
        </nav>
      </div>
    </dialog>
  </>;
}
