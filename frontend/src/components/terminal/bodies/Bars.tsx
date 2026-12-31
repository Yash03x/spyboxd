'use client';

import React from 'react';

export interface BarDatum {
  name: string;
  /** Spoken equivalent for a label made of symbols, such as stars. */
  accessibleName?: string;
  /** Drives the fill width. Compared against `max`. */
  weight: number;
  /** Rendered right of the track, pre-formatted. */
  value: React.ReactNode;
  /** Secondary figure, right-most column. */
  sub?: React.ReactNode;
  /** CSS colour for the fill. Defaults to --accent. */
  tone?: string;
}

export interface BarsProps {
  items: BarDatum[];
  /** Scale ceiling. Defaults to the largest weight present. */
  max?: number;
}

/**
 * The single most common body kind. A fixed three-column grid keeps the
 * tracks aligned across panels, which is what makes a wall of them readable.
 */
export default function Bars({ items, max }: BarsProps) {
  // Floored against a non-positive ceiling only. Flooring at 1 crushed every
  // panel whose weights are shares: a 4.1% keyword drew 4% of the track
  // instead of filling it as the largest value present.
  const largest = Math.max(...items.map((item) => item.weight), 0);
  const ceiling = max ?? (largest > 0 ? largest : 1);

  return (
    <div className="spy-bars">
      {items.map((item, index) => (
        <div
          key={`${item.name}-${index}`}
          className="grid items-center border-b border-term-rule2 hover:bg-term-panelhd"
        >
          <span className="min-w-0 font-term-sans text-sm text-term-ink2"
            role={item.accessibleName ? 'img' : undefined} aria-label={item.accessibleName}>
            {item.name}
          </span>
          <span className="relative block h-[8px] overflow-hidden rounded-sm bg-term-track">
            <span
              className="absolute inset-y-0 left-0"
              style={{
                width: `${ceiling > 0 ? Math.min(100, Math.max(0, item.weight / ceiling * 100)) : 0}%`,
                background: item.tone ?? 'var(--accent)',
              }}
            />
          </span>
          <span className="flex items-baseline justify-end gap-2">
            <span className="terminal-num text-sm text-term-ink">{item.value}</span>
            {item.sub !== undefined ? (
              <span className="terminal-num min-w-8 text-right text-xs text-term-muted">
                {item.sub}
              </span>
            ) : null}
          </span>
        </div>
      ))}
    </div>
  );
}
