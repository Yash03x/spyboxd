import Link from 'next/link';

/**
 * Signed-out traffic never sees this — the middleware bounces unknown paths to
 * sign-in with everything else. A signed-in user with a stale bookmark does,
 * and "this page does not exist" is a different fact from "you cannot see
 * this", so it is stated rather than left to a blank default.
 */
export default function NotFound() {
  return (
    <main
      style={{
        minHeight: '100vh',
        display: 'grid',
        placeItems: 'center',
        background: 'var(--bg, #140e0b)',
        color: 'var(--ink, #fbf1e8)',
        fontFamily: 'system-ui, sans-serif',
        padding: '24px',
      }}
    >
      <div style={{ maxWidth: '480px' }}>
        <p style={{ margin: 0, fontSize: '14px', letterSpacing: '0.08em', opacity: 0.6 }}>
          ▸ 404
        </p>
        <h1 style={{ margin: '8px 0 0', fontSize: '34px', fontWeight: 600 }}>
          No page lives at this address
        </h1>
        <p style={{ margin: '10px 0 0', fontSize: '16px', lineHeight: 1.6, opacity: 0.8 }}>
          Check the address or return to Overview to find films, profiles, group trends and your private anime list.
        </p>
        <p style={{ marginTop: '16px' }}>
          <Link href="/overview" style={{ color: 'inherit', fontSize: '14px', letterSpacing: '0.06em' }}>
            GO TO OVERVIEW →
          </Link>
        </p>
      </div>
    </main>
  );
}
