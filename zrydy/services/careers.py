"""Validation rules for Zrydy Careers candidate profiles and vacancies."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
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



def normalize_interview(data: object) -> dict[str, object]:
    if not isinstance(data, Mapping):
        raise ValueError("Interview details must be provided.")
    local_value = str(data.get("scheduled_at") or "").strip()
    timezone_name = str(data.get("timezone") or "").strip()
    try:
        zone = ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("Choose a valid IANA time zone, such as Africa/Lagos.") from exc
    try:
        local_time = datetime.strptime(local_value, "%Y-%m-%dT%H:%M")
    except ValueError as exc:
        raise ValueError("Enter a valid interview date and time.") from exc
    aware = local_time.replace(tzinfo=zone, fold=0)
    # Reject nonexistent wall-clock times at daylight-saving transitions.
    if aware.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None) != local_time:
        raise ValueError("That local time does not exist because of a clock change. Choose another time.")
    now = datetime.now(timezone.utc)
    scheduled_utc = aware.astimezone(timezone.utc)
    if scheduled_utc < now + timedelta(minutes=5) or scheduled_utc > now + timedelta(days=180):
        raise ValueError("Schedule the interview at least 5 minutes from now and within the next 180 days.")
    try:
        duration = int(data.get("duration_minutes") or 45)
    except (TypeError, ValueError) as exc:
        raise ValueError("Choose a valid interview duration.") from exc
    if duration not in {15, 30, 45, 60, 90, 120}:
        raise ValueError("Choose a supported interview duration.")
    interview_type = str(data.get("interview_type") or "video").strip().casefold()
    if interview_type not in {"video", "phone", "in_person"}:
        raise ValueError("Choose video, phone, or in-person.")
    location_or_link = str(data.get("location_or_link") or "").strip()
    message = str(data.get("message") or "").strip()
    if len(location_or_link) > 500 or len(message) > 1500:
        raise ValueError("Interview details exceed the allowed length.")
    if interview_type == "video" and location_or_link and not location_or_link.startswith(("https://", "http://")):
        raise ValueError("Video interview links must begin with HTTPS or HTTP.")
    if interview_type == "in_person" and not location_or_link:
        raise ValueError("Enter the meeting location for an in-person interview.")
    return {
        "scheduled_at_utc": scheduled_utc.isoformat(timespec="seconds"),
        "timezone": timezone_name,
        "duration_minutes": duration,
        "interview_type": interview_type,
        "location_or_link": location_or_link,
        "message": message,
    }
