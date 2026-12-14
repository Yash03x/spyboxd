'use client';

import React from 'react';
import { PinStatistic } from './SavedWorkspace';

export interface PanelStat {
  /** The big number. Pre-formatted -- the panel does not format. */
  big: React.ReactNode;
  unit: string;
  /** CSS colour, defaults to --ink. Use --accent/--ok/--bad to grade it. */
  tone?: string;
}

export interface PanelProps {
  /** Named layout roles let the overview reflow without changing bookmark IDs. */
  placement?: 'summary' | 'activity' | 'months' | 'ratings' | 'matrix' | 'profiles' | 'marathons' | 'explore';
  panelId?: string;
  pinParams?: Record<string, string | string[]>;
  title: string;
  /** The `SRC` line: the table and column this panel reads. */
  src?: string;
  /** One or two sentences of plain-English context, in the sans face. */
  blurb?: string;
  stats?: PanelStat[];
  /**
   * The honest line at the bottom. Not decoration: where a panel cannot answer
   * fully it says so here. Prefer a value computed from real coverage over a
   * hardcoded sentence.
   */
  caveat?: React.ReactNode;
  /** Launch affordance for the twelve new signals: amber border and a badge. */
  isNew?: boolean;
  /** Take the full width of the panel grid. */
  wide?: boolean;
  children?: React.ReactNode;
}

/**
 * Shared panel chrome. Keep source notes and limitations next to the evidence.
 */
export default function Panel({
  placement,
  panelId,
  pinParams,
  title,
  src,
  blurb,
  stats,
  caveat,
  isNew = false,
  wide = false,
  children,
}: PanelProps) {
  return (
    <section
      id={panelId}
      data-placement={placement}
      aria-label={title}
      tabIndex={panelId ? -1 : undefined}
      className={`spy-panel min-w-0 border bg-term-panel ${isNew ? 'border-term-accent' : 'border-term-rule'} ${
        wide ? 'col-span-full' : ''
      }`}
      style={{ ...(wide ? { gridColumn: '1 / -1' } : {}), scrollMarginTop: '8rem' }}
    >
      <header
        className="spy-panel-header"
        style={{
          background: isNew
            ? 'color-mix(in srgb, var(--accent) 12%, var(--panelhd))'
            : 'var(--panelhd)',
        }}
      >
        <h2 aria-label={title} className="m-0 flex min-w-0 items-center gap-2">
          <span className={placement ? 'spy-sentence' : undefined}>{placement ? title : `▸ ${title}`}</span>
          {isNew ? (
            <span className="shrink-0 rounded-[2px] bg-term-accent px-1 py-px text-term-onaccent">
              NEW
            </span>
          ) : null}
        </h2>
        {src ? (
          <span className="spy-source" title={src}>{src}</span>
        ) : null}
        {panelId ? <PinStatistic title={title} panelId={panelId} pinParams={pinParams} /> : null}
      </header>

      {blurb ? (
        <p className="spy-blurb">
          {blurb}
        </p>
      ) : null}

      {stats && stats.length > 0 ? (
        <div className="spy-stats">
          {stats.map((stat, index) => (
            <span key={index} className="spy-stat">
              <span
                className="terminal-num font-bold"
                style={{ color: stat.tone ?? 'var(--ink)' }}
              >
                {stat.big}
              </span>
              <span className="spy-stat-unit">{stat.unit}</span>
            </span>
          ))}
        </div>
      ) : null}

      {children}

      {caveat ? (
        <p className="spy-caveat">{caveat}</p>
      ) : null}
    </section>
  );
}
