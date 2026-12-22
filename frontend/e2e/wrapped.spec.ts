import { expect, test, type Page } from '@playwright/test';
import { readFile } from 'node:fs/promises';
import { installApiMocks, profiles } from './fixtures/api';
import { wrappedFixture } from './fixtures/wrapped';

const wrapped = '/overview?tab=wrapped&profiles=alpha&profiles=bravo';
const report = (page: Page) => page.getByRole('region', { name: 'Film diary Wrapped' });
const chapter = (page: Page, name: string) => report(page).getByRole('link', { name, exact: true });

async function openChapters(page: Page) {
  const button = report(page).getByRole('button', { name: /Choose chapter:/ });
  await expect(report(page).getByRole('navigation', { name: 'Wrapped chapters' })).toBeVisible();
  if (await button.isVisible() && await button.getAttribute('aria-expanded') === 'false') await button.click();
}

async function chooseChapter(page: Page, name: string) {
  await openChapters(page);
  await chapter(page, name).click();
}

test('Overview opens a scoped recap; chapters never reload the stats', async ({ page }) => {
  await installApiMocks(page, { letterboxdUsername: 'bravo' });
  const calls: URL[] = [];
  const errors: string[] = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('request', r => { if (r.url().includes('/api/wrapped?')) calls.push(new URL(r.url())); });
  await page.goto('/overview?profiles=alpha&profiles=bravo');
  await page.getByRole('tab', { name: /WRAPPED/ }).click();
  const view = report(page);
  await expect(view.getByRole('heading', { name: '2026 Wrapped' })).toBeVisible();
  await expect(view.getByText('30 more watches than in all of 2025.')).toBeVisible();
  await expect(view.getByLabel('Wrapped profile')).toHaveValue('bravo');
  await expect(view.getByRole('heading', { name: 'Your year in film' })).toBeVisible();
  await expect(view.getByRole('heading', { name: 'October peak' })).toBeVisible();
  await expect(view.getByRole('list', { name: 'Month by month' }).locator('[data-peak]')).toHaveText(/October: 31/);
  const march = view.getByRole('button', { name: /^March: / });
  await march.click();
  const films = page.getByRole('dialog', { name: 'Films behind the numbers' });
  await expect(films).toContainText('8 matching watches across 7 films');
  await films.getByLabel('Search contributing films').fill('Last Tram');
  await expect(films).toContainText('2 matching watches across 1 film.');
  // Escape can first clear a native search field. Use the close control after typing.
  await films.getByRole('button', { name: 'Close film list' }).click();
  await expect(march).toBeFocused();
  const count = view.locator('ol b').first();
  expect(await count.evaluate(el => el.clientHeight <= parseFloat(getComputedStyle(el).lineHeight) + 1)).toBe(true);
  expect(calls[0].searchParams.getAll('profiles')).toEqual(profiles.map(p => p.username));
  await chapter(page, 'Next: Rhythm').click();
  await expect(view.getByText('12 days')).toBeVisible();
  await chooseChapter(page, 'Taste');
  await expect(view.getByRole('img', { name: /1 highlighted/ })).toBeVisible();
  await view.getByText('All production countries · 1', { exact: true }).click();
  await expect(view.getByRole('listitem').filter({ hasText: 'France' })).toBeVisible();
  await view.locator('summary').filter({ hasText: 'microgenres' }).click();
  await expect(view.getByText('Drama · island · 5')).toBeVisible();
  await chooseChapter(page, 'Highlights');
  await expect(view.getByText('279h 14m')).toBeVisible();
  await expect(view.getByText('The First Train (2026)')).toBeVisible();
  await expect(view.getByText(/went from 3 ★ in 2025 to 5 ★ in 2026/)).toBeVisible();
  await openChapters(page);
  await chapter(page, 'LB twin').focus();
  await page.keyboard.press('Enter');
  await expect(view.getByText(/Pearson r = 0.91/)).toBeVisible();
  await view.getByText('Compare all 5 ratings').click();
  await expect(view.getByRole('row', { name: /The Last Tram/ })).toBeVisible();
  await chooseChapter(page, 'All stats');
  await expect(view.getByRole('columnheader')).toHaveText(['Measure', '2026', '2025']);
  await expect(view.getByRole('row', { name: 'Diary watches 248 218' })).toBeVisible();
  await expect(view.getByRole('row', { name: 'Through 2026-12-14 2025-12-31' })).toBeVisible();
  await expect(view.getByRole('link', { name: '2025', exact: true })).toHaveAttribute('href', /research_to=2025-12-31/);
  expect(calls).toHaveLength(1);
  await page.getByLabel('Wrapped profile').selectOption('alpha');
  await expect(view.getByText(/Diary totals for @alpha/)).toBeVisible();
  await page.getByLabel('Wrapped year').selectOption('2025');
  await expect(view.getByRole('columnheader', { name: '2024' })).toBeVisible();
  await page.reload();
  await expect(view.getByLabel('Wrapped year')).toHaveValue('2025');
  expect(new URL(page.url()).searchParams.getAll('profiles')).toEqual(['alpha', 'bravo']);
  expect(calls.at(-1)?.searchParams.get('subject')).toBe('alpha');
  expect(errors).toEqual([]);
});

