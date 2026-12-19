import pytest

from app import app, get_db, init_db
from zrydy.services.businesses import role_allows
from zrydy.services.careers import normalize_candidate_profile, normalize_cover_letter, normalize_job


@pytest.fixture
def client(tmp_path):
    app.config["TESTING"] = True
    app.config["DATABASE_URL"] = ""
    app.config["DATABASE"] = str(tmp_path / "careers-workflows.db")
    app.config["SECRET_KEY"] = "careers-workflows-test-secret"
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
            "password": "secret123",
            "confirm_password": "secret123",
        },
        follow_redirects=True,
    )


def test_career_profile_and_job_validation():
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


def test_careers_application_employer_review_and_candidate_privacy(client):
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

    cover_letter = "I am interested in this role because I have built small Flask applications and want to grow with your team."
    applied = client.post(
        f"/careers/jobs/{job_id}/apply",
        data={"cover_letter": cover_letter},
        follow_redirects=True,
    )
    assert applied.status_code == 200
    assert b"Your application has been submitted" in applied.data
    assert cover_letter.encode() in applied.data

    duplicate = client.post(
        f"/careers/jobs/{job_id}/apply",
        data={"cover_letter": cover_letter},
        follow_redirects=True,
    )
    assert b"already applied" in duplicate.data.lower()

    # An applicant cannot read the employer's private applicant dashboard.
    forbidden = client.get("/businesses/northstar-digital/applications")
    assert forbidden.status_code == 403

    client.post("/logout")
    owner_login = client.post(
        "/login",
        data={"username": "careersowner", "password": "secret123"},
        follow_redirects=True,
    )
    assert owner_login.status_code == 200
    dashboard = client.get("/businesses/northstar-digital/applications")
    assert dashboard.status_code == 200
    assert b"candidateone" in dashboard.data
    assert b"Junior software developer" in dashboard.data
    assert cover_letter.encode() in dashboard.data

    with app.app_context():
        application_id = get_db().execute(
            "SELECT id FROM career_applications WHERE job_id = ?", (job_id,)
        ).fetchone()["id"]

    updated = client.post(
        f"/businesses/northstar-digital/applications/{application_id}/update",
        data={"status": "interview", "employer_notes": "Invite the candidate to a technical interview."},
        follow_redirects=True,
    )
    assert updated.status_code == 200
    assert b"Application status updated" in updated.data

    client.post("/logout")
    client.post(
        "/login",
        data={"username": "candidateone", "password": "secret123"},
        follow_redirects=True,
    )
    candidate_applications = client.get("/careers/my-applications")
    assert candidate_applications.status_code == 200
    assert b"Interview" in candidate_applications.data
    assert b"Invite the candidate to a technical interview" not in candidate_applications.data
