"""Add Property photo galleries and approximate map coordinates."""
from alembic import op
import sqlalchemy as sa

revision = "20261219_14"
down_revision = "20261219_13"
branch_labels = None
depends_on = None

_STATE_TABLE = "_zrydy_property_gallery_migration_state"


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_columns = {column["name"] for column in inspector.get_columns("property_listings")}
    owns_latitude = "latitude" not in existing_columns
    owns_longitude = "longitude" not in existing_columns
    if owns_latitude:
        op.add_column("property_listings", sa.Column("latitude", sa.Numeric(9, 3)))
    if owns_longitude:
        op.add_column("property_listings", sa.Column("longitude", sa.Numeric(9, 3)))
    owns_images = not inspector.has_table("property_images")
    if owns_images:
        op.create_table(
            "property_images",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("property_id", sa.Integer(), sa.ForeignKey("property_listings.id", ondelete="CASCADE"), nullable=False),
            sa.Column("organisation_id", sa.Integer(), sa.ForeignKey("business_organisations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("uploaded_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("storage_key", sa.String(500), nullable=False, unique=True),
            sa.Column("original_filename", sa.String(180), nullable=False),
            sa.Column("mime_type", sa.String(100), nullable=False),
            sa.Column("size_bytes", sa.Integer(), nullable=False),
            sa.Column("alt_text", sa.String(250), nullable=False, server_default=""),
            sa.Column("is_cover", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
            sa.CheckConstraint("size_bytes > 0 AND size_bytes <= 8388608", name="ck_property_image_size"),
            sa.CheckConstraint("is_cover IN (0,1)", name="ck_property_image_cover"),
        )
        op.create_index("ix_property_images_gallery", "property_images", ["property_id", "is_cover", "sort_order", "id"])
    op.create_table(
        _STATE_TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("owns_latitude", sa.Boolean(), nullable=False),
        sa.Column("owns_longitude", sa.Boolean(), nullable=False),
        sa.Column("owns_images", sa.Boolean(), nullable=False),
    )
    op.bulk_insert(
        sa.table(
            _STATE_TABLE, sa.column("id", sa.Integer()),
            sa.column("owns_latitude", sa.Boolean()),
            sa.column("owns_longitude", sa.Boolean()),
            sa.column("owns_images", sa.Boolean()),
        ),
        [{"id": 1, "owns_latitude": owns_latitude,
          "owns_longitude": owns_longitude, "owns_images": owns_images}],
    )


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table(_STATE_TABLE):
        return
    state = bind.execute(sa.text(
        f"SELECT owns_latitude, owns_longitude, owns_images FROM {_STATE_TABLE} WHERE id = 1"
    )).first()
    owns_latitude, owns_longitude, owns_images = (
        tuple(bool(value) for value in state) if state else (False, False, False)
    )
    if owns_images and inspector.has_table("property_images"):
        op.drop_index("ix_property_images_gallery", table_name="property_images")
        op.drop_table("property_images")
    if owns_longitude and inspector.has_table("property_listings"):
        op.drop_column("property_listings", "longitude")
    if owns_latitude and inspector.has_table("property_listings"):
        op.drop_column("property_listings", "latitude")
    op.drop_table(_STATE_TABLE)
