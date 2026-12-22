'use client';

import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import Panel from '../../components/terminal/Panel';
import { useAdminScope } from '../../hooks/useAdminScope';
import { useCurrentUser } from '../../hooks/useCurrentUser';
import { dataHealthApi, type FilmIntake, type IntakeFilm, type IntakeFilter } from '../../services/api';
import styles from './FilmIntakePanel.module.css';

const LIMIT = 8;
const filters: Record<IntakeFilter, string> = {
  all: 'All', review: 'Needs review', pending: 'In progress', verified: 'Checked',
};
const states = {
  queued: 'Queued', checking: 'Checking', retry: 'Retry scheduled', review: 'Needs review', verified: 'Checked',
};
const settings: Record<FilmIntake['configuration'], string> = {
  enabled: '',
  disabled: 'Automatic checks are off. Enable new film enrichment in the local worker.',
  provider: 'Checks paused. Check the TMDB configuration.',
  register: 'Checks paused. Check the local film review register.',
  checkpoint: 'Checks paused. Check the active Wrapped checkpoint.',
};
const reasons: Record<string, string> = {
  identity: 'The source identifiers could not be confirmed',
  title: 'The titles differ',
  year: 'Check the release year',
  source_missing: 'Missing Letterboxd identity, title or year',
  link_missing: 'No confirmed provider link',
  director_conflict: 'The directors disagree',
  country_conflict: 'Country credits conflict or are invalid',
  runtime_conflict: 'The runtimes differ',
  language_conflict: 'Invalid language code',
  duplicate: 'Another film already owns this ID',
  invalid_tags: 'The tags could not be read reliably',
  invalid_data: 'The provider returned an invalid field',
  protected: 'Existing metadata or a saved edition needs review',
  paused: 'A source is unavailable or limiting requests',
  corroboration: 'No second identifier or director match',
  runtime: 'Missing runtime',
  origin: 'Missing country of origin',
  language: 'Missing language',
  countries: 'Missing production countries',
  directors: 'Missing director',
  genres: 'Missing genres',
  themes: 'No usable themes',
  microgenres: 'No microgenre combinations',
  check_ghost: 'Check the synopsis for an untagged ghost theme',
};

function Evidence({ film }: { film: IntakeFilm }) {
  const m = film.metadata;
  if (!m) return <p>No metadata applied. The original watch is unaffected.</p>;
  const fields = [
    ['Director', m.directors.join(', ')],
    ['Origin', m.origins.join(', ')],
    ['Co-production', m.coproductions.join(', ') || 'None confirmed'],
    ['Language', m.languages.join(', ')],
    ['Runtime', m.runtime ? `${m.runtime} min` : ''],
    ['Genres', m.genres.join(', ')],
    ['Themes', m.themes.join(', ')],
  ];
  return (
    <>
      <dl>
        {fields.map(([name, value]) => (
          <div key={name}><dt>{name}</dt><dd>{value || 'Unknown'}</dd></div>
        ))}
      </dl>
      {m.microgenres.length > 0 && (
        <details className={styles.tags}>
          <summary>{m.microgenres.length} microgenres from genres and themes</summary>
          <ul>{m.microgenres.map((tag) => <li key={tag}>{tag}</li>)}</ul>
        </details>
      )}
    </>
  );
}

