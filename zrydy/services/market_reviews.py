"""Validation for verified Market service reviews."""
from __future__ import annotations


def normalize_market_review(data: object) -> dict[str, object]:
    if not hasattr(data, "get"):
        raise ValueError("Review details must be provided.")
    try:
        rating = int(data.get("rating") or 0)
    except (TypeError, ValueError) as exc:
        raise ValueError("Choose a rating from 1 to 5 stars.") from exc
    if rating not in {1, 2, 3, 4, 5}:
        raise ValueError("Choose a rating from 1 to 5 stars.")
    body = str(data.get("review") or "").strip()
    if len(body) > 2000:
        raise ValueError("Your review must be 2,000 characters or fewer.")
    if not body and not rating:
        raise ValueError("Add a rating.")
    return {"rating": rating, "body": body}


def normalize_market_review_report(data: object) -> dict[str, str]:
    if not hasattr(data, "get"):
        raise ValueError("Choose a reason for reporting this review.")
    reason = str(data.get("reason") or "").strip().casefold()
    allowed = {"spam", "abuse", "fake", "private_information", "other"}
    if reason not in allowed:
        raise ValueError("Choose a valid report reason.")
    details = str(data.get("details") or "").strip()
    if len(details) > 1000:
        raise ValueError("Report details must be 1,000 characters or fewer.")
    return {"reason": reason, "details": details}
