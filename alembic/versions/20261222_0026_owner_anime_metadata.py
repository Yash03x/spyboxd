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


def downgrade() -> None:
    op.drop_table("anime_metadata_publications")
