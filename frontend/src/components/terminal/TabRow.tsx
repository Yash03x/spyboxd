'use client';

import Link from 'next/link';
import { usePathname, useSearchParams } from 'next/navigation';
import React, { useEffect, useRef } from 'react';
import type { SectionDef, TabDef } from './sections';

/**
 * Sticky under the masthead. Tabs are links carrying `?tab=`, not local
 * state, so every tab in the product is linkable and survives a reload.
 */
export default function TabRow({ section, active }: { section: SectionDef; active: TabDef }) {
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const rowRef = useRef<HTMLDivElement>(null);
  const activeRef = useRef<HTMLAnchorElement>(null);

  useEffect(() => {
    const row = rowRef.current;
    const link = activeRef.current;
    if (!row || !link) return;
    const edge = row.getBoundingClientRect();
    const tab = link.getBoundingClientRect();
    // A directly linked Research tab can begin off-screen on a phone. Move
    // only this horizontal strip, not the reader's vertical page position.
    if (tab.left < edge.left) row.scrollLeft += tab.left - edge.left;
    else if (tab.right > edge.right) row.scrollLeft += tab.right - edge.right;
  }, [active.id]);

  if (section.tabs.length < 2) return null;

  const hrefFor = (tab: TabDef) => {
    // Everything else in the query string -- the profile selection, the
    // subject, the region -- has to survive a tab change.
    const params = new URLSearchParams(searchParams.toString());
    params.set('tab', tab.id);
    return `${pathname}?${params.toString()}`;
  };

  return (
    <div
      ref={rowRef}
      id="section-tabs"
      role="tablist"
      className="spy-tabs sticky z-40 flex items-stretch overflow-x-auto border-b border-term-rule bg-term-bg"
    >
      {section.tabs.map((tab) => {
        const isActive = tab.id === active.id;
        return (
          <Link
            prefetch={false}
            key={tab.id}
            ref={isActive ? activeRef : undefined}
            href={hrefFor(tab)}
            role="tab"
            aria-selected={isActive}
            scroll={section.id === 'overview' || section.id === 'people'}
            className="relative shrink-0 px-4 py-3 font-term-sans text-xs font-semibold tracking-tab no-underline hover:no-underline"
            style={{ color: isActive ? 'var(--accent)' : 'var(--muted)' }}
          >
            {tab.label}
            <span className="ml-[7px] text-t95 font-normal text-term-dim">{tab.panels}</span>
            <span
              className="absolute inset-x-0 bottom-0 h-[2px]"
              style={{ background: isActive ? 'var(--accent)' : 'transparent' }}
            />
          </Link>
        );
      })}
    </div>
  );
}
