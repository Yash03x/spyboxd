'use client';

import { Suspense } from 'react';
import { useSearchParams } from 'next/navigation';

import LibraryCover from '../../../components/cinema/LibraryCover';
import TerminalShell from '../../../components/terminal/TerminalShell';
import SelectionBar from '../../../components/terminal/SelectionBar';
import { getSection, getTab } from '../../../components/terminal/sections';
import { useTerminalSelection } from '../../../hooks/useTerminalSelection';
import GapsTab from '../../../views/films/GapsTab';
import LibraryTab from '../../../views/films/LibraryTab';
import TasteMapTab from '../../../views/films/TasteMapTab';
import GroupTrendsTab from '../../../views/films/GroupTrendsTab';
import ResearchTab from '../../../views/films/ResearchTab';
import MicrogenresTab from '../../../views/films/MicrogenresTab';

function FilmsSection() {
  const section = getSection('films');
  const searchParams = useSearchParams();
  const tab = getTab(section, searchParams.get('tab'));
  // Films is about a library rather than a comparison, so one profile is a
  // perfectly good selection here.
  const selection = useTerminalSelection({
    minSelection: 1,
    // A diary link that no longer has any available members should prompt
    // for a new selection, never show unrelated people's evidence instead.
    defaultCount: tab.id === 'research' && searchParams.has('profiles') ? 0 : undefined,
  });

  const controls = (
    <SelectionBar
      profiles={selection.available}
      selected={selection.selected}
      hrefFor={selection.toggleHref}
      groupHrefFor={selection.urlFor}
      isLocked={selection.isLockedByMinimum}
    />
  );

  return (
    <TerminalShell section={section} tabId={tab.id} controls={controls}
      feature={tab.id === 'library' ? <LibraryCover profiles={selection.selected} /> : null}
    >
      {tab.id === 'library' ? <LibraryTab profiles={selection.selected} /> : null}
      {tab.id === 'taste' ? <TasteMapTab profiles={selection.selected} /> : null}
      {tab.id === 'microgenres' ? <MicrogenresTab profiles={selection.selected} /> : null}
      {tab.id === 'gaps' ? <GapsTab profiles={selection.selected} /> : null}
      {tab.id === 'trends' ? <GroupTrendsTab profiles={selection.selected} /> : null}
      {tab.id === 'research' ? <ResearchTab profiles={selection.selected} available={selection.available} /> : null}
    </TerminalShell>
  );
}

export default function FilmsPage() {
  return (
    <Suspense fallback={null}>
      <FilmsSection />
    </Suspense>
  );
}
