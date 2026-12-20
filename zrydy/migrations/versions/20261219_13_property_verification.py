"""Add private property evidence submissions and reviewer audit history."""
from alembic import op
import sqlalchemy as sa

revision = "20261219_13"
down_revision = "20261219_12"
branch_labels = None
depends_on = None

_STATE_TABLE = "_zrydy_property_verification_migration_state"


def upgrade():
    inspector = sa.inspect(op.get_bind())
    owns_evidence = not inspector.has_table("property_verification_evidence")
    owns_events = not inspector.has_table("property_verification_events")
    if owns_evidence:
        op.create_table(
            "property_verification_evidence",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("property_id", sa.Integer(), sa.ForeignKey("property_listings.id", ondelete="CASCADE"), nullable=False),
            sa.Column("organisation_id", sa.Integer(), sa.ForeignKey("business_organisations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("submitted_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("evidence_type", sa.String(32), nullable=False),
            sa.Column("storage_key", sa.String(500), nullable=False, unique=True),
            sa.Column("original_filename", sa.String(180), nullable=False),
            sa.Column("mime_type", sa.String(100), nullable=False),
            sa.Column("size_bytes", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
            sa.CheckConstraint("evidence_type IN ('ownership_document','agent_authority','identity_document','business_registration','other')", name="ck_property_evidence_type"),
            sa.CheckConstraint("size_bytes > 0 AND size_bytes <= 15728640", name="ck_property_evidence_size"),
        )
        op.create_index("ix_property_evidence_listing", "property_verification_evidence", ["property_id", "created_at"])
    if owns_events:
        op.create_table(
            "property_verification_events",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("property_id", sa.Integer(), sa.ForeignKey("property_listings.id", ondelete="CASCADE"), nullable=False),
            sa.Column("organisation_id", sa.Integer(), sa.ForeignKey("business_organisations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("actor_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL")),
            sa.Column("action", sa.String(32), nullable=False),
            sa.Column("previous_status", sa.String(12), nullable=False),
            sa.Column("new_status", sa.String(12), nullable=False),
            sa.Column("reason", sa.String(1000), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
            sa.CheckConstraint("action IN ('evidence_submitted','review_decision')", name="ck_property_verification_event_action"),
        )
        op.create_index("ix_property_verification_events_listing", "property_verification_events", ["property_id", "created_at"])
        op.create_index("ix_property_verification_events_org", "property_verification_events", ["organisation_id", "created_at"])
    op.create_table(
        _STATE_TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("owns_evidence", sa.Boolean(), nullable=False),
        sa.Column("owns_events", sa.Boolean(), nullable=False),
    )
    op.bulk_insert(
        sa.table(_STATE_TABLE, sa.column("id", sa.Integer()),
                 sa.column("owns_evidence", sa.Boolean()), sa.column("owns_events", sa.Boolean())),
        [{"id": 1, "owns_evidence": owns_evidence, "owns_events": owns_events}],
    )


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table(_STATE_TABLE):
        return
    state = bind.execute(sa.text(
        f"SELECT owns_evidence, owns_events FROM {_STATE_TABLE} WHERE id = 1"
    )).first()
    owns_evidence, owns_events = tuple(bool(value) for value in state) if state else (False, False)
    if owns_events and inspector.has_table("property_verification_events"):
        op.drop_index("ix_property_verification_events_org", table_name="property_verification_events")
        op.drop_index("ix_property_verification_events_listing", table_name="property_verification_events")
        op.drop_table("property_verification_events")
    if owns_evidence and inspector.has_table("property_verification_evidence"):
        op.drop_index("ix_property_evidence_listing", table_name="property_verification_evidence")
        op.drop_table("property_verification_evidence")
    op.drop_table(_STATE_TABLE)
