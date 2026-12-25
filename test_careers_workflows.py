from datetime import datetime, timedelta
from io import BytesIO

import pytest

from app import app, get_db, init_db
from zrydy.services.businesses import role_allows
from zrydy.services.careers import (
    normalize_candidate_profile, normalize_cover_letter, normalize_interview, normalize_job,
)


@pytest.fixture
def client(tmp_path):
    app.config["TESTING"] = True
    app.config["DATABASE_URL"] = ""
    app.config["DATABASE"] = str(tmp_path / "careers-workflows.db")
    app.config["SECRET_KEY"] = "careers-workflows-test-secret"
    app.config["PUBLIC_BASE_URL"] = "https://zrydy.example.test"
    app.config["PRODUCTION_MODE"] = False
    app.config["CAREER_PRIVATE_UPLOAD_FOLDER"] = str(tmp_path / "private")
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


def test_career_profile_job_and_interview_validation():
    profile = normalize_candidate_profile({
        "headline": "Junior software developer",
        "summary": "Building useful software and learning every day.",
        "skills": "Python, Flask, SQL",
        "location": "Lagos",
        "country_code": "ng",
        "portfolio_url": "https://portfolio.example.test",
    })
    assert profile["country_code"] == "NG"
    job = normalize_job({
        "title": "Junior Python Developer",
        "job_type": "internship",
        "workplace": "remote",
        "location": "Anywhere",
        "country_code": "NG",
        "description": "Work with our engineering team to build and maintain web applications.",
        "requirements": "Basic Python knowledge and willingness to learn.",
        "salary_min": "50000.00",
        "salary_max": "80000.00",
        "salary_currency": "ngn",
        "status": "published",
    })
    assert str(job["salary_min"]) == "50000.00"
    assert job["salary_currency"] == "NGN"
    assert role_allows("owner", "manage_recruitment")
    assert role_allows("editor", "manage_recruitment")
    assert not role_allows("analyst", "manage_recruitment")
    with pytest.raises(ValueError):
        normalize_cover_letter("too short")
    tomorrow = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
    interview = normalize_interview({
        "scheduled_at": tomorrow,
        "timezone": "Africa/Lagos",
        "duration_minutes": "45",
        "interview_type": "video",
        "location_or_link": "https://meet.example.test/room",
    })
    assert interview["timezone"] == "Africa/Lagos"
    assert interview["scheduled_at_utc"].endswith("+00:00")
    with pytest.raises(ValueError):
        normalize_interview({
            "scheduled_at": tomorrow, "timezone": "Not/AZone",
            "duration_minutes": "45", "interview_type": "video",
        })


