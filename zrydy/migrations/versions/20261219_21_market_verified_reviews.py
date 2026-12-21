"""Add verified customer reviews to Market service bookings."""
from alembic import op
import sqlalchemy as sa

revision = "20261219_21"
down_revision = "20261219_20"
branch_labels = None
depends_on = None

_STATE_TABLE = "_zrydy_market_reviews_migration_state"


def upgrade():
    inspector = sa.inspect(op.get_bind())
    owns_table = not inspector.has_table("business_service_reviews")
    if owns_table:
        op.create_table(
            "business_service_reviews",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("booking_id", sa.Integer(),
                      sa.ForeignKey("business_service_bookings.id", ondelete="CASCADE"),
                      nullable=False, unique=True),
            sa.Column("listing_id", sa.Integer(),
                      sa.ForeignKey("business_listings.id", ondelete="CASCADE"), nullable=False),
            sa.Column("organisation_id", sa.Integer(),
                      sa.ForeignKey("business_organisations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("customer_id", sa.Integer(),
                      sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("rating", sa.Integer(), nullable=False),
            sa.Column("body", sa.String(2000), nullable=False, server_default=""),
            sa.Column("business_response", sa.String(2000), nullable=False, server_default=""),
            sa.Column("responded_by", sa.Integer(),
                      sa.ForeignKey("users.id", ondelete="SET NULL")),
            sa.Column("responded_at", sa.DateTime()),
            sa.Column("created_at", sa.DateTime(), nullable=False,
                      server_default=sa.func.current_timestamp()),
            sa.Column("updated_at", sa.DateTime(), nullable=False,
                      server_default=sa.func.current_timestamp()),
            sa.CheckConstraint("rating BETWEEN 1 AND 5", name="ck_market_review_rating"),
        )
        op.create_index("ix_market_reviews_listing_created", "business_service_reviews",
                        ["listing_id", "created_at"])
        op.create_index("ix_market_reviews_org_created", "business_service_reviews",
                        ["organisation_id", "created_at"])
    op.create_table(
        _STATE_TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("owns_table", sa.Boolean(), nullable=False),
    )
    op.bulk_insert(sa.table(_STATE_TABLE, sa.column("id", sa.Integer()),
                            sa.column("owns_table", sa.Boolean())),
                   [{"id": 1, "owns_table": owns_table}])


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table(_STATE_TABLE):
        return
    state = bind.execute(sa.text(
        f"SELECT owns_table FROM {_STATE_TABLE} WHERE id = 1"
    )).first()
    if state and bool(state[0]) and inspector.has_table("business_service_reviews"):
        op.drop_index("ix_market_reviews_org_created", table_name="business_service_reviews")
        op.drop_index("ix_market_reviews_listing_created", table_name="business_service_reviews")
        op.drop_table("business_service_reviews")
    op.drop_table(_STATE_TABLE)
