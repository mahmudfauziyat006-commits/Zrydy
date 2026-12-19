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


def create_career_application(db, job, applicant_user_id: int, cover_letter: str,
                              cv_document_id: int | None = None) -> int:
    if cv_document_id is not None:
        document = db.execute(
            "SELECT id FROM career_documents WHERE id = ? AND user_id = ?",
            (cv_document_id, applicant_user_id),
        ).fetchone()
        if document is None:
            raise ValueError("Choose a CV uploaded to your own candidate account.")
    row = db.execute(
        """INSERT INTO career_applications
           (job_id, organisation_id, applicant_user_id, cover_letter, cv_document_id)
           VALUES (?, ?, ?, ?, ?) RETURNING id""",
        (job["id"], job["organisation_id"], applicant_user_id, cover_letter, cv_document_id),
    ).fetchone()
    db.commit()
    return int(row["id"] if hasattr(row, "keys") else row[0])


def list_user_career_applications(db, user_id: int):
    return db.execute(
        """SELECT a.id, a.status, a.cover_letter, a.cv_document_id, a.created_at, a.updated_at,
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
                  cp.portfolio_url AS candidate_portfolio,
                  d.id AS cv_document_id, d.original_filename AS cv_filename
           FROM career_applications a
           JOIN career_jobs j ON j.id = a.job_id
           JOIN users u ON u.id = a.applicant_user_id
           LEFT JOIN career_profiles cp ON cp.user_id = a.applicant_user_id
           LEFT JOIN career_documents d ON d.id = a.cv_document_id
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


def create_career_document(db, user_id: int, document: dict[str, object]) -> int:
    row = db.execute(
        """INSERT INTO career_documents
           (user_id, storage_key, original_filename, mime_type, size_bytes)
           VALUES (?, ?, ?, ?, ?) RETURNING id""",
        (user_id, document["storage_key"], document["original_filename"],
         document["mime_type"], document["size_bytes"]),
    ).fetchone()
    db.commit()
    return int(row["id"] if hasattr(row, "keys") else row[0])


def list_career_documents(db, user_id: int):
    return db.execute(
        """SELECT id, original_filename, mime_type, size_bytes, created_at
           FROM career_documents WHERE user_id = ? ORDER BY created_at DESC, id DESC""",
        (user_id,),
    ).fetchall()


def get_career_document(db, document_id: int):
    return db.execute(
        "SELECT * FROM career_documents WHERE id = ?", (document_id,)
    ).fetchone()


def get_application_document_for_candidate(db, application_id: int, user_id: int):
    return db.execute(
        """SELECT d.* FROM career_applications a
           JOIN career_documents d ON d.id = a.cv_document_id
           WHERE a.id = ? AND a.applicant_user_id = ?""",
        (application_id, user_id),
    ).fetchone()


def get_application_document_for_employer(db, organisation_id: int, application_id: int):
    return db.execute(
        """SELECT d.* FROM career_applications a
           JOIN career_documents d ON d.id = a.cv_document_id
           WHERE a.id = ? AND a.organisation_id = ?""",
        (application_id, organisation_id),
    ).fetchone()


def create_career_interview(db, application_id: int, user_id: int, interview: dict[str, object]) -> int:
    row = db.execute(
        """INSERT INTO career_interviews
           (application_id, scheduled_by, scheduled_at_utc, timezone, duration_minutes,
            interview_type, location_or_link, message)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?) RETURNING id""",
        (application_id, user_id, interview["scheduled_at_utc"], interview["timezone"],
         interview["duration_minutes"], interview["interview_type"],
         interview["location_or_link"], interview["message"]),
    ).fetchone()
    db.commit()
    return int(row["id"] if hasattr(row, "keys") else row[0])


def list_application_interviews(db, application_id: int):
    return db.execute(
        """SELECT i.*, u.username AS scheduler_username
           FROM career_interviews i JOIN users u ON u.id = i.scheduled_by
           WHERE i.application_id = ? ORDER BY i.scheduled_at_utc DESC, i.id DESC""",
        (application_id,),
    ).fetchall()


def get_career_interview(db, application_id: int, interview_id: int):
    return db.execute(
        "SELECT * FROM career_interviews WHERE application_id = ? AND id = ?",
        (application_id, interview_id),
    ).fetchone()


def set_career_interview_status(db, application_id: int, interview_id: int, status: str) -> bool:
    cursor = db.execute(
        """UPDATE career_interviews SET status = ?, updated_at = CURRENT_TIMESTAMP
           WHERE application_id = ? AND id = ? AND status = 'scheduled'""",
        (status, application_id, interview_id),
    )
    db.commit()
    return cursor.rowcount > 0


def create_career_notification(db, user_id: int, actor_id: int, kind: str,
                               body: str, target_url: str = "") -> None:
    if user_id == actor_id:
        return
    preferences = db.execute(
        "SELECT notification_preferences, quiet_mode FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()
    if preferences:
        if preferences["quiet_mode"] and kind not in {"message", "mention", "follow", "pulse"}:
            return
        if preferences["notification_preferences"] == "none":
            return
        if preferences["notification_preferences"] == "essential" and kind not in {"message", "mention", "follow", "pulse"}:
            return
    db.execute(
        "INSERT INTO notifications (user_id, actor_id, kind, body, target_url) VALUES (?, ?, ?, ?, ?)",
        (user_id, actor_id, kind, body, target_url),
    )
    db.commit()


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
    db.execute(
        f"""CREATE TABLE IF NOT EXISTS career_documents (
            id {identity}, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            storage_key VARCHAR(500) NOT NULL UNIQUE, original_filename VARCHAR(180) NOT NULL,
            mime_type VARCHAR(100) NOT NULL, size_bytes INTEGER NOT NULL CHECK (size_bytes > 0 AND size_bytes <= 10485760),
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        )"""
    )
    columns = (
        db.execute("SELECT column_name FROM information_schema.columns WHERE table_name = 'career_applications'").fetchall()
        if postgres else db.execute("PRAGMA table_info(career_applications)").fetchall()
    )
    has_cv_column = any(
        (column["column_name"] if postgres else column["name"]) == "cv_document_id"
        for column in columns
    )
    if not has_cv_column:
        db.execute(
            "ALTER TABLE career_applications ADD COLUMN cv_document_id INTEGER REFERENCES career_documents(id) ON DELETE SET NULL"
        )
    db.execute(
        f"""CREATE TABLE IF NOT EXISTS career_interviews (
            id {identity}, application_id INTEGER NOT NULL REFERENCES career_applications(id) ON DELETE CASCADE,
            scheduled_by INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            scheduled_at_utc VARCHAR(40) NOT NULL, timezone VARCHAR(80) NOT NULL,
            duration_minutes INTEGER NOT NULL DEFAULT 45 CHECK (duration_minutes IN (15, 30, 45, 60, 90, 120)),
            interview_type VARCHAR(12) NOT NULL CHECK (interview_type IN ('video','phone','in_person')),
            location_or_link VARCHAR(500) NOT NULL DEFAULT '', message TEXT NOT NULL DEFAULT '',
            status VARCHAR(12) NOT NULL DEFAULT 'scheduled' CHECK (status IN ('scheduled','cancelled','completed')),
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        )"""
    )
    for statement in (
        "CREATE INDEX IF NOT EXISTS ix_career_documents_user ON career_documents (user_id, created_at)",
        "CREATE INDEX IF NOT EXISTS ix_career_interviews_application ON career_interviews (application_id, scheduled_at_utc)",
        "CREATE INDEX IF NOT EXISTS ix_career_jobs_public ON career_jobs (status, published_at)",
        "CREATE INDEX IF NOT EXISTS ix_career_jobs_org_status ON career_jobs (organisation_id, status, updated_at)",
        "CREATE INDEX IF NOT EXISTS ix_career_applications_org_status ON career_applications (organisation_id, status, created_at)",
        "CREATE INDEX IF NOT EXISTS ix_career_applications_applicant ON career_applications (applicant_user_id, created_at)",
    ):
        db.execute(statement)
    db.commit()



def list_user_career_interviews(db, user_id: int):
    return db.execute(
        """SELECT i.*, j.title AS job_title, o.name AS business_name
           FROM career_interviews i
           JOIN career_applications a ON a.id = i.application_id
           JOIN career_jobs j ON j.id = a.job_id
           JOIN business_organisations o ON o.id = a.organisation_id
           WHERE a.applicant_user_id = ?
           ORDER BY i.scheduled_at_utc DESC, i.id DESC""",
        (user_id,),
    ).fetchall()


def list_business_career_interviews(db, organisation_id: int):
    return db.execute(
        """SELECT i.*, a.applicant_user_id, j.title AS job_title
           FROM career_interviews i
           JOIN career_applications a ON a.id = i.application_id
           JOIN career_jobs j ON j.id = a.job_id
           WHERE a.organisation_id = ?
           ORDER BY i.scheduled_at_utc DESC, i.id DESC""",
        (organisation_id,),
    ).fetchall()
