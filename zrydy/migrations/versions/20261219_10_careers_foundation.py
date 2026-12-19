"""Add candidate profiles, vacancies, and job applications."""
from alembic import op
import sqlalchemy as sa

revision = "20261219_10"
down_revision = "20261219_09"
branch_labels = None
depends_on = None

_STATE_TABLE = "_zrydy_careers_migration_state"


def _create_profiles():
    op.create_table(
        "career_profiles",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("headline", sa.String(120), nullable=False, server_default=""),
        sa.Column("summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("skills", sa.Text(), nullable=False, server_default=""),
        sa.Column("location", sa.String(120)),
        sa.Column("country_code", sa.String(2)),
        sa.Column("portfolio_url", sa.String(255)),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
    )


def _create_jobs():
    op.create_table(
        "career_jobs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("organisation_id", sa.Integer(), sa.ForeignKey("business_organisations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("title", sa.String(160), nullable=False),
        sa.Column("slug", sa.String(160), nullable=False),
        sa.Column("job_type", sa.String(20), nullable=False),
        sa.Column("workplace", sa.String(12), nullable=False),
        sa.Column("location", sa.String(120)),
        sa.Column("country_code", sa.String(2)),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("requirements", sa.Text(), nullable=False, server_default=""),
        sa.Column("salary_min", sa.Numeric(14, 2)),
        sa.Column("salary_max", sa.Numeric(14, 2)),
        sa.Column("salary_currency", sa.String(3)),
        sa.Column("status", sa.String(12), nullable=False, server_default="draft"),
        sa.Column("published_at", sa.DateTime()),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
        sa.UniqueConstraint("organisation_id", "slug", name="uq_career_jobs_org_slug"),
        sa.CheckConstraint("job_type IN ('full_time','part_time','contract','internship','apprenticeship','freelance')", name="ck_career_jobs_type"),
        sa.CheckConstraint("workplace IN ('onsite','hybrid','remote')", name="ck_career_jobs_workplace"),
        sa.CheckConstraint("status IN ('draft','published','closed')", name="ck_career_jobs_status"),
    )
    op.create_index("ix_career_jobs_public", "career_jobs", ["status", "published_at"])
    op.create_index("ix_career_jobs_org_status", "career_jobs", ["organisation_id", "status", "updated_at"])


def _create_applications():
    op.create_table(
        "career_applications",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("job_id", sa.Integer(), sa.ForeignKey("career_jobs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("organisation_id", sa.Integer(), sa.ForeignKey("business_organisations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("applicant_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("cover_letter", sa.Text(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="submitted"),
        sa.Column("employer_notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
        sa.UniqueConstraint("job_id", "applicant_user_id", name="uq_career_application_per_job"),
        sa.CheckConstraint("status IN ('submitted','shortlisted','interview','rejected','withdrawn')", name="ck_career_applications_status"),
    )
    op.create_index("ix_career_applications_org_status", "career_applications", ["organisation_id", "status", "created_at"])
    op.create_index("ix_career_applications_applicant", "career_applications", ["applicant_user_id", "created_at"])


def upgrade():
    inspector = sa.inspect(op.get_bind())
    owns_profiles = not inspector.has_table("career_profiles")
    owns_jobs = not inspector.has_table("career_jobs")
    owns_applications = not inspector.has_table("career_applications")
    if owns_profiles:
        _create_profiles()
    if owns_jobs:
        _create_jobs()
    if owns_applications:
        _create_applications()
    op.create_table(
        _STATE_TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("owns_profiles", sa.Boolean(), nullable=False),
        sa.Column("owns_jobs", sa.Boolean(), nullable=False),
        sa.Column("owns_applications", sa.Boolean(), nullable=False),
    )
    op.bulk_insert(
        sa.table(_STATE_TABLE, sa.column("id", sa.Integer()),
                 sa.column("owns_profiles", sa.Boolean()), sa.column("owns_jobs", sa.Boolean()),
                 sa.column("owns_applications", sa.Boolean())),
        [{"id": 1, "owns_profiles": owns_profiles, "owns_jobs": owns_jobs,
          "owns_applications": owns_applications}],
    )


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table(_STATE_TABLE):
        return
    state = bind.execute(sa.text(
        f"SELECT owns_profiles, owns_jobs, owns_applications FROM {_STATE_TABLE} WHERE id = 1"
    )).first()
    owns_profiles, owns_jobs, owns_applications = (
        tuple(bool(value) for value in state) if state else (False, False, False)
    )
    if owns_applications and inspector.has_table("career_applications"):
        op.drop_index("ix_career_applications_applicant", table_name="career_applications")
        op.drop_index("ix_career_applications_org_status", table_name="career_applications")
        op.drop_table("career_applications")
    if owns_jobs and inspector.has_table("career_jobs"):
        op.drop_index("ix_career_jobs_org_status", table_name="career_jobs")
        op.drop_index("ix_career_jobs_public", table_name="career_jobs")
        op.drop_table("career_jobs")
    if owns_profiles and inspector.has_table("career_profiles"):
        op.drop_table("career_profiles")
    op.drop_table(_STATE_TABLE)