def test_careers_application_employer_review_cv_privacy_and_interviews(client):
    assert signup(client, "careersowner", "owner@example.com").status_code == 200
    business = client.post(
        "/businesses/new",
        data={"name": "Northstar Digital", "business_type": "technology", "visibility": "public"},
        follow_redirects=True,
    )
    assert business.status_code == 200
    assert b"Northstar Digital" in business.data

    created_job = client.post(
        "/businesses/northstar-digital/jobs/new",
        data={
            "title": "Junior Python Developer",
            "job_type": "internship",
            "workplace": "remote",
            "location": "Remote",
            "country_code": "NG",
            "description": "Work with our engineering team to build and maintain web applications for customers.",
            "requirements": "Basic Python knowledge, communication, and willingness to learn.",
            "salary_min": "50000",
            "salary_max": "80000",
            "salary_currency": "NGN",
            "status": "published",
        },
        follow_redirects=True,
    )
    assert created_job.status_code == 200
    assert b"Junior Python Developer" in created_job.data

    with app.app_context():
        job_id = get_db().execute(
            "SELECT id FROM career_jobs WHERE slug = 'junior-python-developer'"
        ).fetchone()["id"]

    public_jobs = client.get("/careers")
    assert public_jobs.status_code == 200
    assert b"Junior Python Developer" in public_jobs.data

    client.post("/logout")
    assert signup(client, "candidateone", "candidate@example.com").status_code == 200
    saved_profile = client.post(
        "/careers/profile",
        data={
            "headline": "Junior software developer",
            "summary": "I build practical web applications and enjoy solving problems.",
            "skills": "Python, Flask, SQL, communication",
            "location": "Lagos",
            "country_code": "NG",
            "portfolio_url": "https://portfolio.example.test",
        },
        follow_redirects=True,
    )
    assert saved_profile.status_code == 200
    assert b"candidate profile has been saved" in saved_profile.data.lower()

    # PDF content is checked, stored in the private folder, and never served as a public URL.
    upload = client.post(
        "/careers/documents/upload",
        data={"cv_file": (BytesIO(b"%PDF-1.7\nPrivate CV content\n%%EOF"), "candidate-cv.pdf")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert upload.status_code == 200
    assert b"uploaded privately" in upload.data.lower()
    with app.app_context():
        document = get_db().execute(
            "SELECT id, storage_key FROM career_documents WHERE user_id = "
            "(SELECT id FROM users WHERE username = 'candidateone')"
        ).fetchone()
        job_id = get_db().execute("SELECT id FROM career_jobs WHERE slug = 'junior-python-developer'").fetchone()["id"]
    document_id = document["id"]
    assert document["storage_key"].startswith("career-cvs/")
    own_download = client.get(f"/careers/documents/{document_id}/download")
    assert own_download.status_code == 200
    assert own_download.data.startswith(b"%PDF-")

    cover_letter = "I am interested in this role because I have built small Flask applications and want to grow with your team."
    applied = client.post(
        f"/careers/jobs/{job_id}/apply",
        data={"cover_letter": cover_letter, "cv_document_id": str(document_id)},
        follow_redirects=True,
    )
    assert applied.status_code == 200
    assert b"Your application has been submitted" in applied.data
    assert cover_letter.encode() in applied.data

    duplicate = client.post(
        f"/careers/jobs/{job_id}/apply",
        data={"cover_letter": cover_letter, "cv_document_id": str(document_id)},
        follow_redirects=True,
    )
    assert b"already applied" in duplicate.data.lower()

    # An applicant cannot read the employer's private applicant dashboard.
    assert client.get("/businesses/northstar-digital/applications").status_code == 403

    client.post("/logout")
    owner_login = client.post(
        "/login",
        data={"username": "careersowner", "password": "ZrydyTestPass2026!"},
        follow_redirects=True,
    )
    assert owner_login.status_code == 200
    dashboard = client.get("/businesses/northstar-digital/applications")
    assert dashboard.status_code == 200
    assert b"candidateone" in dashboard.data
    assert b"Junior software developer" in dashboard.data
    assert cover_letter.encode() in dashboard.data
    assert b"candidate-cv.pdf" in dashboard.data

    with app.app_context():
        application_id = get_db().execute(
            "SELECT id FROM career_applications WHERE job_id = ?", (job_id,)
        ).fetchone()["id"]

    # The employer cannot use the candidate-only document-library route.
    assert client.get(f"/careers/documents/{document_id}/download").status_code == 404
    employer_cv = client.get(
        f"/businesses/northstar-digital/applications/{application_id}/cv"
    )
    assert employer_cv.status_code == 200
    assert employer_cv.data.startswith(b"%PDF-")

    updated = client.post(
        f"/businesses/northstar-digital/applications/{application_id}/update",
        data={"status": "interview", "employer_notes": "Invite the candidate to a technical interview."},
        follow_redirects=True,
    )
    assert updated.status_code == 200
    assert b"Application status updated" in updated.data

    tomorrow = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
    scheduled = client.post(
        f"/businesses/northstar-digital/applications/{application_id}/interviews/new",
        data={
            "scheduled_at": tomorrow,
            "timezone": "Africa/Lagos",
            "duration_minutes": "45",
            "interview_type": "video",
            "location_or_link": "https://meet.example.test/northstar",
            "message": "Please bring a portfolio example.",
        },
        follow_redirects=True,
    )
    assert scheduled.status_code == 200
    assert b"Interview scheduled" in scheduled.data

    with app.app_context():
        interview_id = get_db().execute(
            "SELECT id FROM career_interviews WHERE application_id = ?", (application_id,)
        ).fetchone()["id"]
        candidate_user_id = get_db().execute(
            "SELECT id FROM users WHERE username = 'candidateone'"
        ).fetchone()["id"]
        assert get_db().execute(
            "SELECT id FROM notifications WHERE user_id = ? AND kind = 'career'",
            (candidate_user_id,),
        ).fetchone() is not None

    client.post("/logout")
    client.post(
        "/login",
        data={"username": "candidateone", "password": "ZrydyTestPass2026!"},
        follow_redirects=True,
    )
    candidate_applications = client.get("/careers/my-applications")
    assert candidate_applications.status_code == 200
    assert b"Interview" in candidate_applications.data
    assert b"Invite the candidate to a technical interview" not in candidate_applications.data
    assert b"meet.example.test" in candidate_applications.data

    cancelled = client.post(
        f"/careers/interviews/{interview_id}/cancel", follow_redirects=True
    )
    assert cancelled.status_code == 200
    with app.app_context():
        state = get_db().execute(
            "SELECT status FROM career_interviews WHERE id = ?", (interview_id,)
        ).fetchone()["status"]
        assert state == "cancelled"
        owner_id = get_db().execute(
            "SELECT id FROM users WHERE username = 'careersowner'"
        ).fetchone()["id"]
        assert get_db().execute(
            "SELECT id FROM notifications WHERE user_id = ? AND kind = 'career'",
            (owner_id,),
        ).fetchone() is not None


def test_careers_rejects_invalid_cv_files(client):
    assert signup(client, "cvtester", "cvtester@example.com").status_code == 200
    invalid = client.post(
        "/careers/documents/upload",
        data={"cv_file": (BytesIO(b"not really a pdf"), "fake.pdf")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert invalid.status_code == 200
    assert b"do not match" in invalid.data.lower()
    with app.app_context():
        assert get_db().execute("SELECT COUNT(*) AS total FROM career_documents").fetchone()["total"] == 0
