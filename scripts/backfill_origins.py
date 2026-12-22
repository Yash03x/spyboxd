"""Cache explicit TMDB origin codes after migration 0024; never guess from production order.

    PYTHONPATH=backend .venv/bin/python scripts/backfill_origins.py --dry-run
    PYTHONPATH=backend .venv/bin/python scripts/backfill_origins.py --apply
"""
import argparse

from sqlalchemy import text

from database.connection import engine

BATCH = text("""
    WITH batch AS (
        SELECT movie_id FROM movie_enrichments
        WHERE origin_countries IS NULL ORDER BY movie_id
        LIMIT :size FOR UPDATE
    )
    UPDATE movie_enrichments AS m
    SET origin_countries = CASE WHEN jsonb_typeof(m.raw_payload #> '{details,origin_country}') = 'array'
        THEN m.raw_payload #> '{details,origin_country}' ELSE '[]'::jsonb END
    FROM batch
    WHERE m.movie_id = batch.movie_id AND m.origin_countries IS NULL
    RETURNING m.movie_id
""")


def backfill(db_engine, *, apply=False, size=250):
    if not 1 <= size <= 1000:
        raise ValueError("Batch size must be 1–1000")
    if not apply:
        with db_engine.connect() as db:
            return db.scalar(text("SELECT count(*) FROM movie_enrichments WHERE origin_countries IS NULL"))
    total = 0
    while True:
        with db_engine.begin() as db:
            db.execute(text("SET LOCAL lock_timeout = '3s'"))
            count = len(db.execute(BATCH, {"size": size}).all())
        total += count
        if not count:
            return total


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--dry-run", action="store_true")
    modes.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    print("Backfilled" if args.apply else "Pending", backfill(engine, apply=args.apply))
