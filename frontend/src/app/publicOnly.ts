// A local checkout can serve anonymous totals without provisioning a Clerk
// instance. Private pages stay closed and the API still enforces its own access checks.
export const publicOnly =
  process.env.NODE_ENV === 'development' && !process.env.NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY?.trim();

export function isPublicRoute(pathname: string) {
  return pathname === '/' || /^\/sign-(?:in|up)(?:\/|$)/.test(pathname);
}
