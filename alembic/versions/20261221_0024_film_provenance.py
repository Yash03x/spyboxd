"""Separate TV identities from movie IDs and cache the actual origin codes.

Existing readers remain compatible. Leave extraction to the resumable
backfill rather than rewriting the provider cache under a DDL lock.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261221_0024"
down_revision = "20261003_0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("movie_enrichments", sa.Column("origin_countries", postgresql.JSONB(), nullable=True))
    op.add_column("movies", sa.Column("tmdb_episode_id", sa.BigInteger(), nullable=True))
    op.create_index("uq_movies_tmdb_episode_id", "movies", ["tmdb_episode_id"], unique=True,
                    postgresql_where=sa.text("tmdb_episode_id IS NOT NULL"))
    op.add_column("movies", sa.Column("tmdb_tv_id", sa.BigInteger(), nullable=True))
    op.create_index("uq_movies_tmdb_tv_id", "movies", ["tmdb_tv_id"], unique=True,
                    postgresql_where=sa.text("tmdb_tv_id IS NOT NULL"))
    op.create_check_constraint("ck_movies_tmdb_namespace", "movies",
                               "(tmdb_tv_id IS NULL OR (tmdb_tv_id > 0 AND tmdb_id IS NULL)) "
                               "AND (tmdb_episode_id IS NULL OR (tmdb_episode_id > 0 AND tmdb_id IS NULL AND tmdb_tv_id IS NULL))")


def downgrade() -> None:
    op.drop_constraint("ck_movies_tmdb_namespace", "movies", type_="check")
    op.drop_index("uq_movies_tmdb_episode_id", table_name="movies")
    op.drop_column("movies", "tmdb_episode_id")
    op.drop_index("uq_movies_tmdb_tv_id", table_name="movies")
    op.drop_column("movies", "tmdb_tv_id")
    op.drop_column("movie_enrichments", "origin_countries")
