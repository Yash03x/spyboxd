import { useId, useRef, useState } from 'react';
import { Download, X } from 'lucide-react';
import { openDialog } from '../../lib/openDialog';
import { toCsv } from '../../lib/csv';
import type { WrappedReport } from '../../services/wrappedApi';
import type { ShareChapter } from './chapterStory';
import { count, credits, date, dimensions, headings, periods, stats, traitName } from './summary';
import styles from './Wrapped.module.css';

// A reproducible, offline share card. Never capture the surrounding screen,
// auth context, profile handles, film titles, URLs or third-party artwork.
async function card({ group, current: y, previous: before }: WrappedReport, chapter?: ShareChapter) {
  const canvas = document.createElement('canvas');
  canvas.width = 1080;
  canvas.height = 1350;
  const ctx = canvas.getContext('2d');
  if (!ctx) throw Error('Image export unavailable');
  const palette = getComputedStyle(document.documentElement);
  const ember = (token: string) => palette.getPropertyValue('--ember-' + token).trim();
  const ink = ember('text');
  const primary = ember('primary');
  const gold = ember('gold');
  ctx.fillStyle = ember('bg');
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.fillStyle = ember('surface');
  ctx.beginPath();
  ctx.roundRect(48, 170, 984, 1050, 32);
  ctx.fill();
  function text(value: string, x: number, baseline: number, size: number, width: number, color = ink, mono = false) {
    ctx!.fillStyle = color;
    ctx!.font = mono ? size + 'px monospace' : 'bold ' + size + 'px Arial, sans-serif';
    ctx!.fillText(value, x, baseline, width);
  }
  text(String(y.year), 60, 120, 90, 225, primary);
  text('Wrapped', 294, 120, 90, 540);
  text('SPYBOXD', 855, 112, 34, 175, ink, true);
  text(chapter?.measure.toUpperCase() ?? (group.length ? 'GROUP WATCHES · ' + group.length + ' PROFILES' : 'DIARY WATCHES'), 104, 265, 36, 840, ink, true);
  text(chapter?.value ?? count(y.watches) + '.', 82, 559, 350, 885, primary);
  text(chapter?.context ?? (before.watches
    ? count(before.watches) + ' in all of ' + before.year
    : 'No entries recorded last year'), 108, 645, 46, 855);
  ctx.strokeStyle = gold;
  ctx.lineWidth = 3;
  ctx.setLineDash([12, 12]);
  ctx.beginPath();
  ctx.moveTo(48, 725);
  ctx.lineTo(1032, 725);
  ctx.stroke();
  for (const x of [48, 1032]) {
    ctx.fillStyle = ember('bg');
    ctx.beginPath();
    ctx.arc(x, 725, 30, 0, Math.PI * 2);
    ctx.fill();
  }
  const metrics = chapter?.metrics ?? [
    ['UNIQUE FILMS', count(y.films)], ['ACTIVE DAYS', count(y.active_days)],
    ['AVG RATING', y.average_rating?.toFixed(2) ?? '—'], ['FIVE STARS', count(y.stars[9])],
    group.length ? ['SHARED FILMS', count(y.social.shared)] : ['STREAK (DAYS)', count(y.streak.days)], ['REWATCHES', count(y.rewatches)],
  ];
  metrics.forEach(([label, value], i) => {
    const x = 102 + i % 3 * 304;
    const base = i < 3 ? 890 : 1095;
    text(String(value), x, base, 86, 265, gold);
    text(label.toUpperCase(), x, base + 52, 29, 270, ink, true);
  });
  text('Diary dates · Jan 1 – ' + date(y.through) + ', ' + y.year + ' · ' + count(y.rated) + ' rated', 54, 1300, 34, 972, ink, true);
  return new Promise<Blob>((resolve, reject) => {
    canvas.toBlob(blob => blob ? resolve(blob) : reject(Error('Empty PNG')), 'image/png');
  });
}

