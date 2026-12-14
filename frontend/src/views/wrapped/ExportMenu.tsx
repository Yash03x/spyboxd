import { useRef, useState } from 'react';
import { Download, X } from 'lucide-react';
import { toCsv } from '../../lib/csv';
import type { WrappedReport } from '../../services/wrappedApi';
import { count, date, headings, stats } from './summary';
import styles from './Wrapped.module.css';

// A reproducible, offline share card. Never capture the surrounding screen,
// auth context, profile handles, film titles, URLs or third-party artwork.
async function card({ group, current: y, previous: before }: WrappedReport) {
  const canvas = document.createElement('canvas');
  canvas.width = 1080;
  canvas.height = 1350;
  const ctx = canvas.getContext('2d');
  if (!ctx) throw Error('Image export unavailable');
  const white = '#f5f6f8';
  const amber = '#ffbb46';
  ctx.fillStyle = '#0e1014';
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.fillStyle = '#171a20';
  ctx.beginPath();
  ctx.roundRect(48, 170, 984, 1050, 32);
  ctx.fill();
  function text(value: string, x: number, baseline: number, size: number, width: number, color = white, mono = false) {
    ctx!.fillStyle = color;
    ctx!.font = mono ? size + 'px monospace' : 'bold ' + size + 'px Arial, sans-serif';
    ctx!.fillText(value, x, baseline, width);
  }
  text(String(y.year), 60, 120, 90, 225, amber);
  text('Wrapped', 294, 120, 90, 540);
  text('SPYBOXD', 855, 112, 34, 175, white, true);
  text(group.length ? 'GROUP WATCHES · ' + group.length + ' PROFILES' : 'DIARY WATCHES', 104, 265, 36, 840, white, true);
  text(count(y.watches) + '.', 82, 559, 350, 885, amber);
  text(before.watches
    ? count(before.watches) + ' by ' + date(before.through) + ', ' + before.year
    : 'No entries recorded for the prior period', 108, 645, 46, 855);
  ctx.strokeStyle = '#aab4c2';
  ctx.lineWidth = 3;
  ctx.setLineDash([12, 12]);
  ctx.beginPath();
  ctx.moveTo(48, 725);
  ctx.lineTo(1032, 725);
  ctx.stroke();
  for (const x of [48, 1032]) {
    ctx.fillStyle = '#0e1014';
    ctx.beginPath();
    ctx.arc(x, 725, 30, 0, Math.PI * 2);
    ctx.fill();
  }
  const metrics = [
    ['UNIQUE FILMS', count(y.films)], ['ACTIVE DAYS', count(y.active_days)],
    ['AVG RATING', y.average_rating?.toFixed(2) ?? '—'], ['FIVE STARS', count(y.stars[9])],
    group.length ? ['SHARED FILMS', count(y.social.shared)] : ['STREAK (DAYS)', count(y.streak.days)], ['REWATCHES', count(y.rewatches)],
  ];
  metrics.forEach(([label, value], i) => {
    const x = 102 + i % 3 * 304;
    const base = i < 3 ? 890 : 1095;
    text(value, x, base, 86, 265, amber);
    text(label, x, base + 52, 29, 270, white, true);
  });
  text('Diary dates · Jan 1 – ' + date(y.through) + ', ' + y.year + ' · ' + count(y.rated) + ' rated', 54, 1300, 34, 972, white, true);
  return new Promise<Blob>((resolve, reject) => {
    canvas.toBlob(blob => blob ? resolve(blob) : reject(Error('Empty PNG')), 'image/png');
  });
}

function download(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  a.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 30_000);
}

export function ExportMenu({ data }: { data: WrappedReport }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [failed, setFailed] = useState(false);
  async function save(format: 'png' | 'csv' | 'json') {
    setFailed(false);
    try {
      const file = format === 'png' ? await card(data)
        : format === 'csv' ? new Blob([toCsv(
          ['Profile', ...headings(data)], stats(data).map(row => [data.group.length ? data.group.join(' / ') : data.subject, ...row]),
        )], { type: 'text/csv;charset=utf-8' })
        : new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
      if (!dialog.current?.open) return;
      download(file, 'spyboxd-wrapped-' + data.current.year + '.' + format);
      dialog.current.close();
    } catch {
      setFailed(true);
    }
  }

  return <>
    <button type="button" onClick={() => dialog.current?.showModal()} aria-haspopup="dialog">
      <Download size={19} aria-hidden />Export
    </button>
    <dialog ref={dialog} className={styles.dialog} aria-labelledby="wrapped-export">
      <header>
        <h2 id="wrapped-export">Export {data.current.year} Wrapped</h2>
        <button type="button" aria-label="Close exports" onClick={() => dialog.current?.close()}><X size={20} aria-hidden /></button>
      </header>
      <p>Share a portrait recap without profile names or film titles.</p>
      <button type="button" disabled={!data.current.watches} onClick={() => save('png')}>Download share card (PNG)</button>
      <p>Private files for {data.group.length ? 'the selected group' : '@' + data.subject}. These can include other profiles’ names, ratings and film titles.</p>
      <button type="button" onClick={() => { dialog.current?.close(); window.print(); }}>Print / save all chapters as PDF</button>
      <button type="button" onClick={() => save('csv')}>Both years’ stats (CSV)</button>
      <button type="button" onClick={() => save('json')}>Full report with evidence (JSON)</button>
      {failed && <p role="alert">Couldn’t create this file. Try another export format.</p>}
    </dialog>
  </>;
}
