"""Persistence operations for business profiles and their teams."""


def create_business(db, owner_id, profile):
    db.execute(
        """INSERT INTO business_profiles
           (owner_id, name, slug, category, description, website)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (owner_id, profile["name"], profile["slug"], profile["category"],
         profile["description"], profile["website"]),
    )
    business = get_business_by_slug(db, profile["slug"])
    db.execute(
        """INSERT INTO business_members
           (business_id, user_id, role) VALUES (?, ?, 'owner')""",
        (business["id"], owner_id),
    )
    db.commit()
    return business


def get_business_by_slug(db, slug):
    return db.execute(
        """SELECT b.*, u.username AS owner_username, u.full_name AS owner_name,
                  (SELECT COUNT(*) FROM business_members m WHERE m.business_id = b.id) AS team_size
           FROM business_profiles b JOIN users u ON u.id = b.owner_id
           WHERE b.slug = ?""",
        (slug,),
    ).fetchone()


def list_user_businesses(db, user_id):
    return db.execute(
        """SELECT b.*, m.role AS my_role,
                  (SELECT COUNT(*) FROM business_members all_members WHERE all_members.business_id = b.id) AS team_size
           FROM business_profiles b JOIN business_members m ON m.business_id = b.id
           WHERE m.user_id = ? ORDER BY b.created_at DESC, b.id DESC""",
        (user_id,),
    ).fetchall()


def get_business_members(db, business_id):
    return db.execute(
        """SELECT m.user_id, m.role, m.joined_at, u.username, u.full_name, u.profile_picture
           FROM business_members m JOIN users u ON u.id = m.user_id
           WHERE m.business_id = ?
           ORDER BY CASE m.role WHEN 'owner' THEN 0 WHEN 'admin' THEN 1 ELSE 2 END,
                    u.full_name COLLATE NOCASE""",
        (business_id,),
    ).fetchall()


def get_membership(db, business_id, user_id):
    return db.execute(
        "SELECT role FROM business_members WHERE business_id = ? AND user_id = ?",
        (business_id, user_id),
    ).fetchone()


def add_business_member(db, business_id, username, role):
    user = db.execute(
        """SELECT id, username, is_suspended FROM users
           WHERE LOWER(username) = LOWER(?)""",
        (username,),
    ).fetchone()
    if user is None or user["is_suspended"]:
        return "not_found"
    existing = get_membership(db, business_id, user["id"])
    if existing:
        return "already_member"
    db.execute(
        "INSERT INTO business_members (business_id, user_id, role) VALUES (?, ?, ?)",
        (business_id, user["id"], role),
    )
    db.commit()
    return "added"


def remove_business_member(db, business_id, user_id):
    membership = get_membership(db, business_id, user_id)
    if membership is None or membership["role"] == "owner":
        return False
    db.execute(
        "DELETE FROM business_members WHERE business_id = ? AND user_id = ?",
        (business_id, user_id),
    )
    db.commit()
    return True