function catalogueCsv(data: WrappedReport) {
  const keys = [...dimensions, ...credits];
  const metrics = new Map<string, { label: string; byWatch?: boolean }>();
  for (const { label, target } of stats(data)) {
    if (target?.contribution && !metrics.has(target.contribution)) {
      metrics.set(target.contribution, { label, byWatch: target.byWatch });
    }
  }
  const years = periods(data);
  const films = years.map(y => new Map(y.evidence.map(f => [f.movie_id, f.rating])));
  return toCsv(['Profile', 'Diary year', 'Film', 'Release year', 'Letterboxd film ID', 'TMDB',
    'Watches', 'First watch', 'Last watch', 'Rating', 'Minutes', ...keys.map(traitName), 'Origin source', 'Genre source', 'Language source', 'Runtime source', 'No spoken language', 'Theme evidence',
    'Matching watches by measure', 'Film measures', 'In both years', 'Rated in both years', 'Runtime basis', 'Catalogue status', 'Incomplete film checks',
    'Pairing review', 'Provider keywords', 'Original themes', 'Original combinations', 'Original theme evidence',
    'Alternative runtime (minutes)', 'Alternative runtime source', 'Episode durations (seconds)', 'Alternative origin codes', 'Alternative origin source', 'Pairing source'],
  years.flatMap((y, index) => y.evidence.map(f => [
    data.group.length ? data.group.join(' / ') : data.subject, y.year, f.title, f.year, f.letterboxd_id,
    f.tmdb_url, f.watches, f.first, f.last, f.rating, f.minutes,
    ...keys.map(k => f.traits[k]?.join(' | ') ?? ''),
    f.origin_source || (f.traits.origins?.length || f.traits.shared_origins?.length ? f.tmdb_url : ''),
    f.genre_source || (f.traits.genres?.length ? f.tmdb_url : ''),
    f.language_source || (f.traits.languages?.length ? f.tmdb_url : ''),
    f.runtime_source || (f.minutes ? f.tmdb_url : ''),
    f.no_spoken_language ? 'Yes' : f.traits.languages?.length ? 'No' : '',
    Object.entries(f.theme_sources).map(([label, s]) => [label, s.kind, s.source, s.url].filter(Boolean).join(': ')).join(' | '),
    ...[true, false].map(watch => Object.entries(f.contributions ?? {}).flatMap(([key, n]) => {
      const row = metrics.get(key);
      return row && !!row.byWatch === watch ? [row.label + (watch ? ': ' + n : '')] : [];
    }).join(' | ')),
    films[1 - index].has(f.movie_id) ? 'Yes' : 'No',
    f.rating != null && films[1 - index].get(f.movie_id) != null ? 'Yes' : 'No',
    f.runtime_basis ?? '',
    data.catalogue?.checkpoint?.changes?.[f.movie_id]?.join(' | ') ??
      (data.catalogue?.checkpoint?.changes ? 'unchanged' : 'not checked'),
    data.catalogue?.intake?.[f.movie_id] ?? '',
    f.pair_status ?? 'generated', f.catalogue_tags?.keywords.join(' | '),
    f.catalogue_tags?.themes.join(' | '), f.catalogue_tags?.microgenres.join(' | '),
    Object.entries(f.catalogue_tags?.theme_sources ?? {}).map(([label, s]) => [label, s.kind, s.source, s.url].filter(Boolean).join(': ')).join(' | '),
    f.credit_notes?.runtime?.minutes, f.credit_notes?.runtime?.url,
    f.credit_notes?.episode_seconds?.join(' | '), f.credit_notes?.origin?.codes.join(' | '), f.credit_notes?.origin?.url,
    f.pair_method ?? (f.pair_status === 'reviewed' ? 'register' : ''),
  ])));
}

function download(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  a.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 30_000);
}

export function ExportMenu({ data, chapter }: { data: WrappedReport; chapter?: ShareChapter }) {
  const titleId = useId();
  const dialog = useRef<HTMLDialogElement>(null);
  const [failed, setFailed] = useState(false);
  const review = data.catalogue?.pair_review;
  async function save(format: 'png' | 'csv' | 'films' | 'json', story?: ShareChapter) {
    setFailed(false);
    try {
      const file = format === 'png' ? await card(data, story)
        : format === 'films' ? new Blob([catalogueCsv(data)], { type: 'text/csv;charset=utf-8' })
        : format === 'csv' ? new Blob([toCsv(
          ['Profile', ...headings(data)], stats(data).map(({ label, cells }) =>
            [data.group.length ? data.group.join(' / ') : data.subject, label, ...cells]),
        )], { type: 'text/csv;charset=utf-8' })
        : new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
      if (!dialog.current?.open) return;
      download(file, 'spyboxd-wrapped-' + data.current.year + (story ? '-' + story.id : '') + (format === 'films' ? '-films.csv' : '.' + format));
      dialog.current.close();
    } catch {
      setFailed(true);
    }
  }

  return <>
    <button type="button" onClick={event => openDialog(dialog.current, event.currentTarget)} aria-haspopup="dialog">
      <Download size={19} aria-hidden />Export
    </button>
    <dialog ref={dialog} className={styles.dialog} aria-labelledby={titleId}>
      <header>
        <h2 id={titleId}>Export {data.current.year} Wrapped</h2>
        <button type="button" aria-label="Close exports" onClick={() => dialog.current?.close()}><X size={20} aria-hidden /></button>
      </header>
      {(Object.keys(data.catalogue?.intake ?? {}).length > 0 || !!review?.pending || !!review?.changed
        || ['changed', 'unavailable'].includes(data.catalogue?.checkpoint?.status ?? '')) &&
        <p role="alert">Some film checks are incomplete or credits changed. Review them before sharing.</p>}
      <p>Share a portrait recap without profile names or film titles.</p>
      <button type="button" disabled={!data.current.watches} onClick={() => save('png')}>Download share card (PNG)</button>
      {chapter && <button type="button" onClick={() => save('png', chapter)}>Download this chapter (PNG)</button>}
      <p>Private files for {data.group.length ? 'the selected group' : '@' + data.subject}. These can include other profiles’ names, ratings and film titles.</p>
      <button type="button" onClick={() => { dialog.current?.close(); window.print(); }}>Print / save all chapters as PDF</button>
      <button type="button" onClick={() => save('csv')}>Both years’ stats (CSV)</button>
      <button type="button" onClick={() => save('films')}>Contributing films and tags (CSV)</button>
      <button type="button" onClick={() => save('json')}>Full report with evidence (JSON)</button>
      {failed && <p role="alert">Couldn’t create this file. Try another export format.</p>}
    </dialog>
  </>;
}
