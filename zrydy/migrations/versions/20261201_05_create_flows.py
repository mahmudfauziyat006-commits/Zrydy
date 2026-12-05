"""Add source metadata, draft support, help posts, and post helpful marks."""

from alembic import op
import sqlalchemy as sa

revision = "20261201_05"
down_revision = "20261130_04"
branch_labels = None
depends_on = None

OWNED_COLUMNS = "zrydy_20261201_05_owned_columns"
OWNED_OBJECTS = "zrydy_20261201_05_owned_objects"
INDEXES = (
    ("ix_post_helpful_marks_post_user", "post_helpful_marks", ("post_id", "user_id")),
    ("ix_help_posts_created_at", "help_posts", ("created_at",)),
    ("ix_help_posts_category_created_at", "help_posts", ("skill_category_id", "created_at")),
)


def _column_names(bind, table_name):
    return {column["name"] for column in sa.inspect(bind).get_columns(table_name)}


def _record_owned_column(bind, table_name, column_name):
    existing_tables = set(sa.inspect(bind).get_table_names())
    if OWNED_COLUMNS not in existing_tables:
        op.create_table(
            OWNED_COLUMNS,
            sa.Column("table_name", sa.String(length=64), nullable=False),
            sa.Column("column_name", sa.String(length=64), nullable=False),
            sa.PrimaryKeyConstraint("table_name", "column_name"),
        )
    op.execute(
        sa.text(
            f"INSERT INTO {OWNED_COLUMNS} (table_name, column_name) "
            "VALUES (:table_name, :column_name)"
        ).bindparams(table_name=table_name, column_name=column_name)
    )


def _add_owned_column(bind, table_name, column):
    if column.name not in _column_names(bind, table_name):
        if bind.dialect.name == "sqlite" and column.foreign_keys:
            with op.batch_alter_table(table_name) as batch_op:
                batch_op.add_column(column)
        else:
            op.add_column(table_name, column)
        _record_owned_column(bind, table_name, column.name)


def _record_owned_object(bind, object_type, object_name, table_name):
    if OWNED_OBJECTS not in set(sa.inspect(bind).get_table_names()):
        op.create_table(
            OWNED_OBJECTS,
            sa.Column("object_type", sa.String(length=16), nullable=False),
            sa.Column("object_name", sa.String(length=64), nullable=False),
            sa.Column("table_name", sa.String(length=64), nullable=False),
            sa.PrimaryKeyConstraint("object_type", "object_name"),
        )
    bind.execute(
        sa.text(
            f"INSERT INTO {OWNED_OBJECTS} (object_type, object_name, table_name) "
            "VALUES (:object_type, :object_name, :table_name)"
        ),
        {
            "object_type": object_type,
            "object_name": object_name,
            "table_name": table_name,
        },
    )


