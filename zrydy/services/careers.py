"""Validation rules for Zrydy Careers candidate profiles and vacancies."""
from __future__ import annotations

import re
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation

_JOB_TYPES = frozenset({"full_time", "part_time", "contract", "internship", "apprenticeship", "freelance"})
_WORKPLACE_TYPES = frozenset({"onsite", "hybrid", "remote"})
_JOB_STATUSES = frozenset({"draft", "published", "closed"})
_APPLICATION_STATUSES = frozenset({"submitted", "shortlisted", "interview", "rejected", "withdrawn"})


def normalize_candidate_profile(data: object) -> dict[str, str | None]:
    if not isinstance(data, Mapping):
        raise ValueError("Candidate profile details must be provided.")
    headline = str(data.get("headline") or "").strip()
    summary = str(data.get("summary") or "").strip()
    skills = str(data.get("skills") or "").strip()
    location = str(data.get("location") or "").strip()
    country_code = str(data.get("country_code") or "").strip().upper() or None
    portfolio_url = str(data.get("portfolio_url") or "").strip()
    if len(headline) > 120 or len(summary) > 2500 or len(skills) > 1000 or len(location) > 120:
        raise ValueError("One or more candidate profile fields exceed their length limit.")
    if country_code and not re.fullmatch(r"[A-Z]{2}", country_code):
        raise ValueError("Country must be a two-letter country code.")
    if portfolio_url and (len(portfolio_url) > 255 or not portfolio_url.startswith(("https://", "http://"))):
        raise ValueError("Portfolio URL must begin with HTTP or HTTPS.")
    return {
        "headline": headline, "summary": summary, "skills": skills,
        "location": location or None, "country_code": country_code,
        "portfolio_url": portfolio_url or None,
    }


def normalize_job(data: object) -> dict[str, object]:
    if not isinstance(data, Mapping):
        raise ValueError("Job details must be provided.")
    title = str(data.get("title") or "").strip()
    if not title or len(title) > 160:
        raise ValueError("Job title must be between 1 and 160 characters.")
    job_type = str(data.get("job_type") or "full_time").strip().casefold()
    workplace = str(data.get("workplace") or "onsite").strip().casefold()
    if job_type not in _JOB_TYPES:
        raise ValueError("Choose a valid employment type.")
    if workplace not in _WORKPLACE_TYPES:
        raise ValueError("Choose onsite, hybrid, or remote.")
    location = str(data.get("location") or "").strip()
    country_code = str(data.get("country_code") or "").strip().upper() or None
    description = str(data.get("description") or "").strip()
    requirements = str(data.get("requirements") or "").strip()
    if len(location) > 120 or len(description) < 40 or len(description) > 8000 or len(requirements) > 4000:
        raise ValueError("Check the job location, description, and requirements lengths.")
    if country_code and not re.fullmatch(r"[A-Z]{2}", country_code):
        raise ValueError("Country must be a two-letter country code.")
    raw_min = str(data.get("salary_min") or "").strip()
    raw_max = str(data.get("salary_max") or "").strip()
    salary_min = salary_max = None
    try:
        salary_min = Decimal(raw_min) if raw_min else None
        salary_max = Decimal(raw_max) if raw_max else None
    except InvalidOperation as exc:
        raise ValueError("Enter a valid salary range.") from exc
    for amount in (salary_min, salary_max):
        if amount is not None and (not amount.is_finite() or amount < 0 or amount > Decimal("999999999999.99")):
            raise ValueError("Salary values must be non-negative and within the supported limit.")
    if salary_min is not None and salary_max is not None and salary_min > salary_max:
        raise ValueError("Minimum salary cannot exceed maximum salary.")
    currency = str(data.get("salary_currency") or "").strip().upper()
    if (salary_min is not None or salary_max is not None) and not re.fullmatch(r"[A-Z]{3}", currency):
        raise ValueError("Choose a three-letter currency code for the salary range.")
    status = str(data.get("status") or "draft").strip().casefold()
    if status not in _JOB_STATUSES:
        raise ValueError("Choose draft, published, or closed.")
    return {
        "title": title, "job_type": job_type, "workplace": workplace,
        "location": location or None, "country_code": country_code,
        "description": description, "requirements": requirements,
        "salary_min": salary_min, "salary_max": salary_max,
        "salary_currency": currency or None, "status": status,
    }


def normalize_cover_letter(value: object) -> str:
    letter = str(value or "").strip()
    if len(letter) < 20 or len(letter) > 3000:
        raise ValueError("Your application note must be between 20 and 3,000 characters.")
    return letter


def normalize_application_update(data: object) -> dict[str, str]:
    if not isinstance(data, Mapping):
        raise ValueError("Application update details must be provided.")
    status = str(data.get("status") or "").strip().casefold()
    notes = str(data.get("employer_notes") or "").strip()
    if status not in _APPLICATION_STATUSES - {"withdrawn"}:
        raise ValueError("Choose a valid employer application status.")
    if len(notes) > 2000:
        raise ValueError("Private employer notes must be 2,000 characters or fewer.")
    return {"status": status, "employer_notes": notes}