async function download(page: Page, name: RegExp, filename = /^spyboxd-wrapped-2026\./) {
  await report(page).getByRole('button', { name: 'Export', exact: true }).click();
  const file = page.waitForEvent('download');
  await page.getByRole('dialog').getByRole('button', { name }).click();
  const result = await file;
  expect(result.suggestedFilename()).toMatch(filename);
  return readFile(await result.path());
}

test('exports are real downloads; print includes every chapter', async ({ page }) => {
  await installApiMocks(page);
  await page.goto(wrapped);
  const png = await download(page, /share card/);
  expect(png.toString('ascii', 1, 4)).toBe('PNG');
  expect([png.readUInt32BE(16), png.readUInt32BE(20)]).toEqual([1080, 1350]);
  const csv = (await download(page, /stats \(CSV\)/)).toString();
  expect(csv.trimStart().split(/\r?\n/)[0]).toBe('"Profile","Measure","2026","2025"');
  expect(csv).toContain('"alpha","Diary watches","248","218"');
  expect(csv).toContain('"LB twin","bravo"');
  expect(csv).toContain('primary countries of origin · Canada');
  expect(csv).toContain('co-production countries · France');
  await report(page).getByRole('button', { name: 'Export', exact: true }).click();
  const evidenceFile = page.waitForEvent('download');
  await page.getByRole('button', { name: /Contributing films and tags/ }).click();
  const filmFile = await evidenceFile;
  expect(filmFile.suggestedFilename()).toBe('spyboxd-wrapped-2026-films.csv');
  const filmCsv = (await readFile(await filmFile.path())).toString();
  expect(filmCsv).toContain('"2025","The Last Tram"');
  expect(filmCsv).toContain('Example review');
  expect(filmCsv).toContain('March: 2');
  expect(filmCsv).toContain('Seen by two or more');
  expect(filmCsv).toContain('"https://example.org/origin","https://example.org/genre"');
  expect(filmCsv).toContain("'=Uncatalogued");
  const json = JSON.parse((await download(page, /JSON/)).toString());
  expect(json.current.twin.evidence).toHaveLength(5);
  expect(json.previous.through).toBe('2025-12-31');
  expect(json.previous.watches).toBe(218);
  expect(json.previous_full).toBeNull();
  // A4's content width also hits the phone navigation breakpoint. Its
  // bottom gutter must not generate a trailing sheet after the final row.
  await page.setViewportSize({ width: 680, height: 960 });
  await page.emulateMedia({ media: 'print' });
  await expect(page.locator('.spy-shell')).toHaveCSS('padding-bottom', '0px');
  await expect(page.locator('#main-content')).toHaveCSS('padding-bottom', '0px');
  await expect(report(page)).toHaveCSS('margin-bottom', '0px');
  await expect(report(page).getByRole('row', { name: /Top animation/ })).toBeVisible();
  await expect(page.getByText('Pearson r = 0.91', { exact: false }).last()).toBeVisible();
  await expect(page.getByText('Multi-watch days').last()).toBeVisible();
  await expect(page.getByRole('row', { name: /The Last Tram/ }).first()).toBeVisible();
  await expect(page.getByRole('button', { name: 'Export' })).toBeHidden();
  await expect(page.getByRole('img', { name: /1 highlighted/ })).toBeVisible();
});

test('scope change discards an inaccessible twin, including in the export', async ({ page }) => {
  await installApiMocks(page, { isAdmin: true });
  await page.route('**/profiles/tracked*', route => route.fulfill({ json: { profiles: profiles.slice(0, 1) } }));
  await page.goto(wrapped + '&chapter=twin&subject=bravo');
  await expect(report(page).getByText(/Pearson r = 0.91/)).toBeVisible();
  await page.getByRole('button', { name: 'Monitored', exact: true }).click();
  await expect(page.getByLabel('Wrapped profile')).toHaveValue('alpha');
  await expect(report(page).getByText('No clear twin')).toBeVisible();
  expect((await download(page, /JSON/)).toString()).not.toContain('bravo');
});

