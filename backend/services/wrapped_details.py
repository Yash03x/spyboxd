"""Descriptive cinema, calendar and year-over-year measures for Wrapped."""
from collections import Counter, defaultdict
from datetime import date, timedelta
from statistics import mean, median

from services.content_traits import catalogue_labels
from services.countries import COUNTRY_TRAITS
from services.wrapped_social import closer, label

SEASONS = ("Winter", "Spring", "Summer", "Autumn")


def credit_traits(credits, companies, collection):
    crew = credits.get("crew")
    crew = crew if isinstance(crew, list) else []
    cast = credits.get("cast")
    cast = cast if isinstance(cast, list) else []

    def jobs(*roles):
        return catalogue_labels([c for c in crew if isinstance(c, dict) and c.get("job") in roles])

    directors = jobs("Director")
    actors = catalogue_labels([
        actor for i, actor in enumerate(cast) if isinstance(actor, dict)
        and (actor["order"] if isinstance(actor.get("order"), int) else i) < 8
    ])
    return {
        "directors": directors, "actors": actors,
        "actor_director": [a + " / " + d for a in actors for d in directors],
        "cinematographers": jobs("Director of Photography"),
        "producers": jobs("Producer"), "editors": jobs("Editor"),
        "designers": jobs("Production Design"), "costumes": jobs("Costume Design"),
        "sound": jobs("Sound Designer", "Sound Mixer", "Sound Director"),
        "animation": jobs("Animation Director", "Animation"),
        "composers": jobs("Original Music Composer"), "writers": jobs("Writer", "Screenplay"),
        "studios": catalogue_labels(companies), "franchises": catalogue_labels([collection]),
    }


def _avg(values):
    return round(mean(values), 2) if values else None


def releases(keys, latest, films, year):
    by_year = defaultdict(list)
    for key in keys:
        if films[key]["year"]:
            by_year[films[key]["year"]].append(key)
    timeline = []
    for date_year, ids in sorted(by_year.items(), reverse=True):
        scores = [latest[i] for i in ids if i in latest]
        timeline.append({"year": date_year, "films": len(ids), "rated": len(scores),
                         "average": _avg(scores)})

    def top(new):
        ids = sorted((i for i in latest if films[i]["year"] and
                      (films[i]["year"] == year if new else films[i]["year"] < year)),
                     key=lambda i: (-latest[i], label(films[i]), i))
        return [{"film": label(films[i]), "rating": round(latest[i], 2)} for i in ids[:5]]

    def extreme(field, fn):
        candidates = [i for i in keys if films[i][field] and films[i][field] > 0]
        if not candidates:
            return None
        film = films[fn(candidates, key=lambda i: films[i][field])]
        return {"film": label(film), "value": film[field]}

    return {
        "timeline": timeline, "premieres": top(True), "older": top(False),
        "popular": extreme("audience", max), "obscure": extreme("audience", min),
        "highest": extreme("crowd", max), "lowest": extreme("crowd", min),
    }


def _top(counter):
    return min(counter, key=lambda k: (-counter[k], k), default=None)


