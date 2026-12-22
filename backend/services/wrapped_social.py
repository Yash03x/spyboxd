"""Cross-profile Wrapped. All functions consume already-authorized diary rows."""
from collections import Counter, defaultdict
from itertools import combinations
from statistics import mean

from services.insights import _pearson

MIN_SHARED = 5


def record(events):
    # Ordered by watch date and event ID. An unrated rewatch never erases a rating.
    days = defaultdict(set)
    ratings = {}
    for event in events:
        days[event.movie_id].add(event.watched_date)
        if event.rating is not None:
            ratings[event.movie_id] = event.rating
    return days, ratings


def film_title(film):
    return {"title": film["title"], "year": film["year"]}


def label(film):
    return film["title"] + (f" ({film['year']})" if film["year"] else "")


def pair_summary(left, right, records):
    days, ratings = records[left]
    other_days, other = records[right]
    common = days.keys() & other_days.keys()
    shared = sorted(ratings.keys() & other.keys())
    n = len(shared)
    r = _pearson([ratings[i] for i in shared], [other[i] for i in shared]) if n >= MIN_SHARED else None
    return {
        "left": left, "username": right,
        "shared": len(common), "union": len(days) + len(other_days) - len(common),
        "same_day": sum(bool(days[i] & other_days[i]) for i in common),
        "rated": n,
        "correlation": round(r, 4) if r is not None else None,
        "score": round(r * n / (n + MIN_SHARED), 6) if r is not None else None,
        "exact": sum(ratings[i] == other[i] for i in shared),
        "mean_gap": round(mean(abs(ratings[i] - other[i]) for i in shared), 3) if n else None,
    }


def _clusters(ranked):
    """Connected components of strong positive pairs. No assertion of transitivity."""
    edges = defaultdict(set)
    for pair in ranked:
        if pair["score"] is not None and pair["score"] >= 0.35:
            a, b = pair["left"], pair["username"]
            edges[a].add(b)
            edges[b].add(a)
    groups = []
    remaining = set(edges)
    while remaining:
        component = set()
        queue = [min(remaining)]
        while queue:
            node = queue.pop()
            if node not in component:
                component.add(node)
                queue.extend(edges[node] - component)
        remaining -= component
        groups.append(sorted(component))
    return sorted(groups, key=lambda group: (-len(group), group))


def _firsts(records):
    first = defaultdict(dict)
    dates = Counter()
    for name, (days, _) in records.items():
        for key, seen in days.items():
            first[key][name] = min(seen)
            dates.update((key, d) for d in seen)
    return first, dates


def _awards(records, films, keys):
    # Personal: consider only the subject's titles. Group: all selected titles.
    candidates = []
    for key in sorted(keys):
        ratings = {name: scores[key] for name, (_, scores) in records.items() if key in scores}
        if len(ratings) >= min(3, len(records)) and len(ratings) >= 2:
            candidates.append((key, ratings))
    if not candidates:
        return [], None, None

    def summary(pair):
        key, ratings = pair
        return {**film_title(films[key]), "mean": round(mean(ratings.values()), 2),
                "range": max(ratings.values()) - min(ratings.values()), "ratings": ratings}

    favourite = max(candidates, key=lambda row: (mean(row[1].values()), len(row[1])))
    split = max(candidates, key=lambda row: (max(row[1].values()) - min(row[1].values()), len(row[1])))
    return candidates, summary(favourite), summary(split) if len(set(split[1].values())) > 1 else None


