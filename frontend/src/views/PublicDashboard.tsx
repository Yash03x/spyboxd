'use client';

import { SignOutButton, UserButton, useAuth } from '@clerk/nextjs';
import { useQuery } from '@tanstack/react-query';
import Link from 'next/link';
import type { ReactNode } from 'react';

import { ArrowDown, ArrowRight, LogOut } from 'lucide-react';
import { publicOnly } from '../app/publicOnly';
import { Backdrop } from '../components/cinema/Artwork';
import { Wordmark } from '../components/terminal/Rail';
import Panel from '../components/terminal/Panel';
import { LibraryNote, libraryTotals, ratingBars, ratingSource } from '../components/terminal/LibraryNote';
import Bars from '../components/terminal/bodies/Bars';
import Notes from '../components/terminal/bodies/Notes';
import Rows, { cell } from '../components/terminal/bodies/Rows';
import MonthlyActivity, { completedAverages } from '../components/terminal/bodies/MonthlyActivity';
import { BarsSkeleton, PanelError, PanelSkeleton } from '../components/terminal/states';
import { ThemeToggle } from '../components/terminal/theme';
import { publicDashboardApi } from '../services/api';

/**
 * The signed-out landing page. Deliberately outside the private sections — no rail,
 * no tab row — but the same panels, tokens and voice, because a visitor's first
 * impression of the product should be the product.
 *
 * Nothing here identifies anybody. Every figure is a database-wide total or an
 * anonymous distribution; names, pairs, titles and dates stay inside the
 * signed-in workspace.
 */
export default function PublicDashboard() {
  return publicOnly ? <Dashboard /> : <DashboardWithAccount />;
}

function DashboardWithAccount() {
  const { isSignedIn } = useAuth();
  return <Dashboard isSignedIn={isSignedIn} />;
}

