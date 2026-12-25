from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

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
            "password": "ZrydyTestPass2026!",
            "confirm_password": "ZrydyTestPass2026!",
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
    assert b"not a legal guarantee" in details.data.lower()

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
        data={"username": "propertyowner", "password": "ZrydyTestPass2026!"},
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
        data={"username": "propertycustomer", "password": "ZrydyTestPass2026!"},
        follow_redirects=True,
    )
    my_viewings = client.get("/property/my-viewings")
    assert my_viewings.status_code == 200
    assert b"Confirmed" in my_viewings.data
    assert b"Please call when you arrive" in my_viewings.data

    # Calendar files are private to the requester and authorised business members.
    client.post("/logout")
    assert signup(client, "viewingoutsider", "viewingoutsider@example.com").status_code == 200
    assert client.get(f"/property/viewings/{viewing_id}/calendar.ics").status_code == 404
    client.post("/logout")
    client.post(
        "/login", data={"username": "propertycustomer", "password": "ZrydyTestPass2026!"},
        follow_redirects=True,
    )
    calendar = client.get(f"/property/viewings/{viewing_id}/calendar.ics")
    assert calendar.status_code == 200
    assert calendar.mimetype == "text/calendar"
    assert b"BEGIN:VCALENDAR" in calendar.data
    assert b"STATUS:CONFIRMED" in calendar.data
    assert b"DTSTART:" in calendar.data
    assert b"DTEND:" in calendar.data

    cancelled = client.post(
        f"/property/viewings/{viewing_id}/cancel", follow_redirects=True,
    )
    assert cancelled.status_code == 200
    assert b"viewing request has been cancelled" in cancelled.data.lower()


def test_business_can_manage_private_viewing_hours_and_blackouts(client):
    assert signup(client, "calendarowner", "calendarowner@example.com").status_code == 200
    created = client.post(
        "/businesses/new",
        data={"name": "Calendar Realty", "business_type": "real_estate", "visibility": "public"},
        follow_redirects=True,
    )
    assert created.status_code == 200

    page = client.get("/businesses/calendar-realty/property-availability")
    assert page.status_code == 200
    assert b"Weekly opening hours" in page.data

    saved = client.post(
        "/businesses/calendar-realty/property-availability",
        data={
            "action": "save_rules", "timezone": "Africa/Lagos",
            "day_0_start": "09:00", "day_0_end": "17:00",
            "day_1_start": "09:00", "day_1_end": "17:00",
            "day_2_start": "", "day_2_end": "",
            "day_3_start": "09:00", "day_3_end": "17:00",
            "day_4_start": "09:00", "day_4_end": "16:00",
            "day_5_start": "", "day_5_end": "",
            "day_6_start": "", "day_6_end": "",
            "slot_minutes": "30", "minimum_notice_minutes": "60",
            "booking_horizon_days": "30",
        },
        follow_redirects=True,
    )
    assert saved.status_code == 200
    assert b"Weekly viewing hours saved" in saved.data

    blackout = client.post(
        "/businesses/calendar-realty/property-availability",
        data={
            "action": "add_blackout", "start_date": "2026-12-24",
            "end_date": "2026-12-26", "reason": "Holiday closure",
        },
        follow_redirects=True,
    )
    assert blackout.status_code == 200
    assert b"Holiday closure" in blackout.data

    with app.app_context():
        from zrydy.repositories.property import (
            get_property_viewing_availability, list_property_viewing_blackouts,
        )
        business = get_db().execute(
            "SELECT id FROM business_organisations WHERE slug = 'calendar-realty'"
        ).fetchone()
        rules = get_property_viewing_availability(get_db(), business["id"])
        assert rules["timezone"] == "Africa/Lagos"
        assert rules["weekly"]["0"][0] == {"start": "09:00", "end": "17:00"}
        blackouts = list_property_viewing_blackouts(get_db(), business["id"])
        assert len(blackouts) == 1
        blackout_id = blackouts[0]["id"]

    removed = client.post(
        f"/businesses/calendar-realty/property-availability/blackouts/{blackout_id}/delete",
        follow_redirects=True,
    )
    assert removed.status_code == 200
    assert b"Unavailable dates removed" in removed.data

    client.post("/logout")
    assert signup(client, "calendarstranger", "calendarstranger@example.com").status_code == 200
    assert client.get("/businesses/calendar-realty/property-availability").status_code == 403


