'use client';

import { Suspense } from 'react';
import { useSearchParams } from 'next/navigation';
import dynamic from 'next/dynamic';
import TerminalShell from '../../../components/terminal/TerminalShell';
import { getSection } from '../../../components/terminal/sections';
import DiscoveryFeature from '../../../views/overview/DiscoveryFeature';
import OverviewTab from '../../../views/overview/OverviewTab';

const Wrapped = dynamic(() => import('../../../views/wrapped/Wrapped'), {
  loading: () => <p role="status">Loading Wrapped…</p>,
});

function OverviewSection() {
  const section = getSection('overview');
  const tab = useSearchParams().get('tab');
  return (
    <TerminalShell section={section} tabId={tab} feature={tab !== 'wrapped' ? <DiscoveryFeature /> : null}>
      {tab === 'wrapped' ? <Wrapped /> : <OverviewTab />}
    </TerminalShell>
  );
}

export default function OverviewPage() {
  return (
    <Suspense fallback={null}>
      <OverviewSection />
    </Suspense>
  );
}
