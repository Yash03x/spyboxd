from __future__ import annotations

import csv
import io
import math
import json
from pathlib import Path
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Dict, List, Optional, TextIO, Tuple

import pandas as pd

from services.import_contracts import (
    bundle_fingerprint,
    clean_text,
    file_sha256,
    frame_records,
    movie_identity_from_row,
    parse_boolean,
)
from services.profile_username import canonical_profile_username


FULL_SCRAPE_REQUIRED_DATASETS = {
    "profile",
    "films",
    "diary",
    "likes",
    "reviews",
    "watchlist",
    "lists",
    "list_items",
    "favorites",
}

# Schema v3 adds the social surfaces. Gating them on the manifest version keeps
# every existing v2 bundle valid while new bundles must account for them.
V3_SCRAPE_REQUIRED_DATASETS = FULL_SCRAPE_REQUIRED_DATASETS | {"following", "followers"}


@dataclass
class LoadedProfileData:
    username: str
    profile_info: Dict
    ratings: pd.DataFrame
    reviews: pd.DataFrame
    watched: pd.DataFrame
    diary: pd.DataFrame
    watchlist: pd.DataFrame
    comments: pd.DataFrame
    lists: List[pd.DataFrame]
    list_metadata: pd.DataFrame
    favorites: pd.DataFrame
    likes: pd.DataFrame
    all_films: pd.DataFrame
    following: pd.DataFrame
    followers: pd.DataFrame
    liked_reviews: pd.DataFrame
    liked_lists: pd.DataFrame
    # {(lost_kind, entry_type): frame} from the export's deleted/ and orphaned/ folders
    lost_entries: Dict[Tuple[str, str], pd.DataFrame]
    avg_rating: float
    total_reviews: int
    join_date: Optional[date]
    source_kind: str
    source_fingerprint: str
    source_files: Dict[str, Dict[str, Any]]
    manifest: Dict[str, Any]
    # {boxd.it url: {"author": str, "film_slug": str | None}} produced by the
    # residential resolver. Letterboxd blocks the datacenter addresses the API
    # runs on, so the redirect can only be followed where the export was
    # scraped; the answer travels in the bundle instead of being refetched.
    like_resolutions: Dict[str, Dict[str, Any]] = field(default_factory=dict)


# A blank in a numeric identifier column otherwise turns the whole column
# into floats. This can round large viewing IDs and changes "42" to "42.0",
# breaking both full-load reconciliation and subsequent RSS matching.
_MOVIE_TITLES = ("Name", "Title", "Film", "Movie")
_LITERAL_CONVERTERS = dict.fromkeys((
    *_MOVIE_TITLES,
    "List_Name", "List Name", "list_name",
    "Person_ID", "Person ID", "Username", "User Name", "Handle",
    "Film_ID", "Letterboxd_ID", "Letterboxd ID", "Movie_ID",
    "Diary_Entry_ID", "Diary Entry ID", "Entry_ID", "Entry ID", "Viewing_ID", "Viewing ID",
    "Slug", "Film_Slug", "Letterboxd Slug",
), str)


_MOVIE_FILES = {
    "films.csv", "all_films.csv", "films_comprehensive.csv", "ratings.csv",
    "watched.csv", "diary.csv", "reviews.csv", "watchlist.csv", "likes.csv",
    "likes/films.csv", "favorites.csv", "list_items.csv",
}


def _validate_movie_rows(frame: pd.DataFrame, label: str) -> None:
    columns = [title for title in _MOVIE_TITLES if title in frame]
    if not columns:
        raise ValueError(f"Missing movie title column in {label}")
    # A damaged row must not silently retire the corresponding saved film.
    for row_number, titles in enumerate(frame[columns].itertuples(index=False, name=None), start=2):
        if not any(clean_text(title) for title in titles):
            raise ValueError(f"Missing movie title in {label} at row {row_number}")


