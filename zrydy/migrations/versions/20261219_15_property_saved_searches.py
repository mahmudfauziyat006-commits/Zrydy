"""Add saved Property searches and duplicate-safe listing alert records."""
from alembic import op
import sqlalchemy as sa

revision = "20261219_15"
down_revision = "20261219_14"
branch_labels = None
depends_on = None

_STATE_TABLE = "_zrydy_property_searches_migration_state"


def upgrade():
    inspector = sa.inspect(op.get_bind())
    owns_searches = not inspector.has_table("property_saved_searches")
    owns_events = not inspector.has_table("property_search_alert_events")
    if owns_searches:
        op.create_table(
            "property_saved_searches",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("name", sa.String(80), nullable=False),
            sa.Column("search_text", sa.String(100), nullable=False, server_default=""),
            sa.Column("transaction_type", sa.String(12), nullable=False, server_default=""),
            sa.Column("property_type", sa.String(16), nullable=False, server_default=""),
            sa.Column("country_code", sa.String(2), nullable=False, server_default=""),
            sa.Column("city", sa.String(100), nullable=False, server_default=""),
            sa.Column("min_price", sa.Numeric(14, 2)),
            sa.Column("max_price", sa.Numeric(14, 2)),
            sa.Column("price_currency", sa.String(3), nullable=False, server_default=""),
            sa.Column("alert_enabled", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
            sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
            sa.CheckConstraint("alert_enabled IN (0,1)", name="ck_property_saved_search_alert_enabled"),
        )
        op.create_index("ix_property_saved_searches_user", "property_saved_searches", ["user_id", "created_at"])
        op.create_index("ix_property_saved_searches_alerts", "property_saved_searches", ["alert_enabled", "id"])
    if owns_events:
        op.create_table(
            "property_search_alert_events",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("saved_search_id", sa.Integer(), sa.ForeignKey("property_saved_searches.id", ondelete="CASCADE"), nullable=False),
            sa.Column("property_id", sa.Integer(), sa.ForeignKey("property_listings.id", ondelete="CASCADE"), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
            sa.UniqueConstraint("saved_search_id", "property_id", name="uq_property_search_alert_event"),
        )
        op.create_index("ix_property_search_alert_events_property", "property_search_alert_events", ["property_id", "created_at"])
    op.create_table(
        _STATE_TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("owns_searches", sa.Boolean(), nullable=False),
        sa.Column("owns_events", sa.Boolean(), nullable=False),
    )
    op.bulk_insert(
        sa.table(_STATE_TABLE, sa.column("id", sa.Integer()),
                 sa.column("owns_searches", sa.Boolean()), sa.column("owns_events", sa.Boolean())),
        [{"id": 1, "owns_searches": owns_searches, "owns_events": owns_events}],
    )


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table(_STATE_TABLE):
        return
    state = bind.execute(sa.text(
        f"SELECT owns_searches, owns_events FROM {_STATE_TABLE} WHERE id = 1"
    )).first()
    owns_searches, owns_events = tuple(bool(value) for value in state) if state else (False, False)
    if owns_events and inspector.has_table("property_search_alert_events"):
        op.drop_index("ix_property_search_alert_events_property", table_name="property_search_alert_events")
        op.drop_table("property_search_alert_events")
    if owns_searches and inspector.has_table("property_saved_searches"):
        op.drop_index("ix_property_saved_searches_alerts", table_name="property_saved_searches")
        op.drop_index("ix_property_saved_searches_user", table_name="property_saved_searches")
        op.drop_table("property_saved_searches")
    op.drop_table(_STATE_TABLE)
