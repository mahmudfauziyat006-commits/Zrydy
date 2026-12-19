from datetime import datetime, timedelta

import pytest

from app import app, get_db, init_db
from zrydy.services.property import normalize_property_listing, normalize_viewing_request


@pytest.fixture
def client(tmp_path):
    app.config["TESTING"] = True
    app.config["DATABASE_URL"] = ""
    app.config["DATABASE"] = str(tmp_path / "property-workflows.db")
    app.config["SECRET_KEY"] = "property-workflows-test-secret"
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


def test_property_validation_and_explicit_local_timezone():
    listing = normalize_property_listing({
        "title": "Modern two bedroom apartment",
        "transaction_type": "rent",
        "property_type": "apartment",
        "description": "A bright apartment close to public transport, shops and everyday services.",
        "country_code": "ng",
        "region": "Lagos State",
        "city": "Lagos",
        "neighborhood": "Ikeja",
        "bedrooms": "2",
        "bathrooms": "2",
        "parking_spaces": "1",
        "area_value": "110",
        "area_unit": "sqm",
        "price_amount": "1800000",
        "price_currency": "ngn",
        "price_period": "monthly",
        "status": "published",
    })
    assert listing["country_code"] == "NG"
    assert listing["price_currency"] == "NGN"
    assert listing["slug"] == "modern-two-bedroom-apartment"
    future = (datetime.now() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")
    viewing = normalize_viewing_request({
        "preferred_at": future,
        "timezone": "Africa/Lagos",
        "message": "I would like to view the property with my family.",
    })
    assert viewing["timezone"] == "Africa/Lagos"
    assert viewing["preferred_at_utc"].endswith("+00:00")
    with pytest.raises(ValueError):
        normalize_property_listing({
            "title": "Bad land listing", "transaction_type": "sale", "property_type": "land",
            "description": "A large parcel of land suitable for development and investment.",
            "city": "Lagos", "price_amount": "100", "price_currency": "NGN",
            "price_period": "monthly",
        })


def test_property_public_discovery_private_viewings_and_notifications(client):
    assert signup(client, "propertyowner", "propertyowner@example.com").status_code == 200
    created_business = client.post(
        "/businesses/new",
        data={"name": "Harbour Homes", "business_type": "real_estate", "visibility": "public"},
        follow_redirects=True,
    )
    assert created_business.status_code == 200
    assert b"Harbour Homes" in created_business.data

    created_property = client.post(
        "/businesses/harbour-homes/properties/new",
        data={
            "title": "Modern two bedroom apartment",
            "transaction_type": "rent",
            "property_type": "apartment",
            "description": "A bright apartment close to public transport, shops and everyday services.",
            "country_code": "NG",
            "region": "Lagos State",
            "city": "Lagos",
            "neighborhood": "Ikeja",
            "bedrooms": "2",
            "bathrooms": "2",
            "parking_spaces": "1",
            "area_value": "110",
            "area_unit": "sqm",
            "price_amount": "1800000",
            "price_currency": "NGN",
            "price_period": "monthly",
            "status": "published",
        },
        follow_redirects=True,
    )
    assert created_property.status_code == 200
    assert b"Modern two bedroom apartment" in created_property.data

    with app.app_context():
        property_row = get_db().execute(
            "SELECT id, verification_status FROM property_listings WHERE slug = 'modern-two-bedroom-apartment'"
        ).fetchone()
        property_id = property_row["id"]
        assert property_row["verification_status"] == "unverified"

    directory = client.get("/property?city=Lagos&transaction=rent&type=apartment")
    assert directory.status_code == 200
    assert b"Modern two bedroom apartment" in directory.data
    currency_match = client.get("/property?min_price=1000000&max_price=2000000&currency=NGN")
    assert b"Modern two bedroom apartment" in currency_match.data
    wrong_currency = client.get("/property?currency=USD")
    assert b"Modern two bedroom apartment" not in wrong_currency.data
    details = client.get(f"/property/{property_id}")
    assert details.status_code == 200
    assert b"not reviewed" in details.data.lower()
    assert b"exact street address is not displayed publicly" in details.data.lower()

    # A business member cannot submit a customer viewing request for their own listing.
    future = (datetime.now() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")
    owner_request = client.post(
        f"/property/{property_id}/viewings",
        data={"preferred_at": future, "timezone": "Africa/Lagos"},
    )
    assert owner_request.status_code == 403

    client.post("/logout")
    assert signup(client, "propertycustomer", "customer@example.com").status_code == 200
    requested = client.post(
        f"/property/{property_id}/viewings",
        data={
            "preferred_at": future,
            "timezone": "Africa/Lagos",
            "message": "I would like to view this apartment this week.",
        },
        follow_redirects=True,
    )
    assert requested.status_code == 200
    assert b"viewing request has been sent" in requested.data.lower()

    with app.app_context():
        viewing_id = get_db().execute(
            "SELECT id FROM property_viewing_requests WHERE property_id = ?",
            (property_id,),
        ).fetchone()["id"]
        owner_id = get_db().execute(
            "SELECT id FROM users WHERE username = 'propertyowner'"
        ).fetchone()["id"]
        assert get_db().execute(
            "SELECT id FROM notifications WHERE user_id = ? AND kind = 'property'",
            (owner_id,),
        ).fetchone() is not None

    assert client.get("/businesses/harbour-homes/property-viewings").status_code == 403
    client.post("/logout")
    client.post(
        "/login",
        data={"username": "propertyowner", "password": "secret123"},
        follow_redirects=True,
    )
    inbox = client.get("/businesses/harbour-homes/property-viewings")
    assert inbox.status_code == 200
    assert b"propertycustomer" in inbox.data
    response = client.post(
        f"/businesses/harbour-homes/property-viewings/{viewing_id}/respond",
        data={"status": "confirmed", "business_response": "Viewing confirmed. Please call when you arrive."},
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"customer notified" in response.data.lower()

    client.post("/logout")
    client.post(
        "/login",
        data={"username": "propertycustomer", "password": "secret123"},
        follow_redirects=True,
    )
    my_viewings = client.get("/property/my-viewings")
    assert my_viewings.status_code == 200
    assert b"Confirmed" in my_viewings.data
    assert b"Please call when you arrive" in my_viewings.data
