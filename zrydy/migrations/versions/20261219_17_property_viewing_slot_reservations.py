"""Add unique claims for customer-selected Property viewing slots."""
from alembic import op
import sqlalchemy as sa

revision = "20261219_17"
down_revision = "20261219_16"
branch_labels = None
depends_on = None

_STATE_TABLE = "_zrydy_property_slot_claim_migration_state"


def upgrade():
    inspector = sa.inspect(op.get_bind())
    owns_table = not inspector.has_table("property_viewing_slot_reservations")
    if owns_table:
        op.create_table(
            "property_viewing_slot_reservations",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("property_id", sa.Integer(),
                      sa.ForeignKey("property_listings.id", ondelete="CASCADE"),
                      nullable=False),
            sa.Column("starts_at_utc", sa.String(40), nullable=False),
            sa.Column("viewing_request_id", sa.Integer(),
                      sa.ForeignKey("property_viewing_requests.id", ondelete="CASCADE"),
                      nullable=False, unique=True),
            sa.Column("slot_minutes", sa.Integer(), nullable=False, server_default="30"),
            sa.Column("created_at", sa.DateTime(), nullable=False,
                      server_default=sa.func.current_timestamp()),
            sa.UniqueConstraint("property_id", "starts_at_utc",
                                name="uq_property_viewing_slot_claim"),
        )
        op.create_index(
            "ix_property_viewing_slot_reservations_time",
            "property_viewing_slot_reservations", ["starts_at_utc"],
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
    if owns_table and inspector.has_table("property_viewing_slot_reservations"):
        op.drop_index("ix_property_viewing_slot_reservations_time",
                      table_name="property_viewing_slot_reservations")
        op.drop_table("property_viewing_slot_reservations")
    op.drop_table(_STATE_TABLE)
