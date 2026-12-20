"""Add customer-approved Property viewing reschedule proposals."""
from alembic import op
import sqlalchemy as sa

revision = "20261219_18"
down_revision = "20261219_17"
branch_labels = None
depends_on = None

_STATE_TABLE = "_zrydy_property_reschedule_migration_state"


def upgrade():
    inspector = sa.inspect(op.get_bind())
    owns_table = not inspector.has_table("property_viewing_reschedule_proposals")
    if owns_table:
        op.create_table(
            "property_viewing_reschedule_proposals",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("viewing_request_id", sa.Integer(),
                      sa.ForeignKey("property_viewing_requests.id", ondelete="CASCADE"),
                      nullable=False),
            sa.Column("property_id", sa.Integer(),
                      sa.ForeignKey("property_listings.id", ondelete="CASCADE"),
                      nullable=False),
            sa.Column("proposed_at_utc", sa.String(40), nullable=False),
            sa.Column("timezone", sa.String(80), nullable=False),
            sa.Column("slot_minutes", sa.Integer(), nullable=False),
            sa.Column("proposed_by_user_id", sa.Integer(),
                      sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("message", sa.Text(), nullable=False, server_default=""),
            sa.Column("status", sa.String(12), nullable=False, server_default="pending"),
            sa.Column("created_at", sa.DateTime(), nullable=False,
                      server_default=sa.func.current_timestamp()),
            sa.Column("responded_at", sa.DateTime(), nullable=True),
            sa.CheckConstraint(
                "slot_minutes IN (15,30,45,60,90,120)",
                name="ck_property_reschedule_slot_minutes",
            ),
            sa.CheckConstraint(
                "status IN ('pending','accepted','declined','cancelled')",
                name="ck_property_reschedule_status",
            ),
        )
        op.create_index(
            "ix_property_reschedule_viewing_status",
            "property_viewing_reschedule_proposals",
            ["viewing_request_id", "status"],
        )
        op.create_index(
            "ux_property_reschedule_pending_viewing",
            "property_viewing_reschedule_proposals",
            ["viewing_request_id"],
            unique=True,
            postgresql_where=sa.text("status = 'pending'"),
            sqlite_where=sa.text("status = 'pending'"),
        )
        op.create_index(
            "ux_property_reschedule_pending_slot",
            "property_viewing_reschedule_proposals",
            ["property_id", "proposed_at_utc"],
            unique=True,
            postgresql_where=sa.text("status = 'pending'"),
            sqlite_where=sa.text("status = 'pending'"),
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
    if owns_table and inspector.has_table("property_viewing_reschedule_proposals"):
        op.drop_index("ux_property_reschedule_pending_slot",
                      table_name="property_viewing_reschedule_proposals")
        op.drop_index("ux_property_reschedule_pending_viewing",
                      table_name="property_viewing_reschedule_proposals")
        op.drop_index("ix_property_reschedule_viewing_status",
                      table_name="property_viewing_reschedule_proposals")
        op.drop_table("property_viewing_reschedule_proposals")
    op.drop_table(_STATE_TABLE)
