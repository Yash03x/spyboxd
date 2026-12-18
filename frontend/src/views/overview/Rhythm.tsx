'use client';

import { useRef, useState } from 'react';
import Link from 'next/link';
import { ArrowRight, ChevronLeft, ChevronRight, Maximize, X } from 'lucide-react';

import { Backdrop, Poster } from '../../components/cinema/Artwork';
import { count, dayLabel } from '../../components/cinema/format';
import { openDialog } from '../../lib/openDialog';
import { Wordmark } from '../../components/terminal/Rail';
import { evidenceUrl, type Discovery } from '../../services/discoveryApi';
import DiaryFilters from './DiaryFilters';

interface RhythmProps {
  data: Discovery;
  available: string[];
  apply: (next: string[], days: number) => void;
}

function DailyPlot({ data, index, select }: { data: Discovery; index: number; select: (index: number) => void }) {
  const { days } = data;
  const day = days[index];
  if (!day) return null;
  const maximum = Math.max(...days.map(d => d.watches), 1);
  const step = Math.ceil(maximum / 5);
  const ticks = Math.ceil(maximum / step);
  const ceiling = ticks * step;
  const wrap = (i: number) => (i + days.length) % days.length;
  const label = `${dayLabel(day.date)} · ${count(day.watches, 'watch', 'watches')} · ${count(day.films, 'film')}`;
  return <>
    <div className="cinema-plot" data-days={days.length} role="group" aria-label="Recorded diary watches per day. Use arrow keys to select a date.">
      {Array.from({ length: ticks + 1 }, (_, i) =>
        <span key={i} style={{ bottom: `${100 * i / ticks}%` }} className="cinema-gridline" aria-hidden>
          <span>{step * i}</span>
        </span>
      )}
      {days.map((d, i) => <button key={d.date} type="button" aria-pressed={i === index}
        tabIndex={i === index ? 0 : -1}
        title={`${dayLabel(d.date)} · ${d.watches}`}
        aria-label={`${dayLabel(d.date, true)}: ${count(d.watches, 'watch', 'watches')}, ${count(d.films, 'film')}`}
        onClick={() => select(i)}
        onKeyDown={event => {
          const next = new Map([['ArrowLeft', i - 1], ['ArrowRight', i + 1], ['Home', 0], ['End', days.length - 1]]).get(event.key);
          if (next === undefined) return;
          event.preventDefault();
          const focus = wrap(next);
          select(focus);
          event.currentTarget.parentElement?.querySelectorAll('button')[focus]?.focus({ preventScroll: true });
        }}>
        <span style={{ height: `${100 * d.watches / ceiling}%` }} />
        <small aria-hidden data-edge={i === 0 || i === days.length - 1 || i === Math.floor(days.length / 2)}>
          {dayLabel(d.date)}
        </small>
      </button>)}
    </div>
    <div className="cinema-date-detail">
      <div className="cinema-day-select">
        <button type="button" aria-label="Previous day" onClick={() => select(wrap(index - 1))}><ChevronLeft /></button>
        <strong aria-live="polite" aria-atomic>{label}</strong>
        <button type="button" aria-label="Next day" onClick={() => select(wrap(index + 1))}><ChevronRight /></button>
      </div>
      <div className="cinema-examples">
        {day.examples.map(f => <Link key={f.movie_id} href={evidenceUrl(data, f.movie_id, day.date)} prefetch={false}>
          <Poster title={f.title} year={f.year} src={f.poster_url} />
        </Link>)}
      </div>
      {day.watches ?
        <Link className="cinema-cta" href={evidenceUrl(data, undefined, day.date)} prefetch={false}>
          See the watches <ArrowRight aria-hidden />
        </Link> : <p>No dated entries.</p>}
    </div>
    <p className="cinema-method">Only dated diary entries. Rewatches count as watches, not extra films.</p>
  </>;
}

export default function Rhythm({ data, available, apply }: RhythmProps) {
  const ref = useRef<HTMLDialogElement>(null);
  const [index, select] = useState(() => data.days.reduce((best, d, i) => d.watches >= data.days[best].watches ? i : best, 0));
  const [expanded, setExpanded] = useState(false);
  const { summary: s } = data;
  const period = `${dayLabel(data.from, true)} – ${dayLabel(data.to, true)}`;
  const plot = <DailyPlot data={data} index={index} select={select} />;
  return <div className="cinema-block" role="region" aria-label="Watching rhythm">
    <div className="cinema-heading">
      <h2>Watching rhythm</h2>
      <p className="cinema-stats">
        {count(s.watches, 'watch', 'watches')} <i>·</i> {count(s.films, 'film')} <i>·</i> {count(s.active_members, 'active profile')}
        {s.average_rating != null ? <> <i>·</i> {s.average_rating.toFixed(1)} <span>★</span> ({s.rated} rated)</> : ' · None rated'}
      </p>
      <button type="button" className="spy-icon-button" aria-label="Expand watching rhythm" aria-haspopup="dialog"
        onClick={event => { setExpanded(true); openDialog(ref.current, event.currentTarget); }}><Maximize size={21} /></button>
    </div>
    <p className="cinema-method">{period} · Diary watches by watch date · Today may be incomplete
      {s.low_rating_sample && s.rated ? ' · Small rating sample' : ''}</p>
    {plot}
    <dialog ref={ref} className="cinema-full" aria-label="Watching rhythm" onClose={event => {
      if (event.target === event.currentTarget) setExpanded(false);
    }}>
      {expanded && <>
        <div className="cinema-screen-title">
          <Backdrop src={data.featured?.backdrop_url} />
          <div className="cinema-controls">
            <Wordmark />
            <DiaryFilters profiles={data.profiles} available={available} days={data.period_days} apply={(names, days) => {
              ref.current?.close();
              apply(names, days);
            }} />
            <button type="button" aria-label="Exit watching rhythm" className="spy-icon-button" onClick={() => ref.current?.close()}><X /></button>
          </div>
          <h2 className="cinema-title">Watching rhythm</h2>
          <p>{count(s.watches, 'diary watch', 'diary watches')} · {period}</p>
        </div>
        {plot}
      </>}
    </dialog>
  </div>;
}
