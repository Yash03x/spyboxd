'use client';

import { useEffect, useRef } from 'react';
import Link from 'next/link';
import { SignOutButton, UserButton, useAuth } from '@clerk/nextjs';
import { LogOut } from 'lucide-react';
import { BUILD_REVISION, SHORT_BUILD_REVISION } from '../../buildRevision';
import { useScopedProfiles } from '../../hooks/useScopedProfiles';
import { useAdminScope } from '../../hooks/useAdminScope';
import { ThemeToggle } from './theme';
import Rail, { Wordmark } from './Rail';
import ExploreGuide from './ExploreGuide';
import SavedWorkspace from './SavedWorkspace';
import type { SectionDef } from './sections';

export function ScopeSwitch() {
  const { isAdmin, scope, setScope } = useAdminScope();
  if (!isAdmin) return null;
  return <div className="spy-scope" role="group" aria-label="Data scope">
    {(['tracked', 'global'] as const).map(value => (
      <button key={value} type="button" aria-pressed={scope === value} onClick={() => setScope(value)}>
        {value === 'tracked' ? 'Monitored' : 'Global admin'}
      </button>
    ))}
  </div>;
}

export function Context({ section, scopeInFeature }: { section: SectionDef; scopeInFeature: boolean }) {
  const { effectiveScope } = useAdminScope();
  const privateList = section.id === 'anime';
  const profiles = useScopedProfiles({ enabled: !privateList });

  return (
    <div className="spy-context">
      <span className="spy-location">{section.ordinal} {section.name.toUpperCase()}</span>
      {privateList ? <span>PRIVATE MAL LIST · YOUR ACCOUNT ONLY</span> : <>
        {!scopeInFeature && <ScopeSwitch />}
        {profiles.data ? (
          <Link prefetch={false} href="/data?tab=refreshes" title="Check full imports and recent activity">
            {profiles.data.length} PROFILES <span>{effectiveScope === 'global' ? '· MANAGED LIBRARY' : '· MONITORED'}</span>
          </Link>
        ) : null}
      </>}
      <span data-testid="build-revision" className="hidden 2xl:inline" title={`frontend build ${BUILD_REVISION}`}>{SHORT_BUILD_REVISION}</span>
    </div>
  );
}

export default function StatusBar({ section }: { section: SectionDef }) {
  const { isSignedIn } = useAuth();
  const bar = useRef<HTMLElement>(null);
  useEffect(() => {
    const update = () => bar.current?.toggleAttribute('data-scrolled', window.scrollY > 24);
    update();
    window.addEventListener('scroll', update, { passive: true });
    return () => window.removeEventListener('scroll', update);
  }, []);
  const privateList = section.id === 'anime';
  const profiles = useScopedProfiles({ enabled: !privateList });
  return (
    <header ref={bar} className="spy-toolbar">
      <Wordmark />
      <Rail active={section.id} />
      <ExploreGuide profiles={privateList ? [] : profiles.data ?? []} privateList={privateList} />
      <div className="spy-toolbar-actions">
        <SavedWorkspace />
        <ThemeToggle />
        {isSignedIn ? (
          <>
            <UserButton />
            <SignOutButton redirectUrl="/">
              <button type="button" aria-label="Sign out" className="spy-icon-button" title="Sign out">
                <LogOut size={19} aria-hidden />
              </button>
            </SignOutButton>
          </>
        ) : <Link className="spy-button" href="/sign-in">Sign in</Link>}
      </div>
    </header>
  );
}
