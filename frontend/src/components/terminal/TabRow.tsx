'use client';

import Link from 'next/link';
import { usePathname, useSearchParams } from 'next/navigation';
import React, { useEffect, useRef } from 'react';
import type { SectionDef, TabDef } from './sections';

function revealTab(row: HTMLElement, link: HTMLElement) {
  // Only scroll the strip. A deep link can also target a panel further down.
  const edge = row.getBoundingClientRect();
  const tab = link.getBoundingClientRect();
  if (tab.left < edge.left) row.scrollLeft += tab.left - edge.left;
  else if (tab.right > edge.right) row.scrollLeft += tab.right - edge.right;
}

function moveFocus(event: React.KeyboardEvent<HTMLDivElement>) {
  if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
  const row = event.currentTarget;
  const tabs = Array.from(row.querySelectorAll<HTMLAnchorElement>('[role=tab]'));
  const index = tabs.findIndex(tab => tab === event.target);
  if (index < 0) return;
  let next: number;
  switch (event.key) {
    case 'Home': next = 0; break;
    case 'End': next = tabs.length - 1; break;
    case 'ArrowLeft': next = (index + tabs.length - 1) % tabs.length; break;
    case 'ArrowRight': next = (index + 1) % tabs.length; break;
    case ' ':
      event.preventDefault();
      tabs[index].click();
      return;
    default: return;
  }
  event.preventDefault();
  tabs[next].focus({ preventScroll: true });
  revealTab(row, tabs[next]);
}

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
    revealTab(row, link);
    const observer = new ResizeObserver(() => {
      const focused = row.querySelector<HTMLAnchorElement>('[role=tab]:focus');
      revealTab(row, focused ?? link);
    });
    observer.observe(row);
    observer.observe(link);
    return () => observer.disconnect();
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
      aria-label={section.name}
      onKeyDown={moveFocus}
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
            tabIndex={isActive ? 0 : -1}
            aria-selected={isActive}
            scroll={section.id === 'overview' || section.id === 'people'}
            className="relative shrink-0 px-4 py-3 font-term-sans text-xs font-semibold tracking-tab no-underline hover:no-underline"
            style={{ color: isActive ? 'var(--accent)' : 'var(--muted)' }}
          >
            <span>{tab.label}<span className="spy-tab-count ml-2 text-term-dim">{tab.panels}</span></span>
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
