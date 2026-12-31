'use client';

import Link from 'next/link';
import { useId, useState, type CSSProperties } from 'react';

import type { Connection } from '../../../lib/followConnections';

interface EgoGraphProps {
  centre: string;
  leaves: Connection[];
  hrefFor: (username: string) => string;
}

const PAGE_SIZE = 8;
const labels = { mutual: 'Mutual', following: 'Following', follower: 'Follower' };
const arrows = { mutual: '↔', following: '→', follower: '←' };

function position(index: number, count: number) {
  const angle = Math.PI * (2 * index / count - 0.5);
  return { x: 300 + 190 * Math.cos(angle), y: 226 + 190 * Math.sin(angle) };
}

/** The same keyboard-navigable list forms a ring when there's room for it.
 * Decorative SVG edges leave all the links available to screen readers. */
export default function EgoGraph({ centre, leaves, hrefFor }: EgoGraphProps) {
  const id = useId();
  const [page, setPage] = useState(0);
  const [compact, setCompact] = useState(false);
  const lastPage = Math.max(0, Math.ceil(leaves.length / PAGE_SIZE) - 1);
  const current = Math.min(page, lastPage);
  const start = current * PAGE_SIZE;
  const visible = leaves.slice(start, start + PAGE_SIZE);
  const nodes = visible.map((leaf, index) => ({ ...leaf, ...position(index, visible.length) }));

  return (
    <div className="spy-ego" data-list={compact}>
      <div className="spy-ego-key">
        <span data-kind="mutual">MUTUAL</span>
        <span>ONE WAY</span>
        <span data-untracked>NOT TRACKED</span>
        <button type="button" className="spy-choice" aria-pressed={compact} onClick={() => setCompact(!compact)}>
          List view
        </button>
      </div>
      <div className="spy-ego-map" role="group" aria-label={`Follow graph centred on @${centre}`}>
        <svg viewBox="0 0 600 486" aria-hidden focusable="false">
          {nodes.map(node => (
            <line key={node.username} x1="300" y1="226" x2={node.x} y2={node.y}
              data-kind={node.kind} data-untracked={!node.tracked || undefined} />
          ))}
        </svg>
        <div className="spy-ego-centre" title={`@${centre}`}>
          <span className="spy-ego-avatar" aria-hidden>{centre.slice(0, 2).toUpperCase()}</span>
          <strong>@{centre}</strong>
        </div>
        <ul aria-label={`Connections for @${centre}`}>
          {nodes.map(({ username, tracked, kind, x, y }, index) => {
            const descriptionId = `${id}-relationship-${index}`;
            const name = (
              <>
                <span className="spy-ego-avatar" aria-hidden>{username.slice(0, 2).toUpperCase()}</span>
                <span className="spy-ego-name" title={`@${username}`}>@{username}</span>
              </>
            );
            return (
              <li key={username} data-kind={kind} data-untracked={!tracked || undefined}
                style={{ '--x': `${x / 6}%`, '--y': `${100 * y / 486}%` } as CSSProperties}>
                {tracked ? (
                  <Link href={hrefFor(username)} aria-label={`@${username}`} scroll={false}
                    className="spy-ego-person" aria-describedby={descriptionId}>
                    {name}
                  </Link>
                ) : <span className="spy-ego-person">{name}</span>}
                <span id={descriptionId} className="spy-ego-relation">
                  <span aria-hidden>{arrows[kind]} </span>{labels[kind]}
                  {!tracked && <span className="sr-only">, not tracked</span>}
                </span>
              </li>
            );
          })}
        </ul>
      </div>
      <div className="spy-ego-pages">
        {lastPage > 0 && (
          <button type="button" className="spy-choice" disabled={!current}
            onClick={() => setPage(current - 1)}>Previous</button>
        )}
        <span role="status">
          {lastPage > 0 ? `${start + 1}–${start + visible.length} of ` : ''}
          {leaves.length.toLocaleString()} {leaves.length === 1 ? 'connection' : 'connections'}
        </span>
        {lastPage > 0 && (
          <button type="button" className="spy-choice" disabled={current === lastPage}
            onClick={() => setPage(current + 1)}>Next</button>
        )}
      </div>
    </div>
  );
}
