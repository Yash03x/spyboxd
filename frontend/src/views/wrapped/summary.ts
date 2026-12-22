import type { CountryKey, Film, Match, TraitKey, WrappedReport, WrappedYear } from '../../services/wrappedApi';

export const months = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
export const days = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
export const countryKeys = ['origins', 'shared_origins', 'coproductions', 'countries'] as const;
export const dimensions = ['genres', 'directors', ...countryKeys, 'languages', 'decades', 'themes', 'microgenres'] as const;
export const credits = ['actors', 'actor_director', 'cinematographers', 'composers', 'writers', 'studios', 'franchises',
  'producers', 'editors', 'designers', 'costumes', 'sound', 'animation'] as const;
export const traitName = (key: string) => ({
  origins: 'primary countries of origin', shared_origins: 'shared countries of origin',
  coproductions: 'co-production countries', countries: 'all production countries',
  actor_director: 'actor / director duos', designers: 'production designers', costumes: 'costume designers', sound: 'sound crew',
} as Record<string, string>)[key] ?? key;
export const signed = (n: number) => (n > 0 ? '+' : '') + n;
export const pairName = (p: Match | null, group: boolean) => p
  ? (group ? '@' + p.left + ' & ' : '') + '@' + p.username : null;
export const title = (film: Film | null) => film ? film.title + (film.year ? ' (' + film.year + ')' : '') : null;
export const date = (iso: string | null) => iso ? new Date(iso + 'T00:00:00Z').toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' }) : '—';
export const peak = (values: Array<number | null>) => values.indexOf(Math.max(...values.map(v => v ?? 0)));
export const duration = (minutes: number) => Math.floor(minutes / 60) + 'h ' + minutes % 60 + 'm';
export const count = (n: number) => n.toLocaleString('en-US');

export function periods(data: WrappedReport) {
  return [data.current, data.previous];
}

export function unknownOrigins(y: WrappedYear) {
  return y.films - y.taste.origins.known_films - y.taste.shared_origins.known_films;
}

// No usable credits is not evidence that the viewer saw zero countries.
export function countryCount(y: WrappedYear, key: CountryKey) {
  if (!y.films) return null;
  if (key !== 'countries' && unknownOrigins(y) === y.films) return null;
  if ((key === 'countries' || key === 'coproductions') && !y.taste.countries.known_films) return null;
  return y.taste[key].distinct;
}

export function headline({ group, current: now, previous: before }: WrappedReport) {
  const change = now.watches - before.watches;
  if (before.watches) {
    if (!change) return 'Exactly as many watches as in all of ' + before.year + '.';
    const unit = Math.abs(change) === 1 ? 'watch' : 'watches';
    return count(Math.abs(change)) + (change > 0 ? ' more ' : ' fewer ') + unit + ' than in all of ' + before.year + '.';
  }
  if (group.length) return now.social.shared + ' films appeared in more than one diary.';
  if (now.repeat_plays) return count(now.repeat_plays) + (now.repeat_plays === 1 ? ' return trip' : ' return trips') + ' to films already seen this year.';
  return now.watches === 1 ? 'One entry in the diary.' : 'A different film every time.';
}

export type InspectTarget = {
  original?: boolean;
  frequency?: 'recurring' | 'singletons';
  contribution?: string; metric?: string; byWatch?: boolean;
  field: TraitKey | 'films'; label?: string; past?: boolean; rated?: boolean; missing?: boolean; all?: boolean;
};
type Cell = number | string | null;
type Row = { label: string; cells: Cell[]; target?: InspectTarget };

