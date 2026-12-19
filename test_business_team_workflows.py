import sqlite3

from zrydy.repositories.businesses import (
    accept_business_invitation,
    create_business,
    create_business_invitation,
    ensure_business_schema,
    get_business_for_user,
    list_business_invitations,
    list_user_businesses,
    remove_business_member,
    revoke_business_invitation,
    update_business_member_role,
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
    db.executemany("INSERT INTO users (username) VALUES (?)", [("owner",), ("visitor",), ("editor",)])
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
    organisation = db.execute("SELECT * FROM business_organisations WHERE id = ?", (organisation_id,)).fetchone()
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
        row["slug"] for row in db.execute(
            "SELECT slug FROM business_organisations WHERE id IN (?, ?)", (first_id, second_id)
        ).fetchall()
    }
    assert slugs == {"northstar-studio", "northstar-studio-2"}


def test_invitation_is_single_use_and_requires_matching_email():
    db = make_database()
    organisation_id = create_business(db, 1, profile())
    create_business_invitation(
        db, organisation_id, "visitor@example.com", "editor", 1,
        "a" * 64, "2099-01-01 00:00:00",
    )
    assert not accept_business_invitation(db, "a" * 64, "someone-else@example.com", 2)
    assert accept_business_invitation(db, "a" * 64, "visitor@example.com", 2)
    assert not accept_business_invitation(db, "a" * 64, "visitor@example.com", 2)
    membership = db.execute(
        "SELECT role FROM business_memberships WHERE organisation_id = ? AND user_id = 2",
        (organisation_id,),
    ).fetchone()
    assert membership["role"] == "editor"


def test_expired_invitation_cannot_be_accepted():
    db = make_database()
    organisation_id = create_business(db, 1, profile())
    create_business_invitation(
        db, organisation_id, "visitor@example.com", "analyst", 1,
        "b" * 64, "2000-01-01 00:00:00",
    )
    assert not accept_business_invitation(db, "b" * 64, "visitor@example.com", 2)


def test_revoked_invitation_cannot_be_accepted():
    db = make_database()
    organisation_id = create_business(db, 1, profile())
    create_business_invitation(
        db, organisation_id, "visitor@example.com", "analyst", 1,
        "c" * 64, "2099-01-01 00:00:00",
    )
    invitation = list_business_invitations(db, organisation_id)[0]
    assert revoke_business_invitation(db, organisation_id, invitation["id"])
    assert not accept_business_invitation(db, "c" * 64, "visitor@example.com", 2)


def test_owner_membership_cannot_be_changed_or_removed_by_repository():
    db = make_database()
    organisation_id = create_business(db, 1, profile())
    assert not update_business_member_role(db, organisation_id, 1, "editor")
    assert not remove_business_member(db, organisation_id, 1)
    assert db.execute(
        "SELECT role FROM business_memberships WHERE organisation_id = ? AND user_id = 1",
        (organisation_id,),
    ).fetchone()["role"] == "owner"
