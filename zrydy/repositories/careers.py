"""Persistence operations for Zrydy Careers."""
from __future__ import annotations

import sqlite3
from decimal import Decimal

sqlite3.register_adapter(Decimal, str)

from zrydy.services.businesses import slugify_business_name


def save_candidate_profile(db, user_id: int, profile: dict[str, object]) -> None:
    db.execute(
        """INSERT INTO career_profiles
           (user_id, headline, summary, skills, location, country_code, portfolio_url, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
           ON CONFLICT(user_id) DO UPDATE SET
             headline = excluded.headline, summary = excluded.summary,
             skills = excluded.skills, location = excluded.location,
             country_code = excluded.country_code, portfolio_url = excluded.portfolio_url,
             updated_at = CURRENT_TIMESTAMP""",
        (user_id, profile["headline"], profile["summary"], profile["skills"],
         profile["location"], profile["country_code"], profile["portfolio_url"]),
    )
    db.commit()


def get_candidate_profile(db, user_id: int):
    return db.execute("SELECT * FROM career_profiles WHERE user_id = ?", (user_id,)).fetchone()


def create_career_job(db, organisation_id: int, user_id: int, job: dict[str, object]) -> int:
    base = slugify_business_name(str(job["title"])) or "job"
    slug = base
    suffix = 2
    while db.execute(
        "SELECT 1 FROM career_jobs WHERE organisation_id = ? AND slug = ?",
        (organisation_id, slug),
    ).fetchone():
        tail = f"-{suffix}"
        slug = f"{base[:160 - len(tail)].rstrip('-')}{tail}"
        suffix += 1
    row = db.execute(
        """INSERT INTO career_jobs
           (organisation_id, created_by, title, slug, job_type, workplace, location,
            country_code, description, requirements, salary_min, salary_max,
            salary_currency, status, published_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                   CASE WHEN ? = 'published' THEN CURRENT_TIMESTAMP ELSE NULL END)
           RETURNING id""",
        (organisation_id, user_id, job["title"], slug, job["job_type"], job["workplace"],
         job["location"], job["country_code"], job["description"], job["requirements"],
         job["salary_min"], job["salary_max"], job["salary_currency"], job["status"], job["status"]),
    ).fetchone()
    db.commit()
    return int(row["id"] if hasattr(row, "keys") else row[0])


def list_public_career_jobs(db, search: str = "", job_type: str = "", workplace: str = "", country_code: str = ""):
    clauses = ["j.status = 'published'", "o.visibility = 'public'"]
    params: list[object] = []
    if search:
        term = f"%{search.casefold()}%"
        clauses.append("(lower(j.title) LIKE ? OR lower(j.description) LIKE ? OR lower(j.requirements) LIKE ? OR lower(o.name) LIKE ?)")
        params.extend([term, term, term, term])
    if job_type:
        clauses.append("j.job_type = ?")
        params.append(job_type)
    if workplace:
        clauses.append("j.workplace = ?")
        params.append(workplace)
    if country_code:
        clauses.append("j.country_code = ?")
        params.append(country_code)
    return db.execute(
        """SELECT j.*, o.name AS business_name, o.slug AS business_slug
           FROM career_jobs j JOIN business_organisations o ON o.id = j.organisation_id
           WHERE """ + " AND ".join(clauses) + """
           ORDER BY j.published_at DESC, j.id DESC LIMIT 60""",
        tuple(params),
    ).fetchall()


def get_public_career_job(db, job_id: int):
    return db.execute(
        """SELECT j.*, o.name AS business_name, o.slug AS business_slug
           FROM career_jobs j JOIN business_organisations o ON o.id = j.organisation_id
           WHERE j.id = ? AND j.status = 'published' AND o.visibility = 'public'""",
        (job_id,),
    ).fetchone()


def list_business_career_jobs(db, organisation_id: int):
    return db.execute(
        """SELECT * FROM career_jobs WHERE organisation_id = ?
           ORDER BY CASE status WHEN 'published' THEN 0 WHEN 'draft' THEN 1 ELSE 2 END,
                    updated_at DESC, id DESC""",
        (organisation_id,),
    ).fetchall()


def get_business_career_job(db, organisation_id: int, job_id: int):
    return db.execute(
        "SELECT * FROM career_jobs WHERE organisation_id = ? AND id = ?",
        (organisation_id, job_id),
    ).fetchone()


def set_career_job_status(db, organisation_id: int, job_id: int, status: str) -> bool:
    cursor = db.execute(
        """UPDATE career_jobs SET status = ?,
           published_at = CASE WHEN ? = 'published' THEN COALESCE(published_at, CURRENT_TIMESTAMP) ELSE published_at END,
           updated_at = CURRENT_TIMESTAMP WHERE organisation_id = ? AND id = ?""",
        (status, status, organisation_id, job_id),
    )
    db.commit()
    return cursor.rowcount > 0


def create_career_application(db, job, applicant_user_id: int, cover_letter: str) -> int:
    row = db.execute(
        """INSERT INTO career_applications
           (job_id, organisation_id, applicant_user_id, cover_letter)
           VALUES (?, ?, ?, ?) RETURNING id""",
        (job["id"], job["organisation_id"], applicant_user_id, cover_letter),
    ).fetchone()
    db.commit()
    return int(row["id"] if hasattr(row, "keys") else row[0])