function FilmRow({ film, profiles, enabled }: { film: IntakeFilm; profiles: string[]; enabled: boolean }) {
  const cache = useQueryClient();
  const retry = useMutation({
    mutationFn: () => dataHealthApi.retryFilmIntake(profiles, film.id),
    onSuccess: () => cache.invalidateQueries({ queryKey: ['film-intake'] }),
  });
  const reasonsText = film.issues.map((code) => reasons[code] ?? 'Check source data').join(' · ');
  return (
    <details className={styles.film}>
      <summary>
        <span>
          <strong>{film.title}</strong> {film.year}
          {reasonsText && <small>{reasonsText}</small>}
        </span>
        <span data-state={film.status}>{states[film.status]}</span>
      </summary>
      <div className={styles.evidence}>
        <Evidence film={film} />
        {film.status === 'review' && (
          <p>{film.metadata
            ? `Compare the credits before updating local film #${film.id}. A new check cannot approve a change.`
            : film.can_retry ? 'Check the source first. Queue another check once it has been corrected.'
              : 'Review this film against the saved catalogue.'}</p>
        )}
        <div className={styles.actions}>
          {film.source && <a href={film.source} target="_blank" rel="noreferrer">Letterboxd ↗</a>}
          {film.metadata?.tmdb_url && <a href={film.metadata.tmdb_url} target="_blank" rel="noreferrer">TMDB ↗</a>}
          {film.can_retry && enabled && (
            <button type="button" disabled={retry.isPending || retry.isSuccess} onClick={() => retry.mutate()}>
              {retry.isPending ? 'Queuing…' : retry.isSuccess ? 'Queued' : 'Queue another check'}
            </button>
          )}
        </div>
        {retry.isError && <p role="alert">Couldn’t queue a check. Refresh the list and try again.</p>}
        {film.retry_at ? <p>Next attempt after {new Date(film.retry_at).toLocaleString()}</p>
          : film.checked_at && <p>Last checked {new Date(film.checked_at).toLocaleString()}</p>}
      </div>
    </details>
  );
}


function Queue({ profiles, owner, scope }: { profiles: string[]; owner: string; scope: string }) {
  const [filter, setFilter] = useState<IntakeFilter>('all');
  const [page, setPage] = useState(0);
  const query = useQuery({
    queryKey: ['film-intake', owner, scope, profiles, filter, page],
    queryFn: () => dataHealthApi.getFilmIntake(profiles, filter, page * LIMIT, LIMIT),
    refetchInterval: (q) => q.state.data?.configuration === 'enabled' && q.state.data.counts.pending ? 30000 : false,
    retry: 1,
  });
  const data = query.data;
  if (query.isError) {
    return <p role="alert">Couldn’t load film checks. <button onClick={() => query.refetch()}>Try again</button></p>;
  }
  if (!data) return <p role="status">Reading film checks…</p>;
  const counts = { ...data.counts, all: data.counts.pending + data.counts.review + data.counts.verified };
  const total = counts[filter];
  return (
    <>
      {settings[data.configuration] && <p role="status">{settings[data.configuration]}</p>}
      <div className={styles.filters} role="group" aria-label="Filter new films">
        {(Object.keys(filters) as IntakeFilter[]).map((key) => (
          <button type="button" key={key} aria-pressed={filter === key}
            onClick={() => { setFilter(key); setPage(0); }}>
            {filters[key]} <b>{counts[key]}</b>
          </button>
        ))}
        <button type="button" disabled={query.isFetching} onClick={() => query.refetch()}>
          {query.isFetching ? 'Refreshing…' : 'Refresh list'}
        </button>
      </div>
      {data.films.length === 0 && (
        <p role="status">{!counts.all ? 'No new films for these profiles since checks began.'
          : page > 0 ? 'This page is now empty. See the previous page.' : 'No films in this filter.'}</p>
      )}
      {data.films.map((film) => (
        <FilmRow key={film.id} film={film} profiles={profiles} enabled={data.configuration === 'enabled'} />
      ))}
      {(page > 0 || total > LIMIT) && (
        <div className={styles.actions}>
          <button type="button" disabled={!page} onClick={() => setPage(page - 1)}>Previous</button>
          <span>Page {page + 1}</span>
          <button type="button" disabled={(page + 1) * LIMIT >= total} onClick={() => setPage(page + 1)}>Next</button>
        </div>
      )}
    </>
  );
}

export default function FilmIntakePanel({ profiles, selectionLoading }: {
  profiles: string[]; selectionLoading: boolean;
}) {
  const { isAdmin, userReady, effectiveScope } = useAdminScope();
  const user = useCurrentUser();
  const owner = user.data?.user_id;
  if (!userReady || !isAdmin || !owner || !user.isSuccess || selectionLoading || !profiles.length) return null;
  return (
    <Panel title="NEW FILM CHECKS" src="Admin · Letterboxd · TMDB" wide
      blurb="Open a film to see its sources and the credits used in Wrapped. Films that need review appear first."
      caveat="Only new arrivals in this selection. Checked means the source checks passed, not that every theme is known.">
      <div className={styles.queue}>
        <Queue key={JSON.stringify([owner, effectiveScope, profiles])} profiles={profiles} owner={owner} scope={effectiveScope} />
      </div>
    </Panel>
  );
}
