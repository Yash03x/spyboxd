import type { Discovery } from '../../src/services/discoveryApi';

export function discoveryFixture(url: URL): Discovery {
  const members = url.searchParams.getAll('profiles');
  const duration = Number(url.searchParams.get('days') || 30);
  const names = ['Salt', 'The Climb', 'June', 'Fable', 'Low Tide', 'A Walk', 'Yesterday'];
  const date = (delta: number) => new Date(Date.UTC(2026, 6, 30 - delta)).toISOString().slice(0, 10);
  const films = names.map((title, i) => ({
    movie_id: i + 2, title, year: 2024, poster_url: null, backdrop_url: null,
  }));
  const grouped = members.length > 1;
  const ratings: Record<string, number> = grouped ? { [members[0]]: 3, [members[1]]: 5 } : { [members[0]]: 3 };
  const shared = {
    ...films[0], title: 'After the Rain', viewers: Math.min(members.length, 3),
    watches: Math.min(members.length, 3) + 1, rewatches: 1, last: date(0), ratings, previous_viewers: 1,
  };
  const days = Array.from({ length: duration }, (_, i) => {
    const watches = i === Math.floor(duration / 2) ? 7 : i % 5;
    return {
      date: date(duration - i - 1), watches, films: Math.min(watches, 5),
      examples: films.slice(0, Math.min(3, watches)),
    };
  });
  const watches = days.reduce((sum, d) => sum + d.watches, 0);
  return {
    profiles: members, from: date(duration - 1), to: date(0), period_days: duration,
    previous_from: date(duration * 2 - 1), previous_to: date(duration),
    featured: shared, shared: grouped ? [shared] : [], rising: grouped ? shared : null, split: grouped ? shared : null,
    recent: films.map((f, index) => ({
      ...f, event_id: index + 10, username: members[index % members.length], date: date(index),
      rating: index === 4 ? null : 5 - (index % 4) * .5, rewatch: false,
    })),
    days,
    summary: {
      watches, films: 8, rated: watches - 4, average_rating: 3.8, rewatches: 1,
      members: members.length, active_members: members.length, watches_per_member_30_days: 5, low_rating_sample: false,
    },
    match: grouped ? {
      left: members[0], username: members[1], shared: 5, rated: 5, correlation: .8,
      score: .4, same_day: 1, exact: 3, mean_gap: .4,
      evidence: films.slice(0, 5).map((f, i) => ({ ...f, rating: [1,2,3,4,5][i], their_rating: [1,2,4,3,5][i] })),
    } : null,
  };
}
