"""Add categories, category relations, helpful marks, and threaded comments."""

from alembic import op
import sqlalchemy as sa

revision = "20261130_01"
down_revision = None
branch_labels = None
depends_on = None

CATEGORIES = (
    ("Arts", "arts"),
    ("Business", "business"),
    ("Community", "community"),
    ("Education", "education"),
    ("Entertainment", "entertainment"),
    ("Health", "health"),
    ("Lifestyle", "lifestyle"),
    ("Science", "science"),
    ("Sports", "sports"),
    ("Technology", "technology"),
)


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "categories" not in existing_tables:
        op.create_table(
        "categories",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(length=64), nullable=False, unique=True),
        sa.Column("slug", sa.String(length=80), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.current_timestamp(), nullable=False),
        )
    if "post_categories" not in existing_tables:
        op.create_table(
        "post_categories",
        sa.Column("post_id", sa.Integer(), nullable=False),
        sa.Column("category_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["post_id"], ["posts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["category_id"], ["categories.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("post_id", "category_id"),
        )
    if "followed_categories" not in existing_tables:
        op.create_table(
        "followed_categories",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("category_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["category_id"], ["categories.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id", "category_id"),
        )
    if "helpful_marks" not in existing_tables:
        op.create_table(
        "helpful_marks",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("comment_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.current_timestamp(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["comment_id"], ["comments.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id", "comment_id"),
        )
    comment_columns = {column["name"] for column in inspector.get_columns("comments")}
    if "parent_comment_id" not in comment_columns:
        with op.batch_alter_table("comments") as batch_op:
            batch_op.add_column(sa.Column("parent_comment_id", sa.Integer(), nullable=True))
    categories = sa.table("categories", sa.column("name", sa.String()), sa.column("slug", sa.String()))
    existing_category_count = bind.execute(sa.text("SELECT COUNT(*) FROM categories")).scalar() or 0
    if existing_category_count == 0:
        op.bulk_insert(categories, [{"name": name, "slug": slug} for name, slug in CATEGORIES])


def downgrade():
    inspector = sa.inspect(op.get_bind())
    existing_tables = set(inspector.get_table_names())
    for table_name in ("helpful_marks", "followed_categories", "post_categories", "categories"):
        if table_name in existing_tables:
            op.drop_table(table_name)
    if "comments" in existing_tables:
        comment_columns = {column["name"] for column in inspector.get_columns("comments")}
        if "parent_comment_id" in comment_columns:
            op.execute("ALTER TABLE comments DROP COLUMN parent_comment_id")
