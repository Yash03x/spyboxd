import type { FollowGraphEdge } from '../services/api';

export interface Connection {
  username: string;
  kind: 'mutual' | 'following' | 'follower';
  tracked: boolean;
}

/** Deduplicate the two directions, keeping the caller's scope independent
 * of whether someone else on the server has imported the account. */
export function followConnections(edges: FollowGraphEdge[], profiles: string[]): Connection[] {
  const tracked = new Map(profiles.map(name => [name.toLowerCase(), name]));
  const byName = new Map<string, Connection>();
  for (const edge of edges) {
    if (edge.removed_at !== null) continue;
    const key = edge.counterpart_username.toLowerCase();
    const previous = byName.get(key);
    const mutual = edge.is_mutual || (previous && previous.kind !== edge.direction);
    byName.set(key, {
      username: tracked.get(key) ?? edge.counterpart_username,
      kind: mutual ? 'mutual' : edge.direction,
      tracked: tracked.has(key),
    });
  }

  const rank = (person: Connection) => (person.tracked ? 0 : 2) + (person.kind === 'mutual' ? 0 : 1);
  return [...byName.values()].sort((a, b) => rank(a) - rank(b) || a.username.localeCompare(b.username));
}

const siteSections = new Set(['film', 'films', 'list', 'lists', 'journal', 'tag', 'search', 'members', 'reviews']);

/** Only an explicit member URL can identify an exported comment's target.
 * Short links and arbitrary text may contain a plausible but unrelated name. */
export function commentCounterpart(url: string): string | null {
  if (!URL.canParse(url)) return null;
  const { protocol, hostname, pathname } = new URL(url);
  if (!['https:', 'http:'].includes(protocol) || !['letterboxd.com', 'www.letterboxd.com'].includes(hostname)) {
    return null;
  }
  const name = pathname.split('/')[1].toLowerCase();
  return /^[a-z0-9_-]{1,50}$/.test(name) && !siteSections.has(name) ? name : null;
}