function Dashboard({ isSignedIn = false }: { isSignedIn?: boolean }) {
  const dashboardQuery = useQuery({
    queryKey: ['public-dashboard-analytics'],
    queryFn: ({ signal }) => publicDashboardApi.getAnalytics(signal),
    staleTime: 5 * 60 * 1000,
    refetchOnWindowFocus: false,
  });

  const renderShell = (content: ReactNode) => (
    <main className="terminal-root min-h-screen" data-testid="public-dashboard">
      <PublicHeader isSignedIn={isSignedIn} />
      <div className="cinema spy-welcome">
        <div className="cinema-hero">
          <Backdrop src="/marquee.webp" />
          <div className="cinema-story">
            <h1 className="cinema-title">Film diaries</h1>
            <p>Explore what people watch, how they rate it and where their tastes overlap.</p>
            {isSignedIn ? (
              <Link href="/overview" className="cinema-cta">See recent watches <ArrowRight aria-hidden /></Link>
            ) : (
              <a href="#activity" className="cinema-cta">Explore activity <ArrowDown aria-hidden /></a>
            )}
          </div>
        </div>
      </div>
      <div className="spy-public-content" id="activity" tabIndex={-1}>
        <div className="spy-page-heading">
          <h2>Movie activity at a glance, without exposing anyone&apos;s profile.</h2>
          <p>These totals cover completed imports. Names, film titles and individual viewing dates stay private.</p>
        </div>
        <div className="spy-panels">{content}</div>
      </div>
    </main>
  );

  if (dashboardQuery.isLoading) {
    return renderShell(
      <>
        <Panel title="THE WHOLE DATABASE, IN FOUR NUMBERS" src="rollups" placement="summary" wide>
          <PanelSkeleton rows={2} height={21} />
        </Panel>
        <Panel title="HOW EVERYBODY RATES" src="ratings.rating" placement="ratings">
          <BarsSkeleton rows={10} />
        </Panel>
      </>,
    );
  }

  if (dashboardQuery.error || !dashboardQuery.data) {
    return renderShell(
      <Panel title="PUBLIC TOTALS" src="rollups" wide>
        <PanelError
          severity="fatal"
          title="The public dashboard could not be loaded."
          body="We couldn’t reach the latest totals. Try loading them again."
          onRetry={() => dashboardQuery.refetch()}
          actionLabel="RELOAD"
        />
      </Panel>,
    );
  }

  const analytics = dashboardQuery.data;
  const stats = analytics.system_stats;
  const signals = analytics.signal_counts;
  if (!stats.total_profiles) {
    return renderShell(
      <Panel title="Waiting for the first import" src="profiles" wide>
        <p className="spy-blurb">
          {analytics.data_health.active_profiles
            ? 'Profiles are being monitored, but none has a completed import yet.'
            : 'There are no imported profiles yet.'}
          {' '}Ratings, diary activity and overlap counts will appear here after the first import.
        </p>
        <div className="flex flex-wrap items-center gap-3 px-[var(--panel-inset)] py-3">
          <button type="button" className="spy-button" disabled={dashboardQuery.isFetching}
            onClick={() => dashboardQuery.refetch()}>
            {dashboardQuery.isFetching ? 'Checking…' : 'Check for updates'}
          </button>
          {isSignedIn && <Link className="text-term-accent underline" href="/data?tab=profiles">Choose profiles</Link>}
        </div>
      </Panel>,
    );
  }
  const feeds = analytics.data_health.feeds;
  const feedNote = feeds && feeds.active > 0
    ? ` Recent activity: ${feeds.fresh} of ${feeds.active} feeds checked successfully in the previous ${Math.ceil(feeds.window_seconds / 60)} minutes as of ${new Date(feeds.checked_at).toLocaleString('en-GB', {
      day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit',
    })}.`
    : '';
  const lastSync = analytics.data_health.last_synced_at
    ? new Date(analytics.data_health.last_synced_at).toLocaleDateString('en-GB', {
        day: '2-digit', month: 'short', year: 'numeric',
      })
    : 'Not yet';

  const totals = libraryTotals(analytics);
  const { films, average } = totals;

  // A month still in progress is not a month with less watching in it. The
  // average is taken over completed months only, and the partial one is named
  // rather than quietly dragging the figure down.
  const activity = analytics.activity_data ?? [];
  const completed = completedAverages(activity);
  const partialMonth = activity.find((entry) => entry.is_partial);
  const partialLabel = partialMonth
    ? new Date(`${partialMonth.month}-01T00:00:00Z`).toLocaleDateString('en-GB', {
        month: 'long',
        year: 'numeric',
        timeZone: 'UTC',
      })
    : null;
  const activityCaveat = !completed
    ? (partialLabel ? `${partialLabel} is still in progress. Monthly averages need a complete month.` : null)
    : partialLabel
    ? `${partialLabel} is month to date and is excluded from the completed-month average, which is taken over ${completed.months} completed month${completed.months === 1 ? '' : 's'}.`
    : `Averaged over ${completed.months} completed month${completed.months === 1 ? '' : 's'}.`;

  return renderShell(
    <>
      <Panel
        title="THE WHOLE DATABASE, IN FOUR NUMBERS"
        src="rollups · profiles · movies"
        placement="summary" wide
        stats={[
          { big: stats.total_profiles.toLocaleString(), unit: 'PROFILES', tone: 'var(--accent)' },
          { big: films.toLocaleString(), unit: 'UNIQUE FILMS' },
          { big: stats.total_reviews.toLocaleString(), unit: 'REVIEWS' },
          { big: average, unit: 'AVERAGE' },
        ]}
        // Completed over ACTIVE, not over total_profiles — the snapshot's
        // total is itself completed-only, so the old caveat compared a number
        // against itself and could only ever read "N of N ready".
        caveat={`${analytics.data_health.completed_profiles} of ${analytics.data_health.active_profiles} monitored profiles are ready for analysis. Latest profile import: ${lastSync}.${feedNote}`}
      >
        <LibraryNote data={analytics} />
      </Panel>

      <Panel
        title="HOW EVERYBODY RATES"
        src={ratingSource(stats)} placement="ratings"
        blurb={totals.rated ? `Share of ${totals.rated.toLocaleString()} ratings at each star level. Unrated films are excluded.` : 'No star ratings have been imported yet.'}
      >
        {totals.rated > 0 && <Bars items={ratingBars(totals)} />}
      </Panel>

      <Panel
        title="ACTIVITY, MONTH BY MONTH"
        src="watch_events.watched_date"
        placement="months"
        stats={
          completed
            ? [
                { big: completed.watchAverage.toFixed(1), unit: 'WATCHES / MONTH' },
                { big: completed.uniqueAverage?.toFixed(1) ?? '—', unit: 'UNIQUE FILMS / MONTH' },
              ]
            : undefined
        }
        caveat={completed && completed.uniqueAverage == null
          ? `${activityCaveat} Some months lack distinct film counts, so the unique-film average is unavailable.`
          : activityCaveat}
      >
        <MonthlyActivity activity={activity} />
      </Panel>

      <Panel
        title="ANONYMOUS OVERLAP TOTALS"
        src={stats.mixed_library ? 'profile_films · older ratings' : stats.library ? 'profile_films.latest_watched_date' : 'ratings.watched_date'}
        blurb="Each person contributes their latest recorded date for a film. Matching dates alone can’t tell us whether they watched together."
        wide
      >
        <Rows
          columns="minmax(0,1fr) 90px"
          head={['WHAT', ['COUNT', 'right']]}
          rows={[
            ['Same-day watches', signals.same_day_events],
            ['One day apart', signals.one_day_gap_events],
            ['Shared titles', signals.shared_titles],
            ['Profiles with diary dates', signals.profiles_with_diary_dates],
          ].map(([label, value]) => ({
            cells: [
              cell(label as string, { font: 's', size: '11px' }),
              cell((value as number).toLocaleString(), { align: 'right', tone: 'var(--ink)' }),
            ],
          }))}
        />
      </Panel>

      {!publicOnly && <Panel title="WHAT SIGNING IN ADDS" src="the private workspace" wide>
        <Notes
          items={[
            {
              label: 'Who watched the same thing, and when',
              text: 'Compare diary dates for the same film and see which entries support each overlap.',
            },
            {
              label: 'What one person is like, and how two relate',
              text: 'Rewatches, drift, obscurity, review habits, the follow graph, and where two people part company.',
            },
            {
              label: 'What to actually watch tonight',
              text: 'Ranked across whoever is in the room, from what they have queued and what nobody has seen.',
            },
            {
              label: 'Where the data came from, and what is missing',
              text: 'Check which profiles have been refreshed, how far their diaries go back and where dates are missing.',
            },
          ]}
        />
        <div className="flex flex-wrap items-center gap-3 border-t border-term-rule2 px-[var(--panel-inset)] py-3">
          <Link
            href={isSignedIn ? '/data?tab=profiles' : '/sign-in?redirect_url=%2Fdata%3Ftab%3Dprofiles'}
            className="inline-flex min-h-11 items-center rounded-lg bg-term-accent px-4 py-2 text-sm font-semibold text-term-onaccent no-underline hover:underline"
          >
            {isSignedIn ? 'Choose monitored profiles' : 'Sign in for private tools'}
          </Link>
          <span className="font-term-sans text-t10 text-term-dim">
            Latest profile import: {lastSync}
          </span>
        </div>
      </Panel>}
    </>,
  );
}

