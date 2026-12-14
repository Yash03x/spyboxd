import type { Film, Match, WrappedReport, WrappedYear } from '../../services/wrappedApi';

export const months = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
export const days = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
export const dimensions = ['genres', 'directors', 'countries', 'languages', 'decades', 'themes', 'microgenres'] as const;
export const credits = ['actors', 'actor_director', 'cinematographers', 'composers', 'writers', 'studios', 'franchises',
  'producers', 'editors', 'designers', 'costumes', 'sound', 'animation'] as const;
export const traitName = (key: string) => ({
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
  return data.previous_full ? [data.current, data.previous, data.previous_full] : [data.current, data.previous];
}

export function headline({ group, current: now, previous: before, previous_full }: WrappedReport) {
  const change = now.watches - before.watches;
  const baseline = previous_full ? 'at this point in ' + before.year : 'in ' + before.year;
  if (before.watches >= 5 && Math.abs(change) >= Math.max(5, before.watches * 0.1)) {
    return 'That’s ' + count(Math.abs(change)) + (change > 0 ? ' more' : ' fewer') + ' than ' + baseline + '.';
  }
  if (now.watches >= 10 && !change) return 'Exactly as many as ' + baseline + '.';
  if (group.length) return now.social.shared + ' films appeared in more than one diary.';
  if (now.repeat_plays) return count(now.repeat_plays) + (now.repeat_plays === 1 ? ' return trip' : ' return trips') + ' to films already seen this year.';
  return now.watches === 1 ? 'One entry in the diary.' : 'A different film every time.';
}

type Cell = number | string | null;
export type Row = [string, ...Cell[]];

export function stats(data: WrappedReport): Row[] {
  const years = periods(data);
  const group = !!data.group.length;
  const items: Row[] = [];
  function row(label: string, value: (year: WrappedYear) => Cell | undefined) {
    items.push([label, ...years.map(y => value(y) ?? null)]);
  }
  row('Through', y => y.through);
  row('Diary watches', y => y.watches);
  row('Unique films', y => y.films);
  row('Marked rewatches', y => y.rewatches);
  row('Repeat plays within year', y => y.repeat_plays);
  row('Liked entries', y => y.liked);
  row('Reviewed entries', y => y.reviewed);
  row('Rated entries', y => y.rated);
  row('Average rating', y => y.average_rating);
  row('Median rating', y => y.median_rating);
  row('Runtime known · watches', y => y.timed_watches);
  row('Recorded minutes', y => y.runtime_minutes);
  row('Median minutes', y => y.median_minutes);
  row('Known release year · films', y => y.release_year_known);
  row('Released that year · films', y => y.release_year_known ? y.new_releases : null);
  row('Active days', y => y.active_days);
  row('Multi-watch days', y => y.multi_watch_days);
  row('Longest streak · days', y => y.streak.days);
  row('Streak start', y => y.streak.start);
  row('Streak end', y => y.streak.end);
  row('Busiest day', y => y.busiest_day);
  row('Peak daily watches', y => y.busiest_count);
  row('Opening film', y => title(y.first));
  row('Most recent film', y => title(y.last));
  row('Most repeated', y => title(y.repeat));
  row('Times watched', y => y.repeat?.count);
  const { encore } = data;
  const swing = encore.change_of_heart;
  const matched = (value: Cell): Cell[] => years.map(y => y === data.previous_full ? null : value);
  items.push(['Films in both periods', ...matched(encore.returning_films)]);
  items.push(['Rated in both periods', ...matched(encore.rated_both_years)]);
  if (swing) {
    items.push(['Biggest change · ' + title(swing), ...years.map(y =>
      y === data.current ? swing.after : y === data.previous ? swing.before : null)]);
  }
  row('Oldest', y => title(y.oldest));
  row('Newest', y => title(y.newest));
  row('Longest', y => title(y.longest));
  row('Shortest', y => title(y.shortest));
  row(group ? 'Members with diary entries' : 'Peers with diary entries', y => y.active_peers);
  if (!group) {
    row('LB twin', y => y.twin?.username);
    row('Pearson r', y => y.twin?.correlation);
    row('Shared ratings', y => y.twin?.rated);
    row('Exact agreements', y => y.twin?.exact);
    row('Mean star gap', y => y.twin?.mean_gap);
    row('Same-day films with twin', y => y.twin?.same_day);
  }
  row('Closest film overlap', y => pairName(y.overlap, group));
  row('Films in common', y => y.overlap?.shared);
  row('Combined distinct films', y => y.overlap?.union);
  row('Not marked rewatch', y => y.watches - y.rewatches);
  row('Unreviewed entries', y => y.watches - y.reviewed);
  row('Unrated entries', y => y.watches - y.rated);
  row('Recorded days of screen time', y => y.runtime_minutes ? +(y.runtime_minutes / 1440).toFixed(2) : null);
  row('Active weeks in a row', y => y.habits.week_streak);
  row('Most watches in seven days', y => y.habits.week?.watches);
  row('Longest gap · inactive days', y => y.habits.drought?.days);
  row('Most minutes on a date', y => y.habits.marathon?.minutes);
  row('Double features · days', y => y.habits.double);
  row('Triple features · days', y => y.habits.triple);
  row('Weekday average', y => y.habits.weekday_mean);
  row('Weekday ratings', y => y.habits.weekday_rated);
  row('Weekend average', y => y.habits.weekend_mean);
  row('Weekend ratings', y => y.habits.weekend_rated);
  row('Largest active-day rating swing', y => y.habits.swing?.delta);
  row('Fastest repeat · days', y => y.habits.fastest?.days);
  row('Fastest repeat · film', y => y.habits.fastest?.film);
  for (const season of ['Winter', 'Spring', 'Summer', 'Autumn']) {
    row(season + ' watches', y => y.habits.seasons[season] ?? (y.through.endsWith('12-31') ? 0 : null));
  }
  row('Average age · years', y => y.cinema.age);
  row('Age sample', y => y.cinema.age_sample);
  row('Median release delay · days', y => y.cinema.delay);
  row('Delay sample', y => y.cinema.delay_sample);
  row('Median audience · LB ratings', y => y.cinema.audience);
  row('Known audience · films', y => y.cinema.audience_sample);
  row('Mainstream · ≥100k ratings', y => y.cinema.audience_sample ? y.cinema.mainstream : null);
  row('Obscure · <10k ratings', y => y.cinema.audience_sample ? y.cinema.obscure : null);
  row('Films compared with LB average', y => y.cinema.crowd_sample);
  for (const kind of ['above', 'below'] as const) {
    row('Furthest ' + kind + ' LB average', y => y.cinema[kind]?.film);
    row('Gap ' + kind + ' LB average', y => y.cinema[kind]?.gap);
  }
  row('Outside top genres · %', y => y.cinema.explore);
  row('Peer-rated sample', y => y.social.peer_sample || null);
  row('Signed difference vs peers', y => y.social.bias);
  row('Mean absolute peer gap', y => y.social.distance);
  row('Seen by one person', y => y.social.solo);
  row('Seen by two or more', y => y.social.shared);
  row('Seen by three or more', y => y.social.popular);
  row('Same-date films · 2+ people', y => y.social.same_day);
  row('Same-date films · 3+ people', y => y.social.three_same_day);
  row('Group favourite', y => title(y.social.favourite));
  row('Most divisive', y => title(y.social.split));
  row('Eligible for awards', y => y.social.contenders);
  row('All scores ≥4', y => y.social.loved);
  row('Score spread ≥2', y => y.social.divisive);
  row('First to log · films', y => y.social.first_count);
  row('Movie soulmate', y => pairName(y.social.soulmate, group));
  row('Rating nemesis', y => pairName(y.social.nemesis, group));
  if (group) {
    row('First to log · leader', y => y.social.leader);
    row('Taste clusters', y => y.social.clusters.map(names => names.join(' / ')).join('; ') || null);
  } else {
    row('Diary shadow', y => y.social.shadow);
    row('Shadow matches', y => y.social.shadow_count);
  }
  row('Dated watchlist additions', y => y.activity.added);
  row('Then watched in period', y => y.activity.watched);
  row('Published public lists', y => y.activity.lists);
  row('Dated comments', y => y.activity.comments);
  row('Published reviews', y => y.activity.published);
  row('Most liked review', y => y.activity.review?.film);
  row('Review likes', y => y.activity.review?.likes);
  months.forEach((month, i) => row(month, y => y.months[i]));
  days.forEach((day, i) => row(day, y => y.weekdays[i]));
  for (let i = 0; i < 10; i++) row((i + 1) / 2 + ' ★', y => y.stars[i]);
  for (const dim of [...dimensions, ...credits]) {
    const name = traitName(dim);
    row('Highest rated ' + name + ' · stars / rated films', y =>
      y.taste[dim].highest.map(t => t.label + ' (' + t.average + ' / ' + t.films + ')').join(', ') || null);
    row('Distinct ' + name, y => y.taste[dim].known_films ? y.taste[dim].distinct : null);
    row('Films with ' + name, y => y.taste[dim].known_films);
    row('Top ' + name + ' · films', y => y.taste[dim].top.map(t => t.label + ' (' + t.films + ')').join(', ') || null);
  }
  return items;
}

export function headings(data: WrappedReport) {
  return ['Measure', ...periods(data).map(y => String(y.year) + (y === data.previous_full ? ' full' : ''))];
}
