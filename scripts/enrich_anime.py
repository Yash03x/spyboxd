#!/usr/bin/env python3
"""Resume a bounded public-metadata backfill for privately imported anime IDs."""
import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from database.connection import engine, SessionLocal
from database.models import AnimeMetadataCache, AnimeMetadataPublication, PersonalAnimeImport
from services.anime_metadata import (
    CACHE_DAYS, AniListClient, MetadataError, aware, normalize_mal_metadata,
    publish_metadata_batch,
)
from services.mal_client import MALClient, MALError
from sqlalchemy import func, text


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--limit', type=int, default=2000)
    parser.add_argument('--force', action='store_true', help='Recheck cached metadata; never alter personal imports.')
    parser.add_argument('--provider', choices=('anilist', 'mal'), default='anilist', help='MAL requires MAL_CLIENT_ID and uses exact public title IDs.')
    parser.add_argument('--missing-only', action='store_true', help='Only fill empty catalogue records; keep all known metadata unchanged.')
    args = parser.parse_args()
    if not 1 <= args.limit <= 20000:
        parser.error('limit must be between 1 and 20000')
    with engine.connect() as lock:
        if not lock.execute(text('SELECT pg_try_advisory_lock(937552221)')).scalar():
            print('An anime metadata backfill is already running.')
            return 1
        try:
            with SessionLocal() as db:
                newest = db.query(func.max(PersonalAnimeImport.id)).group_by(PersonalAnimeImport.user_id)
                latest = {snapshot.user_id: snapshot for snapshot in
                          db.query(PersonalAnimeImport).filter(PersonalAnimeImport.id.in_(newest))}
                snapshot_ids = {owner_id: snapshot.id for owner_id, snapshot in latest.items()}
                owner_ids = {
                    owner_id: {row['mal_id'] for row in snapshot.payload['entries']}
                    for owner_id, snapshot in latest.items()
                }
                ids = sorted({mal_id for values in owner_ids.values() for mal_id in values})
                cached = {row.mal_id: row for row in db.query(AnimeMetadataCache).all()}
                now = datetime.now(timezone.utc)
                scoped = [mal_id for mal_id in ids if not args.missing_only or mal_id not in cached or not cached[mal_id].payload]
                eligible = {key for key in scoped if args.force or key not in cached
                            or not cached[key].last_error
                            or aware(cached[key].attempted_at) < now - timedelta(hours=6)}
                refresh_due = {key for key in eligible if args.force or key not in cached
                               or not cached[key].fetched_at
                               or aware(cached[key].fetched_at) < now - timedelta(days=CACHE_DAYS)}
                published = set(db.query(AnimeMetadataPublication.user_id, AnimeMetadataPublication.mal_id))
                db.commit()
                pending = {
                    owner_id: {mal_id for mal_id in values if (owner_id, mal_id) not in published}
                    for owner_id, values in owner_ids.items()
                }
                # Never reveal a cache timestamp predating this owner's list.
                # A regular backfill verifies even cached titles once per new
                # publication. A missing-only run must not replace good rows.
                publication_due = set().union(*pending.values()).intersection(eligible)
                refresh_due.update(publication_due)
                # First process pending publications in stable order, regardless
                # of a hit or miss in another owner's cache. Then refresh older rows.
                work = sorted(publication_due) + sorted(refresh_due - publication_due)
                due = work[:args.limit]
                print(json.dumps({
                    'imported_title_ids': len(ids), 'due': len(due),
                    'cached': len(ids) - len(refresh_due),
                    'publication_pending': len(publication_due),
                }), flush=True)
                try:
                    client = MALClient() if args.provider == 'mal' else AniListClient()
                except MALError as exc:
                    print(f'Backfill paused: {exc}', flush=True)
                    return 1
                failed, updated = 0, 0
                batch_size = 1 if args.provider == 'mal' else 40
                for offset in range(0, len(due), batch_size):
                    batch = due[offset:offset + batch_size]
                    try:
                        result = ({batch[0]: normalize_mal_metadata(client.get_anime_metadata(batch[0]), batch[0])}
                                  if args.provider == 'mal' else client.get_many(batch))
                    except (MetadataError, MALError) as exc:
                        print(f'Backfill paused: {exc} Existing metadata is unchanged.', flush=True)
                        return 1
                    for mal_id in batch:
                        row = cached.get(mal_id)
                        if row is None:
                            row = AnimeMetadataCache(mal_id=mal_id, payload={})
                            db.add(row)
                            cached[mal_id] = row
                        row.attempted_at = datetime.now(timezone.utc)
                        if mal_id in result:
                            row.payload = result[mal_id]
                            row.fetched_at = row.attempted_at
                            row.last_error = None
                            updated += 1
                        else:
                            row.last_error = 'AniList has no unique exact MAL ID match; existing metadata retained.'
                            failed += 1
                    db.flush()  # SessionLocal disables autoflush; cache FKs must exist first.
                    publish_metadata_batch(db, snapshot_ids, {
                        owner_id: selected for owner_id, unpublished in pending.items()
                        if (selected := unpublished.intersection(result))
                    })
                    db.commit()
                    print(json.dumps({'processed': min(offset + batch_size, len(due)), 'updated': updated, 'unmatched': failed, 'of': len(due)}), flush=True)
                print(json.dumps({'updated': updated, 'failed': failed, 'remaining': len(work) - len(due)}), flush=True)
                return 1 if failed else 0
        finally:
            lock.execute(text('SELECT pg_advisory_unlock(937552221)'))


if __name__ == '__main__':
    raise SystemExit(main())
