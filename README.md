# Spyboxd

[![Production CI](https://github.com/Yash03x/spyboxd/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Yash03x/spyboxd/actions/workflows/ci.yml)

**Website: [spyboxd.com](https://spyboxd.com)**

Spyboxd turns public Letterboxd histories into group analytics, taste comparisons, co-watch signals, and practical movie recommendations. The public homepage shows an identity-free view of the collection; the signed-in workspace lets each account monitor its own set of profiles.

[Open Spyboxd](https://spyboxd.com) · [Sign in](https://spyboxd.com/sign-in) · [Create an account](https://spyboxd.com/sign-up)

## Product

| Surface | What it provides |
| --- | --- |
| Public dashboard | Aggregate profile, film, review, rating, activity, signal, freshness, and coverage metrics without exposing profile identities. |
| My Dashboard | A private overview of the profiles an account monitors, including group activity, rating patterns, recent changes, and Spy Signals. |
| Spy Signals | Same-film watches on the same day or within a selected gap, group co-watch patterns, and occurrence-aware Rewatch Echoes. |
| Compare | Pair Dossier, Taste DNA, Taste Through Time, and Signal Calendar views for two selected profiles. |
| Watch Together | Ranked group picks from unseen films, watchlist overlap, collective blind spots, or an imported public list. Results can be filtered by runtime, genre, offer type, and availability country. |
| Analysis | Single-profile rating distributions, diary activity, recent watches, ratings, reviews, and data limitations when an import has known gaps. |
| My Profiles | Private monitoring choices over the shared profile catalog, plus requests for profiles that still need a full import. |

New accounts use their exact Letterboxd username as their Spyboxd handle and primary profile. If that profile is already imported, Spyboxd links it immediately; otherwise it creates a pending request for the next residential full sync.

The signed-in workspace has labelled **Overview, Overlaps, People, Tonight, Films, Data, and Anime** navigation. The searchable insight guide carries the selected group between sections, and the long individual and pair pages have a searchable panel index. Profile selection also supports username search for larger libraries.

- **Films → Group Trends** compares yearly watch activity, each member's contribution, and up to 50 taste traits ordered by viewing volume or alignment, with watched and rated sample sizes. Undated history, year-to-date periods, pooled ratings, and trait limits are stated alongside the results.
- **People → Circle** shows who follows whom. Search by username across all imported connections, move between accounts with the arrow keys or use the list on a narrow screen. Select another monitored profile to centre the view on that person. Mutuals count both directions even across pages.
- **Tonight → Lists** pages through every public list in the selected group. Choose a list to rank its films with the current group and filters. Totals include matching lists on later pages.
- **Tonight → Picks** combines runtime, genre, country, offer type, and rewatch preferences in shareable URLs. The default watchlist-based ranking gives every selected person equal influence and shows its score breakdown; unknown ratings are neutral, not positive evidence. It is a ranking heuristic, not a prediction of everyone's taste.
- **Tonight → Where to Watch** reads cached country offers, including Worldwide, and separates missing or stale provider checks from a confirmed lack of offers. Movie-detail refresh timestamps never stand in for provider refresh timestamps.

## Data architecture

Spyboxd separates complete profile collection from production serving. The production server does not perform full Letterboxd HTML scraping.

```mermaid
flowchart LR
    L["Letterboxd public HTML"] --> R["Residential full sync"]
    R --> B["Validated schema-v2 bundle"]
    B --> I["Authenticated atomic ingestion"]

    F["Letterboxd RSS"] --> W["Conservative RSS worker"]
    T["TMDB and watch-provider data"] --> E["Scheduled cache enrichment"]

    I --> P[(PostgreSQL)]
    W --> P
    E --> P
    P --> C["Cached aggregate analytics"]
    P --> A["FastAPI"]
    C --> A
    A --> N["Next.js and Clerk"]
```

- A residential runner captures complete public profile surfaces and produces a manifest-backed bundle only when the requested datasets and recorded counts are internally consistent.
- The API validates each bundle, resolves canonical movies, and commits profile state, watch occurrences, lists, watchlists, reviews, compatibility tables, and sync lineage in one transaction.
- PostgreSQL stores each imported profile and canonical movie once. Per-user access is represented separately through account-to-profile mappings rather than duplicated profile data.
- The RSS worker observes recent public diary and review additions between full syncs. RSS is never treated as complete history and never deletes data.
- TMDB enrichment is independent of Letterboxd ingestion. It adds cached metadata and country-specific streaming, rental, and purchase availability when present.
- Expensive global dashboard analytics are cached after data-changing operations; ordinary account dashboards are calculated only over that account's monitored profiles.

## Privacy and access

- Overview and the public homepage show active film IDs and one current rating per profile and film. Rewatches count again only in the diary. Open **How films and ratings are counted** to compare with the original title/year records. For partially migrated profiles, totals combine the current library with unmatched older records. Unique film links and IDs take precedence, including for removed films. Title and year provide a last resort. The dashboard labels the resulting estimate and keeps the original totals available to older clients.
- The homepage distinguishes the latest profile import from the number of recent successful RSS checks. The feed window is a health measure, not a claim about full history or watchlists.
- `/` and the public dashboard API expose a strict aggregate allowlist. They do not return usernames, profile pairs, film titles, watch dates, or profile-level activity.
- Profile snapshots, lists, activity, analytics, requests, and management tools require a Clerk-authenticated session.
- Ordinary accounts can access only profiles they monitor. Their monitoring choices and profile requests are private to that account. For admins, **Monitored** also narrows the ratings used for comparisons and discovery, availability country counts and follow suggestions.
- Administrative mutations require a trusted boolean admin claim or a server-side Clerk user-ID allowlist; ingestion uses a separate upload token.
- An official Letterboxd export may contain private activity. Publishing one to the shared workspace requires a signed-in administrator’s explicit consent for that upload. The residential token cannot grant consent. A manifest cannot grant it either. Use the residential path only for public HTML snapshots.
- Clerk's stable user ID remains the authorization key. The signed Letterboxd username claim supplies the account's display handle and primary-profile link.

## Data integrity

Spyboxd is deliberately explicit about what its sources can and cannot establish.

- Full residential snapshots are the reconciliation source for public profile state. RSS is an additions-only freshness layer and cannot prove deletions or complete watch, list, favorite, or watchlist history.
- Letterboxd ZIP limits apply to **one upload request**, not to each file separately. Defaults are 20 archives, 100 MiB compressed, 1,000 entries, 512 MiB expanded and 100 MiB per entry. If the combined request is too large, send smaller batches. The residential runner already sends one profile at a time. The server checks the entire batch against these limits before importing any profile.
- Each diary entry is a watch event. Rewatches appear in activity and each film contributes at most one current vote per person. Future dates cannot create recent activity or a shared watch.
- Source coverage uses the last completed, authoritative read of each dataset. A skipped watchlist keeps its previous date. A list's last edit comes from the source. Missing source dates stay unknown.
- Missing or private Letterboxd fields are reported through coverage metadata rather than inferred.
- Timing views describe temporal association and follow patterns, not influence or causality.
- Availability country means the country where streaming, rental, or purchase offers are checked; `Worldwide` means any supported country, not a film's origin or language.
- Linking a Letterboxd username connects its public profile data; it is not independent proof that the registrant owns that Letterboxd account.
- If an account changes its username, verify the member identity first. Use the trusted `POST /profiles/{username}/rename` workflow, update the ignored local sync manifest, then repeat the full import under the new name. A ZIP never moves an account automatically. A conflicting member ID stops that profile’s import; a missing ID does not erase the stored one.

## Run on localhost

Use Node.js 24, Python 3.12 or 3.13, and a running local PostgreSQL instance. Docker, Redis, Cloudflare, and Hetzner are not required for this setup.

**Optional Docker Compose only:** PostgreSQL stays on the Compose network, with no host port.
Before first startup, generate a unique URL-safe password (`openssl rand -hex 32`) and
set `POSTGRES_PASSWORD` in the ignored root `.env`. Native localhost does not need it.
For an existing volume, changing the environment does **not** rotate the stored role password.
Back up the database first. In the existing container, run
`docker compose exec postgres psql -U spyboxd -d spyboxd` and use `\password spyboxd`
to set the generated password interactively. Match the private environment value and
recreate the services using the same volume. Never delete the volume to change credentials.

For a new checkout, create a virtual environment and install the locked backend dependencies with `.venv/bin/python -m pip install --require-hashes -r requirements.lock`; install frontend dependencies with `npm ci` from `frontend/`. Copy the example environment files to the ignored `.env` and `frontend/.env.local` only if those files do not already exist. Keep existing credentials and database contents.

The backend's `DATABASE_URL` should point to the local `spyboxd` database. Use matching Clerk development-instance settings in both environment files, with `http://localhost:3000` as the authorized frontend origin. Keep frontend `API_URL` and `NEXT_PUBLIC_API_BASE_URL`, and the residential uploader's `SPYBOXD_API_BASE_URL`, set to `http://localhost:8000`.

Run each service in a separate terminal. Start the API from the repository root:

```sh
PYTHONPATH=backend .venv/bin/python -m uvicorn main:app --app-dir backend --host 127.0.0.1 --port 8000
```

Start the frontend from `frontend/`, using Node.js 24:

```sh
npm run dev -- --hostname localhost --port 3000
```

For **local development without Clerk**, leave `NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY`
unset or empty. The development server shows the anonymous homepage and explains
how to enable sign-in on private routes. The API still requires authentication
for every private request. Production requires real Clerk configuration.
The frontend serves its fonts from locally installed packages.

Open [http://localhost:3000](http://localhost:3000). The API readiness endpoint at [http://localhost:8000/ready](http://localhost:8000/ready) must report `ready`, with database `ok` and schema `current`. If migrations are required, back up an existing database before running `PYTHONPATH=backend .venv/bin/python -m alembic upgrade head` from the repository root. Do not create or replace an existing database as a troubleshooting shortcut.

Optionally start recent-activity updates from the repository root:

```sh
PYTHONPATH=backend .venv/bin/python -m rss_worker
```

RSS adds recent observations; it does not refresh complete history or replace a residential full sync. These commands bind the web services to loopback only and remain running while their terminals are open. Stop them with Ctrl+C. This setup does not publish the app or start it automatically after a reboot.

### Persistent localhost on macOS

After building the frontend, install the API, web and RSS worker as **user-level
LaunchAgents** (no root access or public port exposure):

```sh
.venv/bin/python scripts/local_services.py install --node /absolute/path/to/node24
.venv/bin/python scripts/local_services.py status
.venv/bin/python scripts/local_services.py restart --only api
```

The installer copies Node 24 into a stable private runtime directory, writes
credential-free plists to `~/Library/LaunchAgents`, and logs to
`~/Library/Logs/Spyboxd`. Secrets continue to come from ignored application env
files. PostgreSQL must already be running (for example via Homebrew services).
The frontend must use the hostname **localhost**, matching the browser and
Clerk; changing only the Next listener hostname to 127.0.0.1 can cause Clerk's
absolute middleware rewrite to proxy back into the same app.

These services restart after exit and start at user login. They cannot serve
while the Mac is asleep, shut down or logged out. `stop` unloads them until the
next login or restart; `uninstall` unloads and renames the exact managed plists
to `.disabled` files, retaining logs/runtime/data. Reinstallation backs up prior
plists. Do not run a second manually launched server on ports 3000/8000.

RSS polls due profiles every ten minutes, respecting retry/backoff and database
leases. `/health/rss` reports polling health independently of `/ready`.
RSS only adds/upserts recent feed observations; watchlists, follows, list
membership, deletions and full-history reconciliation still require a full sync.
No-overlap feeds are flagged for a full load rather than silently considered
complete. Network/provider failures retain the previous snapshots.

Keep profile names in the ignored root `sync-profiles.json`. If it does not exist, copy `scripts/sync-profiles.example.json` there before first use. Replace the invented names, set the manifest's API URL to localhost, and run `.venv/bin/python .agents/skills/spyboxd-profile-refresh/scripts/preflight.py --config sync-profiles.json --all` before uploading. Refresh all configured profiles from the repository root with `PYTHONPATH=backend .venv/bin/python scripts/batch_full_sync.py --config sync-profiles.json`. If upstream liked-review/list pages or tag pages are blocked, the explicit `--skip-liked-content` and `--skip-tags` options preserve their previously imported data and record that those surfaces were not refreshed. Without those options, incomplete crawls still fail before upload. Skipping tags omits tag columns rather than importing empty tags.

## Research and your workspace

**Overview** opens with the last 7, 30 or 90 calendar days (through today
UTC) for up to 50 completed profiles. The authenticated `GET /api/discovery`
requires explicit profiles. A featured film leads by distinct viewers, then
watch count and recency, independent of artwork availability. Recent watches
and the daily chart include repeat diary events. Choose a day or film to open
Research with exact date, profile and movie-ID filters. Expand the chart to
inspect bar values and example films with the arrow keys or touch controls.

The opening diary compares the selected profiles only. Rising films use
the change in distinct viewers from the previous equal-length window.
The biggest split is the widest range of latest ratings, and taste twins use
the same adjusted correlation and evidence threshold as Wrapped. The original
panels below retain their own coverage, links, source notes and pin settings.
People → One person opens with favourite artwork, genre counts and the last
90 days of diary entries, followed by the full individual panel collection.

Overview → **Wrapped** opens a personal or group film recap. Choose a completed
profile and year (default 2026), or select **Group** and edit the group. The
authenticated `GET /api/wrapped` requires a subject for Personal or an explicit
selection of 2–50 completed profiles for Group (`group=true` and repeated
`profiles`). Only active diary events count as watches and use the watch date.
The current year ends today (UTC); completed years end on December 31.
All chapters, **All stats** and exports compare with the entire previous
calendar year, January 1 through December 31. Counts describe
the recorded diary, not import completeness. Runtime and ratings use known
entries; catalogue traits count distinct films once per label.

The **LB twin** is drawn from completed profiles in the current scope, not
just the currently selected group. It uses each film's latest rated watch
in the period, with watch-event ID breaking same-day ties. At least five
shared ratings, variation on both sides and positive Pearson correlation are
required. Rank by `r × n / (n + 5)`, then larger sample, then username. Closest
film overlap uses intersection over union, even for unrated films. Neither
measure establishes that people watched together.

**Circle** ranks all pairs in Group and compares the subject to all peers in
Personal. An inverse match uses the most negative adjusted score; soulmate
counts exact scores on at least five co-rated films. Clusters connect pairs
with adjusted scores ≥0.35. A friendship highlight requires ten shared ratings
in each year and an increase in r of at least 0.25 to a positive value. Samples
can change. Firsts and 1–7 day echoes are based on first diary dates within the
period, not historical premieres or claims of influence. Group awards use
three or more raters (two for a pair), counting each person's last score once.

**Taste** and **Microgenres** rank distinct films. Highest-rated labels need
three rated films, weighting films equally after averaging viewers. Spyboxd
pairs a film's recorded genres with its normalized themes, independently of
Nanocrowd. Counts include one-film combinations, which are broken out from
those on multiple films. The ties shown include all labels, not just those in
the top 20, and use exact means before display rounding. Changes compare
recorded labels, not lifetime discoveries. Missing
tags cannot prove that a story lacked a theme. The country map
shows presence, not volume; the ranked list also includes unmapped places.
The local outline is derived from [Natural Earth 1:110m countries v5.1.2](https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson/ne_110m_admin_0_countries.geojson)
(public domain, Equal Earth projection, simplified to integer SVG coordinates).

**Highlights** uses current stored community averages and rating counts, not
historical values. Watchlist additions, public lists, published reviews and
comments use recorded source dates and can be partial. Still to see uses the
current imported queues, excluding films in any selected member's active
film state or diary. Franchise counts have no presumed completion totals.
All-time list progress covers imported public lists only.

The chapter index collapses into a picker on small screens. In **All stats**,
search by measure name; the two year headers stay visible while scrolling.
Select a month, weekday, linked measure or label to see its contributing films.
Switch years, search the full list and follow a title to the scoped diary in
Research. Counts of qualifying watches can exceed the number of films; dates
on the film card span the year, and film ratings use each viewer's last rated
watch. A repeat play requires another watch by the **same person** that year,
not merely a second viewer. Search never limits PDF, CSV or JSON exports.

The country views distinguish one explicit origin, shared origins (no
ordering), extra production credits, and **all** production credits. A
co-production here is an additional production country only when at least
one credited origin is also a production country. Production without that
overlap is still shown under all production countries. Do not infer origin
from filming locations, release markets, language or billing order.

**Open full screen** presents the same report one chapter at a time. Swipe,
use the arrow keys or choose a chapter; Escape returns to the detailed view.
The full-screen export menu also offers a 1080 × 1350 PNG of the current
chapter with aggregate numbers only. Share cards never embed third-party images.

**Export** creates a 1080 × 1350 summary PNG without handles or film titles,
or personal files with names: print all chapters to PDF, save a side-by-side
CSV, save the contributing films CSV (including credits, tags, matching counts
and sources), or download the full JSON including the twin's rating evidence.
Keep named files and film-by-film evidence private.

Films → **Research** compares a chosen date range with the immediately preceding,
equal-length period. Select an optional second group to compare like-for-like
filters. Member-normalised rates distinguish group size from recorded activity;
individual contributions, trait samples and exact watch-event rows remain visible.
Title/profile search, trait filters and sorting apply to the summaries and CSV
export together. Exports include every matching row, not only the visible page,
and neutralise spreadsheet-formula prefixes in imported text. Each export
records the chosen date basis and which rows used the watch date for a missing
log date. If the underlying results change between pages, refresh and export
again. Partial months use the actual number of selected days.

Undated watches are excluded from period statistics and counted as coverage gaps.
Unknown ratings are not zero, overlapping groups are not independent samples, and
trait counts can overlap. Log-date mode explicitly falls back to watch date.
These are descriptive observations, not causal findings or population estimates.

Use **Saved groups** in Films, Tonight or Overlaps, **Pin** on Overview/People
statistics, and **Customise your overview** to choose your panels. **Your workspace**
collects the shortcuts and removal controls. Preferences are versioned, stored
only in this browser and separated by signed-in account; they are not a cloud
backup, and opening a saved link never grants access to otherwise unavailable data.

Tonight → Picks → **Test the rating component against held-out ratings** hides
one member's ratings, ranks using the others, and compares their hidden ratings
with a mean-rating-only baseline. It reports each member's sample and result;
it does not establish future satisfaction or test the full watchlist/availability
recommendation pipeline.

Run `PYTHONPATH=backend .venv/bin/python scripts/audit_data_quality.py` for a
read-only audit of the configured database. It checks active watch and rating
links against film ownership, including stable Letterboxd IDs, and compares
diary counts and dates to the individual watches. It distinguishes broken
links from missing dates, metadata and unavailable import surfaces. A recent RSS read
does not establish full-history freshness. Refresh source data only through the
supported full-sync/export and opt-in metadata jobs; preserve blocked snapshots.

### Catalogue identity and source coverage

RSS can corroborate an existing alias, but cannot create or restore a TMDB link.
The separate metadata job checks the main Letterboxd identity and movie/TV
namespace, not related titles. For a feed-only slug it requires an active record,
a canonical slug with an exact title and year, and unclaimed numeric IDs. An
unavailable or conflicting lookup does not justify a popularity-based substitute.
An individual episode needs its own external ID and episode coordinates. A
series runtime is used only when explicitly supplied or when every regular
episode of an ended single-season series has a verified duration.

After a backup and migration through `20261221_0024`, inspect existing caches:
`PYTHONPATH=backend .venv/bin/python scripts/backfill_origins.py --dry-run`.
Run with `--apply` to copy only explicit TMDB origin arrays into missing cache
fields. This does not fetch new data. The read-only audit above checks ID and
origin drift, duplicate labels, source links and coverage separately. Internal
consistency alone cannot prove that a provider linked the correct film.

Optional private editorial corrections live in the gitignored
`data/catalogue/reviewed-themes.json` (JSON array, owner-readable only).
Use a string `letterboxd_id`, `type` (`movie`, `tv` or `episode`) and numeric
`tmdb_id`; for an episode include `coordinates: [show_id, season, episode]`.
For an exact Letterboxd title with no TMDB record use `type: "letterboxd"`
without a TMDB ID. Do not copy parent series metadata onto individual episodes.

- `synopsis`: short reviewed theme labels anchored to the specific entry, not
  text from the synopsis. An optional `review` has `source`, `url` and `themes`.
- `exclude_keywords`: exact, normalized, film-specific provider labels that
  refer to a title or a credit instead of a subject. This is not a pattern
  match and never excludes these words across other films. The shared rules
  filter non-plot labels and normalize explicit aliases. A TV Movie format
  stays in the genre list but does not produce microgenre combinations.
- `letterboxd_genres` or a movie's `genre_credit` (`url`, `genres`) fills an
  empty genre list only. Provider genres take precedence when available.
- `language` needs the raw `previous` code (or null), reviewed `code` and
  HTTPS source `url`. Use the explicit primary language only. `xx` means no
  spoken language, not an unknown language; neither counts in spoken-language
  shares. The audit separates raw cache gaps from the effective catalogue.
- `runtime` includes positive integer `minutes` and an HTTPS `url` for the
  specific edition. This fills only missing/zero provider runtimes. Leave
  unresolved cuts unmeasured rather than averaging disagreeing sources.
  A documented reference cut may include `basis` (`streaming_cut` or
  `feature_cut`) and a separately cited `alternate_minutes` / `alternate_url`.
  This credits a catalogue duration, not proof of the cut a viewer saw.
  For `season_one` on TV records, supply ordered positive `episode_seconds`;
  round once after summing and check against the reported minutes.
- `origin` includes ISO code lists `previous` and `countries`, and the HTTPS
  evidence `url`. A changed provider set invalidates this correction. Use empty
  `countries` for unresolved evidence. When an explicit classification record
  resolves a conflicting attribution, cite the alternate claim separately
  with `alternate_url`. It is not a co-production credit.

Keep profile names, personal tags and review text out of these records.
Back up separately from the database. Keep a `reviewed-themes.sha256`
file next to the register containing its reviewed SHA-256 digest (hex only).
Only pin a new digest after reviewing the diff. Restart the API after validation
and check coverage again. A duplicate identity, malformed register or mismatched
pin prevents Wrapped from returning an uncorrected edition. With no register
and no pin, provider-only installations remain usable with a notice. A digest
checks reproducibility, not editorial truth. Normal enrichment also refuses
same-title replacements that remove existing genres, keywords, countries or
all named cast or crew, or change recorded origin, runtime or primary language.
Review the provider response and edition before reconciling such conflicts.

### Automatic verification of new films

Back up PostgreSQL and apply the additive migration through `20261222_0025`.
New films from full imports and RSS enter a queue in the import transaction.
Existing catalogue rows are not enrolled. To process the queue, set
`SPYBOXD_ENRICH_NEW_FILMS=true` and a TMDB read credential in the ignored
local `.env`. Restart the API and **existing** RSS service; do not start a
second worker. Turning the flag off stops automatic lookups, not imports.
`--once` and `--only` polls do not run the global queue.

The continuous worker checks at most three films between sweeps. It uses
active, completed profiles and current holdings, including public list
items. It sends a film slug or numeric permalink to Letterboxd and public
IDs to TMDB in separate sessions, never diary entries or account names.
Requests run outside the import transaction. Failed lookups back off and
stalled claims can be reclaimed. A blocked service pauses further lookups.
For film identity and TMDB lookups, the client limits responses to 2 MiB
after decoding and bounds transfer time. An oversized response sends that
film to review without pausing unrelated lookups or reverting its watch.
TMDB redirects are rejected; Letterboxd redirects must stay on canonical
film paths.
Configure the official TMDB API, region, language and cache duration locally.

- A page cross-link must agree with the film identity, title, year and typed
  TMDB response. A matching IMDb ID or director is also required. Conflicts
  (including director, runtime and country contradictions) hold the payload
  for review without writing it. A similarly named search result is never
  an acceptable substitute. Alternate editions may require manual research.
- Missing fields on a matched film are listed for review. A synopsis hint
  cannot generate a theme. An automatic check is not an editorial approval
  for ranking a combination in a reviewed edition of Wrapped.
- **Data → What's missing → New film checks** is admin-only and follows the
  selected profiles. Open a film to compare evidence. After upstream repair,
  queue another check for a still-unmatched film. This cannot approve or
  overwrite an existing cache. For an enriched film, check the source, make
  any cited private corrections as above, restart the API and worker, then
  run `.venv/bin/python scripts/enrich_tmdb.py --refresh --movie-id NUMBER`.
  Before a first checkpoint, the stored projection also protects new films
  against silent changes. Review any proposed diff as described below.
- Wrapped lists outstanding checks for the selected diary films only.
  Watches still count. Inspect the contributing-films CSV or JSON before
  sharing. A new baseline is not created while intake remains unresolved.
  Automatic checks establish agreement between sources, not editorial truth.

### Reviewed Wrapped themes and microgenres

The optional private file `data/catalogue/reviewed-pairs-YEAR.json` covers the
union of distinct films in YEAR and the full year before it. This is separate
from the catalogue corrections above. Without a review register a fresh
installation labels its combinations as generated. For a reviewed edition,
only explicitly selected pairs feed personal and group rankings, comparisons
and exports. The film inspector and private files retain the catalogue themes,
provider keywords and original generated combinations. A missing, changed
or unverified title counts as watched but is omitted from both tag rankings.
An empty result does not prove a theme was absent. Review coverage measures
decisions, not how exhaustive or objectively correct they are.

1. In a private staging copy, run `.venv/bin/python scripts/check_wrapped_catalogue.py
   --year 2026 --audit --pair-candidates --require-pairs`. This intentionally
   fails for missing decisions. Do not publish the output. Check each local
   movie's exact Letterboxd identity and typed TMDB link, release, credited
   genres and synopsis. A null basis requires fixing the inputs first.
2. Select a credited genre and a specific, central subject supported by the
   synopsis and tags or an independent source. No substring matches, inferred
   sentiment, incidental appearances or mechanical genre × theme products.
   Check positive and negative examples across the same category: a ghost
   story may qualify even if the haunting is disputed; a ghost writer does
   not. Apply one canonical spelling and at most one genre per subject on
   a film. If uncertain, leave it pending. Automatic review is opt-in below.
3. Use a register shaped like the **invented**, nonfunctional example below.
   Replace the placeholder with the candidate's actual basis. Supply
   `sources` entries for any subject needing a separate HTTPS citation;
   the default is that film's TMDB synopsis and, where applicable, tags.
   Never copy plots, diaries, user names or personal notes into the register.

```json
{"rules":"reviewed-pairs-v1","year":2026,"films":[
  {"letterboxd_id":"123","type":"movie","tmdb_id":42,"basis":"<64 lowercase hex characters>",
   "pairs":[["Mystery","disappearance"]],"sources":{"disappearance":{"source":"Example journal","url":"https://example.org/article"}}}
]}
```

4. Review the diff, then store its hexadecimal SHA-256 digest alone in the
   companion `reviewed-pairs-YEAR.sha256`. Keep both files private. The basis
   binds identities, title, year, synopsis, genres, original themes and sources.
   Use `--strict --require-pairs` for audit, freeze, preview, activation and
   verification below. Stage and install the register, pins and checkpoint
   together; an activated reviewed edition rejects a missing or different
   register. Back up the entire old directory for rollback. After activation,
   set `SPYBOXD_REVIEWED_WRAPPED_YEARS=2026` in the local backend environment
   (comma-separated for multiple editions). Restart the API and existing RSS
   service. This setting also prevents silently losing reviews if the whole
   directory disappears. A checksum is not an independent fact-check.

### Automatic microgenre review on localhost

Opt in **after** activating a reviewed edition. Set
`SPYBOXD_AUTO_REVIEW_PAIRS=true` and `OPENAI_API_KEY` in the ignored root
`.env` (never use `NEXT_PUBLIC_`, a frontend file or Git). Keep
`SPYBOXD_REVIEWED_WRAPPED_YEARS` set and automatic film verification enabled.
Restart the API and existing RSS service; no extra worker or migration.
To rotate the key change it locally and restart the RSS service. To pause
paid calls set the flag to false and restart that worker. Already reviewed
editions still read their saved decisions. The flag is off by default.

After each unrestricted continuous sweep the worker looks for a **diary**
film with no pinned decision in either year. This covers full imports,
RSS and a former watchlist-only title; an unlogged watchlist item is not
a reason for a paid request. The latest required register carries forward
into a new year when enabled until that year gets its own register. It
does not silently create a new baseline. A carried register cannot be
frozen as a new edition. An existing pinned decision always takes priority,
even when changed evidence has invalidated it.

- Only matched film identities with a corroborated, credited genre and
  public TMDB synopsis qualify. Unchanged checkpointed legacy titles are
  eligible. A confirmed match missing only theme/combination tags can be
  reviewed separately. Missing provider fields remain visible; automatic
  reviews never change credits, provider tags, diaries or pinned files.
- The worker sends **only** the public synopsis and genre names to the
  [OpenAI Responses API](https://developers.openai.com/api/docs/guides/migrate-to-responses).
  A second stateless request also includes one candidate pairing, not
  the first verdict's evidence. No title, IDs, account data, diary, ratings,
  local tags or private register are sent. Requests use `store: false`; see
  [OpenAI data controls](https://developers.openai.com/api/docs/guides/your-data)
  for provider retention. These are billable requests.
- Both passes cite a sentence by number. Check the credited genre, canonical
  label, supporting phrase or corroborating tag, and unchanged evidence
  locally. Unsupported, ambiguous or refused results stay out of rankings
  until the evidence changes or an explicit review is installed. A review
  is not proof of semantic correctness. The film inspector and private
  exports distinguish automatic decisions from inconclusive ones.
- One attempt per sweep, at most **10 attempts per UTC day**, each with
  **at most two calls**. Retries consume that same allowance. Temporary
  provider failures pause work and retry with backoff; repeated watches
  reuse one decision across profiles. An input fingerprint covers the
  review policy, model, identity and evidence. Keep the checksum-checked
  `data/catalogue/automatic-pairs.json` private and backed up alongside
  the catalogue; it stores decisions, evidence offsets and retry/budget
  state, not the synopsis or raw response. Do not remove it to clear a
  warning. A checksum detects accidental changes, not malicious tampering.
- Run `.venv/bin/python scripts/check_wrapped_catalogue.py --year 2026 --audit
  --strict --require-pairs` for aggregate coverage. The separate `--check`
  will still flag new watches or films versus the baseline; never auto-freeze
  a baseline just to clear that warning.

### Reproducible Wrapped checks

For a private, checksum-pinned installation, run from the project root.
Pause imports and metadata edits during review. Take a database backup and
back up the private catalogue directory separately. These commands use a
read-only database transaction. Only freeze and activation write local files.

```sh
.venv/bin/python scripts/check_wrapped_catalogue.py --year 2026 --audit
# Only after inspecting the catalogue and outstanding gaps:
.venv/bin/python scripts/check_wrapped_catalogue.py --year 2026 --freeze
.venv/bin/python scripts/check_wrapped_catalogue.py --year 2026 --activate
.venv/bin/python scripts/check_wrapped_catalogue.py --year 2026 --check
.venv/bin/python scripts/check_wrapped_catalogue.py --year 2026 --check --strict
```

The check compares **every film** and the active profiles' entire dated watch
history, not just totals or the two years on screen. Even a legitimate new
watch or changed rating is a difference. Use `--check --show-films` to see
affected local movie IDs and fields. `--strict` additionally fails on missing
diary runtimes, origins or language credits. Passing checks do not prove
that a provider labelled every theme correctly. Keep all output private.

Wrapped compares just the distinct films in the authorized two-year report,
including the effective sources and rules for reviewed labels. This is a
metadata check, not a freshness indicator or a frozen copy of the app.
Posters, streaming availability and crowd votes may change independently.
New and changed titles are flagged for review in the report and film CSV.
The newest activated year protects subsequent TMDB enrichment. If a
checkpoint is missing its pointer or cannot be verified, investigate before
refreshing. Sites without a checkpoint can still run normally.

Enrichment rolls back each changed protected film before returning a
`catalogue_reviews` proposal. Check the stored and proposed fields against
the source, then accept an eligible change for **one** movie only with
`.venv/bin/python scripts/enrich_tmdb.py --refresh --movie-id NUMBER --reviewed-change KEY`.
The key binds that movie, checkpoint record and exact before/after fields.
It cannot approve a different response, bypass identity or removal checks,
or update the baseline. A dry run only counts candidates.

To adopt reviewed changes, freeze under a **new** `--edition revised-2`,
preview with `--check --edition revised-2`, then use
`--activate --edition revised-2 --replace-active first` (same year). The
previous edition must be the one currently active. This replaces only the
pointer; the original checkpoint stays readable. Never regenerate a
checkpoint automatically to clear a warning. A checkpoint detects drift;
it does not restore lost data or replace a backup.

For release checks, run backend tests against a **separate disposable database**
using `SPYBOXD_TEST_DATABASE_URL`; never point that variable at the live database.
`SPYBOXD_PREVIOUS_APP_REVISION` accepts a verified full ancestor commit for schema
compatibility checks. In `frontend/`, run `npm run test:unit`, `npm run lint`,
`npm run typecheck`, and `npm run test:e2e`. Local Playwright runs build an
isolated `.next-e2e` application on `http://localhost:3100`, with synthetic
accounts and mocked API responses. They leave the `.next` build serving
localhost:3000 alone. To reuse that local fixture build, pass
both `PLAYWRIGHT_REUSE_BUILD=1` and `SPYBOXD_E2E_BUILD=1`.

## Private MyAnimeList workspace

The **Anime** section (`/anime`) runs alongside the Letterboxd sections. Upload
an official MAL anime `.xml` or `.xml.gz` export using **Import MAL export**.
It provides list/status totals, 1–10 rating distributions, format comparisons,
top-rated completions, the unfinished queue, recorded timelines, and a searchable,
sortable, paginated library with all-matches CSV export. Filters, tabs and saved
snapshot views are URL-backed. Open a title by MAL ID to distinguish namesakes.
Pin a snapshot or comparison in **Your workspace** to return to the same imports.

Exports are stored in `personal_anime_imports`, scoped to the authenticated
`app_users` owner. There is **no global-admin read override**, no automatic
Letterboxd-profile association, and no MAL network request or API key requirement.
Nothing is bundled into the frontend or copied into the repository. A valid new
export adds an immutable snapshot; a digest of validated list contents makes
compression, XML formatting and entry order idempotent. The last 20 are shown in
**My Library → Source & Data Quality**. Manual imports and automatic sync share
a per-owner limit of 512 snapshots and 256 MiB of encoded JSON payloads.
New snapshots that would exceed either limit are refused (HTTP 409) without
deleting history. Duplicate imports and unchanged checks still work at the limit.
Older duplicates do not replace a newer snapshot. A workspace is bound to the
first imported MAL account ID. Existing film data is untouched. Import responses
are bounded acknowledgements; the client reloads the private workspace separately.

The importer bounds compressed uploads to 4 MiB, decompressed XML to 12 MiB and
20,000 entries. It rejects DTD/entities, malformed or duplicate IDs, unsupported
statuses, invalid numeric values and mismatched header counts before writing.
Zero scores are unscored and zero episode totals are unknown. Omitted XML
priority, watch counts and rewatch status remain unknown. Previously imported
snapshots retain the values recorded at import time. Partial/invalid dates
remain inspectable but never become guessed dates. Progress inconsistencies are
flagged without clamping source values. Future-date checks use the browser's IANA
time zone (UTC for API callers that omit it).

This is immutable snapshot analysis with optional **read-only MAL sync**. Import time is not the
export generation time. One row is a MAL title, not a franchise or episode event.
Timelines count completed titles with valid finish dates through today.
Links to undated entries and future finishes explain the difference from the
full completion count. Elapsed calendar days measure time between two dates. The XML has no genres, studios, runtimes or community
ratings. Comments/tags/private notes are not imported. Tests use synthetic exports,
never a committed personal dataset.

**My Taste** adds genre/studio/theme/microgenre rankings, personal-vs-community score differences
and explicitly estimated runtime coverage. **My Next Watch** ranks unstarted
plan-to-watch entries using the owner's scored watched history. It shows sample
sizes and shrunk genre/theme/studio contributions, not predicted ratings or
probabilities. Trait drilldowns preserve the exact watched-title scope;
library CSV exports include metadata provenance. Filters and recommendation
time/format controls survive reloads and can be pinned.
Confirmed unreleased or cancelled titles are excluded from next-watch picks;
unknown release status is not treated as proof of availability.

**Films → Microgenres** explores individual and selected-group plot themes with
viewer counts, scored samples, exact film examples and optional taste-alignment
ordering. Plot themes use TMDB keywords with common production labels removed,
explicit alias and subtype rules (not substring matches), and optional reviewed
credits. Microgenres pair one genre with one theme, excluding self-pairs. The minimum category
size counts distinct films, independently of how many profiles watched them.
These are inspectable Spyboxd categories, independent of Nanocrowd's licensed
audience-reaction dataset; they do not infer emotional reactions from a synopsis.
Group Trends also offers these two dimensions.

Anime themes retain AniList tag IDs, categories and relevance ranks. Only tags
ranked at least 60/100 with explicit non-spoiler and non-adult flags are retained.
Missing or ambiguous catalogue matches remain missing. Anime microgenres use
the same genre-plus-theme rule; both dimensions filter the private library and
appear in its CSV exports. Detailed theme affinities contribute to backlog
ranking only with at least three scored watched examples. Microgenre names are
not separate training signals, avoiding another count of the same genre/tag.

Public metadata is a separate cache, never a modification of an imported
snapshot. Backfill/resume it with:

```sh
.venv/bin/python scripts/enrich_anime.py --limit 2000
```

The payload cache stays globally deduplicated, but this job publishes visibility
per owner and title. New titles remain missing until verified by a normal
backfill, even if a different owner already had the same title. Meanwhile,
a new snapshot immediately revokes visibility for titles no longer on that list.
The upgrade preserves existing catalogue coverage for each owner's latest
snapshot only. If the list changes during a backfill, run the job again to
process unpublished titles from the newer snapshot.
Only public numeric MAL title IDs are sent to AniList's public catalogue API.
No username, scores, progress, dates or XML are sent. Batches are limited to 40
IDs and spaced at least 3.1 seconds apart, below its temporarily reduced rate
limit. The job stops on provider errors, persists completed batches, excludes
ambiguous MAL-ID mappings, and retains prior good metadata. A database advisory
lock prevents concurrent backfills. Cache age is seven days; unavailable titles
stay visibly missing. This metadata job does **not** refresh the personal list.
Fill missing exact-ID matches from the official MAL API with
`.venv/bin/python scripts/enrich_anime.py --provider mal --missing-only --force`.
It requires `MAL_CLIENT_ID`, sends only public title IDs, and retains existing known metadata.
Community scores retain their provider identity: AniList's 100-point average is
divided by ten; official MAL averages already use 1–10. Runtime estimates multiply recorded episode progress by
provider episode duration, exclude inconsistent progress, and do not infer
rewatches, playback speed, or missing episodes.

**My Changes** lists the latest 20 private snapshots and keeps older selections
visible when you open a saved comparison link. It compares additions,
removals, scores, progress, statuses, and dates, with before/after evidence,
filters, complete matching CSV export, and links to each historical entry.
These differences are not a watch diary. Episode balance includes corrections
and removals, not just viewing. Unknown fields are not guessed.

For automatic public-list updates, create an application at
[MAL API settings](https://myanimelist.net/apiconfig) and put only `MAL_CLIENT_ID`
in the ignored root `.env`. No client secret or user password is needed.
Import an XML export first to select the account, then enable **MAL synchronization**
in the private Anime section. The `anime` LaunchAgent checks enabled accounts
every six hours while the Mac is awake and online. Manual checks have a ten-minute
cooldown. After changing the environment, restart the API and anime worker.
`.venv/bin/python scripts/local_services.py install --only anime` installs the worker;
`status --only anime` checks it. A private/missing list, invalid page, duplicate ID,
missing rewatch flag, interrupted pagination, empty continuation page or provider
error preserves the last good snapshot.
Concurrent imports win over an in-flight sync; pausing revokes that sync's lease.
No-change checks advance last-success time without creating duplicate snapshots.
MAL list sync does not update Letterboxd sources. XML-only priority and raw
times-watched fields are unknown in API snapshots, not copied as fresh facts.

After a backup, pause API and Anime imports and apply additive migrations through
`20261222_0026` before restarting the API and Anime worker. Targeted checks are
`pytest backend/tests/test_anime_export.py`, `npm run test:unit`, and
`CI=1 npm run test:e2e -- anime.spec.ts` from their respective project directories.

## Production deployment

For a new host, see [Mac → Hetzner data transfer](deploy/transfer/README.md).
The one-time migration targets an empty staging DB. Routine SSH reconciliations
skip recently checked profiles and send changed profile files only. Neither
command is scheduled, enabled by a merge, or a replacement for server backups.

The production deployment uses three hardened systemd services behind Nginx and TLS:

- a Next.js frontend on a loopback-only port;
- a FastAPI application backed by PostgreSQL;
- an independent Letterboxd RSS worker.

Production releases are built and tested by GitHub Actions, packaged as an exact-revision artifact, and deployed into versioned release directories. The pipeline audits locked dependencies, migrates and tests PostgreSQL, checks model/migration parity, lints and builds the frontend, runs Playwright smoke coverage, and validates deployment assets. Alembic migrations run before atomic activation; local and public readiness checks must report the expected revision, and an unhealthy activation restores a compatible retained release without downgrading the database.

With localhost as the selected target, release packaging and Hetzner deployment
are opt-in: both require repository variable `SPYBOXD_ENABLE_HETZNER_DEPLOY=true`.
PR/main CI validation remains enabled. Merging code therefore does not silently
publish this local personal-data installation to the retired server.

Nginx terminates TLS, rate-limits the public API and upload path, and proxies only to loopback services. UFW keeps application ports private. Runtime services use a dedicated unprivileged account and restrictive systemd sandboxing. TMDB cache enrichment runs as a separate bounded production workflow.

## Technology

- **Frontend:** Next.js App Router, React, TanStack Query, Clerk, Tailwind CSS, Framer Motion, Chart.js
- **Backend:** FastAPI, SQLAlchemy, Alembic, Pydantic
- **Data:** PostgreSQL, normalized movie/profile state, occurrence-level watch events, cached analytics
- **Ingestion:** Python residential scraper, validated ZIP imports, incremental RSS observation, TMDB enrichment
- **Operations:** Nginx, systemd, GitHub Actions, exact-SHA releases, guarded rollback

## Repository map

- [`frontend/`](frontend/) — public dashboard and authenticated analytics workspace
- [`backend/`](backend/) — API, authorization, ingestion, analytics, RSS, and enrichment services
- [`alembic/`](alembic/) — additive PostgreSQL schema migrations
- [`scripts/`](scripts/) — residential full-sync, archive import, batch sync, and enrichment entry points
- [`deploy/`](deploy/) — production Nginx, systemd, release, health, and rollback assets
- [`.github/workflows/`](.github/workflows/) — CI, production deployment, rollback, and scheduled enrichment
- [`DATABASE.md`](DATABASE.md) — normalized schema, lineage, compatibility tables, and integrity rules

## Data sources and attribution

Spyboxd is an independent project and is not affiliated with Letterboxd. It works from imported public Letterboxd data. This product uses the TMDB API but is not endorsed or certified by TMDB. Watch-provider availability is supplied through TMDB's JustWatch-powered provider data.
