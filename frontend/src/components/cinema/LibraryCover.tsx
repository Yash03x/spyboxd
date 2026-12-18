'use client';

import { useDiscovery } from '../../hooks/useDiscovery';
import { count } from './format';
import { getSection } from '../terminal/sections';
import SectionIntro from './SectionIntro';

export default function LibraryCover({ profiles }: { profiles: string[] }) {
  const { data } = useDiscovery(profiles, 30);
  return <SectionIntro section={getSection('films')} src={data?.featured?.backdrop_url}>
    {data && data.summary.watches ?
      `${count(data.summary.films, 'film')} in ${count(data.summary.watches, 'watch', 'watches')} · Last 30 days`
      : null}
  </SectionIntro>;
}
