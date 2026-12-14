'use client';

import Link from 'next/link';
import { SignOutButton, UserButton, useAuth } from '@clerk/nextjs';
import { LogOut } from 'lucide-react';
import { BUILD_REVISION, SHORT_BUILD_REVISION } from '../../buildRevision';
import { useScopedProfiles } from '../../hooks/useScopedProfiles';
import { useAdminScope } from '../../hooks/useAdminScope';
import { ThemeToggle } from './theme';
import { Wordmark } from './Rail';
import ExploreGuide from './ExploreGuide';
import SavedWorkspace from './SavedWorkspace';
import type { SectionDef } from './sections';

export default function StatusBar({ section }: { section: SectionDef }) {
  const { isSignedIn } = useAuth();
  const { isAdmin, scope, setScope, effectiveScope } = useAdminScope();
  const profiles = useScopedProfiles();
  const privateList = section.id === 'anime';

  return (
    <div className="spy-toolbar">
      <Wordmark />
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
      <div className="spy-context">
        <span className="spy-location">{section.ordinal} {section.name.toUpperCase()}</span>
        {privateList ? <span>PRIVATE MAL LIST · YOUR ACCOUNT ONLY</span> : <>
          {isAdmin ? (
            <div className="spy-scope" role="group" aria-label="Data scope">
              {(['tracked', 'global'] as const).map((value) => (
                <button key={value} type="button" aria-pressed={scope === value} onClick={() => setScope(value)}>
                  {value === 'tracked' ? 'Monitored' : 'Global admin'}
                </button>
              ))}
            </div>
          ) : null}
          {profiles.data ? (
            <Link href="/data?tab=refreshes" title="Check full imports and recent activity">
              {profiles.data.length} PROFILES <span>{effectiveScope === 'global' ? '· MANAGED LIBRARY' : '· MONITORED'}</span>
            </Link>
          ) : null}
        </>}
        <span data-testid="build-revision" className="hidden 2xl:inline" title={`frontend build ${BUILD_REVISION}`}>{SHORT_BUILD_REVISION}</span>
      </div>
    </div>
  );
}
