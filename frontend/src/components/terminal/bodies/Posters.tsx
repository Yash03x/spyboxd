'use client';

import { Film } from 'lucide-react';
import Image from 'next/image';
import React from 'react';
import { canonicalLetterboxdFilmUrl } from '../../../lib/letterboxd';

export interface PosterDatum {
  title: string;
  sub?: React.ReactNode;
  /** Primary right-hand value. */
  right?: React.ReactNode;
  /** Caption under the value. */
  rightCaption?: React.ReactNode;
  /** CSS colour for the value. Defaults to --ink. */
  tone?: string;
  posterUrl?: string | null;
  href?: string;
  /** Draw the row faded: the fact behind it is stale rather than absent, and
   *  a panel that says a stale row is "shown greyed, not hidden" has to grey
   *  something. */
  dim?: boolean;
}

/**
 * The 34×44 slot is drawn as a film icon when a film has no poster.
 * Films with no poster are the subject of Films › Gaps, so hiding the row
 * would hide the very thing that tab is about.
 *
 * A URL that 404s falls back to the same placeholder rather than painting a
 * broken image: a stale poster path is our problem to absorb, not something to
 * show the reader as a torn icon.
 */
export function PosterSlot({ url, alt }: { url?: string | null; alt: string }) {
  const [failedUrl, setFailedUrl] = React.useState<string>();
  if (url && url !== failedUrl) {
    return (
      <Image
        src={url}
        alt={alt}
        width={34}
        height={44}
        className="spy-poster object-cover" referrerPolicy="no-referrer"
        unoptimized
        onError={() => setFailedUrl(url)}
      />
    );
  }
  return (
    <span className="spy-poster grid place-items-center bg-term-track text-term-muted" aria-hidden>
      <Film size={16} />
    </span>
  );
}

export default function Posters({ items }: { items: PosterDatum[] }) {
  return (
    <div>
      {items.map((item, index) => {
        const href = canonicalLetterboxdFilmUrl(item.href);
        return (
          <div
            key={`${item.title}-${index}`}
            className="grid items-center gap-3 border-b border-term-rule2 px-[var(--panel-inset)] py-2 hover:bg-term-panelhd"
            style={{ gridTemplateColumns: '32px minmax(0,1fr) fit-content(36%)', opacity: item.dim ? 0.55 : 1 }}
          >
            <PosterSlot url={item.posterUrl} alt={item.title} />
            <span className="min-w-0">
              <span className="block font-term-sans text-sm font-medium text-term-ink">
                {href ? (
                  <a href={href} target="_blank" rel="noreferrer">
                    {item.title}
                  </a>
                ) : (
                  item.title
                )}
              </span>
              {item.sub !== undefined ? (
                <span className="mt-[2px] block text-xs text-term-muted">{item.sub}</span>
              ) : null}
            </span>
            <span className="text-right">
              {item.right !== undefined ? (
                <span
                  className="terminal-num block text-sm"
                  style={{ color: item.tone ?? 'var(--ink)' }}
                >
                  {item.right}
                </span>
              ) : null}
              {item.rightCaption !== undefined ? (
                <span className="mt-[2px] block text-xs text-term-muted">{item.rightCaption}</span>
              ) : null}
            </span>
          </div>
        );
      })}
    </div>
  );
}
