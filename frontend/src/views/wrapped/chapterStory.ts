import type { WrappedReport } from '../../services/wrappedApi';
import { count, countryCount, date, duration, headline, title } from './summary';

export type ChapterId = 'year' | 'rhythm' | 'taste' | 'microgenres' | 'highlights' | 'twin' | 'circle' | 'changes' | 'stats';

export type ShareLine = [string, string | number];
export interface ShareChapter {
  id: ChapterId;
  value: string;
  measure: string;
  context: string;
  metrics: ShareLine[];
}

interface Story extends ShareChapter {
  // Not for download. Can include titles, tags or profile handles.
  detail: string;
}

export function chapterStory(report: WrappedReport, id: ChapterId): Story {
  const { current: y, previous: past, encore } = report;
  const { taste, social, twin } = y;
  const group = report.group.length > 0;
  const context = (n: number | null) => past.watches
    ? n === null ? `Not recorded in ${past.year}` : `${count(n)} in all of ${past.year}`
    : 'No entries recorded last year';
  const base: ShareLine[] = [
    ['Unique films', count(y.films)], ['Active days', y.active_days],
    ['Avg rating', y.average_rating?.toFixed(2) ?? '—'], ['Five stars', y.stars[9]],
    group ? ['Shared films', social.shared] : ['Streak (days)', y.streak.days], ['Rewatches', y.rewatches],
  ];
  switch (id) {
    case 'year':
      return {
        id, value: count(y.watches), measure: group ? 'group diary watches' : 'diary watches',
        context: context(past.watches), detail: headline(report), metrics: base,
      };
    case 'rhythm':
      return {
        id, value: count(y.streak.days), measure: 'days in the longest streak', context: context(past.streak.days),
        detail: `${date(y.streak.start)} – ${date(y.streak.end)}. Busiest day: ${date(y.busiest_day)}, with ${y.busiest_count} entries.`,
        metrics: [['Active days', y.active_days], ['Multi-watch', y.multi_watch_days], ['Peak day', y.busiest_count],
          ['Double days', y.habits.double], ['Triple days', y.habits.triple], ['Week streak', y.habits.week_streak]],
      };
    case 'taste':
      return {
        id, value: countryCount(y, 'origins')?.toString() ?? '—', measure: 'primary countries of origin', context: context(countryCount(past, 'origins')),
        detail: taste.genres.top.length ? `${taste.genres.top[0].label} led the way with ${taste.genres.top[0].films} films. One recorded origin: ${taste.origins.known_films} of ${y.films} films. Shared origins count separately.`
          : 'Only films with catalogued metadata contribute to these counts.',
        metrics: [['Primary films', taste.origins.known_films], ['Shared origins', countryCount(y, 'shared_origins') ?? '—'],
          ['Co-prod. countries', countryCount(y, 'coproductions') ?? '—'], ['All production', countryCount(y, 'countries') ?? '—'],
          ['Languages', taste.languages.distinct || '—'], ['Genres', taste.genres.distinct || '—']],
      };
    case 'microgenres': {
      const micro = taste.microgenres;
      const lead = micro.top[0];
      return {
        id, value: micro.known_films ? count(micro.distinct) : '—',
        measure: report.catalogue?.pair_review ? 'reviewed microgenres' : 'microgenres', context: context(past.taste.microgenres.distinct || null),
        detail: lead ? `${lead.label} appeared in ${lead.films} ${lead.films === 1 ? 'film' : 'films'}. These are overlapping genre and theme tags.`
          : 'No genre and theme combinations found in the available metadata.',
        metrics: [['Films tagged', micro.known_films], ['Themes', taste.themes.distinct || '—'], ['Genres', taste.genres.distinct || '—'],
          ['Top tag films', lead?.films ?? '—'], ['Films', y.films], [`Only in ${y.year}`, report.evolution.traits.microgenres?.new_count ?? '—']],
      };
    }
    case 'highlights':
      return {
        id, value: count(y.stars[9]), measure: 'five-star watches', context: context(past.stars[9]),
        detail: y.runtime_minutes ? `${duration(y.runtime_minutes)} of cinema across ${y.timed_watches} watches with a known runtime.` : 'Runtime data unavailable.',
        metrics: [['Watches', y.watches], ['Rated', y.rated], ['Liked', y.liked],
          ['Reviewed', y.reviewed], ['New releases', y.new_releases], ['Timed', y.timed_watches]],
      };
    case 'twin':
      if (group) return {
        id, value: count(social.contenders), measure: 'award contenders',
        context: context(past.social.contenders),
        detail: social.favourite ? `Group favourite: ${title(social.favourite)} · ${social.favourite.mean.toFixed(2)}★ across ${Object.keys(social.favourite.ratings).length} ratings.`
          : 'Not enough shared ratings to name a favourite.',
        metrics: [['Shared films', social.shared], ['Divisive', social.divisive], ['Loved', social.loved],
          ['Rated', y.rated], ['Films', y.films], ['Members', report.group.length]],
      };
      return {
        id, value: twin ? twin.correlation.toFixed(2) : '—', measure: 'LB twin · Pearson r',
        context: twin ? `${twin.rated} films rated by both profiles` : 'No qualifying positive match',
        detail: twin ? `@${twin.username} · ${twin.rated} films rated by both of you. ${twin.exact} identical scores.`
          : `No positive match with at least ${report.minimum_shared} shared ratings and variation on both sides.`,
        metrics: [['Both rated', twin?.rated ?? '—'], ['Exact', twin?.exact ?? '—'], ['Mean gap', twin?.mean_gap.toFixed(2) ?? '—'],
          ['Both watched', twin?.shared ?? '—'], ['Same day', twin?.same_day ?? '—'], ['Active peers', y.active_peers]],
      };
    case 'circle':
      return {
        id, value: count(social.shared), measure: 'films in multiple diaries', context: context(past.social.shared),
        detail: `${social.same_day} shared films were logged on the same watch date. That doesn’t imply watching together.`,
        metrics: [['Same day', social.same_day], ['Same day 3+', social.three_same_day], ['Solo', social.solo ?? '—'],
          ['Shared', social.shared], ['Pairs', social.board.length], ['Active peers', y.active_peers]],
      };
    case 'changes':
      return {
        id, value: count(encore.returning_films), measure: 'films in both years',
        context: `${encore.rated_both_years} rated in both years`,
        detail: encore.change_of_heart ? `${title(encore.change_of_heart)} went from ${encore.change_of_heart.before}★ to ${encore.change_of_heart.after}★.`
          : `${y.year} vs ${past.year}`,
        metrics: [['Films now', y.films], ['Films prior', past.films], ['Rated both', encore.rated_both_years],
          ['New genres', report.evolution.traits.genres?.new_count ?? '—'],
          [`Themes in ${y.year} only`, report.evolution.traits.themes?.new_count ?? '—'], ['Returning', encore.returning_films]],
      };
    case 'stats':
      return {
        id, value: count(y.films), measure: 'unique films', context: context(past.films),
        detail: `${count(y.watches)} diary watches in ${y.year}. ${count(past.watches)} in all of ${past.year}.`,
        metrics: [['Watches', y.watches], ...base.slice(1)],
      };
  }
}
