import pytest
from werkzeug.security import generate_password_hash

from app import app, get_db, init_db


@pytest.fixture
def business_client(tmp_path):
    original = {
        "DATABASE": app.config["DATABASE"],
        "DATABASE_URL": app.config["DATABASE_URL"],
        "SECRET_KEY": app.config["SECRET_KEY"],
        "TESTING": app.config["TESTING"],
        "AUTH_RATE_LIMITS_ENABLED": app.config["AUTH_RATE_LIMITS_ENABLED"],
    }
    app.config.update(
        DATABASE=str(tmp_path / "businesses.db"),
        DATABASE_URL="",
        SECRET_KEY="business-test-secret",
        TESTING=True,
        AUTH_RATE_LIMITS_ENABLED=False,
    )
    init_db()
    with app.test_client() as client:
        with app.app_context():
            db = get_db()
            db.execute(
                "INSERT INTO users (full_name, username, email, password_hash) VALUES (?, ?, ?, ?)",
                ("Business Owner", "owner", "owner@example.com", generate_password_hash("password123")),
            )
            db.execute(
                "INSERT INTO users (full_name, username, email, password_hash) VALUES (?, ?, ?, ?)",
                ("Team Member", "teammate", "teammate@example.com", generate_password_hash("password123")),
            )
            db.execute(
                "INSERT INTO users (full_name, username, email, password_hash) VALUES (?, ?, ?, ?)",
                ("Other Member", "outsider", "outsider@example.com", generate_password_hash("password123")),
            )
            db.commit()
            owner_id = db.execute("SELECT id FROM users WHERE username = 'owner'").fetchone()["id"]
            teammate_id = db.execute("SELECT id FROM users WHERE username = 'teammate'").fetchone()["id"]
        with client.session_transaction() as session:
            session["user_id"] = owner_id
        yield client, owner_id, teammate_id
    app.config.update(original)


def create_business(client):
    return client.post(
        "/businesses",
        data={
            "name": "Northstar Creative",
            "slug": "northstar-creative",
            "category": "Creative Studio",
            "description": "Design and production.",
            "website": "https://northstar.example",
        },
        follow_redirects=True,
    )


def test_owner_can_create_business_and_manage_team(business_client):
    client, owner_id, teammate_id = business_client
    response = create_business(client)
    assert response.status_code == 200
    assert b"Northstar Creative" in response.data

    with app.app_context():
        db = get_db()
        business = db.execute(
            "SELECT id FROM business_profiles WHERE slug = ?",
            ("northstar-creative",),
        ).fetchone()
        owner = db.execute(
            "SELECT role FROM business_members WHERE business_id = ? AND user_id = ?",
            (business["id"], owner_id),
        ).fetchone()
        assert owner["role"] == "owner"

    response = client.post(
        "/business/northstar-creative/team",
        data={"username": "teammate", "role": "admin"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"Team member added" in response.data
    with app.app_context():
        member = get_db().execute(
            "SELECT role FROM business_members WHERE business_id = ? AND user_id = ?",
            (business["id"], teammate_id),
        ).fetchone()
        assert member["role"] == "admin"


def test_non_member_cannot_manage_business_team(business_client):
    client, owner_id, _ = business_client
    create_business(client)
    with app.app_context():
        db = get_db()
        outsider_id = db.execute("SELECT id FROM users WHERE username = 'outsider'").fetchone()["id"]
    with client.session_transaction() as session:
        session["user_id"] = outsider_id
    response = client.post(
        "/business/northstar-creative/team",
        data={"username": "teammate", "role": "member"},
    )
    assert response.status_code == 403


def test_business_slug_and_website_validation():
    from zrydy.services.businesses import validate_business_profile

    with pytest.raises(ValueError):
        validate_business_profile("A", "a", "Retail")
    with pytest.raises(ValueError):
        validate_business_profile("Northstar", "northstar", "Retail", website="javascript:alert(1)")
    profile = validate_business_profile("Northstar", "northstar", "Retail", website="https://example.com")
    assert profile["slug"] == "northstar"


def test_admin_cannot_promote_or_remove_other_admins(business_client):
    client, owner_id, teammate_id = business_client
    create_business(client)
    client.post(
        "/business/northstar-creative/team",
        data={"username": "teammate", "role": "admin"},
    )
    with client.session_transaction() as session:
        session["user_id"] = teammate_id

    response = client.post(
        "/business/northstar-creative/team",
        data={"username": "outsider", "role": "admin"},
    )
    assert response.status_code == 403

    with app.app_context():
        outsider_id = get_db().execute(
            "SELECT id FROM users WHERE username = 'outsider'"
        ).fetchone()["id"]
    with client.session_transaction() as session:
        session["user_id"] = owner_id
    client.post(
        "/business/northstar-creative/team",
        data={"username": "outsider", "role": "admin"},
    )
    with client.session_transaction() as session:
        session["user_id"] = teammate_id
    response = client.post(
        f"/business/northstar-creative/team/{outsider_id}/remove",
    )
    assert response.status_code == 403