test('no recorded data is distinct from a denied read', async ({ page }) => {
  await installApiMocks(page);
  await page.route('**/api/wrapped?**', route => {
    const data = wrappedFixture(new URL(route.request().url()));
    return route.fulfill({ json: { ...data, current: { ...data.current, watches: 0, rated: 0 } } });
  });
  await page.goto(wrapped);
  await expect(report(page).getByText(/No dated watches recorded/)).toBeVisible();
  await page.route('**/api/wrapped?**', route => route.fulfill({ status: 403, json: { detail: 'Denied' } }));
  await page.reload();
  await expect(report(page).getByRole('alert')).toBeVisible();
  await expect(report(page).getByRole('button', { name: 'Export' })).toHaveCount(0);
});

test('chapters fit narrow screens with long handles in both themes', async ({ page }) => {
  await installApiMocks(page);
  await page.setViewportSize({ width: 360, height: 800 });
  await page.route('**/profiles/tracked*', route => route.fulfill({ json: {
    profiles: [{ ...profiles[0], username: 'an_extra_long_profile_name' }, profiles[1]],
  } }));
  await page.goto(wrapped);
  for (const name of ['The year', 'Rhythm', 'Taste', 'Microgenres', 'Highlights', 'LB twin', 'Circle', 'Changes', 'All stats']) {
    await chooseChapter(page, name);
    await expect(report(page).getByRole('button', { name: 'Choose chapter: ' + name })).toHaveAttribute('aria-expanded', 'false');
    expect(await report(page).evaluate(node => node.scrollWidth - node.clientWidth)).toBeLessThanOrEqual(1);
    await page.getByRole('button', { name: /^(DARK|LIGHT)$/ }).click();
  }
});

test('group recap preserves the chosen profiles, comparisons, rankings and evidence', async ({ page }) => {
  await installApiMocks(page);
  const errors: string[] = [];
  const calls: URL[] = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('request', r => { if (r.url().includes('/api/wrapped?')) calls.push(new URL(r.url())); });
  await page.goto(wrapped);
  const view = report(page);
  await chapter(page, 'Group').click();
  await expect(chapter(page, 'Group')).toHaveAttribute('aria-current', 'page');
  await chooseChapter(page, 'Awards');
  await expect(view.getByRole('heading', { name: 'Group favourite' })).toBeVisible();
  await expect(view.getByText('2 of 2 members logged films')).toBeVisible();
  expect(calls.at(-1)?.searchParams.has('subject')).toBe(false);
  expect(calls.at(-1)?.searchParams.get('group')).toBe('true');
  expect(calls.at(-1)?.searchParams.getAll('profiles')).toEqual(['alpha', 'bravo']);
  await chooseChapter(page, 'Microgenres');
  await expect(view.getByText('4 ★ across 5 rated films.')).toBeVisible();
  await view.getByText('Highest rated microgenres', { exact: true }).click();
  await expect(view.getByText('4 ★ · 5 films')).toBeVisible();
  const url = await view.getByRole('link', { name: /Explore microgenres/ }).getAttribute('href');
  expect(new URL(url!, page.url()).searchParams.getAll('profiles')).toEqual(['alpha', 'bravo']);
  await chooseChapter(page, 'Circle');
  await view.getByText(/Compatibility leaderboard/).click();
  await expect(view.getByRole('row', { name: /@alpha & @bravo/ })).toBeVisible();
  await chooseChapter(page, 'Changes');
  await expect(view.getByText('2026 vs 2025', { exact: true })).toBeVisible();
  await expect(view).not.toContainText('matching period');
  await expect(view.getByRole('button', { name: 'Drama', exact: true })).toBeVisible();
  await view.getByText(/Edit group/).click();
  await chapter(page, '@charlie').click();
  await expect(view.getByText('Edit group · 3 selected')).toBeVisible();
  await page.reload();
  await expect(view.getByRole('button', { name: 'Drama', exact: true })).toBeVisible();
  expect(new URL(page.url()).searchParams.getAll('profiles')).toEqual(['alpha', 'bravo', 'charlie']);
  expect(JSON.parse((await download(page, /JSON/)).toString()).group).toEqual(['alpha', 'bravo', 'charlie']);
  const csv = (await download(page, /stats \(CSV\)/)).toString();
  expect(csv).toContain('"alpha / bravo / charlie","Diary watches"');
  expect(csv).toContain('Highest rated microgenres');
  expect(csv).not.toContain('LB twin');
  expect(errors).toEqual([]);
});

