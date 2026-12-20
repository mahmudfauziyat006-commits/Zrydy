"""Add public Market listing image galleries."""
from alembic import op
import sqlalchemy as sa

revision = "20261219_19"
down_revision = "20261219_18"
branch_labels = None
depends_on = None

_STATE_TABLE = "_zrydy_market_gallery_migration_state"


def upgrade():
    inspector = sa.inspect(op.get_bind())
    owns_table = not inspector.has_table("business_listing_images")
    if owns_table:
        op.create_table(
            "business_listing_images",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("listing_id", sa.Integer(),
                      sa.ForeignKey("business_listings.id", ondelete="CASCADE"),
                      nullable=False),
            sa.Column("organisation_id", sa.Integer(),
                      sa.ForeignKey("business_organisations.id", ondelete="CASCADE"),
                      nullable=False),
            sa.Column("uploaded_by", sa.Integer(),
                      sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("storage_key", sa.String(500), nullable=False, unique=True),
            sa.Column("original_filename", sa.String(180), nullable=False),
            sa.Column("mime_type", sa.String(100), nullable=False),
            sa.Column("size_bytes", sa.Integer(), nullable=False),
            sa.Column("alt_text", sa.String(250), nullable=False, server_default=""),
            sa.Column("is_cover", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(), nullable=False,
                      server_default=sa.func.current_timestamp()),
            sa.CheckConstraint(
                "size_bytes > 0 AND size_bytes <= 8388608",
                name="ck_business_listing_image_size",
            ),
        )
        op.create_index(
            "ix_business_listing_images_gallery",
            "business_listing_images",
            ["listing_id", "is_cover", "sort_order", "id"],
        )
        op.create_index(
            "ix_business_listing_images_org",
            "business_listing_images",
            ["organisation_id", "listing_id"],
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
    if owns_table and inspector.has_table("business_listing_images"):
        op.drop_index("ix_business_listing_images_org", table_name="business_listing_images")
        op.drop_index("ix_business_listing_images_gallery", table_name="business_listing_images")
        op.drop_table("business_listing_images")
    op.drop_table(_STATE_TABLE)
