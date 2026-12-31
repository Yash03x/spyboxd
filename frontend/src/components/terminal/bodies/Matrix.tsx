'use client';

import React from 'react';
import type { GroupSignalPair } from '../../../services/api';
import { MIN_RATED_OVERLAP } from '../pairEvidence';

// Skip midtones where neither cream nor dark labels meet 4.5:1 contrast.
const heatSplit = 0.65;
function heatLabel(value: number, max: number) {
  return value / max > heatSplit ? 'var(--onaccent)' : 'var(--ink)';
}

export function heatBackground(value: number, max: number): string {
  if (value <= 0) return 'var(--heat0)';
  const ratio = value / Math.max(max, 1);
  const share = Math.round(ratio <= heatSplit
    ? 12 + 48 * ratio / heatSplit
    : 82 + 18 * (ratio - heatSplit) / (1 - heatSplit));
  return `color-mix(in srgb, var(--accent) ${share}%, var(--heat0))`;
}

interface CoWatchMatrixProps {
  labels: string[];
  pairs: GroupSignalPair[];
}

function comparisonCells({ labels, pairs }: CoWatchMatrixProps) {
  const size = labels.length;
  const index = new Map(labels.map((label, i) => [label.toLowerCase(), i]));
  const byCell = new Map<number, GroupSignalPair>();
  let maxOverlap = 1;
  let maxGap = 0.01;
  for (const pair of pairs) {
    const [i, j] = pair.profiles.map(name => index.get(name.toLowerCase()));
    if (i === undefined || j === undefined) continue;
    byCell.set(i * size + j, pair);
    byCell.set(j * size + i, pair);
    maxOverlap = Math.max(maxOverlap, pair.shared_titles);
    if (pair.rating_overlap_count >= MIN_RATED_OVERLAP) {
      maxGap = Math.max(maxGap, pair.average_rating_gap ?? 0);
    }
  }

  return labels.map((row, i) => labels.map((column, j) => {
    const id = i * size + j;
    const pair = byCell.get(id);
    const shared = pair?.shared_titles ?? 0;
    const rated = pair?.rating_overlap_count ?? 0;
    const gap = rated >= MIN_RATED_OVERLAP ? pair?.average_rating_gap : null;
    const name = i === j ? row : row + ' × ' + column;
    const films = shared.toLocaleString() + (shared === 1 ? ' shared film' : ' shared films');
    const distance = gap != null ? gap.toFixed(2) + '★ average gap'
      : rated < MIN_RATED_OVERLAP ? 'Gap needs ' + MIN_RATED_OVERLAP + ' shared ratings' : 'Gap unavailable';
    const detail = i === j ? 'Same profile · choose another row or column'
      : shared ? films + ' · ' + rated.toLocaleString() + ' rated by both · ' + distance : 'No shared films';
    if (i === j) return { id, name, detail, value: '·', style: { background: 'var(--dim3)' } };
    if (j > i) return {
      id, name, detail, value: shared ? shared.toLocaleString() : '—',
      style: { background: heatBackground(shared, maxOverlap), color: heatLabel(shared, maxOverlap) },
    };
    return {
      id, name, detail, value: gap?.toFixed(2) ?? '—',
      style: { color: gap == null ? 'var(--dim)' : gap <= 0.5 ? 'var(--ok)' : gap >= maxGap * .85 ? 'var(--bad)' : 'var(--ink3)' },
    };
  }));
}