def _csv_header(header: List[str], label: str) -> List[str]:
    names = [cell.strip() for cell in header]
    if not names or any(not name or "\x00" in name for name in names):
        raise ValueError(f"Missing or invalid header in {label}")
    if len({name.casefold() for name in names}) != len(names):
        raise ValueError(f"Duplicate column in {label}")
    return names


def _read_csv_frame(stream: TextIO, label: str) -> pd.DataFrame:
    # Pandas can infer an index from an extra first cell, pad short rows,
    # and rename duplicate columns. Check the original CSV records first so
    # a damaged file cannot silently become an authoritative replacement.
    reader = csv.reader(stream, strict=True)
    header = _csv_header(next((row for row in reader if row), []), label)
    row_count = 0
    for row in reader:
        if not row:  # Physical blank line, not an empty or incomplete record.
            continue
        if len(row) != len(header) or any("\x00" in cell for cell in row):
            raise ValueError(f"Invalid CSV record in {label} at line {reader.line_num}")
        if len(header) > 1 and row == header:
            raise ValueError(f"Repeated header in {label} at line {reader.line_num}")
        row_count += 1
    stream.seek(0)
    frame = pd.read_csv(stream, names=header, header=0, converters=_LITERAL_CONVERTERS)
    if len(frame) != row_count:
        raise ValueError(f"Inconsistent row count in {label}")
    return frame


def _safe_read_csv(path: str, label: str) -> pd.DataFrame:
    try:
        with open(path, encoding="utf-8-sig", newline="") as stream:
            frame = _read_csv_frame(stream, label)
    except (OSError, UnicodeError, csv.Error, pd.errors.ParserError, pd.errors.EmptyDataError) as exc:
        # File presence is an authoritative snapshot even for an official
        # export. Treating an unreadable CSV as an empty frame would delete
        # the last good copy. A valid header-only CSV still means empty.
        raise ValueError(f"Failed to read {label}") from exc
    if label in _MOVIE_FILES or label.startswith("lists/"):
        _validate_movie_rows(frame, label)
    if label == "diary.csv" and not {"Watched Date", "Date"}.intersection(frame.columns):
        raise ValueError("Missing watch date column in diary.csv")
    if label == "lists.csv":
        names = [key for key in ("Name", "Title", "List_Name", "List Name", "list_name") if key in frame]
        if not names or any(
            not any(clean_text(value) for value in row)
            for row in frame[names].itertuples(index=False, name=None)
        ):
            raise ValueError("Missing list name in lists.csv")
    return frame


def _profile_csv_username(profile_info: Dict) -> Optional[str]:
    # Usernames such as "0007" and "none" are literal account identifiers.
    for key in ("Username", "User Name", "Handle"):
        value = profile_info.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _parse_join_date(profile_info: Dict) -> Optional[date]:
    raw_join_date = profile_info.get("Join_Date") or profile_info.get("Date Joined")
    if not raw_join_date:
        return None

    parsed = pd.to_datetime(raw_join_date, errors="coerce")
    if pd.isna(parsed):
        return None
    return parsed.date()


def _file_info(path: Path, row_count: int) -> Dict[str, Any]:
    return {
        "name": path.name,
        "relative_path": path.name,
        "sha256": file_sha256(path),
        "row_count": max(int(row_count), 0),
    }


