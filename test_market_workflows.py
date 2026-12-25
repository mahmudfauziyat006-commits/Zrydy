import pytest

from app import app, get_db, init_db
from zrydy.services.businesses import role_allows
from zrydy.services.market import normalize_enquiry_message, normalize_enquiry_response, normalize_listing


@pytest.fixture
def client(tmp_path):
    app.config["TESTING"] = True
    app.config["DATABASE_URL"] = ""
    app.config["DATABASE"] = str(tmp_path / "market-workflows.db")
    app.config["SECRET_KEY"] = "market-workflows-test-secret"
    app.config["PUBLIC_BASE_URL"] = "https://zrydy.example.test"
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
            "password": "ZrydyTestPass2026!",
            "confirm_password": "ZrydyTestPass2026!",
        },
        follow_redirects=True,
    )


def test_listing_validation_preserves_decimal_precision():
    listing = normalize_listing({
        "title": "Laptop repair",
        "listing_type": "service",
        "category": "Repairs",
        "description": "Professional laptop diagnosis and repair.",
        "price_type": "from",
        "price_amount": "12500.50",
        "price_currency": "ngn",
        "country_code": "ng",
        "city": "Lagos",
        "status": "published",
    })
    assert str(listing["price_amount"]) == "12500.50"
    assert listing["price_currency"] == "NGN"
    assert listing["country_code"] == "NG"

    with pytest.raises(ValueError):
        normalize_listing({
            "title": "Invalid",
            "listing_type": "other",
            "category": "Repairs",
            "description": "Description long enough",
        })


def test_enquiry_and_quote_validation():
    assert role_allows("owner", "manage_inquiries")
    assert role_allows("editor", "manage_inquiries")
    assert not role_allows("analyst", "manage_inquiries")
    assert normalize_enquiry_message("Please tell me more about availability.") == "Please tell me more about availability."
    response = normalize_enquiry_response({
        "response": "Yes, we can help with this request.",
        "quote_amount": "250.75",
        "quote_currency": "ngn",
    })
    assert str(response["quote_amount"]) == "250.75"
    assert response["quote_currency"] == "NGN"
    with pytest.raises(ValueError):
        normalize_enquiry_message("short")


def test_market_listing_enquiry_and_private_business_inbox(client):
    assert signup(client, "marketowner", "owner@example.com").status_code == 200
    created_business = client.post(
        "/businesses/new",
        data={"name": "Lagos Tech Works", "business_type": "services", "visibility": "public"},
        follow_redirects=True,
    )
    assert created_business.status_code == 200
    assert b"Lagos Tech Works" in created_business.data

    listing_response = client.post(
        "/businesses/lagos-tech-works/listings/new",
        data={
            "title": "Laptop repair and diagnostics",
            "listing_type": "service",
            "category": "Technology",
            "description": "Professional laptop diagnostics, repairs, and maintenance.",
            "price_type": "from",
            "price_amount": "12500.50",
            "price_currency": "NGN",
            "country_code": "NG",
            "city": "Lagos",
            "status": "published",
        },
        follow_redirects=True,
    )
    assert listing_response.status_code == 200
    assert b"Laptop repair and diagnostics" in listing_response.data

    with app.app_context():
        listing = get_db().execute(
            "SELECT id FROM business_listings WHERE slug = 'laptop-repair-and-diagnostics'"
        ).fetchone()
        listing_id = listing["id"]

    market_page = client.get("/market")
    assert market_page.status_code == 200
    assert b"Laptop repair and diagnostics" in market_page.data

    client.post("/logout")
    assert signup(client, "marketcustomer", "customer@example.com").status_code == 200
    message = "I need a laptop repaired. Can you confirm your availability this week?"
    sent = client.post(
        f"/market/listings/{listing_id}/enquiries",
        data={"message": message},
        follow_redirects=True,
    )
    assert sent.status_code == 200
    assert b"Your enquiry has been sent privately" in sent.data
    assert message.encode() in sent.data

    # A customer can see their own enquiry, but cannot open the business inbox.
    forbidden = client.get("/businesses/lagos-tech-works/enquiries")
    assert forbidden.status_code == 403

    client.post("/logout")
    login = client.post(
        "/login",
        data={"username": "marketowner", "password": "ZrydyTestPass2026!"},
        follow_redirects=True,
    )
    assert login.status_code == 200
    inbox = client.get("/businesses/lagos-tech-works/enquiries")
    assert inbox.status_code == 200
    assert message.encode() in inbox.data

    with app.app_context():
        enquiry = get_db().execute(
            "SELECT id FROM business_inquiries WHERE listing_id = ?", (listing_id,)
        ).fetchone()
        enquiry_id = enquiry["id"]

    reply = "We can inspect the laptop tomorrow. Please bring the charger."
    responded = client.post(
        f"/businesses/lagos-tech-works/enquiries/{enquiry_id}/respond",
        data={"response": reply, "quote_amount": "25000", "quote_currency": "NGN"},
        follow_redirects=True,
    )
    assert responded.status_code == 200
    assert b"Your response has been sent to the customer" in responded.data

    client.post("/logout")
    client.post(
        "/login",
        data={"username": "marketcustomer", "password": "ZrydyTestPass2026!"},
        follow_redirects=True,
    )
    my_enquiries = client.get("/market/my-enquiries")
    assert my_enquiries.status_code == 200
    assert reply.encode() in my_enquiries.data
    assert b"25,000" in my_enquiries.data or b"25000" in my_enquiries.data


