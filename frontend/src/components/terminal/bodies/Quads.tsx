'use client';

import React from 'react';

export interface QuadDatum {
  tag: string;
  n: React.ReactNode;
  pct?: string;
  note?: string;
  tone?: string;
}

/** A 2×2 grid for four mutually exclusive buckets that together make a whole. */
export default function Quads({ items }: { items: QuadDatum[] }) {
  return (
    <div className="grid grid-cols-2">
      {items.map((item, index) => (
        <div
          key={`${item.tag}-${index}`}
          className="min-w-0 border-b border-r border-term-rule2 px-[var(--panel-inset)] py-3"
        >
          <p className="m-0 text-xs tracking-crumb" style={{ color: item.tone ?? 'var(--accent)' }}>
            {item.tag}
          </p>
          <p className="terminal-num m-0 mt-1 text-t19 font-bold text-term-ink">
            {item.n}
            {item.pct ? (
              <span className="ml-1 text-xs font-normal text-term-muted">{item.pct}</span>
            ) : null}
          </p>
          {item.note ? (
            <p className="m-0 mt-1 font-term-sans text-xs text-term-dim">{item.note}</p>
          ) : null}
        </div>
      ))}
    </div>
  );
}