export function CoWatchMatrix({ labels, pairs }: CoWatchMatrixProps) {
  const cells = React.useMemo(() => comparisonCells({ labels, pairs }), [labels, pairs]);
  const size = labels.length;
  const [cursor, setCursor] = React.useState(size > 1 ? 1 : 0);
  const [focused, setFocused] = React.useState(false);
  const [hover, setHover] = React.useState<number | null>(null);
  const active = hover ?? (focused ? cursor : -1);
  const row = Math.floor(active / size);
  const col = active % size;
  const cell = cells[row]?.[col];
  const hint = React.useId();

  function move(event: React.KeyboardEvent<HTMLTableElement>) {
    const i = Math.floor(cursor / size);
    const j = cursor % size;
    const key = event.key;
    let next = cursor;
    switch (key) {
      case 'ArrowLeft': if (j > 0) next--; break;
      case 'ArrowRight': if (j + 1 < size) next++; break;
      case 'ArrowUp': if (i > 0) next -= size; break;
      case 'ArrowDown': if (i + 1 < size) next += size; break;
      case 'Home': next = event.ctrlKey ? 0 : i * size; break;
      case 'End': next = (event.ctrlKey ? size : i + 1) * size - 1; break;
      case 'Escape': setHover(null); setFocused(false); return;
      default: return;
    }
    event.preventDefault();
    setHover(null);
    setFocused(true);
    event.currentTarget.tBodies[0].rows[Math.floor(next / size)].cells[next % size + 1].focus();
  }

  return (
    <div role="region" aria-label="Profile comparisons">
      <div className="spy-pair-readout">
        {cell ? <><strong>{cell.name}</strong><span>{cell.detail}</span></>
          : <>Hover, tap or use the arrow keys to compare two profiles.</>}
      </div>
      <p className="sr-only" id={hint}>Shared films above the diagonal, average star gap below. Use arrow keys to compare profiles.</p>
      <div className="spy-matrix overflow-x-auto" tabIndex={-1}>
        <table role="grid" aria-label="Shared films and rating gaps" aria-describedby={hint}
          style={{ minWidth: `calc(var(--names) + ${size * 94}px)` }}
          onKeyDown={move} onBlur={() => setFocused(false)}
          onPointerLeave={() => setHover(null)}>
          <thead onPointerEnter={() => setHover(null)}>
            <tr>
              <th scope="col">Profiles</th>
              {labels.map((label, j) => <th key={label} scope="col" data-active={j === col || undefined}>{label}</th>)}
            </tr>
          </thead>
          <tbody>
            {cells.map((line, i) => <tr key={labels[i]}>
              <th scope="row" data-active={i === row || undefined} onPointerEnter={() => setHover(null)}>{labels[i]}</th>
              {line.map(({ id, name, detail, value, style }, j) =>
                <td key={id} role="gridcell" className="terminal-num" tabIndex={cursor === id ? 0 : -1}
                  style={style} aria-label={name + ': ' + detail}
                  data-axis={i === row ? 'row' : j === col ? 'column' : undefined}
                  data-active={id === active || undefined}
                  onPointerEnter={event => { if (event.pointerType !== 'touch') setHover(id); }}
                  onFocus={() => { setCursor(id); setFocused(true); setHover(null); }}
                  onClick={event => { event.currentTarget.focus(); setFocused(true); }}>
                  {value}
                </td>)}
            </tr>)}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export interface CalendarHeatProps {
  /** Column headings, Monday first. */
  days?: string[];
  /** One array of seven counts per week, oldest week first. */
  weeks: number[][];
  cellHeight?: string;
  minWidth?: string;
  /** Optional per-cell title text, same shape as `weeks`. */
  titles?: string[][];
}

/** Seven columns, one square per day, darker where more overlaps landed. */
export function CalendarHeat({
  days = ['M', 'T', 'W', 'T', 'F', 'S', 'S'],
  weeks,
  cellHeight = '17px',
  minWidth = '360px',
  titles,
}: CalendarHeatProps) {
  const max = Math.max(1, ...weeks.flat());

  return (
    <div role="region" aria-label="Daily overlaps" tabIndex={0} className="overflow-x-auto">
      {/* Capped rather than stretched: this panel is full width so the grid
          would otherwise draw 200px-wide "days", and a heat map reads as a
          calendar only while its cells stay roughly square. */}
      <div style={{ minWidth, maxWidth: 720 }} className="px-[10px] py-[9px]">
        <div className="grid gap-[2px]" style={{ gridTemplateColumns: 'repeat(7,minmax(30px,1fr))' }}>
          {days.map((day, index) => (
            <span
              key={`day-${index}`}
              className="grid place-items-center text-t9 text-term-muted2"
              style={{ height: cellHeight }}
            >
              {day}
            </span>
          ))}
          {weeks.flatMap((week, weekIndex) =>
            week.map((value, dayIndex) => (
              <span
                key={`${weekIndex}-${dayIndex}`}
                className="terminal-num grid place-items-center text-t9"
                title={titles?.[weekIndex]?.[dayIndex]}
                role={titles?.[weekIndex]?.[dayIndex] ? 'img' : undefined}
                aria-label={titles?.[weekIndex]?.[dayIndex]}
                style={{
                  height: cellHeight,
                  background: heatBackground(value, max),
                  color: value > 0 ? heatLabel(value, max) : 'transparent',
                }}
              >
                {value > 0 ? value : ''}
              </span>
            )),
          )}
        </div>
      </div>
    </div>
  );
}
