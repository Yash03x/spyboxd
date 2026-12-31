"""Bounded MAL XML import and descriptive insights, without network enrichment.

Grain is one list entry per MAL title, not an episode event or a franchise.
Zero scores and absent/partial dates never become measured values. Original
date strings survive for inspection; comments and other private notes do not.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, timezone
import gzip
import hashlib
import io
import json
import re
from statistics import mean, median
import xml.etree.ElementTree as ET
import zlib

from sqlalchemy import LargeBinary, Text, cast, func, literal
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from database.models import AppUser, PersonalAnimeImport
from services.anime_metadata import prune_owner_metadata_publications

MAX_UPLOAD_BYTES = 4 * 1024 * 1024
MAX_XML_BYTES = 12 * 1024 * 1024
MAX_ENTRIES = 20000
HISTORY_DISPLAY_LIMIT = 20
MAX_SNAPSHOTS_PER_OWNER = 512
MAX_STORED_BYTES_PER_OWNER = 256 * 1024 * 1024
STATUS_LABELS = {
    "watching": "Watching", "completed": "Completed", "on_hold": "On hold",
    "dropped": "Dropped", "plan_to_watch": "Plan to watch",
}
XML_STATUSES = {
    "Watching": "watching", "Completed": "completed", "On-Hold": "on_hold",
    "Dropped": "dropped", "Plan to Watch": "plan_to_watch",
}
HEADER_COUNTS = {
    "user_total_watching": "watching", "user_total_completed": "completed",
    "user_total_onhold": "on_hold", "user_total_dropped": "dropped",
    "user_total_plantowatch": "plan_to_watch",
}


class AnimeImportError(ValueError):
    pass


class AnimeStorageLimit(AnimeImportError):
    """Only new snapshots are refused; existing history is never evicted."""


def _canonical_json(value) -> bytes:
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")


def _semantic_source_hash(payload: dict) -> str:
    """Identify validated list content, independent of XML representation or order."""
    canonical = {
        "version": payload["version"], "username": payload["username"],
        "mal_user_id": payload["mal_user_id"],
        "entries": sorted(payload["entries"], key=lambda entry: entry["mal_id"]),
    }
    return hashlib.sha256(_canonical_json(canonical)).hexdigest()


class _SafeTreeBuilder(ET.TreeBuilder):
    def doctype(self, *_):
        # Parser-level rejection also covers UTF-16 and obfuscated byte encodings.
        raise AnimeImportError("XML document types and entities are not allowed.")


def _integer(value: str, field: str, *, maximum=1_000_000, minimum=0) -> int:
    if not re.fullmatch(r"[0-9]{1,12}", value):
        raise AnimeImportError(f"Invalid {field}: expected a non-negative integer.")
    number = int(value)
    if not minimum <= number <= maximum:
        raise AnimeImportError(f"Invalid {field}: value is out of range.")
    return number


def _date_value(raw: str) -> tuple[str | None, str]:
    if not raw or raw == "0000-00-00":
        return None, "missing"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        try:
            return date.fromisoformat(raw).isoformat(), "full"
        except ValueError:
            pass
    # Validate genuine partial dates, keeping their precision rather than guessing.
    match = re.fullmatch(r"([1-9]\d{3})(?:-(\d{2})(?:-(\d{2}))?)?", raw)
    if match:
        month, day = match.group(2), match.group(3)
        if month is None or (month == "00" and day in (None, "00")):
            return None, "partial"
        if 1 <= int(month) <= 12 and day in (None, "00"):
            return None, "partial"
    return None, "invalid"


def parse_export(content: bytes) -> dict:
    if not content or len(content) > MAX_UPLOAD_BYTES:
        raise AnimeImportError("Choose a non-empty MAL .xml or .xml.gz export up to 4 MiB.")
    if content.startswith(b"\x1f\x8b"):
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(content)) as stream:
                raw = stream.read(MAX_XML_BYTES + 1)
        except (OSError, EOFError, zlib.error) as exc:
            raise AnimeImportError("The gzip export is damaged or incomplete.") from exc
    else:
        raw = content
    if len(raw) > MAX_XML_BYTES:
        raise AnimeImportError("The decompressed export exceeds 12 MiB.")
    try:
        root = ET.fromstring(raw, parser=ET.XMLParser(target=_SafeTreeBuilder()))
    except AnimeImportError:
        raise
    except (ET.ParseError, ValueError, LookupError) as exc:
        # Expat can reject an unsupported encoding before parsing any elements.
        raise AnimeImportError("The file is not a complete, valid MAL XML export.") from exc
    if root.tag != "myanimelist" or len(root.findall("myinfo")) != 1:
        raise AnimeImportError("Expected a MAL anime export with one myinfo header.")
    info = root.find("myinfo")
    assert info is not None
    if len([child.tag for child in info]) != len({child.tag for child in info}):
        raise AnimeImportError("The export header contains repeated fields.")
    if any(len(child) for child in info):
        raise AnimeImportError("The export header contains nested fields.")
    if info.findtext("user_export_type", "").strip() != "1" or root.findall("manga"):
        raise AnimeImportError("This section accepts anime exports, not manga exports.")
    username = info.findtext("user_name", "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", username):
        raise AnimeImportError("The export is missing a valid MAL username.")
    user_id = _integer(info.findtext("user_id", "").strip(), "MAL user ID", minimum=1, maximum=9_999_999_999)
    nodes = root.findall("anime")
    if len(nodes) > MAX_ENTRIES:
        raise AnimeImportError("This export exceeds the 20,000-title limit.")
    entries, seen = [], set()
    for node in nodes:
        keys = [child.tag for child in node]
        if len(keys) != len(set(keys)):
            raise AnimeImportError("An anime entry contains repeated fields.")
        if any(len(child) for child in node):
            # findtext() would silently truncate a value at the first child.
            raise AnimeImportError("An anime entry contains nested fields.")
        def field(key):
            return node.findtext(key, "").strip()
        mal_id = _integer(field("series_animedb_id"), "anime ID", minimum=1, maximum=2_147_483_647)
        if mal_id in seen:
            raise AnimeImportError(f"Duplicate MAL title ID {mal_id}; nothing was imported.")
        seen.add(mal_id)
        title = field("series_title")
        if not title or len(title) > 500:
            raise AnimeImportError("Every anime needs a title of at most 500 characters.")
        status = XML_STATUSES.get(field("my_status"))
        if status is None:
            raise AnimeImportError(f"Unsupported list status for MAL title {mal_id}.")
        media_type = field("series_type") or "Unknown"
        if len(media_type) > 32:
            raise AnimeImportError("The anime format name is too long.")
        score = _integer(field("my_score"), "score", maximum=10) or None
        total = _integer(field("series_episodes"), "total episodes") or None
        watched = _integer(field("my_watched_episodes"), "watched episodes")
        start_raw, finish_raw = field("my_start_date"), field("my_finish_date")
        if len(start_raw) > 20 or len(finish_raw) > 20:
            raise AnimeImportError("An anime date is too long.")
        started, start_precision = _date_value(start_raw)
        finished, finish_precision = _date_value(finish_raw)
        issues = []
        if total is not None and watched > total:
            issues.append("progress_exceeds_total")
        if started and finished and finished < started:
            issues.append("finish_before_start")
        if "invalid" in (start_precision, finish_precision):
            issues.append("invalid_date")
        if "partial" in (start_precision, finish_precision):
            issues.append("partial_date")
        # These optional XML fields can be omitted or blank. An explicit
        # zero or LOW still carries evidence and keeps its original digest.
        priority = field("my_priority")
        if priority not in {"LOW", "MEDIUM", "HIGH"}:
            priority = "UNKNOWN"
        times_watched = field("my_times_watched")
        rewatching = field("my_rewatching")
        entries.append({
            "mal_id": mal_id, "title": title, "media_type": media_type, "status": status,
            "score": score, "episodes": total, "episodes_watched": watched,
            "started_date": started, "finished_date": finished,
            "start_raw": start_raw, "finish_raw": finish_raw,
            "start_precision": start_precision, "finish_precision": finish_precision,
            "priority": priority,
            "times_watched_raw": _integer(times_watched, "times watched") if times_watched else None,
            "is_rewatching": bool(_integer(rewatching, "rewatching flag", maximum=1)) if rewatching else None,
            "issues": issues,
        })
    expected = _integer(info.findtext("user_total_anime", "").strip(), "header total", maximum=MAX_ENTRIES)
    if expected != len(entries):
        raise AnimeImportError("Header title count does not match the export; nothing was imported.")
    counts = Counter(row["status"] for row in entries)
    for key, status in HEADER_COUNTS.items():
        value = info.findtext(key)
        if value is not None and _integer(value.strip(), key, maximum=MAX_ENTRIES) != counts[status]:
            raise AnimeImportError("Header status counts do not match the entries; nothing was imported.")
    payload = {"version": 1, "username": username, "mal_user_id": user_id,
               "entries": entries}
    return {**payload, "source": "MAL XML export", "source_hash": _semantic_source_hash(payload)}


def import_snapshot(db: Session, owner: AppUser, content: bytes, filename: str) -> tuple[PersonalAnimeImport, bool]:
    # Serialize expensive decompression and parsing per owner as well as the
    # eventual publication. save_snapshot repeats this lock for non-XML callers.
    db.query(AppUser).filter(AppUser.id == owner.id).with_for_update().one()
    parsed = parse_export(content)  # Validate the entire export before any write.
    return save_snapshot(db, owner, parsed, filename)


def _entry_count(db: Session):
    entries = PersonalAnimeImport.payload["entries"]
    if db.get_bind().dialect.name == "postgresql":
        return func.jsonb_array_length(entries)
    return func.json_array_length(entries)


def _check_storage(db: Session, owner_id: int, payload: dict) -> None:
    """Measure existing and incoming JSON in the same encoding, under the owner lock."""
    def encoded_bytes(value):
        if db.get_bind().dialect.name == "postgresql":
            return func.octet_length(cast(value, Text))
        return func.length(cast(value, LargeBinary))  # SQLite counts bytes on BLOBs.

    column = PersonalAnimeImport.payload
    count, total = db.query(
        func.count(PersonalAnimeImport.id),
        func.coalesce(func.sum(encoded_bytes(column)), 0)
        + encoded_bytes(literal(payload, type_=column.type)),
    ).filter(PersonalAnimeImport.user_id == owner_id).one()
    if count >= MAX_SNAPSHOTS_PER_OWNER or total > MAX_STORED_BYTES_PER_OWNER:
        raise AnimeStorageLimit(
            "Private Anime storage limit reached. No new snapshot was saved. "
            "Your previous snapshots are unchanged. Contact the administrator."
        )


def save_snapshot(db: Session, owner: AppUser, parsed: dict, filename: str, *, commit=True) -> tuple[PersonalAnimeImport, bool]:
    """Publish a fully validated snapshot, shared by XML intake and MAL sync."""
    # Serialize imports for one account. Concurrent duplicates cannot race a
    # different account into the same private workspace.
    db.query(AppUser).filter(AppUser.id == owner.id).with_for_update().one()
    owner_snapshots = db.query(PersonalAnimeImport).filter_by(user_id=owner.id)
    latest = owner_snapshots.with_entities(PersonalAnimeImport.mal_user_id).order_by(
        PersonalAnimeImport.id.desc()
    ).first()
    if latest and latest.mal_user_id != parsed["mal_user_id"]:
        raise AnimeImportError("This workspace already belongs to another MAL account. Use the same account's export.")
    payload = {key: value for key, value in parsed.items() if key != "source_hash"}
    existing = owner_snapshots.filter_by(source_hash=parsed["source_hash"]).first()
    # Legacy XML rows used a digest of the original bytes. Match their validated
    # payload as well so an encoding, comment, or whitespace change cannot add a
    # second copy after the canonical digest is deployed. API reversions remain
    # distinct snapshots because they intentionally describe a later list state.
    if existing is None and parsed.get("source") == "MAL XML export":
        # Older XML snapshots have no source field. Stream only plausible
        # matches; neither entry order nor JSON object ordering is meaningful.
        legacy = owner_snapshots.filter(
            PersonalAnimeImport.payload["source"].as_string().is_(None),
            PersonalAnimeImport.mal_username == parsed["username"],
            _entry_count(db) == len(parsed["entries"]),
        ).yield_per(1)
        existing = next((row for row in legacy
                         if _semantic_source_hash(row.payload) == parsed["source_hash"]), None)
    if existing:
        if commit:
            db.rollback()
        return existing, False

    _check_storage(db, owner.id, payload)

    snapshot = PersonalAnimeImport(
        user_id=owner.id, source_hash=parsed["source_hash"],
        filename=re.split(r"[/\\]", filename)[-1][:255] or "animelist.xml",
        mal_username=parsed["username"], mal_user_id=parsed["mal_user_id"],
        payload=payload,
    )
    db.add(snapshot)
    try:
        prune_owner_metadata_publications(
            db, owner.id, (entry["mal_id"] for entry in parsed["entries"])
        )
        db.commit() if commit else db.flush()
    except IntegrityError:
        db.rollback()
        raise AnimeImportError("An import conflicted with another request. Refresh and try again.") from None
    db.refresh(snapshot)
    return snapshot, True


def latest_snapshot(db: Session, owner_id: int):
    return db.query(PersonalAnimeImport).filter_by(user_id=owner_id).order_by(PersonalAnimeImport.id.desc()).first()


def snapshot_identity(snapshot: PersonalAnimeImport):
    return {"id": snapshot.id, "imported_at": snapshot.imported_at.isoformat(),
            "titles": len(snapshot.payload["entries"]),
            "source": snapshot.payload.get("source", "MAL XML export"),
            "fetched_at": snapshot.payload.get("fetched_at")}


COMPARISON_FIELDS = ("status", "score", "episodes_watched", "start_raw", "finish_raw",
                     "is_rewatching", "priority", "times_watched_raw", "title", "media_type", "episodes")


def _comparison_value(row, field):
    if field in {"start_raw", "finish_raw"}:
        precision = row.get(field.replace("_raw", "_precision"))
        if precision == "missing":
            return None
        if precision == "partial":
            # XML zero-pads unknown components, e.g. 2025-03-00 vs 2025-03.
            # Keep the source value intact. Never expand it into a full date.
            return row[field].removesuffix("-00").removesuffix("-00")
    return row.get(field)


def changed_entry_fields(left: dict, right: dict) -> list[str]:
    """Use the same comparable evidence for sync decisions and change history."""
    changes = []
    for key in COMPARISON_FIELDS:
        before, after = _comparison_value(left, key), _comparison_value(right, key)
        if key in {"priority", "times_watched_raw", "is_rewatching"}:
            if None in (before, after) or "UNKNOWN" in (before, after):
                continue
        if before != after:
            changes.append(key)
    return changes


def compare_snapshots(db: Session, owner_id: int, before_id: int, after_id: int):
    """Compare list states, never infer a watch event or use current metadata."""
    snapshots = {row.id: row for row in db.query(PersonalAnimeImport).filter(
        PersonalAnimeImport.user_id == owner_id, PersonalAnimeImport.id.in_([before_id, after_id])).all()}
    if before_id not in snapshots or after_id not in snapshots:
        return None  # Identical response for missing and other-owner IDs.
    if before_id >= after_id:
        raise AnimeImportError("Choose an earlier snapshot and a different, later snapshot.")
    before, after = snapshots[before_id], snapshots[after_id]
    if before.mal_user_id != after.mal_user_id:
        raise AnimeImportError("Only snapshots of the same MAL account can be compared.")
    old = {row["mal_id"]: row for row in before.payload["entries"]}
    new = {row["mal_id"]: row for row in after.payload["entries"]}
    changes, unchanged = [], 0
    counts = {"added": 0, "removed": 0, "changed": 0}
    for mal_id in sorted(old.keys() | new.keys()):
        left, right = old.get(mal_id), new.get(mal_id)
        kind = "added" if left is None else "removed" if right is None else "changed"
        fields = changed_entry_fields(left, right) if left and right else []
        if left and right and not fields:
            unchanged += 1
            continue
        counts[kind] += 1
        changes.append({"mal_id": mal_id, "title": (right or left)["title"], "kind": kind,
                        "fields": fields, "before": left, "after": right})
    return {"before": snapshot_identity(before), "after": snapshot_identity(after),
            "counts": {**counts, "unchanged": unchanged}, "changes": changes,
            "episode_balance_delta": sum(row["episodes_watched"] for row in new.values()) - sum(row["episodes_watched"] for row in old.values()),
            "limitations": [
                "These are differences between saved list states, not a diary of when changes happened.",
                "Episode balance includes additions, removals and corrections; it is not episodes watched during the interval.",
                "Import time does not establish XML export freshness. Catalogue enrichment is excluded from this comparison.",
                "Priority, raw times watched and rewatch flags are compared only when both snapshots supply them. MAL API snapshots omit priority and raw times watched.",
            ]}


def summarize(entries: list[dict], *, today: date | None = None) -> dict:
    today = today or datetime.now(timezone.utc).date()
    cutoff = today.isoformat()
    scores = [row["score"] for row in entries if row["score"] is not None]
    completed = [row for row in entries if row["status"] == "completed"]
    dated = [row for row in completed if row["finished_date"] and row["finished_date"] <= cutoff]
    dated_starts = [row for row in entries if row["started_date"] and row["started_date"] <= cutoff]
    durations = [(date.fromisoformat(row["finished_date"]) - date.fromisoformat(row["started_date"])).days
                 for row in dated if row["started_date"] and row["started_date"] <= row["finished_date"]]
    by_status = Counter(row["status"] for row in entries)
    by_score = Counter(scores)
    formats = defaultdict(list)
    years, months = defaultdict(lambda: {"started": 0, "completed": 0}), defaultdict(lambda: {"started": 0, "completed": 0})
    for row in entries:
        formats[row["media_type"]].append(row)
    for field, rows, metric in (("started_date", dated_starts, "started"), ("finished_date", dated, "completed")):
        for row in rows:
            years[row[field][:4]][metric] += 1
            months[row[field][:7]][metric] += 1
    issues = Counter(issue for row in entries for issue in row["issues"])
    issues["future_date"] = sum(any(row[key] and row[key] > cutoff for key in ("started_date", "finished_date")) for row in entries)
    queues = [row for row in entries if row["status"] in {"watching", "on_hold"}]
    known_queue = [row for row in queues if row["episodes"] is not None and row["episodes_watched"] <= row["episodes"]]
    return {
        "total": len(entries), "completed": len(completed), "rated": len(scores),
        "unrated": len(entries) - len(scores), "mean_score": round(mean(scores), 2) if scores else None,
        "median_score": median(scores) if scores else None,
        "episodes_watched": sum(row["episodes_watched"] for row in entries),
        "completion_percent": round(len(completed) * 100 / len(entries), 1) if entries else None,
        "high_scores": sum(score >= 8 for score in scores),
        "statuses": [{"key": key, "label": label, "count": by_status[key]} for key, label in STATUS_LABELS.items()],
        "scores": [{"score": score, "count": by_score[score]} for score in range(1, 11)],
        "formats": [{"label": name, "count": len(rows),
                     "completed": sum(row["status"] == "completed" for row in rows),
                     "rated": sum(row["score"] is not None for row in rows),
                     "mean_score": round(mean([row["score"] for row in rows if row["score"] is not None]), 2)
                     if any(row["score"] is not None for row in rows) else None}
                    for name, rows in sorted(formats.items(), key=lambda pair: (-len(pair[1]), pair[0]))],
        "years": [{"period": key, **value} for key, value in sorted(years.items())],
        "months": [{"period": key, **value} for key, value in sorted(months.items())],
        "dated_completions": len(dated), "undated_completions": sum(not row["finished_date"] for row in completed),
        "future_completions": sum(bool(row["finished_date"] and row["finished_date"] > cutoff)
                                  for row in completed),
        "dated_starts": len(dated_starts), "duration_sample": len(durations),
        "median_elapsed_days": median(durations) if durations else None,
        "same_day_completions": sum(days == 0 for days in durations),
        "known_queue_remaining": sum(row["episodes"] - row["episodes_watched"] for row in known_queue),
        "queue_unknown_length": sum(row["episodes"] is None for row in queues),
        "issues": dict(issues), "as_of": cutoff,
    }


def snapshot_response(db: Session, owner_id: int, *, snapshot_id: int | None = None, today: date | None = None):
    # There is deliberately no admin override: owner exports remain private.
    query = db.query(PersonalAnimeImport).filter_by(user_id=owner_id)
    snapshot = query.filter_by(id=snapshot_id).first() if snapshot_id else latest_snapshot(db, owner_id)
    if snapshot is None:
        return {"snapshot": None}
    # Do not deserialize up to twenty entire lists to render the history menu.
    history = query.with_entities(
        PersonalAnimeImport.id, PersonalAnimeImport.imported_at, _entry_count(db),
        PersonalAnimeImport.payload["source"].as_string(),
        PersonalAnimeImport.payload["fetched_at"].as_string(),
    ).order_by(PersonalAnimeImport.id.desc()).limit(HISTORY_DISPLAY_LIMIT).all()
    entries = snapshot.payload["entries"]
    source = snapshot.payload.get("source")
    return {
        "snapshot": {"id": snapshot.id, "username": snapshot.mal_username, "filename": snapshot.filename,
                     "imported_at": snapshot.imported_at.isoformat(), "sha256": snapshot.source_hash,
                     "exported_at": None, "private": True,
                     "source": source or "MAL XML export",
                     "fingerprint_basis": ("normalized list and predecessor snapshot" if source == "MAL API"
                                           else "normalized XML list" if source else "decompressed XML"),
                     "fetched_at": snapshot.payload.get("fetched_at")},
        "entries": entries, "summary": summarize(entries, today=today),
        "history": [{"id": row_id, "imported_at": imported.isoformat(), "titles": titles,
                     "source": source or "MAL XML export", "fetched_at": fetched}
                    for row_id, imported, titles, source, fetched in history],
        "limitations": [
            ("This immutable snapshot was fetched from the public MAL API. Check sync status for the latest successful check; it is not a watch-event diary."
             if snapshot.payload.get("source") == "MAL API" else
             "This is an uploaded snapshot. Its generation time is not recorded in the XML; import time is not source freshness."),
            "One row is one MAL title, including separate seasons and specials, not a unique franchise or an episode-watch event.",
            "Scores use MAL's 1–10 scale. Zero means unscored and is excluded from rating averages.",
            "Only complete, non-future start and finish dates enter the timeline. Completed titles without finish dates still count in totals.",
            "Episode progress is summed as recorded, without adding assumed rewatches. Personal snapshots contain no episode-watch diary; runtimes, genres, studios and community scores are separate catalogue enrichment, not personal viewing history.",
            "Elapsed days span the recorded start and finish, including breaks; they are not watch time, binge speed or a viewing streak.",
            "Comments, tags and other private notes are not imported. This dataset is not shared with monitored-profile or group statistics.",
        ],
    }
