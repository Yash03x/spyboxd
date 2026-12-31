import { clerkMiddleware } from '@clerk/nextjs/server';
import { type NextRequest, NextResponse } from 'next/server';

import { isPublicRoute, publicOnly } from './app/publicOnly';

// Avoid starting Clerk's keyless setup in a development checkout without
// credentials. Only the homepage and the local account notice are reachable.
function publicDevelopment(request: NextRequest) {
  const { pathname } = request.nextUrl;
  if (isPublicRoute(pathname)) return NextResponse.next();
  const headers = { 'Cache-Control': 'private, no-store' };
  if (/^\/(?:api|trpc|__clerk)(?:\/|$)/.test(pathname) || !['GET', 'HEAD'].includes(request.method)) {
    return NextResponse.json({ error: 'Sign-in required' }, { status: 401, headers });
  }
  return NextResponse.redirect(new URL('/sign-in', request.url), { headers });
}

const authenticated = clerkMiddleware(async (auth, request) => {
  // Playwright builds use a dedicated, non-deployed artifact. Requiring both
  // the job-only environment flag and an explicit cookie keeps anonymous-route
  // tests possible while ensuring a stray browser cookie cannot bypass auth.
  const isE2eAuthenticated =
    process.env.SPYBOXD_E2E_AUTH_BYPASS === '1'
    && request.nextUrl.origin === 'http://localhost:3100'
    && request.cookies.get('spyboxd-e2e-auth')?.value === '1';

  if (!isPublicRoute(request.nextUrl.pathname) && !isE2eAuthenticated) {
    await auth.protect();
  }
});

export default publicOnly ? publicDevelopment : authenticated;

export const config = {
  matcher: [
    // `txt` and `xml` belong with the other static extensions: without
    // them /robots.txt went through Clerk and answered a crawler with a
    // 307 to /sign-in, so the file we ship to say what may be indexed
    // was itself unreadable.
    '/((?!_next|[^?]*\\.(?:html?|css|js(?!on)|jpe?g|webp|png|gif|svg|ttf|woff2?|ico|csv|txt|xml|docx?|xlsx?|zip|webmanifest)).*)',
    '/(api|trpc)(.*)',
    '/__clerk/(.*)',
  ],
};