def test_customer_books_only_available_slots_and_cancel_releases_claim(client):
    import re
    from datetime import date

    assert signup(client, "slotowner", "slotowner@example.com").status_code == 200
    client.post(
        "/businesses/new",
        data={"name": "Slot Homes", "business_type": "real_estate", "visibility": "public"},
        follow_redirects=True,
    )
    tomorrow = date.today() + timedelta(days=1)
    schedule = {
        "action": "save_rules", "timezone": "Africa/Lagos",
        "slot_minutes": "30", "minimum_notice_minutes": "60",
        "booking_horizon_days": "30",
    }
    for weekday in range(7):
        schedule[f"day_{weekday}_start"] = "09:00" if weekday == tomorrow.weekday() else ""
        schedule[f"day_{weekday}_end"] = "10:00" if weekday == tomorrow.weekday() else ""
    saved = client.post(
        "/businesses/slot-homes/property-availability",
        data=schedule, follow_redirects=True,
    )
    assert saved.status_code == 200

    created = client.post(
        "/businesses/slot-homes/properties/new",
        data={
            "title": "Viewing slot test apartment", "transaction_type": "rent",
            "property_type": "apartment",
            "description": "A comfortable apartment close to public transport and local shops.",
            "country_code": "NG", "region": "Lagos State", "city": "Lagos",
            "price_amount": "500000", "price_currency": "NGN",
            "price_period": "monthly", "status": "published",
        },
        follow_redirects=True,
    )
    assert created.status_code == 200
    with app.app_context():
        property_id = get_db().execute(
            "SELECT id FROM property_listings WHERE slug = 'viewing-slot-test-apartment'"
        ).fetchone()["id"]

    client.post("/logout")
    assert signup(client, "slotcustomer", "slotcustomer@example.com").status_code == 200
    details = client.get(f"/property/{property_id}")
    assert details.status_code == 200
    match = re.search(rb'<option value="(20[0-9]{2}-[0-9]{2}-[0-9]{2}T09:00)">', details.data)
    assert match, "Expected the business calendar to offer a 09:00 slot tomorrow."
    preferred_at = match.group(1).decode()

    booked = client.post(
        f"/property/{property_id}/viewings",
        data={"preferred_at": preferred_at, "timezone": "Africa/Lagos"},
        follow_redirects=True,
    )
    assert booked.status_code == 200
    assert b"viewing request has been sent" in booked.data.lower()

    with app.app_context():
        row = get_db().execute(
            "SELECT id FROM property_viewing_requests WHERE property_id = ?",
            (property_id,),
        ).fetchone()
        viewing_id = row["id"]
        claims = get_db().execute(
            "SELECT COUNT(*) AS total FROM property_viewing_slot_reservations WHERE property_id = ?",
            (property_id,),
        ).fetchone()["total"]
        assert claims == 1

    client.post("/logout")
    assert signup(client, "slotcustomer2", "slotcustomer2@example.com").status_code == 200
    duplicate = client.post(
        f"/property/{property_id}/viewings",
        data={"preferred_at": preferred_at, "timezone": "Africa/Lagos"},
        follow_redirects=True,
    )
    assert duplicate.status_code == 200
    assert b"no longer available" in duplicate.data.lower()
    with app.app_context():
        total = get_db().execute(
            "SELECT COUNT(*) AS total FROM property_viewing_requests WHERE property_id = ?",
            (property_id,),
        ).fetchone()["total"]
        assert total == 1

    client.post("/logout")
    client.post(
        "/login", data={"username": "slotcustomer", "password": "ZrydyTestPass2026!"},
        follow_redirects=True,
    )
    cancelled = client.post(
        f"/property/viewings/{viewing_id}/cancel", follow_redirects=True,
    )
    assert cancelled.status_code == 200
    assert b"viewing request has been cancelled" in cancelled.data.lower()
    with app.app_context():
        remaining = get_db().execute(
            "SELECT COUNT(*) AS total FROM property_viewing_slot_reservations WHERE property_id = ?",
            (property_id,),
        ).fetchone()["total"]
        assert remaining == 0


