"""Add shared business profiles and organisation team memberships."""

from alembic import op
import sqlalchemy as sa

revision = "20261219_08"
down_revision = "20261204_07"
branch_labels = None
depends_on = None

_STATE_TABLE = "_zrydy_business_profiles_migration_state"


def _create_invitations():
    op.create_table(
        "business_invitations",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("organisation_id", sa.Integer(), sa.ForeignKey("business_organisations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("invited_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("accepted_at", sa.DateTime()),
        sa.Column("revoked_at", sa.DateTime()),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
        sa.UniqueConstraint("token_hash", name="uq_business_invitations_token_hash"),
        sa.CheckConstraint("role IN ('admin', 'editor', 'analyst')", name="ck_business_invitations_role"),
    )
    op.create_index("ix_business_invitations_org_email", "business_invitations", ["organisation_id", "email"])
    op.create_index("ix_business_invitations_expiry", "business_invitations", ["expires_at"])


def _create_core_tables():
    op.create_table(
        "business_organisations",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("slug", sa.String(length=80), nullable=False),
        sa.Column("business_type", sa.String(length=40), nullable=False, server_default="business"),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("website", sa.String(length=255)),
        sa.Column("contact_email", sa.String(length=254)),
        sa.Column("country_code", sa.String(length=2)),
        sa.Column("visibility", sa.String(length=12), nullable=False, server_default="public"),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
        sa.UniqueConstraint("slug", name="uq_business_organisations_slug"),
        sa.CheckConstraint("visibility IN ('public', 'unlisted', 'private')", name="ck_business_organisations_visibility"),
    )
    op.create_index("ix_business_organisations_visibility_created", "business_organisations", ["visibility", "created_at"])
    op.create_index("ix_business_organisations_created_by", "business_organisations", ["created_by"])

    op.create_table(
        "business_memberships",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("organisation_id", sa.Integer(), sa.ForeignKey("business_organisations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False, server_default="editor"),
        sa.Column("invited_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("joined_at", sa.DateTime()),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
        sa.UniqueConstraint("organisation_id", "user_id", name="uq_business_membership_person"),
        sa.CheckConstraint("role IN ('owner', 'admin', 'editor', 'analyst')", name="ck_business_membership_role"),
    )
    op.create_index("ix_business_memberships_user_role", "business_memberships", ["user_id", "role"])
    op.create_index("ix_business_memberships_org_role", "business_memberships", ["organisation_id", "role"])
    op.create_index(
        "uq_business_membership_single_owner",
        "business_memberships",
        ["organisation_id"],
        unique=True,
        sqlite_where=sa.text("role = 'owner'"),
        postgresql_where=sa.text("role = 'owner'"),
    )


def upgrade():
    inspector = sa.inspect(op.get_bind())
    core_exists = inspector.has_table("business_organisations") and inspector.has_table("business_memberships")
    invitations_exist = inspector.has_table("business_invitations")

    owns_core = not core_exists
    owns_invitations = not invitations_exist

    if owns_core:
        _create_core_tables()
    if owns_invitations:
        _create_invitations()

    # Record exactly which objects this migration created. This matters when
    # the legacy app's idempotent startup provisioning ran before Alembic.
    op.create_table(
        _STATE_TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("owns_core", sa.Boolean(), nullable=False),
        sa.Column("owns_invitations", sa.Boolean(), nullable=False),
    )
    op.bulk_insert(
        sa.table(
            _STATE_TABLE,
            sa.column("id", sa.Integer()),
            sa.column("owns_core", sa.Boolean()),
            sa.column("owns_invitations", sa.Boolean()),
        ),
        [{"id": 1, "owns_core": owns_core, "owns_invitations": owns_invitations}],
    )


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table(_STATE_TABLE):
        # A missing marker means the migration cannot prove ownership of the
        # existing business tables, so preserve them rather than risk data loss.
        return

    state = bind.execute(
        sa.text(f"SELECT owns_core, owns_invitations FROM {_STATE_TABLE} WHERE id = 1")
    ).first()
    owns_core, owns_invitations = (bool(state[0]), bool(state[1])) if state else (False, False)

    if owns_invitations and inspector.has_table("business_invitations"):
        op.drop_index("ix_business_invitations_expiry", table_name="business_invitations")
        op.drop_index("ix_business_invitations_org_email", table_name="business_invitations")
        op.drop_table("business_invitations")

    if owns_core and inspector.has_table("business_memberships"):
        op.drop_index("uq_business_membership_single_owner", table_name="business_memberships")
        op.drop_index("ix_business_memberships_org_role", table_name="business_memberships")
        op.drop_index("ix_business_memberships_user_role", table_name="business_memberships")
        op.drop_table("business_memberships")
        op.drop_index("ix_business_organisations_created_by", table_name="business_organisations")
        op.drop_index("ix_business_organisations_visibility_created", table_name="business_organisations")
        op.drop_table("business_organisations")

    op.drop_table(_STATE_TABLE)
