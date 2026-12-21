"""Add customer service booking requests to Zrydy Market."""
from alembic import op
import sqlalchemy as sa

revision = "20261219_20"
down_revision = "20261219_19"
branch_labels = None
depends_on = None

_STATE_TABLE = "_zrydy_market_bookings_migration_state"


def upgrade():
    inspector = sa.inspect(op.get_bind())
    owns_table = not inspector.has_table("business_service_bookings")
    if owns_table:
        op.create_table(
            "business_service_bookings",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("listing_id", sa.Integer(),
                      sa.ForeignKey("business_listings.id", ondelete="CASCADE"), nullable=False),
            sa.Column("organisation_id", sa.Integer(),
                      sa.ForeignKey("business_organisations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("customer_id", sa.Integer(),
                      sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("requested_start_utc", sa.DateTime(), nullable=False),
            sa.Column("customer_timezone", sa.String(64), nullable=False),
            sa.Column("duration_minutes", sa.Integer(), nullable=False),
            sa.Column("customer_message", sa.String(1000), nullable=False),
            sa.Column("status", sa.String(12), nullable=False, server_default="pending"),
            sa.Column("responded_by", sa.Integer(),
                      sa.ForeignKey("users.id", ondelete="SET NULL")),
            sa.Column("responded_at", sa.DateTime()),
            sa.Column("confirmed_at", sa.DateTime()),
            sa.Column("created_at", sa.DateTime(), nullable=False,
                      server_default=sa.func.current_timestamp()),
            sa.Column("updated_at", sa.DateTime(), nullable=False,
                      server_default=sa.func.current_timestamp()),
            sa.CheckConstraint(
                "duration_minutes IN (30, 60, 90, 120)",
                name="ck_market_booking_duration",
            ),
            sa.CheckConstraint(
                "status IN ('pending', 'confirmed', 'declined', 'cancelled', 'completed')",
                name="ck_market_booking_status",
            ),
        )
        op.create_index(
            "ix_market_service_bookings_org_status_time",
            "business_service_bookings", ["organisation_id", "status", "requested_start_utc"],
        )
        op.create_index(
            "ix_market_service_bookings_customer_time",
            "business_service_bookings", ["customer_id", "requested_start_utc"],
        )
        op.create_index(
            "ix_market_service_bookings_listing_status_time",
            "business_service_bookings", ["listing_id", "status", "requested_start_utc"],
        )
    op.create_table(
        _STATE_TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("owns_table", sa.Boolean(), nullable=False),
    )
    op.bulk_insert(
        sa.table(_STATE_TABLE, sa.column("id", sa.Integer()),
                 sa.column("owns_table", sa.Boolean())),
        [{"id": 1, "owns_table": owns_table}],
    )


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table(_STATE_TABLE):
        return
    state = bind.execute(sa.text(
        f"SELECT owns_table FROM {_STATE_TABLE} WHERE id = 1"
    )).first()
    owns_table = bool(state[0]) if state else False
    if owns_table and inspector.has_table("business_service_bookings"):
        op.drop_index("ix_market_service_bookings_listing_status_time",
                      table_name="business_service_bookings")
        op.drop_index("ix_market_service_bookings_customer_time",
                      table_name="business_service_bookings")
        op.drop_index("ix_market_service_bookings_org_status_time",
                      table_name="business_service_bookings")
        op.drop_table("business_service_bookings")
    op.drop_table(_STATE_TABLE)
