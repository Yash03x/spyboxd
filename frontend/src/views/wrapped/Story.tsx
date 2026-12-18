'use client';

import Link from 'next/link';
import { useRef, useState } from 'react';
import { ArrowLeft, ArrowRight, Maximize, X } from 'lucide-react';

import { Backdrop, Poster } from '../../components/cinema/Artwork';
import { openDialog } from '../../lib/openDialog';
import { Wordmark } from '../../components/terminal/Rail';
import type { WrappedReport } from '../../services/wrappedApi';
import { evidenceUrl } from '../../services/discoveryApi';
import { chapterStory, type ChapterId } from './chapterStory';
import { ExportMenu } from './ExportMenu';
import { count, date } from './summary';
import styles from './Story.module.css';

interface Props {
  data: WrappedReport;
  chapters: Array<{ id: ChapterId; label: string }>;
  index: number;
  goTo: (chapter: ChapterId) => void;
}

function HighestRated({ data }: { data: WrappedReport }) {
  const { current: y } = data;
  if (!y.top_rated.length) return null;
  const selection = {
    from: y.year + '-01-01', to: y.through,
    profiles: data.group.length ? data.group : [data.subject],
  };
  return <div className={styles.films}>
    <div>{y.top_rated.map((f, index) => {
      const cover = <Poster src={f.poster_url} title={f.title} year={f.year} />;
      const label = `${f.title} · ${f.rating} stars`;
      return f.movie_id ?
        <Link key={f.movie_id} aria-label={label} href={evidenceUrl(selection, f.movie_id)} prefetch={false}>{cover}</Link>
        : <span aria-label={label} key={index}>{cover}</span>;
    })}</div>
    <p>Highest rated in {y.year}</p>
  </div>;
}

export default function Story({ data, chapters, index, goTo }: Props) {
  const [open, setOpen] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const touch = useRef<{ x: number; y: number } | null>(null);
  const { current: y, previous: past } = data;
  const chapter = chapters[index];
  const story = chapterStory(data, chapter.id);
  const last = index === chapters.length - 1;
  const picture = y.top_rated[index % Math.max(1, y.top_rated.length)]?.backdrop_url
    || y.top_rated.find(f => f.backdrop_url)?.backdrop_url || '/marquee.webp';
  const measure = y.average_rating == null ? null : <> · {y.average_rating.toFixed(2)} average <span>★</span></>;
  function navigate(i: number) {
    goTo(chapters[(i + chapters.length) % chapters.length].id);
    dialog.current?.scrollTo(0, 0);
  }
  return <>
    <button className={styles.entry} type="button" aria-haspopup="dialog" onClick={event => {
      setOpen(true);
      openDialog(dialog.current, event.currentTarget);
    }}>
      <Backdrop src={picture} />
      <span>{chapter.label}</span>
      <strong><Maximize aria-hidden />Open full screen</strong>
    </button>
    <dialog ref={dialog} className={styles.projector} aria-label={`${y.year} Wrapped story`}
      onClose={event => {
        // React also delivers the nested export menu's close event here.
        if (event.target === event.currentTarget) setOpen(false);
      }}
      onKeyDown={event => {
        if ((event.target as Element).closest('dialog') !== dialog.current) return;
        const to = { ArrowRight: index + 1, ArrowLeft: index - 1, Home: 0, End: chapters.length - 1 };
        if (Object.hasOwn(to, event.key)) {
          event.preventDefault();
          navigate(to[event.key as keyof typeof to]);
        }
      }}>
      {open && <div className={styles.frame}>
        <Backdrop src={picture} />
        <header className={styles.top}>
          <Wordmark />
          <nav aria-label="Story progress">
            {chapters.map((c, i) => <button key={c.id} type="button" aria-label={c.label}
              aria-current={index === i ? 'step' : undefined} onClick={() => navigate(i)} />)}
          </nav>
          <div className={styles.actions}>
            <ExportMenu data={data} chapter={story} />
            <button type="button" onClick={() => dialog.current?.close()}><X aria-hidden />Exit</button>
          </div>
        </header>
        <div className={styles.page} aria-live="polite" aria-atomic
          onTouchStart={event => {
            const p = event.touches[0];
            touch.current = event.touches.length === 1 ? { x: p.clientX, y: p.clientY } : null;
          }}
          onTouchEnd={event => {
            const origin = touch.current;
            touch.current = null;
            if (!origin || event.touches.length) return;
            const p = event.changedTouches[0];
            const dx = p.clientX - origin.x;
            if (Math.abs(dx) >= 55 && Math.abs(dx) > Math.abs(p.clientY - origin.y) * 1.6) navigate(index + (dx < 0 ? 1 : -1));
          }}>
          <div className={styles.stat}>
            <h2>{index === 0 ? `${y.year} Wrapped` : chapter.label}</h2>
            <strong style={{ '--digits': Math.max(4, story.value.length) } as React.CSSProperties}>{story.value}</strong>
            <h3>{story.measure}</h3>
            <p>{story.detail}</p>
            <div className={styles.sample}>
              {index === 0 ? <p>{count(y.films)} films · {y.active_days} active days{measure}</p> : <p>{story.context}</p>}
              <small>Jan 1 – {date(y.through)} · {y.year} vs {past.year} · {count(y.rated)} rated watches</small>
            </div>
          </div>
          {index === 0 ? <HighestRated data={data} /> : <dl className={styles.metrics}>
            {story.metrics.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
          </dl>}
        </div>
        <footer className={styles.bottom}>
          {index > 0 && <button aria-label="Previous chapter" onClick={() => navigate(index - 1)}><ArrowLeft /></button>}
          <span><b>{String(index + 1).padStart(2, '0')}</b> / {String(chapters.length).padStart(2, '0')}</span>
          <span>{chapter.label}</span>
          <button type="button" onClick={() => navigate(index + 1)}>
            {last ? 'Start again' : 'Next: ' + chapters[index + 1].label} <ArrowRight aria-hidden />
          </button>
        </footer>
      </div>}
    </dialog>
  </>;
}
