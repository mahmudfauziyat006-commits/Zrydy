"""Add business listings and private customer enquiries."""
from alembic import op
import sqlalchemy as sa

revision = "20261219_09"
down_revision = "20261219_08"
branch_labels = None
depends_on = None

_STATE_TABLE = "_zrydy_market_migration_state"


def _create_listings():
    op.create_table(
        "business_listings",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("organisation_id", sa.Integer(), sa.ForeignKey("business_organisations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("title", sa.String(160), nullable=False),
        sa.Column("slug", sa.String(160), nullable=False),
        sa.Column("listing_type", sa.String(12), nullable=False),
        sa.Column("category", sa.String(80), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("price_type", sa.String(16), nullable=False),
        sa.Column("price_amount", sa.Numeric(14, 2)),
        sa.Column("price_currency", sa.String(3)),
        sa.Column("country_code", sa.String(2)),
        sa.Column("city", sa.String(100)),
        sa.Column("status", sa.String(12), nullable=False, server_default="draft"),
        sa.Column("published_at", sa.DateTime()),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
        sa.UniqueConstraint("organisation_id", "slug", name="uq_business_listings_org_slug"),
        sa.CheckConstraint("listing_type IN ('product', 'service')", name="ck_business_listings_type"),
        sa.CheckConstraint("price_type IN ('fixed', 'from', 'quote', 'negotiable', 'free')", name="ck_business_listings_price_type"),
        sa.CheckConstraint("status IN ('draft', 'published', 'archived')", name="ck_business_listings_status"),
    )
    op.create_index("ix_business_listings_org_status", "business_listings", ["organisation_id", "status", "updated_at"])
    op.create_index("ix_business_listings_public", "business_listings", ["status", "published_at"])


def _create_inquiries():
    op.create_table(
        "business_inquiries",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("listing_id", sa.Integer(), sa.ForeignKey("business_listings.id", ondelete="CASCADE"), nullable=False),
        sa.Column("organisation_id", sa.Integer(), sa.ForeignKey("business_organisations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("sender_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="open"),
        sa.Column("business_response", sa.Text(), nullable=False, server_default=""),
        sa.Column("quote_amount", sa.Numeric(14, 2)),
        sa.Column("quote_currency", sa.String(3)),
        sa.Column("responded_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("responded_at", sa.DateTime()),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
        sa.CheckConstraint("status IN ('open', 'responded', 'closed')", name="ck_business_inquiries_status"),
    )
    op.create_index("ix_business_inquiries_org_status", "business_inquiries", ["organisation_id", "status", "created_at"])
    op.create_index("ix_business_inquiries_sender", "business_inquiries", ["sender_user_id", "created_at"])


def upgrade():
    inspector = sa.inspect(op.get_bind())
    owns_listings = not inspector.has_table("business_listings")
    owns_inquiries = not inspector.has_table("business_inquiries")
    if owns_listings:
        _create_listings()
    if owns_inquiries:
        _create_inquiries()
    op.create_table(
        _STATE_TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("owns_listings", sa.Boolean(), nullable=False),
        sa.Column("owns_inquiries", sa.Boolean(), nullable=False),
    )
    op.bulk_insert(
        sa.table(_STATE_TABLE, sa.column("id", sa.Integer()),
                 sa.column("owns_listings", sa.Boolean()), sa.column("owns_inquiries", sa.Boolean())),
        [{"id": 1, "owns_listings": owns_listings, "owns_inquiries": owns_inquiries}],
    )


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table(_STATE_TABLE):
        return
    state = bind.execute(sa.text(f"SELECT owns_listings, owns_inquiries FROM {_STATE_TABLE} WHERE id = 1")).first()
    owns_listings, owns_inquiries = (bool(state[0]), bool(state[1])) if state else (False, False)
    if owns_inquiries and inspector.has_table("business_inquiries"):
        op.drop_index("ix_business_inquiries_sender", table_name="business_inquiries")
        op.drop_index("ix_business_inquiries_org_status", table_name="business_inquiries")
        op.drop_table("business_inquiries")
    if owns_listings and inspector.has_table("business_listings"):
        op.drop_index("ix_business_listings_public", table_name="business_listings")
        op.drop_index("ix_business_listings_org_status", table_name="business_listings")
        op.drop_table("business_listings")
    op.drop_table(_STATE_TABLE)
