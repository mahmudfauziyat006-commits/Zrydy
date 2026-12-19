import pytest
from werkzeug.security import generate_password_hash

from app import app, get_db, init_db


@pytest.fixture
def market_client(tmp_path):
    original = {
        "DATABASE": app.config["DATABASE"],
        "DATABASE_URL": app.config["DATABASE_URL"],
        "SECRET_KEY": app.config["SECRET_KEY"],
        "TESTING": app.config["TESTING"],
        "AUTH_RATE_LIMITS_ENABLED": app.config["AUTH_RATE_LIMITS_ENABLED"],
    }
    app.config.update(
        DATABASE=str(tmp_path / "market.db"),
        DATABASE_URL="",
        SECRET_KEY="market-test-secret",
        TESTING=True,
        AUTH_RATE_LIMITS_ENABLED=False,
    )
    init_db()
    with app.test_client() as client:
        with app.app_context():
            db = get_db()
            for full_name, username in (
                ("Business Owner", "marketowner"),
                ("Team Member", "marketmember"),
                ("Customer", "marketbuyer"),
            ):
                db.execute(
                    "INSERT INTO users (full_name, username, email, password_hash) VALUES (?, ?, ?, ?)",
                    (full_name, username, f"{username}@example.com", generate_password_hash("password123")),
                )
            db.commit()
            ids = {
                row["username"]: row["id"]
                for row in db.execute("SELECT id, username FROM users").fetchall()
            }
        with client.session_transaction() as session:
            session["user_id"] = ids["marketowner"]
        yield client, ids
    app.config.update(original)


def create_business(client):
    return client.post(
        "/businesses",
        data={
            "name": "Market Works",
            "slug": "market-works",
            "category": "Professional Services",
            "description": "A test business.",
        },
        follow_redirects=True,
    )


def create_listing(client, **overrides):
    data = {
        "title": "Website design service",
        "description": "Responsive websites for growing businesses.",
        "listing_type": "service",
        "category": "Design",
        "price_type": "quote",
        "price_amount": "",
        "currency_code": "",
    }
    data.update(overrides)
    return client.post("/business/market-works/market/new", data=data, follow_redirects=True)


def test_business_can_publish_listing_and_customer_can_enquire(market_client):
    client, ids = market_client
    create_business(client)
    response = create_listing(client)
    assert response.status_code == 200
    assert b"Website design service" in response.data

    with app.app_context():
        db = get_db()
        listing = db.execute(
            "SELECT id FROM market_listings WHERE title = ?",
            ("Website design service",),
        ).fetchone()
        listing_id = listing["id"]

    with client.session_transaction() as session:
        session["user_id"] = ids["marketbuyer"]
    response = client.post(
        f"/market/listing/{listing_id}/enquire",
        data={"message": "Please send me a quote for a small business website."},
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"Your enquiry has been sent" in response.data

    with app.app_context():
        db = get_db()
        enquiry = db.execute(
            "SELECT sender_id, business_id FROM market_enquiries WHERE listing_id = ?",
            (listing_id,),
        ).fetchone()
        assert enquiry["sender_id"] == ids["marketbuyer"]
        assert db.execute(
            "SELECT COUNT(*) FROM notifications WHERE user_id = ? AND kind = 'market_enquiry'",
            (ids["marketowner"],),
        ).fetchone()[0] == 1


def test_market_directory_searches_published_listings(market_client):
    client, _ = market_client
    create_business(client)
    create_listing(client)
    response = client.get("/market?q=website&type=service")
    assert response.status_code == 200
    assert b"Website design service" in response.data


def test_team_members_cannot_publish_or_read_customer_inbox(market_client):
    client, ids = market_client
    create_business(client)
    client.post(
        "/business/market-works/team",
        data={"username": "marketmember", "role": "member"},
    )
    with client.session_transaction() as session:
        session["user_id"] = ids["marketmember"]
    assert client.get("/business/market-works/market").status_code == 200
    assert client.get("/business/market-works/market/inbox").status_code == 403
    assert client.get("/business/market-works/market/new").status_code == 403


def test_business_team_cannot_send_customer_enquiry_to_own_listing(market_client):
    client, ids = market_client
    create_business(client)
    create_listing(client)
    with app.app_context():
        listing_id = get_db().execute(
            "SELECT id FROM market_listings WHERE title = ?",
            ("Website design service",),
        ).fetchone()["id"]
    assert client.post(
        f"/market/listing/{listing_id}/enquire",
        data={"message": "I want to enquire about this service."},
    ).status_code == 403


def test_fixed_price_requires_explicit_amount_and_currency(market_client):
    client, _ = market_client
    create_business(client)
    response = create_listing(client, price_type="fixed", price_amount="100")
    assert response.status_code == 200
    assert b"price amount and currency are required" in response.data
    with app.app_context():
        assert get_db().execute("SELECT COUNT(*) FROM market_listings").fetchone()[0] == 0
