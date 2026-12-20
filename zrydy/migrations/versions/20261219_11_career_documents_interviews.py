"""Add private candidate documents and employer interview scheduling."""
from alembic import op
import sqlalchemy as sa

revision = "20261219_11"
down_revision = "20261219_10"
branch_labels = None
depends_on = None

_STATE_TABLE = "_zrydy_career_documents_migration_state"


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    owns_documents = not inspector.has_table("career_documents")
    owns_interviews = not inspector.has_table("career_interviews")
    owns_application_column = not any(
        column["name"] == "cv_document_id"
        for column in inspector.get_columns("career_applications")
    )
    if owns_documents:
        op.create_table(
            "career_documents",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("storage_key", sa.String(500), nullable=False, unique=True),
            sa.Column("original_filename", sa.String(180), nullable=False),
            sa.Column("mime_type", sa.String(100), nullable=False),
            sa.Column("size_bytes", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
            sa.CheckConstraint("size_bytes > 0 AND size_bytes <= 10485760", name="ck_career_documents_size"),
        )
        op.create_index("ix_career_documents_user", "career_documents", ["user_id", "created_at"])
    if owns_application_column:
        op.add_column(
            "career_applications",
            sa.Column("cv_document_id", sa.Integer(), sa.ForeignKey("career_documents.id", ondelete="SET NULL")),
        )
    if owns_interviews:
        op.create_table(
            "career_interviews",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("application_id", sa.Integer(), sa.ForeignKey("career_applications.id", ondelete="CASCADE"), nullable=False),
            sa.Column("scheduled_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("scheduled_at_utc", sa.String(40), nullable=False),
            sa.Column("timezone", sa.String(80), nullable=False),
            sa.Column("duration_minutes", sa.Integer(), nullable=False, server_default="45"),
            sa.Column("interview_type", sa.String(12), nullable=False),
            sa.Column("location_or_link", sa.String(500), nullable=False, server_default=""),
            sa.Column("message", sa.Text(), nullable=False, server_default=""),
            sa.Column("status", sa.String(12), nullable=False, server_default="scheduled"),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
            sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
            sa.CheckConstraint("duration_minutes IN (15, 30, 45, 60, 90, 120)", name="ck_career_interviews_duration"),
            sa.CheckConstraint("interview_type IN ('video','phone','in_person')", name="ck_career_interviews_type"),
            sa.CheckConstraint("status IN ('scheduled','cancelled','completed')", name="ck_career_interviews_status"),
        )
        op.create_index("ix_career_interviews_application", "career_interviews", ["application_id", "scheduled_at_utc"])
    op.create_table(
        _STATE_TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("owns_documents", sa.Boolean(), nullable=False),
        sa.Column("owns_interviews", sa.Boolean(), nullable=False),
        sa.Column("owns_application_column", sa.Boolean(), nullable=False),
    )
    op.bulk_insert(
        sa.table(
            _STATE_TABLE, sa.column("id", sa.Integer()),
            sa.column("owns_documents", sa.Boolean()),
            sa.column("owns_interviews", sa.Boolean()),
            sa.column("owns_application_column", sa.Boolean()),
        ),
        [{"id": 1, "owns_documents": owns_documents,
          "owns_interviews": owns_interviews,
          "owns_application_column": owns_application_column}],
    )


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table(_STATE_TABLE):
        return
    state = bind.execute(sa.text(
        f"SELECT owns_documents, owns_interviews, owns_application_column FROM {_STATE_TABLE} WHERE id = 1"
    )).first()
    owns_documents, owns_interviews, owns_application_column = (
        tuple(bool(value) for value in state) if state else (False, False, False)
    )
    if owns_interviews and inspector.has_table("career_interviews"):
        op.drop_index("ix_career_interviews_application", table_name="career_interviews")
        op.drop_table("career_interviews")
    if owns_application_column and inspector.has_table("career_applications"):
        op.drop_column("career_applications", "cv_document_id")
    if owns_documents and inspector.has_table("career_documents"):
        op.drop_index("ix_career_documents_user", table_name="career_documents")
        op.drop_table("career_documents")
    op.drop_table(_STATE_TABLE)