def habits(events, films, end, contributions, busiest, day_streak):
    days = Counter()
    minutes = Counter()
    rated_days = defaultdict(list)
    last = {}
    fastest = None
    weekday, weekend = [], []
    seasons = Counter()
    for row in events:
        day = row.watched_date
        days[day] += 1
        season = SEASONS[day.month % 12 // 3]
        seasons[season] += 1
        counts = contributions[row.movie_id]
        counts[f"month:{day.month}"] += 1
        counts[f"day:{day.weekday()}"] += 1
        counts[f"season:{season}"] += 1
        counts["rewatches" if row.is_rewatch else "not_rewatch"] += 1
        counts["reviewed" if row.has_review else "unreviewed"] += 1
        if row.is_liked:
            counts["liked"] += 1
        if day == busiest:
            counts["busiest_count"] += 1
        if day_streak["start"] <= day <= day_streak["end"]:
            counts["streak"] += 1
        duration = films[row.movie_id]["minutes"]
        counts["timed_watches" if duration else "untimed"] += 1
        if duration:
            minutes[day] += duration
        if row.rating is not None:
            rated_days[day].append(row.rating)
            (weekend if day.weekday() >= 5 else weekday).append(row.rating)
            counts["rated"] += 1
            counts[f"star:{int(row.rating * 2)}"] += 1
            counts["weekend_rated" if day.weekday() >= 5 else "weekday_rated"] += 1
        else:
            counts["unrated"] += 1
        key = (row.profile_id, row.movie_id)
        if key in last:
            counts["repeat_plays"] += 1
            gap = (day - last[key]).days
            if fastest is None or gap < fastest["days"]:
                fastest = {"film": label(films[row.movie_id]), "days": gap,
                           "start": last[key], "end": day}
        last[key] = day

    # Only between recorded dates. Do not treat an unobserved start or end as inactivity.
    dates = sorted(days)
    gaps = [(b - a).days - 1 for a, b in zip(dates, dates[1:])]
    drought = None
    if gaps and max(gaps):
        i = gaps.index(max(gaps))
        drought = {"days": gaps[i], "start": dates[i] + timedelta(days=1),
                   "end": dates[i + 1] - timedelta(days=1)}

    shifts = []
    for a, b in zip(dates, dates[1:]):
        if rated_days[a] and rated_days[b]:
            delta = round(mean(rated_days[b]) - mean(rated_days[a]), 2)
            if delta:
                shifts.append({"start": a, "end": b, "delta": delta})
    week = None
    if dates and end >= date(end.year, 1, 7):
        start = date(end.year, 1, 1)
        total = 0
        for offset in range((end - start).days + 1):
            day = start + timedelta(days=offset)
            total += days[day] - days[day - timedelta(days=7)]
            if offset >= 6 and (not week or total > week["watches"]):
                week = {"start": day - timedelta(days=6), "end": day, "watches": total}
    longest = _top(minutes)
    for row in events:
        day = row.watched_date
        counts = contributions[row.movie_id]
        if week and week["start"] <= day <= week["end"]:
            counts["week"] += 1
        if longest == day and films[row.movie_id]["minutes"]:
            counts["marathon"] += 1
        if days[day] >= 2:
            counts["multi"] += 1
        if days[day] in (2, 3):
            counts["double" if days[day] == 2 else "triple"] += 1
    # Calendar weeks start on Monday; clip both ends to this comparison window.
    cursor = date(end.year, 1, 1)
    weeks, run, streak = [], 0, 0
    while cursor <= end:
        stop = min(end, cursor + timedelta(days=6 - cursor.weekday()))
        n = sum(days[cursor + timedelta(days=d)] for d in range((stop - cursor).days + 1))
        weeks.append({"start": cursor, "end": stop, "watches": n})
        run = run + 1 if n else 0
        streak = max(streak, run)
        cursor = stop + timedelta(days=1)
    return {
        "weeks": weeks, "week_streak": streak,
        "milestones": [
            {"number": i, "film": label(films[row.movie_id]), "date": row.watched_date}
            for i, row in enumerate(events, 1) if i in (10, 25, 50, 75) or i % 100 == 0
        ],
        "drought": drought, "week": week,
        "marathon": {"date": longest, "minutes": minutes[longest]} if longest else None,
        "double": sum(n == 2 for n in days.values()), "triple": sum(n == 3 for n in days.values()),
        "weekend_mean": _avg(weekend), "weekday_mean": _avg(weekday),
        "weekend_rated": len(weekend), "weekday_rated": len(weekday),
        "swing": max(shifts, key=lambda x: abs(x["delta"]), default=None),
        "fastest": fastest, "season": _top(seasons), "seasons": dict(seasons),
    }


def _best(by_label):
    eligible = [(mean(v), len(v), k) for k, v in by_label.items() if len(v) >= 3]
    if eligible:
        score, n, name = min(eligible, key=lambda r: (-r[0], -r[1], r[2]))
        return {"label": name, "average": round(score, 2), "films": n}
    return None


def cinema(first_dates, latest, films, year, social, contributions):
    actors, genres = defaultdict(list), defaultdict(list)
    delays, ages, sizes = [], [], []
    gaps = []
    rare = Counter()
    seen_countries = Counter()
    known_genres = Counter()
    tagged = 0
    for i, day in first_dates.items():
        film = films[i]
        traits = film["traits"]
        if film["year"] and film["year"] <= year:
            contributions[i]["age_sample"] = 1
            ages.append(year - film["year"])
        if film["release"] and film["release"] <= day:
            contributions[i]["delay_sample"] = 1
            delays.append((day - film["release"]).days)
        if film["audience"] and film["audience"] > 0:
            sizes.append(film["audience"])
            contributions[i]["audience_sample"] = 1
            if film["audience"] >= 100000:
                contributions[i]["mainstream"] = 1
            elif film["audience"] < 10000:
                contributions[i]["obscure"] = 1
        rare.update(traits["microgenres"])
        seen_countries.update(traits["countries"])
        known_genres.update(traits["genres"])
        tagged += bool(traits["genres"])
        if i not in latest:
            continue
        for actor in traits["actors"]:
            actors[actor].append(latest[i])
        for genre in traits["genres"]:
            genres[genre].append(latest[i])
        if film["crowd"] is not None:
            contributions[i]["crowd_sample"] = 1
            gaps.append({"film": label(film), "rating": round(latest[i], 2),
                         "crowd": round(film["crowd"], 2), "gap": round(latest[i] - film["crowd"], 2)})

    # A film outside the top three genres gets one exploration credit.
    # This definition works independently for each year without a third year of data.
    core = sorted(known_genres, key=lambda g: (-known_genres[g], g))[:3]
    outside = 0
    for i in first_dates:
        if films[i]["traits"]["genres"] and not set(core).intersection(films[i]["traits"]["genres"]):
            contributions[i]["outside"] = 1
            outside += 1
    explore = round(100 * outside / tagged, 1) if tagged else None
    niche = sorted(rare, key=lambda k: (rare[k], k))
    gaps.sort(key=lambda item: (-abs(item["gap"]), item["film"]))
    persona = None
    if len(first_dates) >= 5:
        if explore is not None and tagged >= 5 and explore >= 30:
            persona = {"name": "Genre wanderer", "why": f"{outside} of {tagged} genre-tagged films fell outside the top three genres."}
        elif len(seen_countries) >= 10:
            persona = {"name": "World tour", "why": f"The diary spans {len(seen_countries)} production countries."}
        elif social["peer_sample"] >= 5 and abs(social["bias"]) >= 0.5:
            persona = {"name": "Tough critic" if social["bias"] < 0 else "Generous critic",
                       "why": f"{social['bias']:+.2f} stars versus peers across {social['peer_sample']} films."}
        elif core and tagged >= 5:
            persona = {"name": f"{core[0]} regular", "why": f"{known_genres[core[0]]} of {tagged} genre-tagged films include {core[0]}."}
    return {
        "age": _avg(ages), "age_sample": len(ages),
        "delay": median(delays) if delays else None, "delay_sample": len(delays),
        "audience": median(sizes) if sizes else None, "audience_sample": len(sizes),
        "mainstream": sum(n >= 100000 for n in sizes), "obscure": sum(n < 10000 for n in sizes),
        "above": next((g for g in gaps if g["gap"] > 0), None),
        "below": next((g for g in gaps if g["gap"] < 0), None), "crowd_sample": len(gaps),
        "actor": _best(actors), "genre": _best(genres),
        "rare": [{"label": k, "films": rare[k]} for k in niche[:3]],
        "core": core, "outside": outside, "explore": explore, "persona": persona,
    }


def evolution(current, previous, films, now_ids, then_ids):
    changes = {}
    for dimension in ("directors", *COUNTRY_TRAITS, "languages", "genres", "decades", "themes", "microgenres"):
        def counts(keys):
            return Counter(value for k in keys for value in films[k]["traits"][dimension])

        now, before = counts(now_ids), counts(then_ids)
        if not now or not before:
            changes[dimension] = None
            continue
        new = sorted(now.keys() - before.keys(), key=lambda key: (-now[key], key))
        gone = sorted(before.keys() - now.keys(), key=lambda key: (-before[key], key))
        changes[dimension] = {"new": new[:10], "gone": gone[:10],
                              "new_count": len(new), "gone_count": len(gone)}

    def delta(a, b):
        return round(a - b, 2) if a is not None and b is not None else None

    social, prior = current["social"], previous["social"]
    return {
        "traits": changes,
        "friendship": closer(social["board"], prior["board"]),
        "distance": delta(social["distance"], prior["distance"]),
        "explore": delta(current["cinema"]["explore"], previous["cinema"]["explore"]),
        "age": delta(current["cinema"]["age"], previous["cinema"]["age"]),
        "length": delta(current["median_minutes"], previous["median_minutes"]),
        "rating": delta(current["average_rating"], previous["average_rating"]),
    }
