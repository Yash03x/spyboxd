"""Gate shared anime metadata through owner-specific publication state.

Revision ID: 20261222_0026
Revises: 20261222_0025
"""
from alembic import op
import sqlalchemy as sa

revision = "20261222_0026"
down_revision = "20261222_0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "anime_metadata_publications",
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("app_users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "mal_id",
            sa.Integer(),
            sa.ForeignKey("anime_metadata_cache.mal_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "published_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("user_id", "mal_id"),
    )
    # Preserve the latest list's existing coverage only. Historical imports
    # and future uploads must not confer access to the shared cache.
    op.execute("""
        WITH latest AS (
            SELECT DISTINCT ON (user_id) user_id, payload
            FROM personal_anime_imports ORDER BY user_id, id DESC
        )
        INSERT INTO anime_metadata_publications (user_id, mal_id)
        SELECT DISTINCT latest.user_id, cache.mal_id
        FROM latest
        CROSS JOIN LATERAL jsonb_array_elements(latest.payload -> 'entries') AS title(entry)
        JOIN anime_metadata_cache AS cache
          ON cache.mal_id::text = title.entry ->> 'mal_id'
        WHERE cache.fetched_at IS NOT NULL AND cache.payload <> '{}'::jsonb
    """)


def downgrade() -> None:
    op.drop_table("anime_metadata_publications")