def test_business_can_edit_market_listing_and_editor_can_publish_but_analyst_cannot(client):
    assert signup(client, "marketeditowner", "marketeditowner@example.com").status_code == 200
    client.post(
        "/businesses/new",
        data={"name": "Market Edit Studio", "business_type": "services", "visibility": "public"},
        follow_redirects=True,
    )
    created = client.post(
        "/businesses/market-edit-studio/listings/new",
        data={
            "title": "Original laptop repair", "listing_type": "service",
            "category": "Repairs",
            "description": "Professional laptop diagnosis and repair for local customers.",
            "price_type": "from", "price_amount": "12000",
            "price_currency": "NGN", "country_code": "NG", "city": "Lagos",
            "status": "published",
        },
        follow_redirects=True,
    )
    assert created.status_code == 200
    with app.app_context():
        owner_id = get_db().execute(
            "SELECT id FROM users WHERE username = 'marketeditowner'"
        ).fetchone()["id"]
        organisation_id = get_db().execute(
            "SELECT id FROM business_organisations WHERE slug = 'market-edit-studio'"
        ).fetchone()["id"]
        listing_id = get_db().execute(
            "SELECT id FROM business_listings WHERE organisation_id = ?",
            (organisation_id,),
        ).fetchone()["id"]

    client.post("/logout")
    assert signup(client, "marketeditor", "marketeditor@example.com").status_code == 200
    with app.app_context():
        editor_id = get_db().execute(
            "SELECT id FROM users WHERE username = 'marketeditor'"
        ).fetchone()["id"]
        get_db().execute(
            """INSERT INTO business_memberships
               (organisation_id, user_id, role, invited_by, joined_at)
               VALUES (?, ?, 'editor', ?, CURRENT_TIMESTAMP)""",
            (organisation_id, editor_id, owner_id),
        )
        get_db().commit()

    updated = client.post(
        f"/businesses/market-edit-studio/listings/{listing_id}/edit",
        data={
            "title": "Updated laptop repair service", "listing_type": "service",
            "category": "Computer repairs",
            "description": "Updated service details with diagnostics, repairs and support.",
            "price_type": "fixed", "price_amount": "15000",
            "price_currency": "NGN", "country_code": "NG", "city": "Ikeja",
            "status": "archived",
        },
        follow_redirects=True,
    )
    assert updated.status_code == 200
    assert b"Market listing updated" in updated.data
    with app.app_context():
        listing = get_db().execute(
            "SELECT title, slug, status, city, price_amount FROM business_listings WHERE id = ?",
            (listing_id,),
        ).fetchone()
        assert listing["title"] == "Updated laptop repair service"
        assert listing["slug"] == "updated-laptop-repair-service"
        assert listing["status"] == "archived"
        assert listing["city"] == "Ikeja"
        assert str(listing["price_amount"]) == "15000"

    editor_publish = client.post(
        f"/businesses/market-edit-studio/listings/{listing_id}/status",
        data={"status": "published"}, follow_redirects=True,
    )
    assert editor_publish.status_code == 200
    with app.app_context():
        assert get_db().execute(
            "SELECT status FROM business_listings WHERE id = ?", (listing_id,)
        ).fetchone()["status"] == "published"
    public_detail = client.get(f"/market/listings/{listing_id}")
    assert public_detail.status_code == 200
    assert b"Updated laptop repair service" in public_detail.data

    client.post("/logout")
    assert signup(client, "marketanalyst", "marketanalyst@example.com").status_code == 200
    with app.app_context():
        analyst_id = get_db().execute(
            "SELECT id FROM users WHERE username = 'marketanalyst'"
        ).fetchone()["id"]
        get_db().execute(
            """INSERT INTO business_memberships
               (organisation_id, user_id, role, invited_by, joined_at)
               VALUES (?, ?, 'analyst', ?, CURRENT_TIMESTAMP)""",
            (organisation_id, analyst_id, owner_id),
        )
        get_db().commit()
    forbidden_edit = client.post(
        f"/businesses/market-edit-studio/listings/{listing_id}/edit",
        data={
            "title": "Intrusion", "listing_type": "service", "category": "Other",
            "description": "An analyst cannot edit listing content.",
            "price_type": "quote", "status": "draft",
        },
    )
    assert forbidden_edit.status_code == 403
    forbidden_status = client.post(
        f"/businesses/market-edit-studio/listings/{listing_id}/status",
        data={"status": "archived"},
    )
    assert forbidden_status.status_code == 403

    client.post("/logout")
    assert signup(client, "marketoutsider", "marketoutsider@example.com").status_code == 200
    forbidden_edit = client.post(
        f"/businesses/market-edit-studio/listings/{listing_id}/edit",
        data={
            "title": "Intrusion", "listing_type": "service", "category": "Other",
            "description": "This edit should not be permitted for an unrelated user.",
            "price_type": "quote", "status": "draft",
        },
    )
    assert forbidden_edit.status_code in {403, 404}