def social(members, subject, films, contributions):
    """subject=None means an explicitly selected group, never the full library."""
    records = {name: record(members[name]) for name in sorted(members, key=str.casefold)}
    peers = [name for name in records if name != subject]
    pairs = ((subject, name) for name in peers) if subject else combinations(peers, 2)
    board = [pair_summary(a, b, records) for a, b in pairs]
    board.sort(key=lambda p: (p["score"] is None, -(p["score"] or 0), -p["rated"]))
    positive = [p for p in board if (p["score"] or 0) > 0]
    negative = [p for p in board if (p["score"] or 0) < 0]
    twin = None
    if subject and positive:
        best = positive[0]
        mine, theirs = records[subject][1], records[best["username"]][1]
        shared = sorted(mine.keys() & theirs.keys(),
                        key=lambda i: (-abs(mine[i] - theirs[i]), films[i]["title"], i))
        for key in shared:
            contributions[key]["twin_rated"] = 1
            if mine[key] == theirs[key]:
                contributions[key]["twin_exact"] = 1
        for key, days in records[subject][0].items():
            if days & records[best["username"]][0].get(key, set()):
                contributions[key]["twin_same_day"] = 1
        twin = {**best, "evidence": [
            {**film_title(films[i]), "rating": mine[i], "their_rating": theirs[i]} for i in shared
        ]}
    overlap = max((p for p in board if p["shared"]),
                  key=lambda p: (p["shared"] / p["union"], p["shared"]), default=None)
    exact = max((p for p in board if p["rated"] >= MIN_SHARED and p["exact"]),
                key=lambda p: (p["exact"], p["exact"] / p["rated"]), default=None)
    opposite = min(negative, key=lambda p: (p["score"], -p["rated"]), default=None)

    first, dates = _firsts(records)
    keys = set(records[subject][0]) if subject else set(first)
    candidates, favourite, split = _awards(records, films, keys)
    social_stats = {
        "board": board, "nemesis": opposite, "soulmate": exact,
        "favourite": favourite, "split": split, "contenders": len(candidates),
        "clusters": [] if subject else _clusters(board),
        "members": [] if subject else [
            {"name": name, "watches": len(members[name]), "films": len(days),
             "solo": sum(len(first[key]) == 1 for key in days),
             "rated": len(ratings), "mean": round(mean(ratings.values()), 2) if ratings else None}
            for name, (days, ratings) in records.items()
        ],
    }

    # A solo credit is relative to the selected diaries, never an all-time first.
    eligible = [k for k in keys if len(first[k]) >= 3]
    solo = sorted(k for k in keys if len(first[k]) == 1)
    coincidences = sorted(
        ((k, day, n) for (k, day), n in dates.items() if n >= 2 and k in keys
         and (not subject or day in records[subject][0][k])),
        key=lambda item: (-item[2], item[1], item[0]),
    )
    # Store only flags on titles already present in the report. Never add
    # a peer-only film or copy a peer's dates, ratings or profile IDs.
    if overlap:
        for key in records[overlap["left"]][0].keys() & records[overlap["username"]][0].keys():
            contributions[key]["overlap"] = 1
    for key in keys:
        if len(first[key]) >= 2:
            contributions[key]["shared"] = 1
        elif len(records) >= 2:
            contributions[key]["solo"] = 1
    for key in eligible:
        contributions[key]["popular"] = 1
    for key, _, n in coincidences:
        contributions[key]["same_day"] = 1
        if n >= 3:
            contributions[key]["three_same_day"] = 1
    for key, ratings in candidates:
        contributions[key]["contenders"] = 1
        if max(ratings.values()) - min(ratings.values()) >= 2:
            contributions[key]["divisive"] = 1
        if min(ratings.values()) >= 4:
            contributions[key]["loved"] = 1
    social_stats.update({
        "solo": len(solo) if len(records) >= 2 else None,
        "solo_examples": [label(films[i]) for i in solo[:5]] if len(records) >= 2 else [],
        "shared": len(keys) - len(solo),
        "popular": len(eligible),
        "same_day": len({k for k, _, _ in coincidences}),
        "three_same_day": len({k for k, _, n in coincidences if n >= 3}),
        "encounters": [{"film": label(films[k]), "date": day, "viewers": n}
                       for k, day, n in coincidences[:5]],
        "divisive": sum(max(r.values()) - min(r.values()) >= 2 for _, r in candidates),
        "loved": sum(min(r.values()) >= 4 for _, r in candidates),
    })

    leaders = defaultdict(list)
    echoes = defaultdict(list)
    lead_films, shadow_films = defaultdict(list), defaultdict(list)
    for key in sorted(keys):
        days = first[key]
        first_day = min(days.values())
        earliest = [name for name, day in days.items() if day == first_day]
        if len(days) >= 3 and len(earliest) == 1:
            leaders[earliest[0]].append(label(films[key]))
            lead_films[earliest[0]].append(key)
        if subject:
            for name, day in days.items():
                lag = (day - days[subject]).days
                if 1 <= lag <= 7:
                    echoes[name].append({"film": label(films[key]), "days": lag})
                    shadow_films[name].append(key)
    leader = subject or max(sorted(leaders), key=lambda name: len(leaders[name]), default=None)
    shadow = max(sorted(echoes), key=lambda name: len(echoes[name]), default=None)
    for key in lead_films[leader]:
        contributions[key]["first_count"] = 1
    for key in shadow_films[shadow]:
        contributions[key]["shadow_count"] = 1
    social_stats.update({
        "leader": leader,
        "first_count": len(leaders[leader]) if leader else 0,
        "first_examples": leaders[leader][:5] if leader else [],
        "shadow": shadow, "shadow_count": len(echoes[shadow]) if shadow else 0,
        "echoes": echoes[shadow][:5] if shadow else [],
    })
    offsets = []
    if subject:
        for i, rating in records[subject][1].items():
            others = [records[p][1][i] for p in peers if i in records[p][1]]
            if others:
                contributions[i]["peer_sample"] = 1
                offsets.append(rating - mean(others))
    social_stats.update({
        "peer_sample": len(offsets),
        "bias": round(mean(offsets), 2) if offsets else None,
        "distance": round(mean(map(abs, offsets)), 2) if offsets else None,
    })
    return {
        "peers": len(peers), "active_peers": sum(bool(members[p]) for p in peers),
        "twin": twin, "overlap": overlap, "social": social_stats,
    }


def closer(now, before):
    """Descriptive movement, not a significance test on different film samples."""
    previous = {(p["left"], p["username"]): p for p in before}
    changes = []
    for pair in now:
        prior = previous.get((pair["left"], pair["username"]))
        if (prior and min(pair["rated"], prior["rated"]) >= 10
                and prior["correlation"] is not None and pair["correlation"] is not None):
            change = round(pair["correlation"] - prior["correlation"], 4)
            if change >= 0.25 and pair["correlation"] > 0:
                changes.append({"pair": pair, "before": prior, "delta": change})
    return max(changes, key=lambda row: row["delta"], default=None)
