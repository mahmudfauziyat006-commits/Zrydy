"""Add a default feed mode to users."""

from alembic import op
import sqlalchemy as sa

revision = "20261130_02"
down_revision = "20261130_01"
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    user_columns = {column["name"] for column in inspector.get_columns("users")}
    if "feed_mode" not in user_columns:
        op.add_column(
            "users",
            sa.Column("feed_mode", sa.String(length=32), nullable=False, server_default="digest"),
        )


def downgrade():
    inspector = sa.inspect(op.get_bind())
    user_columns = {column["name"] for column in inspector.get_columns("users")}
    if "feed_mode" in user_columns:
        op.execute("ALTER TABLE users DROP COLUMN feed_mode")
