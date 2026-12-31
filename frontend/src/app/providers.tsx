'use client';

import { useAuth } from '@clerk/nextjs';
import { QueryClient, QueryClientProvider, useQueryClient } from '@tanstack/react-query';
import Image from 'next/image';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useEffect, useState } from 'react';
import { setApiTokenProvider } from '../services/api';
import { isPublicRoute, publicOnly } from './publicOnly';

export default function Providers({ children }: { children: React.ReactNode }) {
  // A slow sign-in service must not delay anonymous totals. Keep them in
  // a separate client so clearing the session cache can't cancel this query.
  const pathname = usePathname();
  const home = pathname === '/';
  if (!home && publicOnly) return <AccountUnavailable reason="local" />;
  return (
    <Queries key={home ? 'public' : 'session'}>
      {home ? children : <SessionBoundary privatePage={!isPublicRoute(pathname)}>{children}</SessionBoundary>}
    </Queries>
  );
}

function Queries({ children }: { children: React.ReactNode }) {
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            refetchOnWindowFocus: false,
            retry: 1,
            staleTime: 5 * 60 * 1000,
          },
        },
      })
  );

  return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>;
}

function SessionBoundary({ children, privatePage }: { children: React.ReactNode; privatePage: boolean }) {
  const { getToken, isLoaded, isSignedIn, sessionId, userId } = useAuth();
  const queryClient = useQueryClient();
  const authScope = isLoaded
    ? `${isSignedIn ? userId ?? 'signed-in' : 'signed-out'}:${sessionId ?? 'no-session'}`
    : null;
  const [readyScope, setReadyScope] = useState<string | null>(null);

  useEffect(() => {
    if (!authScope) {
      setApiTokenProvider(null);
      setReadyScope(null);
      return;
    }

    // Never retain one account's cached responses after Clerk changes users or
    // sessions. Install the token source before mounting query consumers.
    queryClient.clear();
    setApiTokenProvider(
      isSignedIn
        ? async () => (await getToken()) ?? null
        : null,
    );
    setReadyScope(authScope);

    return () => {
      setApiTokenProvider(null);
      queryClient.clear();
    };
  }, [authScope, getToken, isSignedIn, queryClient]);

  const authReady = Boolean(authScope && readyScope === authScope);

  // Clerk can announce a sign-out from another tab without navigating.
  // Unmount private views immediately, before they can query without a token.
  if (privatePage && isLoaded && !isSignedIn) return <AccountUnavailable reason="expired" />;
  return authReady ? children : <PreparingAccount />;
}

function PreparingAccount() {
  const [waiting, setWaiting] = useState(false);
  useEffect(() => {
    const timer = window.setTimeout(() => setWaiting(true), 10_000);
    return () => window.clearTimeout(timer);
  }, []);
  if (waiting) return <AccountUnavailable />;
  return (
    <main className="grid min-h-screen place-items-center px-6" aria-live="polite">
      <div className="text-center">
        <Image src="/icon.svg" alt="" width={48} height={48}
          className="mx-auto h-12 w-12 rounded-xl border border-term-rule" priority />
        <p className="mt-4 text-sm text-term-muted">Preparing Spyboxd…</p>
      </div>
    </main>
  );
}

const notices = {
  local: {
    title: 'Public dashboard only',
    description: 'This development server has no Clerk keys. Private tools need a configured sign-in service.',
  },
  expired: {
    title: 'Your session ended',
    description: 'Sign in again to see your profiles and saved views.',
  },
  waiting: {
    title: 'Sign-in is taking a while',
    description: 'You can retry or explore public activity while the account service reconnects.',
  },
};

function AccountUnavailable({ reason = 'waiting' }: { reason?: keyof typeof notices }) {
  const { title, description } = notices[reason];
  return (
    <main className="terminal-root grid min-h-screen place-items-center px-6">
      <div className="max-w-md">
        <h1 className="text-2xl font-semibold">{title}</h1>
        <p className="my-4 text-term-ink3" role="status">{description}</p>
        <div className="flex flex-wrap items-center gap-4">
          {reason === 'waiting' && <button type="button" className="spy-button" onClick={() => window.location.reload()}>Retry</button>}
          {reason === 'expired' && <Link className="spy-button" href="/sign-in">Sign in again</Link>}
          <Link className="py-3 text-term-accent underline" href="/">View public dashboard</Link>
        </div>
      </div>
    </main>
  );
}