def _create_reschedule_booking(client, suffix):
    tomorrow = datetime.now(ZoneInfo("Africa/Lagos")).date() + timedelta(days=1)
    owner = f"rescheduleowner{suffix}"
    customer = f"reschedulecustomer{suffix}"
    assert signup(client, owner, f"{owner}@example.com").status_code == 200
    client.post(
        "/businesses/new",
        data={"name": "Reschedule Homes", "business_type": "real_estate", "visibility": "public"},
        follow_redirects=True,
    )
    schedule = {
        "action": "save_rules", "timezone": "Africa/Lagos",
        "slot_minutes": "30", "minimum_notice_minutes": "60",
        "booking_horizon_days": "30",
    }
    for weekday in range(7):
        schedule[f"day_{weekday}_start"] = "09:00" if weekday == tomorrow.weekday() else ""
        schedule[f"day_{weekday}_end"] = "11:00" if weekday == tomorrow.weekday() else ""
    saved = client.post(
        "/businesses/reschedule-homes/property-availability",
        data=schedule, follow_redirects=True,
    )
    assert saved.status_code == 200
    created = client.post(
        "/businesses/reschedule-homes/properties/new",
        data={
            "title": "Reschedule viewing apartment", "transaction_type": "rent",
            "property_type": "apartment",
            "description": "A comfortable apartment close to public transport and local shops.",
            "country_code": "NG", "region": "Lagos State", "city": "Lagos",
            "price_amount": "500000", "price_currency": "NGN",
            "price_period": "monthly", "status": "published",
        },
        follow_redirects=True,
    )
    assert created.status_code == 200
    with app.app_context():
        property_id = get_db().execute(
            "SELECT id FROM property_listings WHERE slug = 'reschedule-viewing-apartment'"
        ).fetchone()["id"]
    client.post("/logout")
    assert signup(client, customer, f"{customer}@example.com").status_code == 200
    preferred_at = tomorrow.strftime("%Y-%m-%d") + "T09:00"
    booked = client.post(
        f"/property/{property_id}/viewings",
        data={"preferred_at": preferred_at, "timezone": "Africa/Lagos"},
        follow_redirects=True,
    )
    assert booked.status_code == 200
    with app.app_context():
        viewing_id = get_db().execute(
            "SELECT id FROM property_viewing_requests WHERE property_id = ?",
            (property_id,),
        ).fetchone()["id"]
    return property_id, viewing_id, owner, customer, tomorrow


def test_customer_accepts_business_reschedule_and_slot_moves_atomically(client):
    property_id, viewing_id, owner, customer, tomorrow = _create_reschedule_booking(client, "accept")
    client.post("/logout")
    client.post("/login", data={"username": owner, "password": "ZrydyTestPass2026!"}, follow_redirects=True)
    inbox = client.get("/businesses/reschedule-homes/property-viewings")
    assert inbox.status_code == 200
    proposed_local = tomorrow.strftime("%Y-%m-%d") + "T09:30"
    proposed = client.post(
        f"/businesses/reschedule-homes/property-viewings/{viewing_id}/propose-reschedule",
        data={
            "preferred_at": proposed_local, "timezone": "Africa/Lagos",
            "message": "Please come half an hour later.",
        },
        follow_redirects=True,
    )
    assert proposed.status_code == 200
    assert b"reschedule proposal sent" in proposed.data.lower()
    with app.app_context():
        proposal = get_db().execute(
            "SELECT id, proposed_at_utc, status FROM property_viewing_reschedule_proposals WHERE viewing_request_id = ?",
            (viewing_id,),
        ).fetchone()
        assert proposal["status"] == "pending"
        proposal_id = proposal["id"]
        assert proposal["proposed_at_utc"].startswith(tomorrow.strftime("%Y-%m-%d") + "T08:30")

    client.post("/logout")
    assert signup(client, customer + "other", f"{customer}other@example.com").status_code == 200
    duplicate = client.post(
        f"/property/{property_id}/viewings",
        data={"preferred_at": proposed_local, "timezone": "Africa/Lagos"},
        follow_redirects=True,
    )
    assert b"no longer available" in duplicate.data.lower()

    client.post("/logout")
    client.post("/login", data={"username": customer, "password": "ZrydyTestPass2026!"}, follow_redirects=True)
    my_viewings = client.get("/property/my-viewings")
    assert my_viewings.status_code == 200
    assert b"NEW TIME PROPOSED" in my_viewings.data
    accepted = client.post(
        f"/property/viewings/reschedules/{proposal_id}/accept", follow_redirects=True,
    )
    assert accepted.status_code == 200
    assert b"new viewing time accepted" in accepted.data.lower()
    with app.app_context():
        appointment = get_db().execute(
            "SELECT preferred_at_utc, timezone, status FROM property_viewing_requests WHERE id = ?",
            (viewing_id,),
        ).fetchone()
        reservation = get_db().execute(
            "SELECT starts_at_utc, slot_minutes FROM property_viewing_slot_reservations WHERE viewing_request_id = ?",
            (viewing_id,),
        ).fetchone()
        proposal_status = get_db().execute(
            "SELECT status FROM property_viewing_reschedule_proposals WHERE id = ?",
            (proposal_id,),
        ).fetchone()["status"]
        assert appointment["preferred_at_utc"].startswith(tomorrow.strftime("%Y-%m-%d") + "T08:30")
        assert appointment["timezone"] == "Africa/Lagos"
        assert appointment["status"] == "confirmed"
        assert reservation["starts_at_utc"] == appointment["preferred_at_utc"]
        assert reservation["slot_minutes"] == 30
        assert proposal_status == "accepted"