def _read_official_list_export(path: Path) -> Optional[Tuple[Dict[str, Any], pd.DataFrame]]:
    """Split an official "Letterboxd list export v7" file, or None if plain.

    Official per-list files carry a preamble: a version line, a one-row
    metadata block (Date,Name,Tags,URL,Description), a blank line, then the
    item rows (Position,Name,Year,URL,Description — Description is the item
    note). Plain CSV list files (the scraper's flat format) pass through.
    """
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            first_line = handle.readline()
            if not first_line.casefold().startswith("letterboxd list export"):
                return None
            if "," in first_line or "\x00" in first_line:
                raise ValueError(f"Invalid list export marker in {path.name}")
            reader = csv.reader(handle, strict=True)
            header = _csv_header(next(reader, []), path.name)
            values = next(reader, [])
            separator = next(reader, None)
            if (len(values) != len(header) or any("\x00" in value for value in values)
                    or separator is None or any(value.strip() for value in separator)):
                raise ValueError(f"Incomplete list metadata in {path.name}")
            raw = dict(zip(header, values))
            if not clean_text(raw.get("Name")):
                raise ValueError(f"Missing list name in {path.name}")
            # A real empty list still has its member header. EOF after the
            # metadata block is an interrupted export, not a list deletion.
            items = _read_csv_frame(io.StringIO(handle.read(), newline=""), path.name)
    except (OSError, UnicodeError, csv.Error, pd.errors.ParserError, pd.errors.EmptyDataError) as exc:
        raise ValueError(f"Failed to read official list file {path.name}") from exc
    if not {"Position", "Name"}.issubset(items.columns):
        raise ValueError(f"Missing list item header in {path.name}")
    _validate_movie_rows(items, path.name)
    metadata = {
        "Title": raw["Name"],
        "Description": raw.get("Description", ""),
        "URL": raw.get("URL", ""),
        "Published Date": raw.get("Date", ""),
        "Tags": raw.get("Tags", ""),
    }
    return metadata, items


def _detect_source_kind(
    source_files: Dict[str, Dict[str, Any]],
    *,
    profile_info: Dict[str, Any],
    loaded: Dict[str, pd.DataFrame],
    official_list: bool,
    member_likes: Tuple[pd.DataFrame, pd.DataFrame],
) -> str:
    """Derive provenance from observed files instead of uploader metadata."""
    source_names = set(source_files)
    has_owner_export_file = bool(
        source_names & {"watched.csv", "comments.csv", "likes/films.csv"}
        or any(
            name.startswith(("deleted/", "orphaned/"))
            for name in source_names
        )
    )
    has_owner_profile_field = any(
        name in profile_info for name in ("Pronoun", "Pronouns")
    )
    # Publicly scraped likes have an empty Date column; exports can include
    # the private date. Top-level likes.csv uses Date for a *watch* instead.
    has_export_activity_date = (
        any("Date" in loaded[name].columns for name in ("ratings", "diary", "reviews"))
        or any("Date" in frame.columns and frame["Date"].notna().any() for frame in member_likes)
        or any(column in loaded["watchlist"] and loaded["watchlist"][column].notna().any()
               for column in ("Date", "Added Date", "Added_Date"))
    )
    if official_list or has_owner_export_file or has_owner_profile_field or has_export_activity_date:
        return "letterboxd_export"
    if "films_comprehensive.csv" in source_names:
        return "full_html_upload"
    if "ratings.csv" in source_names:
        return "letterboxd_export"
    return "uploaded_csv_bundle"