def list_user_career_applications(db, user_id: int):
    return db.execute(
        """SELECT a.id, a.status, a.cover_letter, a.created_at, a.updated_at,
                  j.title AS job_title, j.id AS job_id, o.name AS business_name
           FROM career_applications a
           JOIN career_jobs j ON j.id = a.job_id
           JOIN business_organisations o ON o.id = a.organisation_id
           WHERE a.applicant_user_id = ?
           ORDER BY a.created_at DESC, a.id DESC""",
        (user_id,),
    ).fetchall()


def list_business_career_applications(db, organisation_id: int):
    return db.execute(
        """SELECT a.*, j.title AS job_title, u.username AS applicant_username,
                  u.full_name AS applicant_name, cp.headline AS candidate_headline,
                  cp.summary AS candidate_summary, cp.skills AS candidate_skills,
                  cp.location AS candidate_location, cp.country_code AS candidate_country,
                  cp.portfolio_url AS candidate_portfolio
           FROM career_applications a
           JOIN career_jobs j ON j.id = a.job_id
           JOIN users u ON u.id = a.applicant_user_id
           LEFT JOIN career_profiles cp ON cp.user_id = a.applicant_user_id
           WHERE a.organisation_id = ?
           ORDER BY CASE a.status WHEN 'submitted' THEN 0 WHEN 'shortlisted' THEN 1
                                  WHEN 'interview' THEN 2 ELSE 3 END,
                    a.created_at DESC, a.id DESC""",
        (organisation_id,),
    ).fetchall()


def get_business_career_application(db, organisation_id: int, application_id: int):
    return db.execute(
        "SELECT * FROM career_applications WHERE organisation_id = ? AND id = ?",
        (organisation_id, application_id),
    ).fetchone()


def update_career_application(db, organisation_id: int, application_id: int,
                              status: str, employer_notes: str) -> bool:
    cursor = db.execute(
        """UPDATE career_applications SET status = ?, employer_notes = ?,
           updated_at = CURRENT_TIMESTAMP WHERE organisation_id = ? AND id = ?""",
        (status, employer_notes, organisation_id, application_id),
    )
    db.commit()
    return cursor.rowcount > 0


def withdraw_career_application(db, user_id: int, application_id: int) -> bool:
    cursor = db.execute(
        """UPDATE career_applications SET status = 'withdrawn', updated_at = CURRENT_TIMESTAMP
           WHERE applicant_user_id = ? AND id = ? AND status IN ('submitted', 'shortlisted')""",
        (user_id, application_id),
    )
    db.commit()
    return cursor.rowcount > 0


def ensure_careers_schema(db, postgres: bool = False) -> None:
    identity = "SERIAL PRIMARY KEY" if postgres else "INTEGER PRIMARY KEY AUTOINCREMENT"
    db.execute(
        f"""CREATE TABLE IF NOT EXISTS career_profiles (
            id {identity}, user_id INTEGER NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
            headline VARCHAR(120) NOT NULL DEFAULT '', summary TEXT NOT NULL DEFAULT '',
            skills TEXT NOT NULL DEFAULT '', location VARCHAR(120), country_code VARCHAR(2),
            portfolio_url VARCHAR(255), created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        )"""
    )
    db.execute(
        f"""CREATE TABLE IF NOT EXISTS career_jobs (
            id {identity}, organisation_id INTEGER NOT NULL REFERENCES business_organisations(id) ON DELETE CASCADE,
            created_by INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            title VARCHAR(160) NOT NULL, slug VARCHAR(160) NOT NULL,
            job_type VARCHAR(20) NOT NULL CHECK (job_type IN ('full_time','part_time','contract','internship','apprenticeship','freelance')),
            workplace VARCHAR(12) NOT NULL CHECK (workplace IN ('onsite','hybrid','remote')),
            location VARCHAR(120), country_code VARCHAR(2), description TEXT NOT NULL,
            requirements TEXT NOT NULL DEFAULT '', salary_min NUMERIC(14,2), salary_max NUMERIC(14,2),
            salary_currency VARCHAR(3),
            status VARCHAR(12) NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','published','closed')),
            published_at TIMESTAMP, created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (organisation_id, slug)
        )"""
    )
    db.execute(
        f"""CREATE TABLE IF NOT EXISTS career_applications (
            id {identity}, job_id INTEGER NOT NULL REFERENCES career_jobs(id) ON DELETE CASCADE,
            organisation_id INTEGER NOT NULL REFERENCES business_organisations(id) ON DELETE CASCADE,
            applicant_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            cover_letter TEXT NOT NULL,
            status VARCHAR(16) NOT NULL DEFAULT 'submitted'
              CHECK (status IN ('submitted','shortlisted','interview','rejected','withdrawn')),
            employer_notes TEXT NOT NULL DEFAULT '',
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (job_id, applicant_user_id)
        )"""
    )
    for statement in (
        "CREATE INDEX IF NOT EXISTS ix_career_jobs_public ON career_jobs (status, published_at)",
        "CREATE INDEX IF NOT EXISTS ix_career_jobs_org_status ON career_jobs (organisation_id, status, updated_at)",
        "CREATE INDEX IF NOT EXISTS ix_career_applications_org_status ON career_applications (organisation_id, status, created_at)",
        "CREATE INDEX IF NOT EXISTS ix_career_applications_applicant ON career_applications (applicant_user_id, created_at)",
    ):
        db.execute(statement)
    db.commit()
