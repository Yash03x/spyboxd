"""Keep a durable verification queue on newly imported films only.

All columns are nullable so upgrading leaves the existing catalogue alone.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261222_0025"
down_revision = "20261221_0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("movies", sa.Column("intake_status", sa.String(16), nullable=True))
    op.add_column("movies", sa.Column("intake_attempts", sa.Integer(), nullable=True))
    op.add_column("movies", sa.Column("intake_next_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("movies", sa.Column("intake_checked_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("movies", sa.Column("intake_issues", postgresql.JSONB(), nullable=True))
    op.create_index("ix_movies_intake_due", "movies", ["intake_status", "intake_next_at"],
                    postgresql_where=sa.text("intake_status IS NOT NULL"))


def downgrade() -> None:
    op.drop_index("ix_movies_intake_due", table_name="movies")
    for column in ("intake_issues", "intake_checked_at", "intake_next_at", "intake_attempts", "intake_status"):
        op.drop_column("movies", column)