test('missing group members cannot silently widen to the default group', async ({ page }) => {
  await installApiMocks(page);
  const calls: URL[] = [];
  page.on('request', r => { if (r.url().includes('/api/wrapped?')) calls.push(new URL(r.url())); });
  await page.goto('/overview?tab=wrapped&wrapped_mode=group&profiles=alpha&profiles=unavailable');
  await expect(report(page).getByText(/Select 2–50 available/)).toBeVisible();
  expect(calls).toHaveLength(0);
  await chapter(page, '@bravo').click();
  await expect(report(page).getByText(/30 more/)).toBeVisible();
  expect(calls[0].searchParams.getAll('profiles')).toEqual(['alpha', 'bravo']);
});

test('an entirely unavailable group stays empty through mode changes and reload', async ({ page }) => {
  await installApiMocks(page);
  const calls: string[] = [];
  page.on('request', r => { if (r.url().includes('/api/wrapped?') && new URL(r.url()).searchParams.has('group')) calls.push(r.url()); });
  await page.goto('/overview?tab=wrapped&subject=alpha&profiles=unavailable');
  await chooseChapter(page, 'Rhythm');
  await chapter(page, 'Group').click();
  await expect(report(page).getByText(/Select 2–50 available/)).toBeVisible();
  await page.reload();
  await expect(report(page).getByText('Edit group · 0 selected')).toBeVisible();
  expect(calls).toEqual([]);
});

