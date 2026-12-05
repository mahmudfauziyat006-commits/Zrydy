import pytest
from werkzeug.security import check_password_hash

from app import app, init_db


@pytest.fixture
def client(tmp_path):
    app.config["TESTING"] = True
    app.config["DATABASE"] = str(tmp_path / "foundation.db")
    app.config["SECRET_KEY"] = "test-foundation-secret"
    app.config["EMAIL_VERIFICATION_REQUIRED"] = False
    app.config["AUTH_RATE_LIMITS_ENABLED"] = True
    init_db()
    with app.test_client() as test_client:
        yield test_client


def test_health_endpoint(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json == {"status": "ok"}


def test_signup_password_is_hashed_and_login_is_required(client):
    response = client.post(
        "/signup",
        data={
            "full_name": "Foundation User",
            "username": "foundation",
            "email": "foundation@example.com",
            "password": "foundation-password",
            "confirm_password": "foundation-password",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200

    with app.app_context():
        from app import get_db

        user = get_db().execute(
            "SELECT password_hash, email_verified FROM users WHERE username = ?",
            ("foundation",),
        ).fetchone()
        assert user["password_hash"] != "foundation-password"
        assert check_password_hash(user["password_hash"], "foundation-password")
        assert user["email_verified"] == 1


def test_login_rate_limit_blocks_repeated_failures(client):
    for _ in range(11):
        response = client.post(
            "/login",
            data={"username": "missing-foundation-user", "password": "wrong"},
        )
    assert response.status_code == 429


def test_foundation_schema_and_categories(client):
    with app.app_context():
        from app import get_db

        db = get_db()
        categories = db.execute("SELECT name, slug FROM categories ORDER BY name").fetchall()
        assert len(categories) == 12
        assert {row["slug"] for row in categories} == {
            "arts", "business", "community", "education", "entertainment",
            "health", "lifestyle", "science", "sports", "technology",
            "personal", "research",
        }
        user_columns = {row["name"] for row in db.execute("PRAGMA table_info(users)").fetchall()}
        comment_columns = {row["name"] for row in db.execute("PRAGMA table_info(comments)").fetchall()}
        assert "feed_mode" in user_columns
        assert "email_verified" in user_columns
        assert "parent_comment_id" in comment_columns
