'use client';

/**
 * The boundary above every route. Each panel already catches its own query
 * errors and degrades alone — this exists for everything outside a panel: a
 * throw in a layout, a shell component, a hook. Without it, that class of
 * error unmounted the whole tree to a blank page, which is the failure mode
 * this product is least allowed to have: a blank page carries no caveat.
 */
export default function RouteError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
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
          ▸ SOMETHING OUTSIDE A PANEL FAILED
        </p>
        <h1 style={{ margin: '8px 0 0', fontSize: '34px', fontWeight: 600 }}>
          This section could not render
        </h1>
        <p style={{ margin: '10px 0 0', fontSize: '16px', lineHeight: 1.6, opacity: 0.8 }}>
          Try reloading this section. Your imported data hasn’t been changed by this display error.
          {error.digest ? ` Reference: ${error.digest}.` : ''}
        </p>
        <button
          type="button"
          onClick={reset}
          style={{
            marginTop: '16px',
            padding: '7px 14px',
            fontSize: '14px',
            letterSpacing: '0.06em',
            background: 'transparent',
            color: 'inherit',
            border: '1px solid currentColor',
            cursor: 'pointer',
          }}
        >
          TRY AGAIN
        </button>
      </div>
    </main>
  );
}
