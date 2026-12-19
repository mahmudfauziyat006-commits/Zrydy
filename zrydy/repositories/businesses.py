"""Database operations for shared business profiles and memberships."""
from __future__ import annotations

from datetime import datetime


def create_business(db, user_id: int, profile: dict[str, object]) -> int:
    """Create an organisation and its owner membership atomically."""
    base_slug = str(profile["slug"])
    slug = base_slug
    suffix = 2
    while db.execute("SELECT 1 FROM business_organisations WHERE slug = ?", (slug,)).fetchone():
        tail = f"-{suffix}"
        slug = f"{base_slug[:80 - len(tail)].rstrip('-')}{tail}"
        suffix += 1

    try:
        row = db.execute(
            """INSERT INTO business_organisations
               (name, slug, business_type, description, website, contact_email,
                country_code, visibility, created_by)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING id""",
            (profile["name"], slug, profile["business_type"], profile["description"],
             profile["website"], profile["contact_email"], profile["country_code"],
             profile["visibility"], user_id),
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
           WHERE m.user_id = ? ORDER BY o.created_at DESC, o.id DESC""",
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


def get_membership(db, organisation_id: int, user_id: int):
    return db.execute(
        """SELECT role FROM business_memberships
           WHERE organisation_id = ? AND user_id = ?""",
        (organisation_id, user_id),
    ).fetchone()


def list_business_members(db, organisation_id: int):
    return db.execute(
        """SELECT m.user_id, m.role, m.joined_at, u.username, u.full_name, u.email
           FROM business_memberships m
           JOIN users u ON u.id = m.user_id
           WHERE m.organisation_id = ?
           ORDER BY CASE m.role WHEN 'owner' THEN 0 WHEN 'admin' THEN 1
                                WHEN 'editor' THEN 2 ELSE 3 END, u.username""",
        (organisation_id,),
    ).fetchall()


def list_business_invitations(db, organisation_id: int):
    return db.execute(
        """SELECT id, email, role, expires_at, created_at
           FROM business_invitations
           WHERE organisation_id = ? AND accepted_at IS NULL
             AND revoked_at IS NULL AND expires_at > CURRENT_TIMESTAMP
           ORDER BY created_at DESC""",
        (organisation_id,),
    ).fetchall()


def create_business_invitation(db, organisation_id: int, email: str, role: str,
                               invited_by: int, token_hash: str, expires_at: datetime | str) -> None:
    db.execute(
        """UPDATE business_invitations SET revoked_at = CURRENT_TIMESTAMP
           WHERE organisation_id = ? AND lower(email) = lower(?)
             AND accepted_at IS NULL AND revoked_at IS NULL""",
        (organisation_id, email),
    )
    db.execute(
        """INSERT INTO business_invitations
           (organisation_id, email, role, invited_by, token_hash, expires_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (organisation_id, email, role, invited_by, token_hash, expires_at),
    )
    db.commit()


def accept_business_invitation(db, token_hash: str, email: str, user_id: int) -> bool:
    invitation = db.execute(
        """SELECT id, organisation_id, role FROM business_invitations
           WHERE token_hash = ? AND lower(email) = lower(?)
             AND accepted_at IS NULL AND revoked_at IS NULL
             AND expires_at > CURRENT_TIMESTAMP LIMIT 1""",
        (token_hash, email),
    ).fetchone()
    if invitation is None:
        return False
    try:
        db.execute(
            """INSERT INTO business_memberships
               (organisation_id, user_id, role, invited_by, joined_at)
               SELECT organisation_id, ?, role, invited_by, CURRENT_TIMESTAMP
               FROM business_invitations WHERE id = ?""",
            (user_id, invitation["id"]),
        )
        db.execute(
            "UPDATE business_invitations SET accepted_at = CURRENT_TIMESTAMP WHERE id = ?",
            (invitation["id"],),
        )
        db.commit()
        return True
    except Exception:
        db.rollback()
        # An existing membership must not turn a one-time invitation into an error.
        return False


def revoke_business_invitation(db, organisation_id: int, invitation_id: int) -> bool:
    cursor = db.execute(
        """UPDATE business_invitations SET revoked_at = CURRENT_TIMESTAMP
           WHERE id = ? AND organisation_id = ?
             AND accepted_at IS NULL AND revoked_at IS NULL""",
        (invitation_id, organisation_id),
    )
    db.commit()
    return cursor.rowcount > 0


def update_business_member_role(db, organisation_id: int, user_id: int, role: str) -> bool:
    cursor = db.execute(
        """UPDATE business_memberships SET role = ?
           WHERE organisation_id = ? AND user_id = ? AND role <> 'owner'""",
        (role, organisation_id, user_id),
    )
    db.commit()
    return cursor.rowcount > 0


def remove_business_member(db, organisation_id: int, user_id: int) -> bool:
    cursor = db.execute(
        """DELETE FROM business_memberships
           WHERE organisation_id = ? AND user_id = ? AND role <> 'owner'""",
        (organisation_id, user_id),
    )
    db.commit()
    return cursor.rowcount > 0


def ensure_business_schema(db, postgres: bool = False) -> None:
    """Idempotently provision the small business schema used by the live app."""
    identity = "SERIAL PRIMARY KEY" if postgres else "INTEGER PRIMARY KEY AUTOINCREMENT"
    db.execute(
        f"""CREATE TABLE IF NOT EXISTS business_organisations (
            id {identity}, name VARCHAR(120) NOT NULL, slug VARCHAR(80) NOT NULL UNIQUE,
            business_type VARCHAR(40) NOT NULL DEFAULT 'business',
            description TEXT NOT NULL DEFAULT '', website VARCHAR(255),
            contact_email VARCHAR(254), country_code VARCHAR(2),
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
            joined_at TIMESTAMP, created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (organisation_id, user_id)
        )"""
    )
    db.execute(
        f"""CREATE TABLE IF NOT EXISTS business_invitations (
            id {identity},
            organisation_id INTEGER NOT NULL REFERENCES business_organisations(id) ON DELETE CASCADE,
            email VARCHAR(254) NOT NULL,
            role VARCHAR(16) NOT NULL CHECK (role IN ('admin', 'editor', 'analyst')),
            invited_by INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            token_hash VARCHAR(64) NOT NULL UNIQUE,
            expires_at TIMESTAMP NOT NULL,
            accepted_at TIMESTAMP, revoked_at TIMESTAMP,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        )"""
    )
    for statement in (
        "CREATE INDEX IF NOT EXISTS ix_business_organisations_visibility_created ON business_organisations (visibility, created_at)",
        "CREATE INDEX IF NOT EXISTS ix_business_organisations_created_by ON business_organisations (created_by)",
        "CREATE INDEX IF NOT EXISTS ix_business_memberships_user_role ON business_memberships (user_id, role)",
        "CREATE INDEX IF NOT EXISTS ix_business_memberships_org_role ON business_memberships (organisation_id, role)",
        "CREATE INDEX IF NOT EXISTS ix_business_invitations_org_email ON business_invitations (organisation_id, email)",
        "CREATE INDEX IF NOT EXISTS ix_business_invitations_expiry ON business_invitations (expires_at)",
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_business_membership_single_owner ON business_memberships (organisation_id) WHERE role = 'owner'",
    ):
        db.execute(statement)
    db.commit()
