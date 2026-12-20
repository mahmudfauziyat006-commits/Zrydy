"""Add property listings and private viewing requests."""
from alembic import op
import sqlalchemy as sa

revision = "20261219_12"
down_revision = "20261219_11"
branch_labels = None
depends_on = None

_STATE_TABLE = "_zrydy_property_migration_state"


def upgrade():
    inspector = sa.inspect(op.get_bind())
    owns_listings = not inspector.has_table("property_listings")
    owns_viewings = not inspector.has_table("property_viewing_requests")
    if owns_listings:
        op.create_table(
            "property_listings",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("organisation_id", sa.Integer(), sa.ForeignKey("business_organisations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("title", sa.String(160), nullable=False),
            sa.Column("slug", sa.String(160), nullable=False),
            sa.Column("transaction_type", sa.String(12), nullable=False),
            sa.Column("property_type", sa.String(16), nullable=False),
            sa.Column("description", sa.Text(), nullable=False),
            sa.Column("country_code", sa.String(2)),
            sa.Column("region", sa.String(120)),
            sa.Column("city", sa.String(100)),
            sa.Column("neighborhood", sa.String(120)),
            sa.Column("bedrooms", sa.Integer()),
            sa.Column("bathrooms", sa.Integer()),
            sa.Column("parking_spaces", sa.Integer()),
            sa.Column("area_value", sa.Numeric(14, 2)),
            sa.Column("area_unit", sa.String(12)),
            sa.Column("price_amount", sa.Numeric(14, 2), nullable=False),
            sa.Column("price_currency", sa.String(3), nullable=False),
            sa.Column("price_period", sa.String(12), nullable=False),
            sa.Column("status", sa.String(12), nullable=False, server_default="draft"),
            sa.Column("verification_status", sa.String(12), nullable=False, server_default="unverified"),
            sa.Column("published_at", sa.DateTime()),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
            sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
            sa.UniqueConstraint("organisation_id", "slug", name="uq_property_listings_org_slug"),
            sa.CheckConstraint("transaction_type IN ('sale','rent','shortlet')", name="ck_property_transaction_type"),
            sa.CheckConstraint("property_type IN ('house','apartment','land','commercial','office','warehouse','other')", name="ck_property_type"),
            sa.CheckConstraint("status IN ('draft','published','archived')", name="ck_property_status"),
            sa.CheckConstraint("verification_status IN ('unverified','pending','verified','rejected')", name="ck_property_verification_status"),
            sa.CheckConstraint("price_amount >= 0", name="ck_property_price_nonnegative"),
            sa.CheckConstraint("price_period IN ('one_time','monthly','weekly','nightly')", name="ck_property_price_period"),
            sa.CheckConstraint("area_value IS NULL OR area_value > 0", name="ck_property_area"),
            sa.CheckConstraint("area_unit IS NULL OR area_unit IN ('sqm','sqft','acres','hectares')", name="ck_property_area_unit"),
            sa.CheckConstraint("bedrooms IS NULL OR bedrooms BETWEEN 0 AND 100", name="ck_property_bedrooms"),
            sa.CheckConstraint("bathrooms IS NULL OR bathrooms BETWEEN 0 AND 100", name="ck_property_bathrooms"),
            sa.CheckConstraint("parking_spaces IS NULL OR parking_spaces BETWEEN 0 AND 500", name="ck_property_parking"),
        )
        op.create_index("ix_property_listings_public", "property_listings", ["status", "published_at"])
        op.create_index("ix_property_listings_location", "property_listings", ["country_code", "city", "transaction_type", "property_type"])
        op.create_index("ix_property_listings_org_status", "property_listings", ["organisation_id", "status", "updated_at"])
    if owns_viewings:
        op.create_table(
            "property_viewing_requests",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("property_id", sa.Integer(), sa.ForeignKey("property_listings.id", ondelete="CASCADE"), nullable=False),
            sa.Column("organisation_id", sa.Integer(), sa.ForeignKey("business_organisations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("requester_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("preferred_at_utc", sa.String(40), nullable=False),
            sa.Column("timezone", sa.String(80), nullable=False),
            sa.Column("message", sa.Text(), nullable=False, server_default=""),
            sa.Column("status", sa.String(12), nullable=False, server_default="requested"),
            sa.Column("business_response", sa.Text(), nullable=False, server_default=""),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
            sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
            sa.CheckConstraint("status IN ('requested','confirmed','declined','cancelled','completed')", name="ck_property_viewing_status"),
        )
        op.create_index("ix_property_viewings_org_status", "property_viewing_requests", ["organisation_id", "status", "preferred_at_utc"])
        op.create_index("ix_property_viewings_requester", "property_viewing_requests", ["requester_user_id", "created_at"])
    op.create_table(
        _STATE_TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("owns_listings", sa.Boolean(), nullable=False),
        sa.Column("owns_viewings", sa.Boolean(), nullable=False),
    )
    op.bulk_insert(
        sa.table(_STATE_TABLE, sa.column("id", sa.Integer()),
                 sa.column("owns_listings", sa.Boolean()), sa.column("owns_viewings", sa.Boolean())),
        [{"id": 1, "owns_listings": owns_listings, "owns_viewings": owns_viewings}],
    )


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table(_STATE_TABLE):
        return
    state = bind.execute(sa.text(
        f"SELECT owns_listings, owns_viewings FROM {_STATE_TABLE} WHERE id = 1"
    )).first()
    owns_listings, owns_viewings = (
        tuple(bool(value) for value in state) if state else (False, False)
    )
    if owns_viewings and inspector.has_table("property_viewing_requests"):
        op.drop_index("ix_property_viewings_requester", table_name="property_viewing_requests")
        op.drop_index("ix_property_viewings_org_status", table_name="property_viewing_requests")
        op.drop_table("property_viewing_requests")
    if owns_listings and inspector.has_table("property_listings"):
        op.drop_index("ix_property_listings_org_status", table_name="property_listings")
        op.drop_index("ix_property_listings_location", table_name="property_listings")
        op.drop_index("ix_property_listings_public", table_name="property_listings")
        op.drop_table("property_listings")
    op.drop_table(_STATE_TABLE)