test('full screen uses one report for all nine chapters, keeps exports private and returns focus', async ({ page }) => {
  await installApiMocks(page);
  const calls: string[] = [];
  page.on('request', request => {
    if (request.url().includes('/api/wrapped?')) calls.push(request.url());
  });
  await page.goto(wrapped);
  const enter = page.getByRole('button', { name: /Open full screen/ });
  await enter.click();
  const story = page.getByRole('dialog', { name: '2026 Wrapped story' });
  await expect(story.getByRole('heading', { name: '2026 Wrapped' })).toBeVisible();
  await expect(story.getByText('248', { exact: true })).toBeVisible();
  await expect(story.getByText(/150 rated watches/)).toBeVisible();
  await page.keyboard.press('ArrowRight');
  await expect(story.getByRole('heading', { name: 'Rhythm' })).toBeVisible();
  await story.getByRole('button', { name: 'Export' }).click();
  const file = page.waitForEvent('download');
  await story.getByRole('button', { name: 'Download this chapter (PNG)' }).click();
  const png = await file;
  await expect(story.getByRole('button', { name: 'Export' })).toBeFocused();
  expect(png.suggestedFilename()).toBe('spyboxd-wrapped-2026-rhythm.png');
  const bytes = await readFile(await png.path());
  expect(bytes.toString('ascii', 1, 4)).toBe('PNG');
  expect([bytes.readUInt32BE(16), bytes.readUInt32BE(20)]).toEqual([1080, 1350]);
  for (const name of ['Taste', 'Microgenres', 'Highlights', 'LB twin', 'Circle', 'Changes', 'All stats']) {
    await story.getByRole('button', { name: 'Next: ' + name }).click();
    await expect(story.getByRole('heading', { name, exact: true })).toBeVisible();
    expect(await story.evaluate(node => node.scrollWidth - node.clientWidth)).toBeLessThanOrEqual(1);
  }
  await story.getByRole('button', { name: 'Start again' }).click();
  await page.keyboard.press('End');
  await expect(story.getByRole('heading', { name: 'All stats' })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(enter).toBeFocused();
  await openChapters(page);
  await expect(chapter(page, 'All stats')).toHaveAttribute('aria-current', 'page');
  expect(calls).toHaveLength(1);
});

test('group story shows group awards and exits to the selected report', async ({ page }) => {
  await installApiMocks(page);
  await page.goto(wrapped + '&wrapped_mode=group');
  await page.getByRole('button', { name: /Open full screen/ }).click();
  const story = page.getByRole('dialog', { name: '2026 Wrapped story' });
  await story.getByRole('button', { name: 'Awards' }).click();
  await expect(story.getByRole('heading', { name: 'award contenders' })).toBeVisible();
  await story.getByRole('button', { name: 'Exit' }).click();
  await expect(story).toBeHidden();
  await openChapters(page);
  await expect(chapter(page, 'Awards')).toHaveAttribute('aria-current', 'page');
});

test('swiping distinguishes vertical scrolling and exports only anonymous chapter metrics', async ({ page }) => {
  await installApiMocks(page);
  await page.addInitScript(() => {
    const draw = CanvasRenderingContext2D.prototype.fillText;
    const words: string[] = [];
    Object.assign(window, { shareCardText: words });
    CanvasRenderingContext2D.prototype.fillText = function (...args) {
      if (this.canvas.width === 1080 && this.canvas.height === 1350) words.push(args[0]);
      draw.apply(this, args);
    };
  });
  await page.goto(wrapped + '&chapter=highlights');
  await page.getByRole('button', { name: /Open full screen/ }).click();
  const story = page.getByRole('dialog', { name: '2026 Wrapped story' });
  const stat = story.getByRole('heading', { name: 'Highlights', exact: true });
  const swipe = async (x: number, y: number) => {
    await stat.dispatchEvent('touchstart', { touches: [{ identifier: 1, clientX: 230, clientY: 210 }] });
    await stat.dispatchEvent('touchend', { changedTouches: [{ identifier: 1, clientX: x, clientY: y }] });
  };
  await swipe(160, 50);
  await expect(stat).toBeVisible();
  await swipe(115, 214);
  await expect(story.getByText(/@bravo/)).toBeVisible();
  await story.getByRole('button', { name: 'Export' }).click();
  const file = page.waitForEvent('download');
  await story.getByRole('button', { name: 'Download this chapter (PNG)' }).click();
  expect((await file).suggestedFilename()).toMatch(/-twin\.png$/);
  const words = await page.evaluate(() => Reflect.get(window, 'shareCardText') as string[]);
  expect(words).toContain('LB TWIN · PEARSON R');
  expect(words).toContain('0.91');
  expect(words.join(' ')).not.toMatch(/@|bravo|alpha|https?:|The Last Tram/i);
});

test('All stats keeps two pinned years and exports the whole report while searching', async ({ page }) => {
  await installApiMocks(page);
  await page.goto(wrapped + '&chapter=stats');
  const view = report(page);
  const input = view.getByRole('searchbox', { name: 'Find a measure' });
  await view.getByRole('row', { name: /Top animation/ }).scrollIntoViewIfNeeded();
  const header = view.getByRole('columnheader', { name: '2025' });
  await expect(header).toBeInViewport();
  const tabs = await page.locator('#section-tabs').boundingBox();
  expect((await header.boundingBox())!.y).toBeGreaterThanOrEqual(tabs!.y + tabs!.height - 1);
  await input.fill('  MediAN minutes ');
  await expect(view.getByRole('row')).toHaveCount(2);
  await expect(view.getByRole('row', { name: 'Median minutes 110 110' })).toBeVisible();
  expect((await download(page, /stats \(CSV\)/)).toString()).toContain('"alpha","Diary watches","248","218"');
  await page.emulateMedia({ media: 'print' });
  await expect(view.getByRole('row', { name: /Top animation/ })).toBeVisible();
  await page.emulateMedia({ media: 'screen' });
  await expect(input).toHaveValue('  MediAN minutes ');
  await input.fill('does not exist');
  await view.getByRole('button', { name: 'Clear search' }).click();
  await expect(view.getByRole('row', { name: 'Diary watches 248 218' })).toBeVisible();
});

test('inspect exact labels, source links, untagged films and scoped diary links', async ({ page }) => {
  await installApiMocks(page);
  await page.goto(wrapped + '&subject=alpha&chapter=microgenres');
  const view = report(page);
  await view.getByRole('button', { name: '1 on multiple films' }).click();
  const chooser = page.getByRole('dialog', { name: 'Films behind the numbers' });
  await expect(chooser.getByRole('button', { name: /Drama · island/ })).toBeVisible();
  await expect(chooser.getByRole('button', { name: /Drama · ghost/ })).toHaveCount(0);
  await chooser.getByRole('button', { name: '2025 · Multiple films' }).click();
  await chooser.getByRole('button', { name: /Drama · island/ }).click();
  await expect(chooser.getByRole('button', { name: '2025 · 5 films' })).toHaveAttribute('aria-pressed', 'true');
  await page.keyboard.press('Escape');
  await view.getByRole('button', { name: '1 on one film' }).click();
  await expect(chooser.getByRole('button', { name: /Drama · ghost/ })).toBeVisible();
  await expect(chooser.getByRole('button', { name: /Drama · island/ })).toHaveCount(0);
  await page.keyboard.press('Escape');
  const browse = view.getByRole('button', { name: /Search .* themes/ });
  await browse.click();
  const dialog = page.getByRole('dialog', { name: 'Films behind the numbers' });
  await dialog.getByLabel('Find a label').fill('ghost');
  await expect(dialog.getByRole('button', { name: /ghost writer/ })).toBeVisible();
  await dialog.getByRole('button', { name: /^ghost\s*1/ }).click();
  await expect(dialog.getByRole('article')).toHaveCount(1);
  await expect(dialog.getByRole('link', { name: 'Example review' })).toHaveAttribute('rel', 'noreferrer');
  await expect(dialog).toContainText('Origin: Canada');
  await expect(dialog).toContainText('Co-production: France');
  await expect(dialog.getByRole('link', { name: 'Origin source' })).toHaveAttribute('href', 'https://example.org/origin');
  await expect(dialog.getByRole('link', { name: 'Genre source' })).toHaveAttribute('href', 'https://example.org/genre');
  await dialog.getByRole('button', { name: /2025 · 1 film/ }).click();
  const link = dialog.getByRole('link', { name: /The Last Tram/ });
  const params = new URL((await link.getAttribute('href'))!, page.url()).searchParams;
  expect(params.get('research_movie')).toBe('1');
  expect(params.get('research_to')).toBe('2025-12-31');
  expect(params.getAll('profiles')).toEqual(['alpha']);
  await page.keyboard.press('Escape');
  await expect(browse).toBeFocused();
  await view.getByRole('button', { name: /films without themes/ }).click();
  await expect(dialog).toContainText('=Uncatalogued');
  await dialog.getByRole('button', { name: 'Close film list' }).click();
  await chooseChapter(page, 'Taste');
  await view.getByRole('button', { name: 'Co-productions', exact: true }).click();
  await view.getByRole('button', { name: 'France', exact: true }).click();
  await expect(dialog.getByRole('article')).toHaveCount(2);
  await expect(dialog.getByLabel('Film statistic')).toHaveValue('coproductions');
  await dialog.getByLabel('Search contributing films').fill('Tram 1');
  await expect(dialog.getByRole('article')).toHaveCount(1);
  await dialog.getByRole('button', { name: 'Close film list' }).click();
  await view.getByRole('button', { name: 'Shared origins', exact: true }).click();
  await view.getByRole('button', { name: 'Spain', exact: true }).click();
  await expect(dialog).toContainText('Shared origin: France, Spain');
  expect(await dialog.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
});

test('group table opens the actual country contributors, unknown origins and all diary films', async ({ page }) => {
  await installApiMocks(page);
  await page.goto(wrapped + '&wrapped_mode=group&chapter=stats');
  const view = report(page);
  const dialog = page.getByRole('dialog', { name: 'Films behind the numbers' });
  const open = async (name: string) => view.getByRole('button', { name, exact: true }).click();
  await open('co-production countries · France');
  await expect(dialog.getByRole('article')).toHaveCount(2);
  await dialog.getByRole('button', { name: /2025 · 2 films/ }).click();
  const href = await dialog.getByRole('link', { name: /The Last Tram/ }).getAttribute('href');
  const params = new URL(href!, page.url()).searchParams;
  expect(params.getAll('profiles')).toEqual(['alpha', 'bravo']);
  expect(params.get('research_to')).toBe('2025-12-31');
  await page.keyboard.press('Escape');
  await open('Films without a verified origin');
  await expect(dialog.getByRole('article')).toHaveCount(4);
  await expect(dialog).not.toContainText('Shared origin: France');
  await expect(dialog).toContainText('Origin unknown');
  await page.keyboard.press('Escape');
  await open('Films with primary countries of origin');
  await expect(dialog.getByRole('article')).toHaveCount(2);
  await page.keyboard.press('Escape');
  await open('No spoken language · films');
  await expect(dialog.getByRole('article')).toHaveCount(1);
  await expect(dialog.getByRole('link', { name: 'Language source' })).toHaveAttribute('href', 'https://example.org/language');
  await page.keyboard.press('Escape');
  await open('Language unknown · films');
  await expect(dialog.getByRole('article')).toHaveCount(1);
  await expect(dialog).toContainText('Uncatalogued');
  await page.keyboard.press('Escape');
  await open('Seen by two or more');
  await expect(dialog.getByRole('article')).toHaveCount(1);
  await expect(dialog).toContainText('The Last Tram');
  await page.keyboard.press('Escape');
  await open('Rated in both years');
  await expect(dialog.getByRole('article')).toHaveCount(6);
  await expect(dialog).not.toContainText('Uncatalogued');
  await page.keyboard.press('Escape');
  await open('5 ★');
  await expect(dialog).toContainText('2 matching watches across 1 film.');
  await expect(dialog).toContainText('2 of 3 matched');
  await expect(dialog).not.toContainText('Group mean');
  await dialog.getByRole('button', { name: /2025 · 1 film/ }).click();
  await dialog.getByRole('button', { name: /All diary films/ }).click();
  await expect(dialog.getByRole('button', { name: /2025 · 7 films/ })).toHaveAttribute('aria-pressed', 'true');
  await page.keyboard.press('Escape');
  await open('Browse contributing films');
  await expect(dialog.getByRole('article')).toHaveCount(7);
  await dialog.getByLabel('Search contributing films').fill('uncatalogued');
  await expect(dialog.getByRole('article')).toHaveCount(1);
  await expect(dialog).toContainText('=Uncatalogued');
});


test('catalogue changes show once per title, follow exports and clear on a verified reload', async ({ page }) => {
  await installApiMocks(page);
  let mode: 'changed' | 'unavailable' | 'unchanged' = 'changed';
  await page.route('**/api/wrapped?**', route => {
    const data = wrappedFixture(new URL(route.request().url()));
    return route.fulfill({ json: { ...data, catalogue: {
      reviews: 'pinned', rules: 'example',
      checkpoint: { status: mode, checked: 7, changes: mode === 'changed' ? { 1: ['identity', 'runtime'], 2: ['new'] } : {} },
    } } });
  });
  await page.goto(wrapped + '&subject=alpha&chapter=microgenres');
  const view = report(page);
  await view.getByText('Review catalogue changes before sharing · 2').click();
  await expect(view.getByText('Changed: identity, runtime')).toBeVisible();
  await expect(view.getByText('New to the catalogue')).toHaveCount(1);
  await view.getByRole('button', { name: 'Export', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: 'Export 2026 Wrapped' });
  await expect(dialog.getByRole('alert')).toContainText('before sharing');
  const pending = page.waitForEvent('download');
  await dialog.getByRole('button', { name: /Contributing films/ }).click();
  const csv = await readFile(await (await pending).path(), 'utf8');
  expect(csv).toContain('Catalogue status');
  expect(csv).toContain('identity | runtime');
  mode = 'unavailable';
  await page.reload();
  await expect(view.getByRole('alert')).toContainText('could not be verified');
  mode = 'unchanged';
  await page.reload();
  await expect(view.getByText(/Catalogue unchanged · 7 distinct films/)).toBeVisible();
  await expect(view.getByText(/Review catalogue changes/)).toHaveCount(0);
});


test('pending film checks are visible before export even without a checkpoint', async ({ page }) => {
  await installApiMocks(page);
  await page.route('**/api/wrapped?**', route => {
    const data = wrappedFixture(new URL(route.request().url()));
    return route.fulfill({ json: { ...data, catalogue: {
      reviews: 'pinned', rules: 'example', intake: { 1: 'review', 2: 'pending' },
    } } });
  });
  await page.goto(wrapped + '&subject=alpha&chapter=stats');
  const view = report(page);
  await view.getByText('Incomplete film checks · 2').click();
  await expect(view.getByText('Verification pending')).toBeVisible();
  await expect(view.getByText('Needs review', { exact: true })).toBeVisible();
  await view.getByRole('button', { name: 'Export', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: 'Export 2026 Wrapped' });
  await expect(dialog.getByRole('alert')).toContainText('before sharing');
  const pending = page.waitForEvent('download');
  await dialog.getByRole('button', { name: /Contributing films/ }).click();
  const csv = await readFile(await (await pending).path(), 'utf8');
  expect(csv).toContain('Incomplete film checks');
  expect(csv).toContain('"pending"');
  expect(csv).toContain('"review"');
});

test('only reviewed pairings rank; source tags, references and exclusions stay inspectable', async ({ page }) => {
  await installApiMocks(page);
  await page.route('**/api/wrapped?**', route => {
    const data = wrappedFixture(new URL(route.request().url()));
    for (const year of [data.current, data.previous]) {
      year.films = year.evidence.length;
      year.taste.themes.known_films = 5;
      for (const [i, f] of year.evidence.entries()) {
        f.pair_status = i < 5 ? 'reviewed' : i === 5 ? 'pending' : 'changed';
        if (i === 5) f.pair_method = 'inconclusive';
        f.catalogue_tags = {
          keywords: i ? [] : ['sequel', 'island'], themes: [...f.traits.themes ?? []],
          microgenres: i ? [] : ['Comedy · ghost'], theme_sources: {},
        };
        if (i === 0) {
          f.pair_method = 'automatic';
          f.runtime_basis = 'Streaming cut';
          f.credit_notes = {
            runtime: { minutes: 101, url: 'https://example.org/cut' },
            origin: { codes: ['GB'], url: 'https://example.org/other' },
          };
        }
        f.traits.themes = i === 0 ? ['ghost', 'island'] : i < 5 ? ['island'] : [];
      }
    }
    return route.fulfill({ json: { ...data, catalogue: {
      reviews: 'pinned', rules: 'example', pair_review: { reviewed: 5, automatic: 1, pending: 1, changed: 1, pairs: 6, rules: 'example' },
    } } });
  });
  await page.goto(wrapped + '&subject=alpha&chapter=microgenres');
  const view = report(page);
  await view.getByText('Excluded from tag rankings · 2 films').click();
  await expect(view.getByText('Evidence changed', { exact: true })).toBeVisible();
  await expect(view).toContainText('5 of 7 distinct films reviewed');
  await expect(view.getByText('No clear pairing in the synopsis')).toBeVisible();
  await expect(view).toContainText('1 film was reviewed automatically against the TMDB synopsis');
  await view.getByRole('button', { name: 'Search original tags' }).click();
  const dialog = page.getByRole('dialog', { name: 'Films behind the numbers' });
  await dialog.getByLabel('Find a label').fill('sequel');
  await dialog.getByRole('button', { name: /^sequel/ }).click();
  await expect(dialog).toContainText('AI-reviewed against the TMDB synopsis');
  await expect(dialog.getByRole('link', { name: 'alternate cut runs 101 min' })).toHaveAttribute('href', 'https://example.org/cut');
  await expect(dialog.getByRole('link', { name: 'GB', exact: true })).toHaveAttribute('href', 'https://example.org/other');
  await dialog.getByText('Pairing sources and original tags').click();
  await expect(dialog.getByText('Provider keywords: sequel, island')).toBeVisible();
  await expect(dialog.getByRole('link', { name: 'Example review' })).toBeVisible();
  await dialog.getByLabel('Film statistic').selectOption('microgenres');
  await expect(dialog.getByRole('button', { name: /Comedy · ghost/ })).toBeVisible();
  await dialog.getByRole('button', { name: 'Ranked in Wrapped' }).click();
  await expect(dialog.getByRole('button', { name: /Comedy · ghost/ })).toHaveCount(0);
  await expect(dialog.getByRole('button', { name: /Drama · ghost/ })).toBeVisible();
  await dialog.getByRole('button', { name: /Awaiting pairing review/ }).click();
  await expect(dialog.getByRole('article')).toHaveCount(2);
  await expect(dialog).toContainText('Not ranked; the watch still counts.');
  await expect(dialog).toContainText('Automatic review found no clear pairing.');
  expect(await dialog.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
  await page.keyboard.press('Escape');
  const csv = (await download(page, /Contributing films/, /^spyboxd-wrapped-2026-films\.csv$/)).toString();
  for (const label of ['Provider keywords', 'sequel | island', 'Drama · ghost', 'Comedy · ghost',
    'https://example.org/cut', 'https://example.org/other', 'Pairing review', '"changed"']) expect(csv).toContain(label);
  const json = JSON.parse((await download(page, /JSON/)).toString());
  expect(json.catalogue.pair_review.reviewed).toBe(5);
  expect(json.previous.evidence[0].pair_method).toBe('automatic');
  expect(csv).toContain('"automatic"');
  expect(csv).toContain('"inconclusive"');
  expect(csv).toContain('"register"');
  expect(json.previous.evidence[0].catalogue_tags.microgenres).toEqual(['Comedy · ghost']);
  expect(json.previous.evidence[0].traits.microgenres).not.toContain('Comedy · ghost');
});