function PublicHeader({ isSignedIn }: { isSignedIn: boolean | undefined }) {
  return (
    <header className="spy-public-header">
      <Wordmark />
      <div className="spy-public-access flex shrink-0 items-center gap-2">
        {publicOnly ? <span>Public view</span> : isSignedIn ? (
          <>
            <Link
              href="/overview"
              aria-label="Open My Dashboard"
              className="rounded-[3px] border border-term-accent px-2 py-[3px] text-term-accent no-underline hover:no-underline"
            >
              <span className="sm:hidden">Dashboard</span>
              <span className="hidden sm:inline">Open My Dashboard</span>
            </Link>
            <SignOutButton redirectUrl="/">
              <button
                type="button"
                aria-label="Sign out"
                title="Sign out"
                className="rounded-lg px-2 py-1 hover:text-term-accent"
              >
                <LogOut size={20} className="sm:hidden" aria-hidden />
                <span className="hidden sm:inline">Sign out</span>
              </button>
            </SignOutButton>
            <UserButton />
          </>
        ) : (
          <>
            <Link
              href="/sign-up"
              aria-label="Create account"
              className="rounded-[3px] border border-term-accent bg-term-accent px-2 py-[3px] font-bold text-term-onaccent no-underline hover:no-underline"
            >
              <span className="sm:hidden">Join</span>
              <span className="hidden sm:inline">Create account</span>
            </Link>
            <Link
              href="/sign-in?redirect_url=%2Fdata%3Ftab%3Dprofiles"
              aria-label="Sign in to monitor profiles"
              className="rounded-[3px] border border-term-rule px-2 py-[3px] text-term-ink3 no-underline hover:border-term-accent hover:text-term-accent hover:no-underline"
            >
              <span className="sm:hidden">Sign in</span>
              <span className="hidden sm:inline">Sign in to monitor profiles</span>
            </Link>
          </>
        )}
        <ThemeToggle />
      </div>
    </header>
  );
}
