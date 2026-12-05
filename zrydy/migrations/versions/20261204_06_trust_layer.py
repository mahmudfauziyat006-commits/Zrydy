"""Add exchanges, trust reviews, Time Credits, settings, and chat receipts."""

from alembic import op
import sqlalchemy as sa

revision = "20261204_06"
down_revision = "20261201_05"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    user_columns = {column["name"] for column in sa.inspect(bind).get_columns("users")}
    if "city" not in user_columns:
        op.add_column("users", sa.Column("city", sa.Text(), nullable=False, server_default=""))
    if "settings_json" not in user_columns:
        op.add_column("users", sa.Column("settings_json", sa.Text(), nullable=False, server_default="{}"))

    op.create_table(
        "exchanges",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("help_post_id", sa.Integer(), sa.ForeignKey("help_posts.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("requester_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("helper_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("initiator_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="pending"),
        sa.Column("accepted_at", sa.DateTime()),
        sa.Column("matched_at", sa.DateTime()),
        sa.Column("requester_completed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("helper_completed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("cancelled_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("cancel_reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("credit_minutes", sa.Integer(), nullable=False, server_default="30"),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
        sa.CheckConstraint("requester_id != helper_id", name="ck_exchanges_distinct_participants"),
        sa.CheckConstraint("status IN ('pending', 'accepted', 'matched', 'completed', 'cancelled')", name="ck_exchanges_status"),
        sa.CheckConstraint("credit_minutes > 0", name="ck_exchanges_positive_credit"),
        sa.UniqueConstraint("help_post_id", "requester_id", "helper_id", name="uq_exchange_help_pair"),
    )
    op.create_index("ix_exchanges_requester_status", "exchanges", ["requester_id", "status"])
    op.create_index("ix_exchanges_helper_status", "exchanges", ["helper_id", "status"])

    op.create_table(
        "trust_reviews",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("exchange_id", sa.Integer(), sa.ForeignKey("exchanges.id", ondelete="CASCADE"), nullable=False),
        sa.Column("reviewer_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("reviewee_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("rating", sa.Integer(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
        sa.CheckConstraint("reviewer_id != reviewee_id", name="ck_trust_reviews_distinct_users"),
        sa.CheckConstraint("rating BETWEEN 1 AND 5", name="ck_trust_reviews_rating"),
        sa.UniqueConstraint("exchange_id", "reviewer_id", name="uq_trust_review_per_exchange_user"),
    )
    op.create_index("ix_trust_reviews_reviewee_created", "trust_reviews", ["reviewee_id", "created_at"])

    op.create_table(
        "time_credit_accounts",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("balance", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
        sa.CheckConstraint("balance >= 0", name="ck_time_credit_nonnegative_balance"),
    )
    op.create_table(
        "time_credit_ledger",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("exchange_id", sa.Integer(), sa.ForeignKey("exchanges.id", ondelete="RESTRICT")),
        sa.Column("entry_type", sa.String(length=24), nullable=False),
        sa.Column("delta_minutes", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
        sa.CheckConstraint("delta_minutes != 0", name="ck_time_credit_nonzero_entry"),
        sa.UniqueConstraint("user_id", "exchange_id", "entry_type", name="uq_time_credit_exchange_entry"),
    )
    op.create_index(
        "uq_time_credit_opening_entry",
        "time_credit_ledger",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("entry_type = 'opening'"),
        sqlite_where=sa.text("entry_type = 'opening'"),
    )
    op.create_index("ix_time_credit_ledger_user_created", "time_credit_ledger", ["user_id", "created_at", "id"])

    op.create_table(
        "group_message_reads",
        sa.Column("group_message_id", sa.Integer(), sa.ForeignKey("group_messages.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("read_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
    )
    op.create_table(
        "chat_message_rate_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("occurred_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
    )
    op.create_index("ix_chat_rate_user_time", "chat_message_rate_events", ["user_id", "occurred_at"])
    op.create_table(
        "active_sessions",
        sa.Column("session_id", sa.String(length=64), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
        sa.Column("last_seen_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
        sa.Column("device_label", sa.String(length=160), nullable=False, server_default="Browser"),
        sa.Column("revoked_at", sa.DateTime()),
    )
    op.create_index("ix_active_sessions_user", "active_sessions", ["user_id", "revoked_at"])

    opening_balance = 60
    bind.execute(
        sa.text(
            "INSERT INTO time_credit_accounts (user_id, balance) "
            "SELECT id, :balance FROM users"
        ),
        {"balance": opening_balance},
    )
    bind.execute(
        sa.text(
            "INSERT INTO time_credit_ledger (user_id, exchange_id, entry_type, delta_minutes) "
            "SELECT id, NULL, 'opening', :balance FROM users"
        ),
        {"balance": opening_balance},
    )

    if bind.dialect.name == "sqlite":
        op.execute(
            """CREATE TRIGGER time_credit_ledger_no_update
               BEFORE UPDATE ON time_credit_ledger
               BEGIN SELECT RAISE(ABORT, 'Time Credit ledger entries are append-only'); END"""
        )
        op.execute(
            """CREATE TRIGGER time_credit_ledger_no_delete
               BEFORE DELETE ON time_credit_ledger
               WHEN EXISTS (SELECT 1 FROM users WHERE id = OLD.user_id)
               BEGIN SELECT RAISE(ABORT, 'Time Credit ledger entries are append-only'); END"""
        )
    elif bind.dialect.name == "postgresql":
        op.execute(
            """CREATE FUNCTION reject_time_credit_ledger_mutation() RETURNS trigger AS $$
               BEGIN
                 IF TG_OP = 'DELETE' AND NOT EXISTS
                    (SELECT 1 FROM users WHERE id = OLD.user_id) THEN
                   RETURN OLD;
                 END IF;
                 RAISE EXCEPTION 'Time Credit ledger entries are append-only';
               END;
               $$ LANGUAGE plpgsql"""
        )
        op.execute(
            """CREATE TRIGGER time_credit_ledger_immutable
               BEFORE UPDATE OR DELETE ON time_credit_ledger
               FOR EACH ROW EXECUTE FUNCTION reject_time_credit_ledger_mutation()"""
        )


def downgrade():
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS time_credit_ledger_no_update")
        op.execute("DROP TRIGGER IF EXISTS time_credit_ledger_no_delete")
    elif bind.dialect.name == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS time_credit_ledger_immutable ON time_credit_ledger")
        op.execute("DROP FUNCTION IF EXISTS reject_time_credit_ledger_mutation()")

    for table in (
        "active_sessions",
        "chat_message_rate_events",
        "group_message_reads",
        "time_credit_ledger",
        "time_credit_accounts",
        "trust_reviews",
        "exchanges",
    ):
        op.drop_table(table)
    user_columns = {column["name"] for column in sa.inspect(bind).get_columns("users")}
    if "settings_json" in user_columns:
        with op.batch_alter_table("users") as batch_op:
            batch_op.drop_column("settings_json")
    if "city" in user_columns:
        with op.batch_alter_table("users") as batch_op:
            batch_op.drop_column("city")
