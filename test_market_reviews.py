from datetime import datetime, timedelta

import pytest

from app import app, get_db, init_db
from zrydy.services.market_reviews import normalize_market_review


@pytest.fixture
def client(tmp_path):
    app.config["TESTING"] = True
    app.config["DATABASE_URL"] = ""
    app.config["DATABASE"] = str(tmp_path / "market-reviews.db")
    app.config["SECRET_KEY"] = "market-reviews-test-secret"
    init_db()
    with app.test_client() as test_client:
        yield test_client


def signup(client, username, email):
    return client.post(
        "/signup",
        data={
            "full_name": username.title(), "username": username, "email": email,
            "password": "secret123", "confirm_password": "secret123",
        },
        follow_redirects=True,
    )


def test_review_validation():
    assert normalize_market_review({"rating": "5", "review": "Excellent service."}) == {
        "rating": 5, "body": "Excellent service.",
    }
    with pytest.raises(ValueError):
        normalize_market_review({"rating": "6", "review": "Not valid."})
    with pytest.raises(ValueError):
        normalize_market_review({"rating": "0", "review": ""})
    with pytest.raises(ValueError):
        normalize_market_review({"rating": "4", "review": "x" * 2001})


def test_only_customer_with_completed_booking_can_review_and_business_can_respond(client):
    assert signup(client, "reviewowner", "reviewowner@example.com").status_code == 200
    client.post(
        "/businesses/new",
        data={"name": "Review Services", "business_type": "services", "visibility": "public"},
        follow_redirects=True,
    )
    client.post(
        "/businesses/review-services/listings/new",
        data={
            "title": "Professional device repair", "listing_type": "service",
            "category": "Technology",
            "description": "Professional device diagnostics, repair and maintenance.",
            "price_type": "quote", "country_code": "NG", "city": "Lagos",
            "status": "published",
        },
        follow_redirects=True,
    )
    with app.app_context():
        owner_id = get_db().execute(
            "SELECT id FROM users WHERE username = 'reviewowner'"
        ).fetchone()["id"]
        listing = get_db().execute(
            "SELECT id, organisation_id FROM business_listings WHERE slug = 'professional-device-repair'"
        ).fetchone()
        listing_id = listing["id"]
    client.post("/logout")
    assert signup(client, "reviewcustomer", "reviewcustomer@example.com").status_code == 200
    future = (datetime.utcnow() + timedelta(days=3)).replace(minute=0, second=0, microsecond=0)
    response = client.post(
        f"/market/listings/{listing_id}/bookings",
        data={
            "requested_start": future.strftime("%Y-%m-%dT%H:%M"),
            "timezone": "Africa/Lagos", "duration_minutes": "60",
            "message": "Please inspect my device and provide a repair estimate.",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    with app.app_context():
        booking_id = get_db().execute(
            "SELECT id FROM business_service_bookings"
        ).fetchone()["id"]
        get_db().execute(
            "UPDATE business_service_bookings SET status = 'completed' WHERE id = ?",
            (booking_id,),
        )
        get_db().commit()

    published = client.post(
        f"/market/my-bookings/{booking_id}/review",
        data={"rating": "5", "review": "Clear communication and excellent service."},
        follow_redirects=True,
    )
    assert published.status_code == 200
    assert b"verified review has been published" in published.data
    duplicate = client.post(
        f"/market/my-bookings/{booking_id}/review",
        data={"rating": "1", "review": "Duplicate attempt."},
        follow_redirects=True,
    )
    assert b"already reviewed" in duplicate.data

    with app.app_context():
        rows = get_db().execute(
            "SELECT rating, body FROM business_service_reviews WHERE booking_id = ?",
            (booking_id,),
        ).fetchall()
        assert len(rows) == 1 and rows[0]["rating"] == 5
    detail = client.get(f"/market/listings/{listing_id}")
    assert b"Customer reviews" in detail.data
    assert b"Clear communication and excellent service." in detail.data
    assert b"5.0 / 5" in detail.data

    client.post("/logout")
    client.post(
        "/login", data={"username": "reviewowner", "password": "secret123"},
        follow_redirects=True,
    )
    inbox = client.get("/businesses/review-services/reviews")
    assert inbox.status_code == 200
    assert b"Customer reviews" in inbox.data
    response = client.post(
        "/businesses/review-services/reviews/1/respond",
        data={"response": "Thank you for trusting our service team."},
        follow_redirects=True,
    )
    assert response.status_code == 200
    detail = client.get(f"/market/listings/{listing_id}")
    assert b"Thank you for trusting our service team." in detail.data

    # A different account can report a published review; admins can hide and restore it.
    report = client.post(
        "/market/reviews/1/report",
        data={"reason": "fake", "details": "Please investigate this review."},
        follow_redirects=True,
    )
    assert report.status_code == 200
    assert b"report has been sent" in report.data
    duplicate_report = client.post(
        "/market/reviews/1/report",
        data={"reason": "spam", "details": "Duplicate report."},
        follow_redirects=True,
    )
    assert b"already reported" in duplicate_report.data
    with app.app_context():
        get_db().execute(
            "UPDATE users SET is_admin = 1 WHERE username = 'reviewowner'"
        )
        get_db().commit()
    queue = client.get("/admin/market-reviews")
    assert queue.status_code == 200
    assert b"Please investigate this review." in queue.data
    hidden = client.post(
        "/admin/market-reviews/action",
        data={"action": "hide", "review_id": "1", "note": "Confirmed policy violation."},
        follow_redirects=True,
    )
    assert hidden.status_code == 200
    detail = client.get(f"/market/listings/{listing_id}")
    assert b"Clear communication and excellent service." not in detail.data
    assert b"No verified customer reviews yet." in detail.data
    restored = client.post(
        "/admin/market-reviews/action",
        data={"action": "restore", "review_id": "1", "note": "Review restored after appeal."},
        follow_redirects=True,
    )
    assert restored.status_code == 200
    detail = client.get(f"/market/listings/{listing_id}")
    assert b"Clear communication and excellent service." in detail.data


def test_uncompleted_booking_and_other_customer_cannot_review(client):
    assert signup(client, "reviewowner2", "reviewowner2@example.com").status_code == 200
    client.post(
        "/businesses/new",
        data={"name": "Review Studio", "business_type": "services", "visibility": "public"},
        follow_redirects=True,
    )
    client.post(
        "/businesses/review-studio/listings/new",
        data={
            "title": "Phone screen repair", "listing_type": "service",
            "category": "Repairs",
            "description": "Reliable screen replacement and device diagnostics.",
            "price_type": "quote", "country_code": "NG", "city": "Lagos",
            "status": "published",
        },
        follow_redirects=True,
    )
    with app.app_context():
        listing_id = get_db().execute(
            "SELECT id FROM business_listings WHERE slug = 'phone-screen-repair'"
        ).fetchone()["id"]
    client.post("/logout")
    assert signup(client, "reviewcustomer2", "reviewcustomer2@example.com").status_code == 200
    future = (datetime.utcnow() + timedelta(days=3)).replace(minute=0, second=0, microsecond=0)
    client.post(
        f"/market/listings/{listing_id}/bookings",
        data={
            "requested_start": future.strftime("%Y-%m-%dT%H:%M"),
            "timezone": "Africa/Lagos", "duration_minutes": "60",
            "message": "Please inspect my phone and advise on repair.",
        },
        follow_redirects=True,
    )
    with app.app_context():
        booking_id = get_db().execute(
            "SELECT id FROM business_service_bookings"
        ).fetchone()["id"]
    response = client.post(
        f"/market/my-bookings/{booking_id}/review",
        data={"rating": "4", "review": "Good."},
    )
    assert response.status_code == 404
    client.post("/logout")
    assert signup(client, "reviewoutsider", "reviewoutsider@example.com").status_code == 200
    response = client.post(
        f"/market/my-bookings/{booking_id}/review",
        data={"rating": "4", "review": "I did not attend."},
    )
    assert response.status_code == 404
