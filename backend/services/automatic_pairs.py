"""Bind automatic reviews to exact film evidence, separate from pinned decisions."""
from __future__ import annotations

import os
import re

from services import automatic_pair_store as store, catalogue_checkpoint as checks
from services.content_traits import film_review
from services.synopsis_review import MODEL, POLICY, _valid_theme, MAX_PAIRS, sentences
from services.wrapped_pairs import _decision

# Local checks are vetoes, never a way to create a pairing. Phrases describe
# narrative evidence, not guesses based on the genre or words in the title.
_EVIDENCE = {
    "bank robbery": r"(?:rob(?:s|bing|bed)? (?:a |the )?bank|bank (?:vault|heist|robbery))",
    "heist": r"(?:heist|rob(?:bing|s)? (?:a |the )?bank|pull off (?:a |the )?robbery)",
    "missing person": r"(?:go(?:es)? missing|vanish(?:es|ed)?|disappear(?:ance|s|ed)?|missing (?:child|girl|boy|sister|brother))",
    "murder investigation": r"(?:(?:investigat\w*|solv\w*|detective|police).{0,80}(?:murder|killer|homicide)"
                            r"|(?:murder|homicide).{0,60}(?:investigat\w*|detective|police|solve))",
    "revenge": r"(?:aveng(?:e|es|ing)|vengeance|revenge|retaliation)",
    "friendship": r"(?:friend(?:ship)?s?|befriends?)",
    "espionage": r"(?:espionage|sp(?:y|ies)|(?:secret|intelligence|cia|mi6) (?:officer|agent|operative)s?)",
    "time travel": r"(?:time (?:travel\w*|machine)|(?:through|back in) time)",
    "kidnapping": r"(?:kidnap\w*|abduct\w*)",
    "ghost": r"(?:ghosts?|ghostly|poltergeists?|(?:restless|vengeful|malevolent|evil) spirits?"
             r"|spirit of (?:a |the )?(?:dead|deceased)|(?:house|home|mansion) (?:is )?haunted by (?:a|the) spirit)",
    "rescue mission": r"(?:(?:set\w* out|mission|journey|race\w*|attempt\w*).{0,50}(?:save|rescue)|rescue mission)",
    "siblings": r"(?:siblings|brothers|sisters|(?:his|her|their) (?:younger |older |twin )?(?:brother|sister))",
    "chance encounter": r"(?:(?:chance|unexpected|accidental) (?:encounter|meeting)|meet\w* by chance|paths cross)",
    "grief": r"(?:grief|griev\w*|mourn\w*|(?:cop\w*|deal\w*|struggl\w*).{0,40}(?:death|loss))",
    "father and son": r"(?:father.{0,60}son|son.{0,60}father|his (?:estranged |absent )?father)",
    "survival": r"surviv(?:al|e|ing|es)",
    "undercover operation": r"(?:undercover|infiltrat\w*)",
    "marriage in crisis": r"(?:marriage.{0,45}(?:collaps\w*|crisis|fall\w* apart|divorce)|troubled marriage)",
    "courtroom": r"(?:courtroom|(?:stands?|goes?) (?:on |to )?trial|court case)",
    "mentorship": r"(?:mentor\w*|protégé|takes? .{0,35}under (?:his|her|their) wing)",
    "revenge mission": r"(?:quest|mission|journey) (?:of |for |to take )?revenge",
}
_FALSE_SPIRIT = re.compile(
    r"\b(?:ghosts?[- ]?(?:writ\w*|towns?|kitchens?|ships?|of (?:the |their |his |her )?past)"
    r"|(?:no|without|not a) (?:real )?ghosts?)\b", re.I)


def supported(theme, passages, film):
    text = "\n".join(passages).casefold().replace("-", " ")
    if theme == "ghost":
        text = _FALSE_SPIRIT.sub("", text)
        return bool(re.search(rf"\b{_EVIDENCE['ghost']}\b", text))
    if theme in film["traits"]["themes"]:
        return True
    phrase = re.escape(theme.replace("-", " "))
    return bool(re.search(rf"\b(?:{phrase}|{_EVIDENCE.get(theme, phrase)})\b", text))


def enabled():
    return os.getenv("SPYBOXD_AUTO_REVIEW_PAIRS", "").strip().lower() in {"1", "yes", "true"}


def eligible(film, original):
    """Only verified intake or a previously checkpointed, unchanged catalogue film."""
    if (not film["_pair_basis"] or film["genre_source"]
            or film["_source_genres"] != film["traits"]["genres"]):
        return False
    if original is not None:
        now = checks.film_record(film)
        if {k: v for k, v in original.items() if k != "pairings"} != now:
            return False
    if film["_intake"] is None:
        return original is not None
    return film["_link_matches"] and (film["_intake"] == "verified" or film["_tag_gap_only"])


def valid_pairs(film, items):
    """Validate stored evidence offsets as well as model output; never keep its prose."""
    lid, movie, tv, episode, *_ = film["_identity"]
    kind = "movie" if movie else "tv" if tv else "episode"
    text = film["_synopsis"]
    genres = film["traits"]["genres"]
    excluded = film_review(lid, movie, tv, episode).exclude_keywords
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_PAIRS:
        raise ValueError
    pairs, sources = [], {}
    spans = {(text.index(s), len(s)) for s in sentences(text)}
    for item in items:
        genre, theme = item["genre"], item["theme"]
        if genre not in genres or not _valid_theme(theme, genres) or theme in excluded:
            raise ValueError
        passages = []
        for field in ("support", "verification"):
            start, length = item[field]
            if (type(start) is not int or type(length) is not int or (start, length) not in spans
                    or not 12 <= length <= 2500 or len(text[start:start + length].split()) < 3):
                raise ValueError
            passages.append(text[start:start + length])
        if not supported(theme, passages, film):
            raise ValueError
        pairs.append([genre, theme])
        sources[theme] = {"source": "TMDB synopsis", "url": film["tmdb_url"]}
    _, decision = _decision({"letterboxd_id": lid, "type": kind, "tmdb_id": movie or tv or episode,
                             "basis": film["_pair_basis"], "pairs": pairs, "sources": sources})
    return decision


def review_key(film):
    return checks.fingerprint([MODEL, POLICY, film["_pair_basis"]])


def decisions(films, register, checkpoint, entries):
    result = {}
    if not entries:
        return result
    targets = {decision.target for decision in register.decisions.values()}
    for mid, film in films.items():
        lid = film["letterboxd_id"]
        if not lid or lid in register.decisions:
            continue
        entry = entries.get(review_key(film))
        if not entry or not eligible(film, checkpoint.get(str(mid))):
            continue
        if entry["status"] == "held":
            film["pair_method"] = "inconclusive"
        if entry["status"] != "approved":
            continue
        decision = valid_pairs(film, entry["pairs"])
        if decision.target not in targets:
            result[lid] = decision
    return result


def edition(year, register):
    """Keep rankings reviewed over New Year without generating a new checkpoint.

    An explicit year's own register always wins. Carry the last required
    register forward only when automatic review is enabled, never backwards.
    """
    years = checks.required_years()
    if not register and enabled() and years and year > max(years):
        if checks.active_titles(year) is None:
            year = max(years)
            register = checks.pairing_register(year)
    if not register or year not in years:
        return register, {}, {}
    return register, checks.active_titles(year), store.read(checks.DIRECTORY)["entries"]
