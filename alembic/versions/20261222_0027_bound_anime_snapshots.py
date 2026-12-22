"""Bound retained private Anime snapshots by count and encoded payload bytes.

Revision ID: 20261222_0027
Revises: 20261222_0026
"""
from alembic import op


revision = "20261222_0027"
down_revision = "20261222_0026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Match the application policy: retain the newest contiguous history that
    # fits both limits. This also cleans up owners that exceeded the policy
    # before transactional retention was introduced.
    op.execute("""
        WITH ranked AS (
            SELECT
                id,
                row_number() OVER (
                    PARTITION BY user_id ORDER BY id DESC
                ) AS snapshot_rank,
                sum(octet_length(payload::text)) OVER (
                    PARTITION BY user_id ORDER BY id DESC
                    ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
                ) AS retained_bytes
            FROM personal_anime_imports
        )
        DELETE FROM personal_anime_imports AS snapshot
        USING ranked
        WHERE snapshot.id = ranked.id
          AND (ranked.snapshot_rank > 20 OR ranked.retained_bytes > 268435456)
    """)


def downgrade() -> None:
    # Retention is intentionally irreversible; deleted private payloads cannot
    # be reconstructed safely during a schema downgrade.
    pass