def load_profile_data(profile_path: str, username: str) -> LoadedProfileData:
    """
    Lightweight profile loader used by uploads and local sync ingestion.
    Keeps the runtime path focused on CSV ingestion only.
    """
    resolved_profile_path = Path(profile_path).resolve()
    source_files: Dict[str, Dict[str, Any]] = {}
    scrape_manifest: Dict[str, Any] = {}
    strict_sources = False

    def read_source(path: Path, label: str, *, source_name: Optional[str] = None) -> pd.DataFrame:
        frame = _safe_read_csv(str(path), label)
        relative_name = source_name or str(path.relative_to(resolved_profile_path))
        info = _file_info(path, len(frame))
        info["name"] = relative_name
        info["relative_path"] = relative_name
        source_files[relative_name] = info
        return frame

    manifest_schema_version: Optional[int] = None
    manifest_path = resolved_profile_path / "manifest.json"
    if manifest_path.exists():
        try:
            with manifest_path.open("r", encoding="utf-8") as handle:
                decoded_manifest = json.load(handle)
            if isinstance(decoded_manifest, dict):
                scrape_manifest = decoded_manifest
                manifest_schema_version = parse_manifest_integer(scrape_manifest.get("schema_version"))
                if "schema_version" in scrape_manifest and manifest_schema_version is None:
                    raise ValueError("Manifest schema_version must be a nonnegative integer")
                strict_sources = manifest_schema_version is not None and manifest_schema_version >= 2
            source_files["manifest.json"] = _file_info(manifest_path, 0)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            raise ValueError(f"Invalid scrape manifest: {exc}") from exc

    like_resolutions: Dict[str, Dict[str, Any]] = {}
    resolved_path = resolved_profile_path / "likes_resolved.json"
    if resolved_path.exists():
        try:
            with resolved_path.open("r", encoding="utf-8") as handle:
                decoded_resolutions = json.load(handle)
            if isinstance(decoded_resolutions, dict):
                like_resolutions = {
                    str(url): value
                    for url, value in decoded_resolutions.items()
                    if isinstance(value, dict) and value.get("author")
                }
            source_files["likes_resolved.json"] = _file_info(resolved_path, 0)
        except (OSError, ValueError, json.JSONDecodeError):
            # A malformed sidecar loses an enrichment, never the import.
            like_resolutions = {}

    profile_csv = resolved_profile_path / "profile.csv"
    if profile_csv.exists():
        profile_df = read_source(profile_csv, "profile.csv")
        profile_info = profile_df.iloc[0].to_dict() if not profile_df.empty else {}
    else:
        profile_info = {}

    files_to_load = [
        "ratings", "reviews", "watched", "diary", "watchlist", "comments", "likes",
        "following", "followers",
    ]
    # Social CSVs are part of the contract from schema v3. A v2 bundle that
    # happens to contain one (stray or corrupt) is read the way the deployed
    # v2 loader behaved: not at all. Official exports may include either or
    # both of the top-level following.csv and followers.csv files.
    skip_social = manifest_schema_version is not None and manifest_schema_version < 3
    loaded: Dict[str, pd.DataFrame] = {}
    for name in files_to_load:
        if name in ("following", "followers") and skip_social:
            loaded[name] = pd.DataFrame()
            continue
        file_path = resolved_profile_path / f"{name}.csv"
        loaded[name] = read_source(file_path, f"{name}.csv") if file_path.exists() else pd.DataFrame()

    # Official account exports store liked films at likes/films.csv. The
    # public HTML scraper intentionally emits the top-level likes.csv contract,
    # so the nested path is a compatibility fallback rather than a second
    # competing source.
    official_likes_path = resolved_profile_path / "likes" / "films.csv"
    if "likes.csv" not in source_files and official_likes_path.exists():
        loaded["likes"] = read_source(
            official_likes_path,
            "likes/films.csv",
            source_name="likes/films.csv",
        )

    # Official exports also enumerate likes the member placed on other
    # members' reviews and lists (Date + boxd.it URL rows).
    liked_reviews = pd.DataFrame()
    liked_lists = pd.DataFrame()
    liked_reviews_path = resolved_profile_path / "likes" / "reviews.csv"
    if liked_reviews_path.exists():
        liked_reviews = read_source(
            liked_reviews_path, "likes/reviews.csv", source_name="likes/reviews.csv"
        )
    liked_lists_path = resolved_profile_path / "likes" / "lists.csv"
    if liked_lists_path.exists():
        liked_lists = read_source(
            liked_lists_path, "likes/lists.csv", source_name="likes/lists.csv"
        )

    # deleted/ holds entries whose film or thread Letterboxd removed;
    # orphaned/ holds entries it could not re-attach. Same row shapes as the
    # live surfaces, kept separate so they never merge into them.
    lost_entries: Dict[Tuple[str, str], pd.DataFrame] = {}
    for lost_kind in ("deleted", "orphaned"):
        lost_dir = resolved_profile_path / lost_kind
        if not lost_dir.is_dir():
            continue
        for entry_type in ("diary", "reviews", "comments"):
            lost_path = lost_dir / f"{entry_type}.csv"
            if not lost_path.exists():
                continue
            relative = f"{lost_kind}/{entry_type}.csv"
            frame = read_source(lost_path, relative, source_name=relative)
            normalized_type = "review" if entry_type == "reviews" else (
                "comment" if entry_type == "comments" else "diary"
            )
            lost_entries[(lost_kind, normalized_type)] = frame

        # Deleted lists keep their full v7 export files. Flatten each into one
        # row per film so the list survives as history even though the list
        # itself is gone from Letterboxd.
        lost_lists_dir = lost_dir / "lists"
        if lost_lists_dir.is_dir():
            list_rows: List[Dict[str, Any]] = []
            for list_path in sorted(lost_lists_dir.iterdir()):
                if not list_path.is_file() or list_path.suffix.casefold() != ".csv":
                    continue
                relative = f"{lost_kind}/lists/{list_path.name}"
                official = _read_official_list_export(list_path)
                if official is None:
                    continue
                metadata_row, items = official
                info = _file_info(list_path, len(items))
                info["name"] = relative
                info["relative_path"] = relative
                source_files[relative] = info
                list_title = metadata_row.get("Title") or list_path.stem
                for _, item in items.iterrows():
                    list_rows.append({
                        "List_Name": list_title,
                        "List_URL": metadata_row.get("URL", ""),
                        "Date": metadata_row.get("Published Date", ""),
                        "Tags": metadata_row.get("Tags", ""),
                        "Name": item.get("Name", ""),
                        "Year": item.get("Year", ""),
                        "Letterboxd URI": item.get("URL", ""),
                        "Position": item.get("Position", ""),
                    })
            if list_rows:
                lost_entries[(lost_kind, "list")] = pd.DataFrame(list_rows)

    all_films = pd.DataFrame()
    for candidate in ["films.csv", "all_films.csv", "films_comprehensive.csv"]:
        candidate_path = resolved_profile_path / candidate
        if not candidate_path.exists():
            continue
        all_films = read_source(candidate_path, candidate)
        if not all_films.empty:
            break

    list_metadata_path = resolved_profile_path / "lists.csv"
    list_metadata = (
        read_source(list_metadata_path, "lists.csv")
        if list_metadata_path.exists()
        else pd.DataFrame()
    )

    lists: List[pd.DataFrame] = []
    official_list = False
    lists_dir = resolved_profile_path / "lists"
    if lists_dir.is_dir():
        for entry_path in sorted(lists_dir.iterdir()):
            if not entry_path.is_file() or entry_path.suffix.casefold() != ".csv":
                continue
            relative_name = f"lists/{entry_path.name}"
            official = _read_official_list_export(entry_path)
            if official is not None:
                official_list = True
                metadata_row, list_df = official
                info = _file_info(entry_path, len(list_df))
                info["name"] = relative_name
                info["relative_path"] = relative_name
                source_files[relative_name] = info
                list_name = metadata_row.get("Title") or entry_path.stem
                list_df.attrs["list_url"] = metadata_row.get("URL")
                metadata_frame = pd.DataFrame([metadata_row])
                list_metadata = (
                    pd.concat([list_metadata, metadata_frame], ignore_index=True)
                    if not list_metadata.empty
                    else metadata_frame
                )
            else:
                list_df = read_source(entry_path, relative_name, source_name=relative_name)
                list_name = entry_path.stem
            list_df["list_name"] = list_name
            list_df["source_filename"] = relative_name
            list_df.attrs["list_name"] = list_name
            list_df.attrs["source_filename"] = relative_name
            lists.append(list_df)

    flat_list_items_path = resolved_profile_path / "list_items.csv"
    if flat_list_items_path.exists():
        flat_items = read_source(flat_list_items_path, "list_items.csv")
        group_column = next(
            (
                column
                for column in ("List_URL", "List URL", "List_Name", "List Name", "list_name")
                if column in flat_items.columns
            ),
            None,
        )
        if not group_column and not flat_items.empty:
            raise ValueError("Missing list name or URL in list_items.csv")
        if group_column:
            groups = flat_items[group_column]
            if group_column in ("List_URL", "List URL"):
                # Missing URLs do not make differently named lists one list.
                name_column = next(
                    (key for key in ("List_Name", "List Name", "list_name") if key in flat_items),
                    None,
                )
                if name_column:
                    groups = groups.fillna(flat_items[name_column])
            if groups.isna().any():
                raise ValueError("Missing list name or URL in list_items.csv")
            for group_name, group in flat_items.groupby(groups, sort=False):
                grouped = group.copy()
                grouped["list_name"] = str(group_name)
                grouped["source_filename"] = "list_items.csv"
                grouped.attrs["list_name"] = str(group_name)
                grouped.attrs["source_filename"] = "list_items.csv"
                lists.append(grouped)

    favorites_path = resolved_profile_path / "favorites.csv"
    favorites = (
        read_source(favorites_path, "favorites.csv")
        if favorites_path.exists()
        else pd.DataFrame()
    )

    ratings = loaded.get("ratings", pd.DataFrame())
    reviews = loaded.get("reviews", pd.DataFrame())

    avg_rating = 0.0
    if not ratings.empty and "Rating" in ratings.columns:
        numeric_ratings = pd.to_numeric(ratings["Rating"], errors="coerce").dropna()
        if not numeric_ratings.empty:
            candidate_avg = float(numeric_ratings.mean())
            if math.isfinite(candidate_avg):
                avg_rating = candidate_avg

    effective_username = username
    if not strict_sources:
        profile_username = _profile_csv_username(profile_info)
        if profile_username:
            effective_username = profile_username

    # This value becomes both profiles.username and, during a detected rename,
    # app_users.letterboxd_username.  Validate it before fingerprinting or any
    # database mutation so ingestion cannot persist an identity that auth will
    # reject on the next request.
    effective_username = canonical_profile_username(effective_username)

    source_kind = _detect_source_kind(
        source_files,
        profile_info=profile_info,
        loaded=loaded,
        official_list=official_list,
        member_likes=(liked_reviews, liked_lists),
    )
    claimed_source_kind = clean_text(scrape_manifest.get("source_kind"), max_length=50)
    if strict_sources and claimed_source_kind and claimed_source_kind != source_kind:
        raise ValueError(
            f"Manifest source_kind {claimed_source_kind!r} does not match observed "
            f"bundle provenance {source_kind!r}"
        )
    # Only the authenticated HTTP path may attest to publication.
    scrape_manifest.pop("publication_consent", None)
    source_fingerprint = bundle_fingerprint(effective_username, source_files.values())
    manifest = {
        **scrape_manifest,
        "source_kind": source_kind,
        "files": sorted(source_files.values(), key=lambda item: item["name"]),
    }
    # A schema-v2 manifest is an integrity boundary. Preserve its claimed
    # username so validation can compare it with the requested import target;
    # replacing it here would make every mismatched bundle appear valid.
    if not strict_sources:
        manifest.setdefault("username", effective_username)

    return LoadedProfileData(
        username=effective_username,
        profile_info=profile_info,
        ratings=ratings,
        reviews=reviews,
        watched=loaded.get("watched", pd.DataFrame()),
        diary=loaded.get("diary", pd.DataFrame()),
        watchlist=loaded.get("watchlist", pd.DataFrame()),
        comments=loaded.get("comments", pd.DataFrame()),
        lists=lists,
        list_metadata=list_metadata,
        favorites=favorites,
        likes=loaded.get("likes", pd.DataFrame()),
        all_films=all_films,
        following=loaded.get("following", pd.DataFrame()),
        followers=loaded.get("followers", pd.DataFrame()),
        liked_reviews=liked_reviews,
        liked_lists=liked_lists,
        lost_entries=lost_entries,
        avg_rating=avg_rating,
        total_reviews=len(reviews),
        join_date=_parse_join_date(profile_info),
        source_kind=source_kind,
        source_fingerprint=source_fingerprint,
        source_files=source_files,
        manifest=manifest,
        like_resolutions=like_resolutions,
    )