def upgrade():
    bind = op.get_bind()
    existing_tables = set(sa.inspect(bind).get_table_names())
    if not {"users", "posts", "comments", "categories", "post_categories", "groups"} <= existing_tables:
        raise RuntimeError("Create flow migration requires the existing social and category tables.")

    _add_owned_column(
        bind,
        "posts",
        sa.Column("source_citation", sa.Text(), nullable=False, server_default=""),
    )
    _add_owned_column(
        bind,
        "posts",
        sa.Column("post_type", sa.String(length=16), nullable=False, server_default="text"),
    )
    _add_owned_column(
        bind,
        "posts",
        sa.Column(
            "group_id",
            sa.Integer(),
            sa.ForeignKey(
                "groups.id",
                name="fk_posts_group_id_groups",
                ondelete="SET NULL",
            ),
            nullable=True,
        ),
    )
    _add_owned_column(
        bind,
        "posts",
        sa.Column("draft", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    comment_columns = _column_names(bind, "comments")
    if {"parent_id", "parent_comment_id"} <= comment_columns:
        bind.execute(
            sa.text(
                "UPDATE comments SET parent_comment_id = parent_id "
                "WHERE parent_comment_id IS NULL AND parent_id IS NOT NULL"
            )
        )

    for name, slug in (("Personal", "personal"), ("Research", "research")):
        exists = bind.execute(
            sa.text("SELECT 1 FROM categories WHERE slug = :slug"),
            {"slug": slug},
        ).first()
        if exists is None:
            bind.execute(
                sa.text("INSERT INTO categories (name, slug) VALUES (:name, :slug)"),
                {"name": name, "slug": slug},
            )

    post_columns = _column_names(bind, "posts")
    if "media_type" in post_columns and "external_link" in post_columns:
        bind.execute(
            sa.text(
                """UPDATE posts
                   SET post_type = CASE
                       WHEN media_type = 'image' THEN 'image'
                       WHEN media_type = 'video' THEN 'video'
                       WHEN COALESCE(external_link, '') <> '' THEN 'link'
                       ELSE 'text'
                   END
                   WHERE post_type = 'text'"""
            )
        )
    bind.execute(
        sa.text(
            """INSERT INTO post_categories (post_id, category_id)
               SELECT p.id, c.id
               FROM posts p CROSS JOIN categories c
               WHERE c.slug = 'personal'
                 AND NOT EXISTS (
                   SELECT 1 FROM post_categories pc
                   WHERE pc.post_id = p.id AND pc.category_id = c.id
                 )"""
        )
    )

    if "post_helpful_marks" not in existing_tables:
        op.create_table(
            "post_helpful_marks",
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("post_id", sa.Integer(), nullable=False),
            sa.Column(
                "created_at",
                sa.DateTime(),
                server_default=sa.func.current_timestamp(),
                nullable=False,
            ),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["post_id"], ["posts.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("user_id", "post_id"),
        )
        _record_owned_object(bind, "table", "post_helpful_marks", "post_helpful_marks")
    if "help_posts" not in existing_tables:
        op.create_table(
            "help_posts",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("request_type", sa.String(length=16), nullable=False),
            sa.Column("skill_category_id", sa.Integer(), nullable=False),
            sa.Column("description", sa.Text(), nullable=False),
            sa.Column("time_estimate", sa.String(length=120), nullable=False),
            sa.Column("location_mode", sa.String(length=16), nullable=False),
            sa.Column("urgency", sa.String(length=16), nullable=False),
            sa.Column("status", sa.String(length=16), nullable=False, server_default="open"),
            sa.Column(
                "created_at",
                sa.DateTime(),
                server_default=sa.func.current_timestamp(),
                nullable=False,
            ),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(
                ["skill_category_id"], ["categories.id"], ondelete="RESTRICT"
            ),
        )
        _record_owned_object(bind, "table", "help_posts", "help_posts")

    for name, table, columns in INDEXES:
        if table not in set(sa.inspect(bind).get_table_names()):
            continue
        existing_indexes = {index["name"] for index in sa.inspect(bind).get_indexes(table)}
        if name not in existing_indexes:
            op.create_index(name, table, list(columns))
            _record_owned_object(bind, "index", name, table)


def downgrade():
    bind = op.get_bind()
    existing_tables = set(sa.inspect(bind).get_table_names())
    owned_objects = []
    if OWNED_OBJECTS in existing_tables:
        owned_objects = bind.execute(
            sa.text(
                f"SELECT object_type, object_name, table_name FROM {OWNED_OBJECTS}"
            )
        ).fetchall()
    for object_type, object_name, table_name in reversed(owned_objects):
        if object_type == "index" and table_name in set(sa.inspect(bind).get_table_names()):
            indexes = {index["name"] for index in sa.inspect(bind).get_indexes(table_name)}
            if object_name in indexes:
                op.drop_index(object_name, table_name=table_name)
    for object_type, object_name, _ in reversed(owned_objects):
        if object_type == "table" and object_name in set(sa.inspect(bind).get_table_names()):
            op.drop_table(object_name)
    if OWNED_OBJECTS in set(sa.inspect(bind).get_table_names()):
        op.drop_table(OWNED_OBJECTS)

    existing_tables = set(sa.inspect(bind).get_table_names())
    if OWNED_COLUMNS in existing_tables:
        owned_columns = bind.execute(
            sa.text(f"SELECT table_name, column_name FROM {OWNED_COLUMNS}")
        ).fetchall()
        for table_name, column_name in reversed(owned_columns):
            if table_name in set(sa.inspect(bind).get_table_names()):
                if column_name in _column_names(bind, table_name):
                    with op.batch_alter_table(table_name) as batch_op:
                        batch_op.drop_column(column_name)
        op.drop_table(OWNED_COLUMNS)