export function stats(data: WrappedReport): Row[] {
  const years = periods(data);
  const group = !!data.group.length;
  const items: Row[] = [];
  function row(label: string, value: (year: WrappedYear) => Cell | undefined, target?: InspectTarget | string, byWatch = false) {
    items.push({
      label, cells: years.map(y => value(y) ?? null),
      target: typeof target === 'string' ? { field: 'films', metric: label, contribution: target, byWatch } : target,
    });
  }
  row('Through', y => y.through);
  row('Diary watches', y => y.watches, { field: 'films' });
  row('Unique films', y => y.films, { field: 'films' });
  row('Marked rewatches', y => y.rewatches, 'rewatches', true);
  row('Repeat plays within year', y => y.repeat_plays, 'repeat_plays', true);
  row('Liked entries', y => y.liked, 'liked', true);
  row('Reviewed entries', y => y.reviewed, 'reviewed', true);
  row('Rated entries', y => y.rated, 'rated', true);
  row('Average rating', y => y.average_rating, 'rated', true);
  row('Median rating', y => y.median_rating, 'rated', true);
  row('Runtime known · watches', y => y.timed_watches, 'timed_watches', true);
  row('Runtime missing · watches', y => y.watches - y.timed_watches, 'untimed', true);
  row('Recorded minutes', y => y.runtime_minutes, 'timed_watches', true);
  row('Median minutes', y => y.median_minutes, 'timed_watches', true);
  row('Known release year · films', y => y.release_year_known, 'release_year_known');
  row('Released that year · films', y => y.release_year_known ? y.new_releases : null, 'new_releases');
  row('Active days', y => y.active_days);
  row('Multi-watch days', y => y.multi_watch_days, 'multi', true);
  row('Longest streak · days', y => y.streak.days, 'streak', true);
  row('Streak start', y => y.streak.start);
  row('Streak end', y => y.streak.end);
  row('Busiest day', y => y.busiest_day, 'busiest_count', true);
  row('Peak daily watches', y => y.busiest_count, 'busiest_count', true);
  row('Opening film', y => title(y.first));
  row('Most recent film', y => title(y.last));
  row('Most repeated', y => title(y.repeat));
  row('Times watched', y => y.repeat?.count);
  const { encore } = data;
  const swing = encore.change_of_heart;
  row('Films in both years', () => encore.returning_films, 'returning_films');
  row('Rated in both years', () => encore.rated_both_years, 'rated_both_years');
  if (swing) {
    items.push({ label: 'Biggest change · ' + title(swing), cells: [swing.after, swing.before] });
  }
  row('Oldest', y => title(y.oldest));
  row('Newest', y => title(y.newest));
  row('Longest', y => title(y.longest));
  row('Shortest', y => title(y.shortest));
  row(group ? 'Members with diary entries' : 'Peers with diary entries', y => y.active_peers);
  if (!group) {
    row('LB twin', y => y.twin?.username);
    row('Pearson r', y => y.twin?.correlation, 'twin_rated');
    row('Shared ratings', y => y.twin?.rated, 'twin_rated');
    row('Exact agreements', y => y.twin?.exact, 'twin_exact');
    row('Mean star gap', y => y.twin?.mean_gap, 'twin_rated');
    row('Same-day films with twin', y => y.twin?.same_day, 'twin_same_day');
  }
  row('Closest film overlap', y => pairName(y.overlap, group));
  row('Films in common', y => y.overlap?.shared, 'overlap');
  row('Combined distinct films', y => y.overlap?.union);
  row('Not marked rewatch', y => y.watches - y.rewatches, 'not_rewatch', true);
  row('Unreviewed entries', y => y.watches - y.reviewed, 'unreviewed', true);
  row('Unrated entries', y => y.watches - y.rated, 'unrated', true);
  row('Recorded days of screen time', y => y.runtime_minutes ? +(y.runtime_minutes / 1440).toFixed(2) : null, 'timed_watches', true);
  row('Active weeks in a row', y => y.habits.week_streak);
  row('Most watches in seven days', y => y.habits.week?.watches, 'week', true);
  row('Longest gap · inactive days', y => y.habits.drought?.days);
  row('Most minutes on a date', y => y.habits.marathon?.minutes, 'marathon', true);
  row('Double features · days', y => y.habits.double, 'double', true);
  row('Triple features · days', y => y.habits.triple, 'triple', true);
  row('Weekday average', y => y.habits.weekday_mean, 'weekday_rated', true);
  row('Weekday ratings', y => y.habits.weekday_rated, 'weekday_rated', true);
  row('Weekend average', y => y.habits.weekend_mean, 'weekend_rated', true);
  row('Weekend ratings', y => y.habits.weekend_rated, 'weekend_rated', true);
  row('Largest active-day rating swing', y => y.habits.swing?.delta);
  row('Fastest repeat · days', y => y.habits.fastest?.days);
  row('Fastest repeat · film', y => y.habits.fastest?.film);
  for (const season of ['Winter', 'Spring', 'Summer', 'Autumn']) {
    row(season + ' watches', y => y.habits.seasons[season] ?? (y.through.endsWith('12-31') ? 0 : null), 'season:' + season, true);
  }
  row('Average age · years', y => y.cinema.age, 'age_sample');
  row('Age sample', y => y.cinema.age_sample, 'age_sample');
  row('Median release delay · days', y => y.cinema.delay, 'delay_sample');
  row('Delay sample', y => y.cinema.delay_sample, 'delay_sample');
  row('Median audience · LB ratings', y => y.cinema.audience, 'audience_sample');
  row('Known audience · films', y => y.cinema.audience_sample, 'audience_sample');
  row('Mainstream · ≥100k ratings', y => y.cinema.audience_sample ? y.cinema.mainstream : null, 'mainstream');
  row('Obscure · <10k ratings', y => y.cinema.audience_sample ? y.cinema.obscure : null, 'obscure');
  row('Films compared with LB average', y => y.cinema.crowd_sample, 'crowd_sample');
  for (const kind of ['above', 'below'] as const) {
    row('Furthest ' + kind + ' LB average', y => y.cinema[kind]?.film);
    row('Gap ' + kind + ' LB average', y => y.cinema[kind]?.gap);
  }
  row('Outside top genres · %', y => y.cinema.explore, 'outside');
  row('Peer-rated sample', y => y.social.peer_sample || null, 'peer_sample');
  row('Signed difference vs peers', y => y.social.bias, 'peer_sample');
  row('Mean absolute peer gap', y => y.social.distance, 'peer_sample');
  row('Seen by one person', y => y.social.solo, 'solo');
  row('Seen by two or more', y => y.social.shared, 'shared');
  row('Seen by three or more', y => y.social.popular, 'popular');
  row('Same-date films · 2+ people', y => y.social.same_day, 'same_day');
  row('Same-date films · 3+ people', y => y.social.three_same_day, 'three_same_day');
  row('Group favourite', y => title(y.social.favourite));
  row('Most divisive', y => title(y.social.split));
  row('Eligible for awards', y => y.social.contenders, 'contenders');
  row('All scores ≥4', y => y.social.loved, 'loved');
  row('Score spread ≥2', y => y.social.divisive, 'divisive');
  row('First to log · films', y => y.social.first_count, 'first_count');
  row('Movie soulmate', y => pairName(y.social.soulmate, group));
  row('Rating nemesis', y => pairName(y.social.nemesis, group));
  if (group) {
    row('First to log · leader', y => y.social.leader);
    row('Taste clusters', y => y.social.clusters.map(names => names.join(' / ')).join('; ') || null);
  } else {
    row('Diary shadow', y => y.social.shadow);
    row('Shadow matches', y => y.social.shadow_count, 'shadow_count');
  }
  row('Dated watchlist additions', y => y.activity.added);
  row('Then watched in period', y => y.activity.watched);
  row('Published public lists', y => y.activity.lists);
  row('Dated comments', y => y.activity.comments);
  row('Published reviews', y => y.activity.published);
  row('Most liked review', y => y.activity.review?.film);
  row('Review likes', y => y.activity.review?.likes);
  months.forEach((month, i) => row(month, y => y.months[i], 'month:' + (i + 1), true));
  days.forEach((day, i) => row(day, y => y.weekdays[i], 'day:' + i, true));
  for (let i = 0; i < 10; i++) row((i + 1) / 2 + ' ★', y => y.stars[i], 'star:' + (i + 1), true);
  for (const dim of [...dimensions, ...credits]) {
    const name = traitName(dim);
    row('Highest rated ' + name + ' · stars / rated films', y =>
      y.taste[dim].highest.map(t => t.label + ' (' + t.average + ' / ' + t.films + ')').join(', ') || null);
    const country = countryKeys.find(key => key === dim);
    row('Distinct ' + name, y => country ? countryCount(y, country) : y.taste[dim].known_films ? y.taste[dim].distinct : null,
      { field: dim });
    row('Films with ' + name, y => y.taste[dim].known_films, { field: dim, all: true });
    row('Top ' + name + ' · films', y => y.taste[dim].top.map(t => t.label + ' (' + t.films + ')').join(', ') || null);
  }
  row('Microgenres on multiple films', y => y.taste.microgenres.recurring, { field: 'microgenres', frequency: 'recurring' });
  row('Microgenres on one film', y => y.taste.microgenres.singletons, { field: 'microgenres', frequency: 'singletons' });
  row('No spoken language · films', y => y.no_spoken_language, 'no_spoken_language');
  row('Language unknown · films', y => y.unknown_language, 'unknown_language');
  row('Films without a verified origin', unknownOrigins, { field: 'origins', missing: true });
  if (data.catalogue?.pair_review) {
    row('Films with reviewed pairings', y => y.taste.microgenres.known_films, { field: 'microgenres', all: true });
    row('Films awaiting pairing review', y => y.films - y.taste.microgenres.known_films, { field: 'microgenres', missing: true });
  } else {
    row('Films without recorded themes', y => y.films - y.taste.themes.known_films, { field: 'themes', missing: true });
    row('Films without recorded microgenres', y => y.films - y.taste.microgenres.known_films, { field: 'microgenres', missing: true });
  }
  for (const key of countryKeys) {
    const names = new Set(years.flatMap(y => y.taste[key].locations.map(c => c.label)));
    for (const name of [...names].sort()) {
      row(traitName(key) + ' · ' + name, y => y.taste[key].locations.find(c => c.label === name)?.films ??
        (countryCount(y, key) === null ? null : 0), { field: key, label: name });
    }
  }
  return items;
}

export function headings(data: WrappedReport) {
  return ['Measure', ...periods(data).map(y => String(y.year))];
}