def validate_import_bundle(
    loaded: LoadedProfileData,
    *,
    require_full_manifest: bool = False,
) -> None:
    """Fail closed for v2 full scrapes while retaining old upload compatibility."""
    schema_version = parse_manifest_integer(loaded.manifest.get("schema_version"))
    has_v2_manifest = schema_version is not None and schema_version >= 2
    if require_full_manifest and not has_v2_manifest:
        raise ValueError("A successful schema-v2 scraper manifest is required for local import")
    if require_full_manifest and loaded.source_kind != "full_html_upload":
        raise ValueError("Residential imports require a full_html_upload manifest")
    if not has_v2_manifest:
        return

    # v3 bundles must also account for the social surfaces; v2 bundles from
    # pre-upgrade scrapers remain valid without them.
    required_datasets = (
        V3_SCRAPE_REQUIRED_DATASETS
        if schema_version is not None and schema_version >= 3
        else FULL_SCRAPE_REQUIRED_DATASETS
    )

    manifest_username = str(loaded.manifest.get("username") or "").strip()
    if not manifest_username:
        raise ValueError("Schema-v2 manifest username is required")
    if manifest_username.casefold() != loaded.username.casefold():
        raise ValueError(
            f"Manifest username {manifest_username!r} does not match {loaded.username!r}"
        )
    profile_username = _profile_csv_username(loaded.profile_info)
    if profile_username and profile_username.casefold() != loaded.username.casefold():
        raise ValueError("Username in profile.csv does not match the import target")

    def dataset_names(key: str, default: set[str]) -> set[str]:
        values = loaded.manifest.get(key, list(default))
        if not isinstance(values, list) or any(
            not isinstance(value, str) or not value.strip() for value in values
        ):
            raise ValueError(f"Manifest {key} must be an array of dataset names")
        return set(values)

    completed = dataset_names("completed_datasets", set())
    raw_unavailable = loaded.manifest.get("unavailable_datasets", {})
    if not isinstance(raw_unavailable, dict):
        raise ValueError("Manifest unavailable_datasets must be an object of dataset reasons")
    unavailable = {
        str(dataset): reason.strip() if isinstance(reason, str) else ""
        for dataset, reason in raw_unavailable.items()
        if str(dataset).strip()
    }
    empty_reasons = sorted(dataset for dataset, reason in unavailable.items() if not reason)
    if empty_reasons:
        raise ValueError(
            "Unavailable datasets require a reason: " + ", ".join(empty_reasons)
        )
    overlap = completed & set(unavailable)
    if overlap:
        raise ValueError(
            "Datasets cannot be both completed and unavailable: "
            + ", ".join(sorted(overlap))
        )

    requested = dataset_names("requested_datasets", required_datasets)
    missing_requests = required_datasets - requested
    if missing_requests:
        raise ValueError(
            "Full scrape manifest did not request datasets: "
            + ", ".join(sorted(missing_requests))
        )

    # Older scrapers did not collect likes on reviews and lists. A new
    # scraper must account for them when it requests those pages.
    expected_datasets = required_datasets | (requested & {"liked_reviews", "liked_lists"})
    missing = expected_datasets - completed - set(unavailable)
    if missing:
        raise ValueError(
            "Full scrape manifest has unaccounted datasets: "
            + ", ".join(sorted(missing))
        )

    mandatory = {"profile", "films", "diary", "reviews", "likes"}
    unavailable_mandatory = mandatory & set(unavailable)
    if unavailable_mandatory:
        raise ValueError(
            "Core datasets cannot be marked unavailable: "
            + ", ".join(sorted(unavailable_mandatory))
        )

    dataset_files = {
        "profile": "profile.csv",
        "films": "films_comprehensive.csv",
        "diary": "diary.csv",
        "likes": "likes.csv",
        "reviews": "reviews.csv",
        "watchlist": "watchlist.csv",
        "lists": "lists.csv",
        "list_items": "list_items.csv",
        "favorites": "favorites.csv",
        "following": "following.csv",
        "followers": "followers.csv",
        "liked_reviews": "likes/reviews.csv",
        "liked_lists": "likes/lists.csv",
    }
    required_files = {dataset_files[name] for name in completed if name in dataset_files}
    missing_files = required_files - set(loaded.source_files)
    if missing_files:
        raise ValueError(
            f"Full scrape artifact is missing files: {', '.join(sorted(missing_files))}"
        )
    if loaded.source_files["profile.csv"]["row_count"] != 1:
        raise ValueError("Full scrape requires exactly one profile.csv row")
    contradictory_files = {
        dataset_files[name]
        for name in unavailable
        if name in dataset_files and dataset_files[name] in loaded.source_files
    }
    if "list_items" in unavailable:
        contradictory_files.update(
            source_name
            for source_name in loaded.source_files
            if source_name.startswith("lists/") and source_name.casefold().endswith(".csv")
        )
    if "tags" in unavailable and any(
        {"Tags", "Tag", "List_Tags", "List Tags"}.intersection(frame.columns)
        for frame in (loaded.all_films, loaded.diary, loaded.reviews, loaded.list_metadata)
    ):
        raise ValueError("Unavailable tags must omit tag columns")
    if contradictory_files:
        raise ValueError(
            "Unavailable datasets must omit their data files: "
            + ", ".join(sorted(contradictory_files))
        )

    counts = loaded.manifest.get("counts") if isinstance(loaded.manifest.get("counts"), dict) else {}
    observed_counts = {
        "films": len(loaded.all_films),
        "diary": len(loaded.diary),
        "likes": len(loaded.likes),
        "reviews": len(loaded.reviews),
        "watchlist": len(loaded.watchlist),
        "lists": len(loaded.list_metadata),
        "list_items": sum(len(frame) for frame in loaded.lists),
        "favorites": len(loaded.favorites),
        "following": len(loaded.following),
        "followers": len(loaded.followers),
        "liked_reviews": len(loaded.liked_reviews),
        "liked_lists": len(loaded.liked_lists),
    }
    mismatches = []
    for dataset_name, observed in observed_counts.items():
        if dataset_name not in completed:
            continue
        expected = parse_manifest_integer(counts.get(dataset_name))
        if expected is None:
            mismatches.append(f"{dataset_name}: manifest count missing, observed={observed}")
        elif expected != observed:
            mismatches.append(f"{dataset_name}: manifest={expected}, observed={observed}")
    if mismatches:
        raise ValueError("Scrape artifact count mismatch: " + "; ".join(mismatches))

    def identity_keys(frame: pd.DataFrame, *, liked_only: bool = False) -> List[str]:
        keys: List[str] = []
        for row in frame_records(frame):
            if liked_only and not parse_boolean(row.get("Is_Liked")):
                continue
            identity = movie_identity_from_row(row)
            if identity is None:
                raise ValueError("Liked-film dataset contains a row without usable movie identity")
            keys.append(identity.canonical_key)
        return keys

    actual_like_keys = identity_keys(loaded.likes)
    if len(actual_like_keys) != len(set(actual_like_keys)):
        raise ValueError("likes.csv contains duplicate movie identities")
    expected_like_keys = set(identity_keys(loaded.all_films, liked_only=True))
    expected_like_keys.update(identity_keys(loaded.diary, liked_only=True))
    if set(actual_like_keys) != expected_like_keys:
        raise ValueError(
            "Liked-film identity mismatch: "
            f"likes.csv={len(set(actual_like_keys))}, authoritative surfaces={len(expected_like_keys)}"
        )


def parse_manifest_integer(value: Any) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed >= 0 else None
