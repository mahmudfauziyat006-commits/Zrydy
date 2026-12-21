"""Add Market review reporting and moderation."""
from alembic import op
import sqlalchemy as sa

revision = "20261219_22"
down_revision = "20261219_21"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {column["name"] for column in inspector.get_columns("business_service_reviews")}
    if "moderation_status" not in columns:
        op.add_column(
            "business_service_reviews",
            sa.Column("moderation_status", sa.String(12), nullable=False,
                      server_default="published"),
        )
    if not inspector.has_table("business_service_review_reports"):
        op.create_table(
            "business_service_review_reports",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("review_id", sa.Integer(),
                      sa.ForeignKey("business_service_reviews.id", ondelete="CASCADE"),
                      nullable=False),
            sa.Column("reporter_id", sa.Integer(),
                      sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("reason", sa.String(32), nullable=False),
            sa.Column("details", sa.String(1000), nullable=False, server_default=""),
            sa.Column("status", sa.String(12), nullable=False, server_default="open"),
            sa.Column("resolved_by", sa.Integer(),
                      sa.ForeignKey("users.id", ondelete="SET NULL")),
            sa.Column("resolved_at", sa.DateTime()),
            sa.Column("created_at", sa.DateTime(), nullable=False,
                      server_default=sa.func.current_timestamp()),
            sa.UniqueConstraint("review_id", "reporter_id", name="uq_market_review_reporter"),
            sa.CheckConstraint("status IN ('open', 'resolved')", name="ck_market_review_report_status"),
        )
        op.create_index(
            "ix_market_review_reports_status", "business_service_review_reports",
            ["status", "created_at"],
        )


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if inspector.has_table("business_service_review_reports"):
        op.drop_index("ix_market_review_reports_status",
                      table_name="business_service_review_reports")
        op.drop_table("business_service_review_reports")
    columns = {column["name"] for column in inspector.get_columns("business_service_reviews")}
    if "moderation_status" in columns:
        op.drop_column("business_service_reviews", "moderation_status")
