'use client';

import React from 'react';
import Link from 'next/link';
import StatusBar, { Context } from './StatusBar';
import TabRow from './TabRow';
import { getTab, type SectionDef } from './sections';

export interface TerminalShellProps {
  section: SectionDef;
  /** The resolved `?tab=` value. */
  tabId?: string | null;
  /**
   * Controls that recompute every panel on the tab -- the profile selection,
   * the closeness tier. Rendered as a bar under the tab row rather than as a
   * panel, because it is not an answer to anything.
   */
  controls?: React.ReactNode;
  feature?: React.ReactNode;
  children: React.ReactNode;
}

/**
 * The shell: navigation, feature, section header, tab row, panel grid.
 *
 * There is deliberately no entrance animation anywhere in here. Opacity
 * multiplies down a tree, so a shell that fades itself in makes the whole
 * app's visibility depend on an animation clock -- and a background tab
 * freezes that clock at 0%, which reads as a blank page rather than as a
 * missing flourish.
 */
export default function TerminalShell({ section, tabId, controls, feature, children }: TerminalShellProps) {
  const tab = getTab(section, tabId);

  return (
    <div className="terminal-root spy-shell min-h-screen" data-feature={feature ? true : undefined} data-section={section.id} data-tab={tab.id}>
      <a href={feature ? "#feature" : "#main-content"} className="sr-only z-[100] rounded bg-term-bg px-4 py-3 text-term-accent focus:not-sr-only focus:fixed focus:left-2 focus:top-2">Skip to insights</a>
      <StatusBar section={section} />
      <main>
        {feature ? <div id="feature" tabIndex={-1}>{feature}</div> : null}
        <Context section={section} scopeInFeature={!!feature && (section.id === 'overview' || section.id === 'people')} />

        {section.id !== 'overview' && (!feature || section.id === 'people') ? (
          <header className="spy-page-heading">
            <h1>{section.name}</h1>
            <p>{section.question}</p>
            <p className="spy-page-help">{section.blurb}</p>
          </header>
        ) : null}

        <TabRow section={section} active={tab} />

        {controls}

        <div
          id="main-content"
          tabIndex={-1}
          className="spy-panels"
        >
          {children}
        </div>
      </main>

      <footer className="spy-footer">
          <p className="m-0 max-w-[60rem] font-term-sans text-t10 text-term-dim">
            {section.id === 'anime' ? 'Anime insights use your private saved snapshot. Dates describe list entries, not an episode-by-episode viewing history. Source & Data Quality explains the limits.' : 'Insights describe recorded public-profile activity, not proof that people watched together or influenced one another. Source notes and Data explain coverage and freshness.'}
          </p>
        <Link prefetch={false} href="/architecture">Architecture</Link>
      </footer>
    </div>
  );
}
