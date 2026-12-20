"""Persist business Property viewing calendars and blackout periods."""
from alembic import op
import sqlalchemy as sa

revision = "20261219_16"
down_revision = "20261219_15"
branch_labels = None
depends_on = None

_STATE_TABLE = "_zrydy_property_availability_migration_state"


def upgrade():
    inspector = sa.inspect(op.get_bind())
    owns_availability = not inspector.has_table("property_viewing_availability")
    owns_blackouts = not inspector.has_table("property_viewing_blackouts")
    if owns_availability:
        op.create_table(
            "property_viewing_availability",
            sa.Column("organisation_id", sa.Integer(),
                      sa.ForeignKey("business_organisations.id", ondelete="CASCADE"),
                      primary_key=True),
            sa.Column("rules_json", sa.Text(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False,
                      server_default=sa.func.current_timestamp()),
        )
    if owns_blackouts:
        op.create_table(
            "property_viewing_blackouts",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("organisation_id", sa.Integer(),
                      sa.ForeignKey("business_organisations.id", ondelete="CASCADE"),
                      nullable=False),
            sa.Column("start_date", sa.String(10), nullable=False),
            sa.Column("end_date", sa.String(10), nullable=False),
            sa.Column("reason", sa.String(160), nullable=False, server_default=""),
            sa.Column("created_at", sa.DateTime(), nullable=False,
                      server_default=sa.func.current_timestamp()),
            sa.CheckConstraint("end_date >= start_date",
                               name="ck_property_viewing_blackout_dates"),
        )
        op.create_index(
            "ix_property_viewing_blackouts_org_dates",
            "property_viewing_blackouts", ["organisation_id", "start_date", "end_date"],
        )
    op.create_table(
        _STATE_TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("owns_availability", sa.Boolean(), nullable=False),
        sa.Column("owns_blackouts", sa.Boolean(), nullable=False),
    )
    op.bulk_insert(
        sa.table(_STATE_TABLE, sa.column("id", sa.Integer()),
                 sa.column("owns_availability", sa.Boolean()),
                 sa.column("owns_blackouts", sa.Boolean())),
        [{"id": 1, "owns_availability": owns_availability,
          "owns_blackouts": owns_blackouts}],
    )


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table(_STATE_TABLE):
        return
    state = bind.execute(sa.text(
        f"SELECT owns_availability, owns_blackouts FROM {_STATE_TABLE} WHERE id = 1"
    )).first()
    owns_availability, owns_blackouts = (
        tuple(bool(value) for value in state) if state else (False, False)
    )
    if owns_blackouts and inspector.has_table("property_viewing_blackouts"):
        op.drop_index("ix_property_viewing_blackouts_org_dates",
                      table_name="property_viewing_blackouts")
        op.drop_table("property_viewing_blackouts")
    if owns_availability and inspector.has_table("property_viewing_availability"):
        op.drop_table("property_viewing_availability")
    op.drop_table(_STATE_TABLE)
