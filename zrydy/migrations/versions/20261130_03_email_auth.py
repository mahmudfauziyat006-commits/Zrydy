"""Add email verification state and one-time auth tokens."""

from alembic import op
import sqlalchemy as sa

revision = "20261130_03"
down_revision = "20261130_02"
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    user_columns = {column["name"] for column in inspector.get_columns("users")}
    if "email_verified" not in user_columns:
        op.add_column(
            "users",
            sa.Column("email_verified", sa.Boolean(), nullable=False, server_default=sa.true()),
        )
    existing_tables = set(inspector.get_table_names())
    if "auth_tokens" not in existing_tables:
        op.create_table(
        "auth_tokens",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("purpose", sa.String(length=32), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False, unique=True),
        sa.Column("expires_at", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.current_timestamp(), nullable=False),
        sa.Column("consumed_at", sa.String(length=32), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        )
    existing_indexes = {index["name"] for index in inspector.get_indexes("auth_tokens")} if "auth_tokens" in inspector.get_table_names() else set()
    if "ix_auth_tokens_user_purpose" not in existing_indexes:
        op.create_index("ix_auth_tokens_user_purpose", "auth_tokens", ["user_id", "purpose"])


def downgrade():
    inspector = sa.inspect(op.get_bind())
    existing_tables = set(inspector.get_table_names())
    if "auth_tokens" in existing_tables:
        existing_indexes = {index["name"] for index in inspector.get_indexes("auth_tokens")}
        if "ix_auth_tokens_user_purpose" in existing_indexes:
            op.drop_index("ix_auth_tokens_user_purpose", table_name="auth_tokens")
        op.drop_table("auth_tokens")
    user_columns = {column["name"] for column in inspector.get_columns("users")}
    if "email_verified" in user_columns:
        op.execute("ALTER TABLE users DROP COLUMN email_verified")
