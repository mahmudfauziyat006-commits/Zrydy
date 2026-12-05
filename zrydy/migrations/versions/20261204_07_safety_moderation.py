"""Add reports, moderation queue/audit, safety screening, and meeting plan shares."""

from alembic import op
import sqlalchemy as sa

revision = "20261204_07"
down_revision = "20261204_06"
branch_labels = None
depends_on = None


def _columns(bind, table):
    return {column["name"] for column in sa.inspect(bind).get_columns(table)}


def upgrade():
    bind = op.get_bind()
    if "is_banned" not in _columns(bind, "users"):
        op.add_column(
            "users",
            sa.Column("is_banned", sa.Boolean(), nullable=False, server_default=sa.false()),
        )
    if "created_at" not in _columns(bind, "users"):
        op.add_column("users", sa.Column("created_at", sa.DateTime(), nullable=True))
    bind.execute(sa.text("UPDATE users SET created_at = :old WHERE created_at IS NULL"), {"old": "2000-01-01"})

    op.create_table(
        "content_submissions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("content_type", sa.String(length=16), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("ip_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
    )
    op.create_index("ix_content_submissions_user_time", "content_submissions", ["user_id", "created_at"])
    op.create_index("ix_content_submissions_ip_time", "content_submissions", ["ip_hash", "created_at"])
    op.create_index("ix_content_submissions_hash_time", "content_submissions", ["content_hash", "created_at"])

    op.create_table(
        "moderation_queue",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("source_type", sa.String(length=16), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(length=80), nullable=False),
        sa.Column("details", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="open"),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
        sa.Column("reviewed_at", sa.DateTime()),
        sa.UniqueConstraint("source_type", "source_id", "reason", name="uq_moderation_flag_source_reason"),
    )
    op.create_index("ix_moderation_queue_status_created", "moderation_queue", ["status", "created_at"])

    op.create_table(
        "moderation_audit_log",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("moderator_id", sa.Integer()),
        sa.Column("moderator_username", sa.String(length=80), nullable=False),
        sa.Column("report_id", sa.Integer()),
        sa.Column("target_type", sa.String(length=16), nullable=False),
        sa.Column("target_id", sa.Integer(), nullable=False),
        sa.Column("action", sa.String(length=24), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
    )
    op.create_index("ix_moderation_audit_target", "moderation_audit_log", ["target_type", "target_id", "created_at"])

    op.create_table(
        "meeting_plan_shares",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("exchange_id", sa.Integer(), sa.ForeignKey("exchanges.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("trusted_contact", sa.String(length=200), nullable=False),
        sa.Column("recipient_email", sa.String(length=254), nullable=False),
        sa.Column("meeting_time", sa.String(length=80), nullable=False),
        sa.Column("meeting_place", sa.String(length=160), nullable=False),
        sa.Column("delivery_status", sa.String(length=16), nullable=False, server_default="queued"),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
    )
    op.create_index("ix_meeting_plan_shares_exchange", "meeting_plan_shares", ["exchange_id", "created_at"])

    if bind.dialect.name == "sqlite":
        op.execute(
            """CREATE TRIGGER moderation_audit_no_update
               BEFORE UPDATE ON moderation_audit_log
               BEGIN SELECT RAISE(ABORT, 'Moderation audit records are immutable'); END"""
        )
        op.execute(
            """CREATE TRIGGER moderation_audit_no_delete
               BEFORE DELETE ON moderation_audit_log
               BEGIN SELECT RAISE(ABORT, 'Moderation audit records are immutable'); END"""
        )
    elif bind.dialect.name == "postgresql":
        op.execute(
            """CREATE FUNCTION reject_moderation_audit_mutation() RETURNS trigger AS $$
               BEGIN RAISE EXCEPTION 'Moderation audit records are immutable'; END;
               $$ LANGUAGE plpgsql"""
        )
        op.execute(
            """CREATE TRIGGER moderation_audit_immutable
               BEFORE UPDATE OR DELETE ON moderation_audit_log
               FOR EACH ROW EXECUTE FUNCTION reject_moderation_audit_mutation()"""
        )


def downgrade():
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS moderation_audit_no_update")
        op.execute("DROP TRIGGER IF EXISTS moderation_audit_no_delete")
    elif bind.dialect.name == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS moderation_audit_immutable ON moderation_audit_log")
        op.execute("DROP FUNCTION IF EXISTS reject_moderation_audit_mutation()")
    for table in (
        "meeting_plan_shares",
        "moderation_audit_log",
        "moderation_queue",
        "content_submissions",
    ):
        op.drop_table(table)
    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_column("is_banned")
        batch_op.drop_column("created_at")
