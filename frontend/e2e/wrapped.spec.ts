import { expect, test, type Page } from '@playwright/test';
import { readFile } from 'node:fs/promises';
import { installApiMocks, profiles } from './fixtures/api';
import { wrappedFixture } from './fixtures/wrapped';

const wrapped = '/overview?tab=wrapped&profiles=alpha&profiles=bravo';
const report = (page: Page) => page.getByRole('region', { name: 'Film diary Wrapped' });
const chapter = (page: Page, name: string) => report(page).getByRole('link', { name, exact: true });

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
  await expect(view.getByText('That’s 36 more than at this point in 2025.')).toBeVisible();
  await expect(view.getByLabel('Wrapped profile')).toHaveValue('bravo');
  const count = view.locator('ol b').first();
  expect(await count.evaluate(el => el.clientHeight <= parseFloat(getComputedStyle(el).lineHeight) + 1)).toBe(true);
  expect(calls[0].searchParams.getAll('profiles')).toEqual(profiles.map(p => p.username));
  await chapter(page, 'Next: Rhythm').click();
  await expect(view.getByText('12 days')).toBeVisible();
  await chapter(page, 'Taste').click();
  await expect(view.getByRole('img', { name: /1 highlighted/ })).toBeVisible();
  await view.getByText('All production countries · 1').click();
  await expect(view.getByRole('listitem').filter({ hasText: 'France' })).toBeVisible();
  await view.locator('summary').filter({ hasText: 'microgenres' }).click();
  await expect(view.getByText('Drama · island · 5')).toBeVisible();
  await chapter(page, 'Highlights').click();
  await expect(view.getByText('279h 14m')).toBeVisible();
  await expect(view.getByText('The First Train (2026)')).toBeVisible();
  await expect(view.getByText(/went from 3 ★ in 2025 to 5 ★ in 2026/)).toBeVisible();
  await chapter(page, 'LB twin').focus();
  await page.keyboard.press('Enter');
  await expect(view.getByText(/Pearson r = 0.91/)).toBeVisible();
  await view.getByText('Compare all 5 ratings').click();
  await expect(view.getByRole('row', { name: /The Last Tram/ })).toBeVisible();
  await chapter(page, 'All stats').click();
  await expect(view.getByRole('row', { name: 'Diary watches 248 212 218' })).toBeVisible();
  expect(calls).toHaveLength(1);
  await page.getByLabel('Wrapped profile').selectOption('alpha');
  await expect(view.getByText(/Calendar periods for @alpha/)).toBeVisible();
  await page.getByLabel('Wrapped year').selectOption('2025');
  await expect(view.getByRole('columnheader', { name: '2024' })).toBeVisible();
  await page.reload();
  await expect(view.getByLabel('Wrapped year')).toHaveValue('2025');
  expect(new URL(page.url()).searchParams.getAll('profiles')).toEqual(['alpha', 'bravo']);
  expect(calls.at(-1)?.searchParams.get('subject')).toBe('alpha');
  expect(errors).toEqual([]);
});

async function download(page: Page, name: RegExp) {
  await report(page).getByRole('button', { name: 'Export', exact: true }).click();
  const file = page.waitForEvent('download');
  await page.getByRole('dialog').getByRole('button', { name }).click();
  const result = await file;
  expect(result.suggestedFilename()).toMatch(/^spyboxd-wrapped-2026\./);
  return readFile(await result.path());
}

test('exports are real downloads; print includes every chapter', async ({ page }) => {
  await installApiMocks(page);
  await page.goto(wrapped);
  const png = await download(page, /share card/);
  expect(png.toString('ascii', 1, 4)).toBe('PNG');
  expect([png.readUInt32BE(16), png.readUInt32BE(20)]).toEqual([1080, 1350]);
  const csv = (await download(page, /CSV/)).toString();
  expect(csv).toContain('"Profile","Measure","2026","2025","2025 full"');
  expect(csv).toContain('"alpha","Diary watches","248","212","218"');
  expect(csv).toContain('"LB twin","bravo"');
  const json = JSON.parse((await download(page, /JSON/)).toString());
  expect(json.current.twin.evidence).toHaveLength(5);
  expect(json.previous.through).toBe('2025-12-14');
  expect(json.previous_full.through).toBe('2025-12-31');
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
    await chapter(page, name).click();
    await expect(chapter(page, name)).toHaveAttribute('aria-current', 'page');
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
  await chapter(page, 'Awards').click();
  await expect(view.getByRole('heading', { name: 'Group favourite' })).toBeVisible();
  await expect(view.getByText('2 of 2 members logged films')).toBeVisible();
  expect(calls.at(-1)?.searchParams.has('subject')).toBe(false);
  expect(calls.at(-1)?.searchParams.get('group')).toBe('true');
  expect(calls.at(-1)?.searchParams.getAll('profiles')).toEqual(['alpha', 'bravo']);
  await chapter(page, 'Microgenres').click();
  await expect(view.getByText('4 ★ across 5 rated films.')).toBeVisible();
  await view.getByText('Highest rated microgenres', { exact: true }).click();
  await expect(view.getByText('4 ★ · 5 films')).toBeVisible();
  const url = await view.getByRole('link', { name: /Explore microgenres/ }).getAttribute('href');
  expect(new URL(url!, page.url()).searchParams.getAll('profiles')).toEqual(['alpha', 'bravo']);
  await chapter(page, 'Circle').click();
  await view.getByText(/Compatibility leaderboard/).click();
  await expect(view.getByRole('row', { name: /@alpha & @bravo/ })).toBeVisible();
  await chapter(page, 'Changes').click();
  await expect(view.getByText('New: Drama')).toBeVisible();
  await view.getByText(/Edit group/).click();
  await chapter(page, '@charlie').click();
  await expect(view.getByText('Edit group · 3 selected')).toBeVisible();
  await page.reload();
  await expect(view.getByText('New: Drama')).toBeVisible();
  expect(new URL(page.url()).searchParams.getAll('profiles')).toEqual(['alpha', 'bravo', 'charlie']);
  expect(JSON.parse((await download(page, /JSON/)).toString()).group).toEqual(['alpha', 'bravo', 'charlie']);
  const csv = (await download(page, /CSV/)).toString();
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
  await expect(report(page).getByText(/36 more/)).toBeVisible();
  expect(calls[0].searchParams.getAll('profiles')).toEqual(['alpha', 'bravo']);
});

test('an entirely unavailable group stays empty through mode changes and reload', async ({ page }) => {
  await installApiMocks(page);
  const calls: string[] = [];
  page.on('request', r => { if (r.url().includes('/api/wrapped?') && new URL(r.url()).searchParams.has('group')) calls.push(r.url()); });
  await page.goto('/overview?tab=wrapped&subject=alpha&profiles=unavailable');
  await chapter(page, 'Rhythm').click();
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
