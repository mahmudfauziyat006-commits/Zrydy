import re
from urllib.parse import urlsplit

import pytest

from app import app, get_db, init_db


@pytest.fixture
def client(tmp_path):
    app.config["TESTING"] = True
    app.config["DATABASE_URL"] = ""
    app.config["DATABASE"] = str(tmp_path / "business-routes.db")
    app.config["SECRET_KEY"] = "business-routes-test-secret"
    init_db()
    with app.test_client() as test_client:
        yield test_client


def signup(client, username, email):
    return client.post(
        "/signup",
        data={
            "full_name": username.title(),
            "username": username,
            "email": email,
            "password": "secret123",
            "confirm_password": "secret123",
        },
        follow_redirects=True,
    )


def test_business_creation_and_team_invitation_acceptance(client):
    owner_signup = signup(client, "businessowner", "owner@example.com")
    assert owner_signup.status_code == 200

    created = client.post(
        "/businesses/new",
        data={"name": "Northstar Routes", "business_type": "services", "visibility": "private"},
        follow_redirects=True,
    )
    assert created.status_code == 200
    with client.session_transaction() as session_state:
        owner_id = session_state.get("user_id")
    with app.app_context():
        organisations = [dict(row) for row in get_db().execute("SELECT id, name, slug, visibility, created_by FROM business_organisations").fetchall()]
        memberships = [dict(row) for row in get_db().execute("SELECT organisation_id, user_id, role FROM business_memberships").fetchall()]
    assert b"Northstar Routes" in created.data, f"final path={created.request.path}; owner_id={owner_id}; organisations={organisations}; memberships={memberships}; redirects={[response.location for response in created.history]}"

    invite = client.post(
        "/businesses/northstar-routes/team/invite",
        data={"email": "editor@example.com", "role": "editor"},
        follow_redirects=True,
    )
    assert invite.status_code == 200
    match = re.search(rb'value="(https://[^"]+/businesses/invitation/[^"]+)"', invite.data)
    assert match, "Owner should receive a private invitation URL"
    invitation_path = urlsplit(match.group(1).decode()).path

    client.post("/logout")
    invitee_signup = signup(client, "invitededitor", "editor@example.com")
    assert invitee_signup.status_code == 200

    accepted = client.post(invitation_path, follow_redirects=True)
    assert accepted.status_code == 200
    assert b"joined the business team" in accepted.data.lower()

    with app.app_context():
        membership = get_db().execute(
            """SELECT m.role FROM business_memberships m
               JOIN business_organisations o ON o.id = m.organisation_id
               WHERE o.slug = 'northstar-routes' AND m.user_id = ?""",
            (get_db().execute("SELECT id FROM users WHERE username = 'invitededitor'").fetchone()["id"],),
        ).fetchone()
    assert membership["role"] == "editor"


def test_business_team_management_is_not_available_to_non_members(client):
    signup(client, "outsider", "outsider@example.com")
    response = client.get("/businesses/not-a-business/team")
    assert response.status_code == 404
