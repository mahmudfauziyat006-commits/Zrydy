from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from app import app, get_db, init_db
from zrydy.services.market_bookings import format_market_booking_time, normalize_service_booking


@pytest.fixture
def client(tmp_path):
    app.config["TESTING"] = True
    app.config["DATABASE_URL"] = ""
    app.config["DATABASE"] = str(tmp_path / "market-bookings.db")
    app.config["SECRET_KEY"] = "market-bookings-test-secret"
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


def create_service_listing(owner):
    assert signup(owner, "bookingowner", "bookingowner@example.com").status_code == 200
    response = owner.post(
        "/businesses/new",
        data={"name": "Booking Services", "business_type": "services", "visibility": "public"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    response = owner.post(
        "/businesses/booking-services/listings/new",
        data={
            "title": "Professional laptop repair",
            "listing_type": "service",
            "category": "Technology",
            "description": "Professional laptop diagnostics and repair services.",
            "price_type": "quote",
            "country_code": "NG",
            "city": "Lagos",
            "status": "published",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    with app.app_context():
        row = get_db().execute(
            "SELECT id FROM business_listings WHERE slug = 'professional-laptop-repair'"
        ).fetchone()
        return int(row["id"])


def future_local_time():
    now = datetime.now(ZoneInfo("Africa/Lagos"))
    value = (now + timedelta(days=3)).replace(minute=0, second=0, microsecond=0)
    return value.strftime("%Y-%m-%dT%H:%M")


def booking_form(start, message="Please diagnose my laptop and explain the repair options."):
    return {
        "requested_start": start,
        "timezone": "Africa/Lagos",
        "duration_minutes": "60",
        "message": message,
    }


def test_booking_validation_and_dst_safety():
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    valid = normalize_service_booking(
        {
            "requested_start": "2026-01-03T12:00",
            "timezone": "Africa/Lagos",
            "duration_minutes": "60",
            "message": "Please inspect and repair my laptop.",
        },
        now=now,
    )
    assert valid["customer_timezone"] == "Africa/Lagos"
    assert valid["requested_start_utc"] == datetime(2026, 1, 3, 11, 0)

    with pytest.raises(ValueError, match="does not exist"):
        normalize_service_booking(
            {
                "requested_start": "2026-03-08T02:30",
                "timezone": "America/New_York",
                "duration_minutes": "60",
                "message": "Please inspect and repair my laptop.",
            },
            now=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
    with pytest.raises(ValueError, match="occurs twice"):
        normalize_service_booking(
            {
                "requested_start": "2026-11-01T01:30",
                "timezone": "America/New_York",
                "duration_minutes": "60",
                "message": "Please inspect and repair my laptop.",
            },
            now=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
    with pytest.raises(ValueError, match="IANA time zone"):
        normalize_service_booking(
            {
                "requested_start": "2026-01-03T12:00",
                "timezone": "Not/A_Timezone",
                "duration_minutes": "60",
                "message": "Please inspect and repair my laptop.",
            },
            now=now,
        )


def test_customer_can_request_and_cancel_service_booking(client):
    listing_id = create_service_listing(client)
    client.post("/logout")
    assert signup(client, "bookingcustomer", "customer@example.com").status_code == 200

    requested = client.post(
        f"/market/listings/{listing_id}/bookings",
        data=booking_form(future_local_time()),
        follow_redirects=True,
    )
    assert requested.status_code == 200
    assert b"My service bookings" in requested.data
    assert b"Pending" in requested.data

    with app.app_context():
        row = get_db().execute(
            "SELECT id, status, customer_timezone FROM business_service_bookings"
        ).fetchone()
        booking_id = row["id"]
        assert row["status"] == "pending"
        assert row["customer_timezone"] == "Africa/Lagos"

    cancelled = client.post(
        f"/market/my-bookings/{booking_id}/cancel", follow_redirects=True,
    )
    assert cancelled.status_code == 200
    with app.app_context():
        status = get_db().execute(
            "SELECT status FROM business_service_bookings WHERE id = ?", (booking_id,)
        ).fetchone()["status"]
        assert status == "cancelled"


def test_business_confirms_only_one_overlapping_appointment(client):
    listing_id = create_service_listing(client)
    with app.app_context():
        owner_id = get_db().execute(
            "SELECT id FROM users WHERE username = 'bookingowner'"
        ).fetchone()["id"]
    client.post("/logout")
    assert signup(client, "customerone", "one@example.com").status_code == 200
    start = future_local_time()
    first = client.post(
        f"/market/listings/{listing_id}/bookings",
        data=booking_form(start),
        follow_redirects=True,
    )
    assert first.status_code == 200
    client.post("/logout")
    assert signup(client, "customertwo", "two@example.com").status_code == 200
    second = client.post(
        f"/market/listings/{listing_id}/bookings",
        data=booking_form(start),
        follow_redirects=True,
    )
    assert second.status_code == 200

    with app.app_context():
        ids = [row["id"] for row in get_db().execute(
            "SELECT id FROM business_service_bookings ORDER BY id"
        ).fetchall()]
    with client.session_transaction() as current_session:
        current_session["user_id"] = owner_id
    inbox = client.get("/businesses/booking-services/bookings")
    assert inbox.status_code == 200
    assert b"Service booking requests" in inbox.data

    confirmed = client.post(
        f"/businesses/booking-services/bookings/{ids[0]}/status",
        data={"status": "confirmed"},
        follow_redirects=True,
    )
    assert confirmed.status_code == 200
    conflict = client.post(
        f"/businesses/booking-services/bookings/{ids[1]}/status",
        data={"status": "confirmed"},
        follow_redirects=True,
    )
    assert conflict.status_code == 200
    assert b"overlaps another confirmed appointment" in conflict.data

    with app.app_context():
        rows = get_db().execute(
            "SELECT status FROM business_service_bookings ORDER BY id"
        ).fetchall()
        assert [row["status"] for row in rows] == ["confirmed", "pending"]

    too_early = client.post(
        f"/businesses/booking-services/bookings/{ids[0]}/status",
        data={"status": "completed"},
        follow_redirects=True,
    )
    assert too_early.status_code == 200
    assert b"scheduled end has passed" in too_early.data
    with app.app_context():
        get_db().execute(
            "UPDATE business_service_bookings SET requested_start_utc = ? WHERE id = ?",
            (datetime.utcnow() - timedelta(hours=3), ids[0]),
        )
        get_db().commit()
    completed = client.post(
        f"/businesses/booking-services/bookings/{ids[0]}/status",
        data={"status": "completed"},
        follow_redirects=True,
    )
    assert completed.status_code == 200
    with app.app_context():
        status = get_db().execute(
            "SELECT status FROM business_service_bookings WHERE id = ?", (ids[0],)
        ).fetchone()["status"]
        assert status == "completed"


def test_product_listing_cannot_receive_service_booking_and_customer_isolation(client):
    listing_id = create_service_listing(client)
    with app.app_context():
        get_db().execute(
            "UPDATE business_listings SET listing_type = 'product' WHERE id = ?",
            (listing_id,),
        )
        get_db().commit()
    client.post("/logout")
    assert signup(client, "productcustomer", "productcustomer@example.com").status_code == 200
    response = client.post(
        f"/market/listings/{listing_id}/bookings",
        data=booking_form(future_local_time()),
    )
    assert response.status_code == 400

    client.post("/logout")
    assert signup(client, "bookingoutsider", "outsider@example.com").status_code == 200
    denied = client.get("/businesses/booking-services/bookings")
    assert denied.status_code in {403, 404}


def test_booking_time_display_uses_explicit_customer_timezone():
    utc_value = datetime(2026, 12, 21, 12, 0)
    assert "13:00" in format_market_booking_time(utc_value, "Africa/Lagos")
    assert "12:00" in format_market_booking_time(utc_value, "UTC")
