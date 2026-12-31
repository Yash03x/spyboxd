/** Signed time difference for completed imports and future RSS retries. */
export function relative(iso: string | null | undefined, now = Date.now()): string {
  if (!iso) return 'never';
  const delta = Date.parse(iso) - now;
  if (!Number.isFinite(delta)) return 'unknown';
  const future = delta > 0;
  const minutes = Math.abs(delta) / 60_000;
  if (minutes < 1) return future ? 'in <1m' : 'just now';
  const amount =
    minutes < 60
      ? `${Math.floor(minutes)}m`
      : minutes < 48 * 60
        ? `${Math.floor(minutes / 60)}h`
        : `${Math.floor(minutes / 1440)}d`;
  return future ? `in ${amount}` : `${amount} ago`;
}

export function duration(seconds: number | null): string {
  if (seconds === null || !Number.isFinite(seconds) || seconds < 0) return '—';
  if (seconds < 90) return `${Math.round(seconds)}s`;
  const minutes = Math.round(seconds / 60);
  if (minutes < 90) return `${minutes}m`;
  const hours = Math.floor(minutes / 60);
  if (hours >= 24) return `${Math.floor(hours / 24)}d ${hours % 24}h`;
  return `${hours}h ${minutes % 60}m`;
}
