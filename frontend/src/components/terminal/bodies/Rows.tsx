'use client';

import Link from 'next/link';
import React from 'react';
import useHorizontalScroll from '../../../hooks/useHorizontalScroll';

export type CellAlign = 'left' | 'right' | 'center';

export interface Cell {
  text: React.ReactNode;
  align?: CellAlign;
  /** Optional supporting type with a minimum readable size. */
  size?: string;
  /** CSS colour. Defaults to --ink2. */
  tone?: string;
  /** 's' switches the cell to IBM Plex Sans -- prose, film titles, names. */
  font?: 's' | 'm';
  /** Allow arbitrary breaks in identifiers, URLs and other long values. */
  wrap?: boolean;
}

export interface RowDef {
  cells: Cell[];
  /** Makes the whole row a link. Used by Overview's cross-panel deep links. */
  href?: string;
}

export interface RowsProps {
  /** CSS grid-template-columns for both the head and every row. */
  columns: string;
  head?: Array<string | [string, CellAlign]>;
  rows: RowDef[];
}

export function cell(text: React.ReactNode, options: Omit<Cell, 'text'> = {}): Cell {
  return { text, ...options };
}

function cellStyle(item: Cell): React.CSSProperties {
  return {
    textAlign: item.align ?? 'left',
    fontSize: item.size ? `max(var(--caption-size), ${item.size})` : 'var(--label-size)',
    color: item.tone ?? 'var(--ink2)',
    fontFamily: item.font === 's' ? 'var(--font-sans)' : 'var(--font-mono)',
    overflowWrap: item.wrap ? 'anywhere' : 'break-word',
  };
}

/**
 * Each panel supplies one template shared by the header and every row.
 * Only overflowing tables need a tab stop for keyboard scrolling.
 */
export default function Rows({ columns, head, rows }: RowsProps) {
  const count = head?.length ?? rows[0]?.cells.length ?? 0;
  const { ref, scrollable, before, after } = useHorizontalScroll(count);
  const description = head?.map(h => typeof h === 'string' ? h : h[0]).join(', ');
  const layout = { gridTemplateColumns: columns };
  return (
    <div
      ref={ref}
      className="spy-rows overflow-x-auto"
      data-columns={count}
      data-before={before || undefined}
      data-after={after || undefined}
      tabIndex={scrollable ? 0 : undefined}
      role={scrollable ? 'group' : undefined}
      aria-label={scrollable ? `Scrollable columns: ${description || count}` : undefined}
    >
      {head ? (
        <div
          className="spy-row-head grid border-b border-term-rule2 text-term-muted"
          style={layout}
        >
          {head.map((entry, index) => {
            const [label, align] = Array.isArray(entry) ? entry : [entry, 'left' as CellAlign];
            return (
              <span key={index} className="min-w-0" style={{ textAlign: align }}>
                {label}
              </span>
            );
          })}
        </div>
      ) : null}

      {rows.map((row, rowIndex) => {
        const body = row.cells.map((item, cellIndex) => (
          <span
            key={cellIndex}
            className="terminal-num min-w-0"
            style={cellStyle(item)}
          >
            {item.text}
          </span>
        ));

        const rowClass =
          'grid items-baseline border-b border-term-rule2 hover:bg-term-panelhd';

        return row.href ? (
          <Link
            key={rowIndex}
            href={row.href}
            className={`${rowClass} no-underline hover:no-underline`}
            style={layout}
          >
            {body}
          </Link>
        ) : (
          <div key={rowIndex} className={rowClass} style={layout}>
            {body}
          </div>
        );
      })}
    </div>
  );
}
