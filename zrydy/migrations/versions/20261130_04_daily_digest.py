"""Add profile match fields and Daily Digest indexes."""

from alembic import op
import sqlalchemy as sa

revision = "20261130_04"
down_revision = "20261130_03"
branch_labels = None
depends_on = None

FEED_INDEXES = (
    ("ix_posts_created_at_id", "posts", ("created_at", "id")),
    ("ix_posts_user_created_at_id", "posts", ("user_id", "created_at", "id")),
    ("ix_post_categories_category_post", "post_categories", ("category_id", "post_id")),
    ("ix_helpful_marks_comment_user", "helpful_marks", ("comment_id", "user_id")),
    ("ix_comments_post_created_at_id", "comments", ("post_id", "created_at", "id")),
)


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    user_columns = {column["name"] for column in inspector.get_columns("users")}
    for column in ("skills", "languages"):
        if column not in user_columns:
            op.add_column(
                "users",
                sa.Column(column, sa.Text(), nullable=False, server_default=""),
            )

    if "feed_mode" in user_columns:
        with op.batch_alter_table("users") as batch_op:
            batch_op.alter_column(
                "feed_mode",
                existing_type=sa.String(length=32),
                server_default="recommended",
            )

    existing_tables = set(inspector.get_table_names())
    for name, table, columns in FEED_INDEXES:
        if table not in existing_tables:
            continue
        existing_indexes = {index["name"] for index in sa.inspect(bind).get_indexes(table)}
        if name not in existing_indexes:
            op.create_index(name, table, list(columns))


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())
    for name, table, _ in reversed(FEED_INDEXES):
        if table not in existing_tables:
            continue
        existing_indexes = {index["name"] for index in sa.inspect(bind).get_indexes(table)}
        if name in existing_indexes:
            op.drop_index(name, table_name=table)

    user_columns = {column["name"] for column in sa.inspect(bind).get_columns("users")}
    if "feed_mode" in user_columns:
        with op.batch_alter_table("users") as batch_op:
            batch_op.alter_column(
                "feed_mode",
                existing_type=sa.String(length=32),
                server_default="digest",
            )
    for column in ("languages", "skills"):
        user_columns = {item["name"] for item in sa.inspect(bind).get_columns("users")}
        if column in user_columns:
            with op.batch_alter_table("users") as batch_op:
                batch_op.drop_column(column)
