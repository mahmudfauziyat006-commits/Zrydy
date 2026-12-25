from io import BytesIO

import pytest

from app import app, get_db, init_db


@pytest.fixture
def client(tmp_path):
    app.config["TESTING"] = True
    app.config["DATABASE_URL"] = ""
    app.config["DATABASE"] = str(tmp_path / "property-verification.db")
    app.config["SECRET_KEY"] = "property-verification-test-secret"
    app.config["CAREER_PRIVATE_UPLOAD_FOLDER"] = str(tmp_path / "private-uploads")
    app.config["PRODUCTION_MODE"] = False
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


def create_business_and_property(client, slug="trust-homes"):
    response = client.post(
        "/businesses/new",
        data={"name": "Trust Homes", "business_type": "real_estate", "visibility": "public"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    response = client.post(
        f"/businesses/{slug}/properties/new",
        data={
            "title": "Verified review test apartment",
            "transaction_type": "rent",
            "property_type": "apartment",
            "description": "A secure and spacious apartment close to transport and shops.",
            "country_code": "NG",
            "city": "Lagos",
            "price_amount": "1500000",
            "price_currency": "NGN",
            "price_period": "monthly",
            "status": "published",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    with app.app_context():
        return get_db().execute(
            "SELECT id FROM property_listings WHERE organisation_id = (SELECT id FROM business_organisations WHERE slug = ?)",
            (slug,),
        ).fetchone()["id"]


def test_property_evidence_is_private_and_admin_review_is_audited(client):
    assert signup(client, "propertyagent", "agent@example.com").status_code == 200
    property_id = create_business_and_property(client)
    verification_url = f"/businesses/trust-homes/properties/{property_id}/verification"
    page = client.get(verification_url)
    assert page.status_code == 200
    assert b"Submit supporting evidence" in page.data

    invalid = client.post(
        f"/businesses/trust-homes/properties/{property_id}/evidence",
        data={
            "evidence_type": "ownership_document",
            "evidence_file": (BytesIO(b"not a pdf document"), "title.pdf", "application/pdf"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert invalid.status_code == 200
    assert b"do not match" in invalid.data.lower()

    pdf = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF"
    uploaded = client.post(
        f"/businesses/trust-homes/properties/{property_id}/evidence",
        data={
            "evidence_type": "ownership_document",
            "evidence_file": (BytesIO(pdf), "title-document.pdf", "application/pdf"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert uploaded.status_code == 200
    assert b"uploaded privately" in uploaded.data.lower()
    assert b"storage_key" not in uploaded.data.lower()

    with app.app_context():
        listing = get_db().execute(
            "SELECT verification_status FROM property_listings WHERE id = ?", (property_id,)
        ).fetchone()
        evidence = get_db().execute(
            "SELECT id, storage_key, size_bytes FROM property_verification_evidence WHERE property_id = ?",
            (property_id,),
        ).fetchone()
        evidence_id = evidence["id"]
        assert listing["verification_status"] == "pending"
        assert evidence["storage_key"].startswith("property-evidence/")
        assert evidence["size_bytes"] == len(pdf)

    business_download = client.get(
        f"/businesses/trust-homes/properties/{property_id}/evidence/{evidence_id}/download"
    )
    assert business_download.status_code == 200
    assert business_download.data == pdf
    assert business_download.headers["Cache-Control"] == "private, no-store"
    assert "attachment" in business_download.headers["Content-Disposition"].lower()

    with app.app_context():
        get_db().execute("UPDATE users SET is_admin = 1 WHERE username = 'propertyagent'")
        get_db().commit()

    queue = client.get("/admin/property-verification")
    assert queue.status_code == 200
    assert b"Verified review test apartment" in queue.data
    assert b"title-document.pdf" in queue.data
    admin_download = client.get(f"/admin/property-verification/evidence/{evidence_id}/download")
    assert admin_download.status_code == 200
    assert admin_download.data == pdf

    approved = client.post(
        f"/admin/property-verification/{property_id}/review",
        data={"decision": "verified", "reason": "Reviewed the submitted ownership document and recorded the limitations."},
        follow_redirects=True,
    )
    assert approved.status_code == 200
    assert b"review recorded" in approved.data.lower()
    public = client.get(f"/property/{property_id}")
    assert public.status_code == 200
    assert b"Evidence reviewed" in public.data
    assert b"not a legal guarantee" in public.data.lower()

    with app.app_context():
        events = get_db().execute(
            "SELECT action, previous_status, new_status, reason FROM property_verification_events WHERE property_id = ? ORDER BY id",
            (property_id,),
        ).fetchall()
        assert [event["action"] for event in events] == ["evidence_submitted", "review_decision"]
        assert events[-1]["new_status"] == "verified"
        assert "limitations" in events[-1]["reason"]


def test_only_platform_admin_can_review_and_rejected_property_is_not_public(client):
    assert signup(client, "propertyagent2", "agent2@example.com").status_code == 200
    property_id = create_business_and_property(client, slug="trust-homes")
    pdf = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF"
    client.post(
        f"/businesses/trust-homes/properties/{property_id}/evidence",
        data={
            "evidence_type": "agent_authority",
            "evidence_file": (BytesIO(pdf), "authority.pdf", "application/pdf"),
        },
        content_type="multipart/form-data",
    )
    assert client.get("/admin/property-verification").status_code == 403
    assert client.post(
        f"/admin/property-verification/{property_id}/review",
        data={"decision": "verified", "reason": "A sufficiently detailed review note."},
    ).status_code == 403

    with app.app_context():
        get_db().execute("UPDATE users SET is_admin = 1 WHERE username = 'propertyagent2'")
        get_db().commit()

    rejected = client.post(
        f"/admin/property-verification/{property_id}/review",
        data={"decision": "rejected", "reason": "The submitted authority document is incomplete and cannot support this listing."},
        follow_redirects=True,
    )
    assert rejected.status_code == 200
    with app.app_context():
        listing = get_db().execute(
            "SELECT status, verification_status FROM property_listings WHERE id = ?",
            (property_id,),
        ).fetchone()
        assert listing["status"] == "draft"
        assert listing["verification_status"] == "rejected"
    assert client.get(f"/property/{property_id}").status_code == 404


def test_property_evidence_access_is_limited_to_business_members(client):
    assert signup(client, "listingowner", "owner@example.com").status_code == 200
    property_id = create_business_and_property(client)
    client.post("/logout")
    assert signup(client, "outsider", "outsider@example.com").status_code == 200
    assert client.get(
        f"/businesses/trust-homes/properties/{property_id}/verification"
    ).status_code == 403
    assert client.post(
        f"/businesses/trust-homes/properties/{property_id}/evidence",
        data={"evidence_type": "other"},
    ).status_code == 403
