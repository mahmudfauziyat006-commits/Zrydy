"""Add reporting and moderation controls for verified Market reviews."""
from alembic import op
import sqlalchemy as sa

revision = "20261219_22"
down_revision = "20261219_21"
branch_labels = None
depends_on = None

_STATE_TABLE = "_zrydy_market_review_moderation_state"


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    review_columns = {column["name"] for column in inspector.get_columns("business_service_reviews")}
    added_columns = []
    if "status" not in review_columns:
        op.add_column("business_service_reviews", sa.Column(
            "status", sa.String(12), nullable=False, server_default="published"))
        op.create_check_constraint("ck_market_review_status", "business_service_reviews",
                                   "status IN ('published', 'hidden')")
        added_columns.append("status")
    if "moderation_note" not in review_columns:
        op.add_column("business_service_reviews", sa.Column(
            "moderation_note", sa.String(500), nullable=False, server_default=""))
        added_columns.append("moderation_note")
    if "moderated_by" not in review_columns:
        op.add_column("business_service_reviews", sa.Column(
            "moderated_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL")))
        added_columns.append("moderated_by")
    if "moderated_at" not in review_columns:
        op.add_column("business_service_reviews", sa.Column("moderated_at", sa.DateTime()))
        added_columns.append("moderated_at")

    owns_reports = not inspector.has_table("business_service_review_reports")
    if owns_reports:
        op.create_table(
            "business_service_review_reports",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("review_id", sa.Integer(),
                      sa.ForeignKey("business_service_reviews.id", ondelete="CASCADE"),
                      nullable=False),
            sa.Column("reporter_id", sa.Integer(),
                      sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("reason", sa.String(40), nullable=False),
            sa.Column("details", sa.String(1000), nullable=False, server_default=""),
            sa.Column("status", sa.String(12), nullable=False, server_default="open"),
            sa.Column("reviewed_by", sa.Integer(),
                      sa.ForeignKey("users.id", ondelete="SET NULL")),
            sa.Column("reviewed_at", sa.DateTime()),
            sa.Column("created_at", sa.DateTime(), nullable=False,
                      server_default=sa.func.current_timestamp()),
            sa.UniqueConstraint("review_id", "reporter_id", name="uq_market_review_reporter"),
            sa.CheckConstraint(
                "reason IN ('spam', 'abuse', 'fake', 'private_information', 'other')",
                name="ck_market_review_report_reason"),
            sa.CheckConstraint("status IN ('open', 'dismissed', 'actioned')",
                               name="ck_market_review_report_status"),
        )
        op.create_index("ix_market_review_reports_status_created",
                        "business_service_review_reports", ["status", "created_at"])

    op.create_table(
        _STATE_TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("added_columns", sa.String(200), nullable=False),
        sa.Column("owns_reports", sa.Boolean(), nullable=False),
    )
    op.bulk_insert(
        sa.table(_STATE_TABLE, sa.column("id", sa.Integer()),
                 sa.column("added_columns", sa.String(200)),
                 sa.column("owns_reports", sa.Boolean())),
        [{"id": 1, "added_columns": ",".join(added_columns),
          "owns_reports": owns_reports}],
    )


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table(_STATE_TABLE):
        return
    state = bind.execute(sa.text(
        f"SELECT added_columns, owns_reports FROM {_STATE_TABLE} WHERE id = 1"
    )).first()
    if state:
        if bool(state[1]) and inspector.has_table("business_service_review_reports"):
            op.drop_index("ix_market_review_reports_status_created",
                          table_name="business_service_review_reports")
            op.drop_table("business_service_review_reports")
        columns = [item for item in str(state[0] or "").split(",") if item]
        current = {column["name"] for column in sa.inspect(bind).get_columns(
            "business_service_reviews")}
        if "status" in columns:
            op.drop_constraint("ck_market_review_status", "business_service_reviews", type_="check")
        for column in reversed(columns):
            if column in current:
                op.drop_column("business_service_reviews", column)
    op.drop_table(_STATE_TABLE)
