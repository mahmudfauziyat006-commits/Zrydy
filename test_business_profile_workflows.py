import sqlite3

from zrydy.repositories.businesses import (
    create_business,
    ensure_business_schema,
    get_business_for_user,
    list_user_businesses,
)
from zrydy.services.businesses import normalize_business_profile


def make_database():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.execute(
        """CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE
        )"""
    )
    db.execute("INSERT INTO users (username) VALUES ('owner')")
    db.execute("INSERT INTO users (username) VALUES ('visitor')")
    ensure_business_schema(db)
    return db


def profile(name="Northstar Studio", visibility="public"):
    return normalize_business_profile({
        "name": name,
        "description": "A small creative company",
        "visibility": visibility,
    })


def test_create_business_assigns_creator_as_owner_atomically():
    db = make_database()
    organisation_id = create_business(db, 1, profile())

    organisation = db.execute(
        "SELECT * FROM business_organisations WHERE id = ?", (organisation_id,)
    ).fetchone()
    membership = db.execute(
        "SELECT * FROM business_memberships WHERE organisation_id = ? AND user_id = 1",
        (organisation_id,),
    ).fetchone()

    assert organisation["name"] == "Northstar Studio"
    assert membership["role"] == "owner"
    assert membership["joined_at"] is not None


def test_business_list_only_contains_the_current_users_memberships():
    db = make_database()
    create_business(db, 1, profile())
    create_business(db, 1, profile("Second Studio"))

    assert len(list_user_businesses(db, 1)) == 2
    assert list_user_businesses(db, 2) == []


def test_private_business_profile_is_hidden_from_non_members():
    db = make_database()
    create_business(db, 1, profile(visibility="private"))

    assert get_business_for_user(db, "northstar-studio", 1)["member_role"] == "owner"
    assert get_business_for_user(db, "northstar-studio", 2) is None


def test_public_business_profile_can_be_viewed_without_membership():
    db = make_database()
    create_business(db, 1, profile())

    business = get_business_for_user(db, "northstar-studio", 2)
    assert business["name"] == "Northstar Studio"
    assert business["member_role"] is None


def test_duplicate_business_names_get_distinct_profile_slugs():
    db = make_database()
    first_id = create_business(db, 1, profile())
    second_id = create_business(db, 1, profile())

    slugs = {
        row["slug"]
        for row in db.execute(
            "SELECT slug FROM business_organisations WHERE id IN (?, ?)",
            (first_id, second_id),
        ).fetchall()
    }
    assert slugs == {"northstar-studio", "northstar-studio-2"}
