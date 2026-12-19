"""Database operations for shared business profiles and memberships."""
from __future__ import annotations


def create_business(db, user_id: int, profile: dict[str, object]) -> int:
    """Create an organisation and its owner membership atomically."""
    base_slug = str(profile["slug"])
    slug = base_slug
    suffix = 2
    while db.execute(
        "SELECT 1 FROM business_organisations WHERE slug = ?", (slug,)
    ).fetchone():
        tail = f"-{suffix}"
        slug = f"{base_slug[:80 - len(tail)].rstrip('-')}{tail}"
        suffix += 1

    try:
        row = db.execute(
            """INSERT INTO business_organisations
               (name, slug, business_type, description, website, contact_email,
                country_code, visibility, created_by)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
               RETURNING id""",
            (
                profile["name"], slug, profile["business_type"],
                profile["description"], profile["website"],
                profile["contact_email"], profile["country_code"],
                profile["visibility"], user_id,
            ),
        ).fetchone()
        organisation_id = row["id"] if hasattr(row, "keys") else row[0]
        db.execute(
            """INSERT INTO business_memberships
               (organisation_id, user_id, role, joined_at)
               VALUES (?, ?, 'owner', CURRENT_TIMESTAMP)""",
            (organisation_id, user_id),
        )
        db.commit()
        return int(organisation_id)
    except Exception:
        db.rollback()
        raise


def list_user_businesses(db, user_id: int):
    return db.execute(
        """SELECT o.id, o.name, o.slug, o.business_type, o.description,
                  o.visibility, o.created_at, m.role
           FROM business_organisations o
           JOIN business_memberships m ON m.organisation_id = o.id
           WHERE m.user_id = ?
           ORDER BY o.created_at DESC, o.id DESC""",
        (user_id,),
    ).fetchall()


def get_business_for_user(db, slug: str, user_id: int):
    return db.execute(
        """SELECT o.*, m.role AS member_role
           FROM business_organisations o
           LEFT JOIN business_memberships m
             ON m.organisation_id = o.id AND m.user_id = ?
           WHERE o.slug = ?
             AND (o.visibility IN ('public', 'unlisted') OR m.user_id IS NOT NULL)
           LIMIT 1""",
        (user_id, slug),
    ).fetchone()


def ensure_business_schema(db, postgres: bool = False) -> None:
    """Idempotently provision the small business schema used by the live app.

    Alembic retains the reversible migration for managed deployments. The
    existing app also provisions legacy tables at startup, so these CREATE IF
    NOT EXISTS statements keep fresh and existing installations compatible.
    """
    identity = "SERIAL PRIMARY KEY" if postgres else "INTEGER PRIMARY KEY AUTOINCREMENT"
    db.execute(
        f"""CREATE TABLE IF NOT EXISTS business_organisations (
            id {identity},
            name VARCHAR(120) NOT NULL,
            slug VARCHAR(80) NOT NULL UNIQUE,
            business_type VARCHAR(40) NOT NULL DEFAULT 'business',
            description TEXT NOT NULL DEFAULT '',
            website VARCHAR(255),
            contact_email VARCHAR(254),
            country_code VARCHAR(2),
            visibility VARCHAR(12) NOT NULL DEFAULT 'public'
              CHECK (visibility IN ('public', 'unlisted', 'private')),
            created_by INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        )"""
    )
    db.execute(
        f"""CREATE TABLE IF NOT EXISTS business_memberships (
            id {identity},
            organisation_id INTEGER NOT NULL REFERENCES business_organisations(id) ON DELETE CASCADE,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            role VARCHAR(16) NOT NULL DEFAULT 'editor'
              CHECK (role IN ('owner', 'admin', 'editor', 'analyst')),
            invited_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            joined_at TIMESTAMP,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (organisation_id, user_id)
        )"""
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS ix_business_organisations_visibility_created "
        "ON business_organisations (visibility, created_at)"
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS ix_business_organisations_created_by "
        "ON business_organisations (created_by)"
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS ix_business_memberships_user_role "
        "ON business_memberships (user_id, role)"
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS ix_business_memberships_org_role "
        "ON business_memberships (organisation_id, role)"
    )
    if postgres:
        db.execute(
            """CREATE UNIQUE INDEX IF NOT EXISTS uq_business_membership_single_owner
               ON business_memberships (organisation_id) WHERE role = 'owner'"""
        )
    else:
        db.execute(
            """CREATE UNIQUE INDEX IF NOT EXISTS uq_business_membership_single_owner
               ON business_memberships (organisation_id) WHERE role = 'owner'"""
        )
    db.commit()
