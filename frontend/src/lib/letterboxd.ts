// Some titles have a numeric permalink before receiving a named slug.
const FILM_PATH = /^\/film\/(?:[A-Za-z0-9][A-Za-z0-9-]{0,249}|film:[1-9][0-9]{0,16})\/?$/;

/** Keep provider-backed film links on Letterboxd's canonical public origin. */
export function canonicalLetterboxdFilmUrl(value: unknown): string | null {
  if (typeof value !== 'string' || !value || value !== value.trim() || value.length > 500) return null;
  if (value.startsWith('//') || value.includes('\\') || value.includes('?') || value.includes('#') || /[\u0000-\u001F\u007F]/.test(value)) return null;
  const absolute = value.match(/^https:\/\/([^/?#]*)(\/.*)$/i);
  if (!value.startsWith('/') && !absolute) return null;
  const authority = absolute?.[1];
  if (authority !== undefined && !/^letterboxd\.com(?::443)?$/i.test(authority)) return null;
  if (!FILM_PATH.test(absolute?.[2] ?? value)) return null;

  try {
    const url = new URL(value, 'https://letterboxd.com');
    if (
      url.protocol !== 'https:'
      || url.hostname !== 'letterboxd.com'
      || url.username
      || url.password
      || url.port
      || url.search
      || url.hash
      || !FILM_PATH.test(url.pathname)
    ) return null;
    const path = url.pathname.endsWith('/') ? url.pathname : `${url.pathname}/`;
    return `https://letterboxd.com${path}`;
  } catch {
    return null;
  }
}