def test_customer_declines_reschedule_and_original_slot_remains_booked(client):
    property_id, viewing_id, owner, customer, tomorrow = _create_reschedule_booking(client, "decline")
    client.post("/logout")
    client.post("/login", data={"username": owner, "password": "ZrydyTestPass2026!"}, follow_redirects=True)
    proposed_local = tomorrow.strftime("%Y-%m-%d") + "T10:00"
    client.post(
        f"/businesses/reschedule-homes/property-viewings/{viewing_id}/propose-reschedule",
        data={"preferred_at": proposed_local, "timezone": "Africa/Lagos"},
        follow_redirects=True,
    )
    with app.app_context():
        proposal_id = get_db().execute(
            "SELECT id FROM property_viewing_reschedule_proposals WHERE viewing_request_id = ?",
            (viewing_id,),
        ).fetchone()["id"]
        original = get_db().execute(
            "SELECT preferred_at_utc FROM property_viewing_requests WHERE id = ?",
            (viewing_id,),
        ).fetchone()["preferred_at_utc"]
    client.post("/logout")
    client.post("/login", data={"username": customer, "password": "ZrydyTestPass2026!"}, follow_redirects=True)
    declined = client.post(
        f"/property/viewings/reschedules/{proposal_id}/decline", follow_redirects=True,
    )
    assert declined.status_code == 200
    assert b"original appointment remains booked" in declined.data.lower()
    with app.app_context():
        appointment = get_db().execute(
            "SELECT preferred_at_utc FROM property_viewing_requests WHERE id = ?",
            (viewing_id,),
        ).fetchone()["preferred_at_utc"]
        reservation = get_db().execute(
            "SELECT starts_at_utc FROM property_viewing_slot_reservations WHERE viewing_request_id = ?",
            (viewing_id,),
        ).fetchone()["starts_at_utc"]
        status = get_db().execute(
            "SELECT status FROM property_viewing_reschedule_proposals WHERE id = ?",
            (proposal_id,),
        ).fetchone()["status"]
        assert appointment == original
        assert reservation == original
        assert status == "declined"


def test_another_customer_cannot_accept_someone_elses_reschedule(client):
    _, viewing_id, owner, customer, tomorrow = _create_reschedule_booking(client, "private")
    client.post("/logout")
    client.post("/login", data={"username": owner, "password": "ZrydyTestPass2026!"}, follow_redirects=True)
    client.post(
        f"/businesses/reschedule-homes/property-viewings/{viewing_id}/propose-reschedule",
        data={
            "preferred_at": tomorrow.strftime("%Y-%m-%d") + "T09:30",
            "timezone": "Africa/Lagos",
        },
        follow_redirects=True,
    )
    with app.app_context():
        proposal_id = get_db().execute(
            "SELECT id FROM property_viewing_reschedule_proposals WHERE viewing_request_id = ?",
            (viewing_id,),
        ).fetchone()["id"]
    client.post("/logout")
    signup(client, customer + "other", f"{customer}other@example.com")
    denied = client.post(
        f"/property/viewings/reschedules/{proposal_id}/accept", follow_redirects=True,
    )
    assert denied.status_code == 404
    with app.app_context():
        status = get_db().execute(
            "SELECT status FROM property_viewing_reschedule_proposals WHERE id = ?",
            (proposal_id,),
        ).fetchone()["status"]
        assert status == "pending"
