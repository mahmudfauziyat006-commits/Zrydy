"""Validation and permission policy for organisation/business profiles.

The service deliberately contains no Flask request or database dependencies.
Database-backed workflows and HTTP routes can build on these stable rules.
"""
from __future__ import annotations

import re
import unicodedata

BUSINESS_ROLES = frozenset({"owner", "admin", "editor", "analyst"})

_ROLE_PERMISSIONS = {
    "owner": frozenset({
        "view_profile", "edit_profile", "manage_members", "publish",
        "view_analytics", "manage_inquiries", "manage_recruitment", "manage_recruitment", "manage_billing", "delete_business",
    }),
    "admin": frozenset({
        "view_profile", "edit_profile", "manage_members", "publish",
        "view_analytics", "manage_inquiries",
    }),
    "editor": frozenset({"view_profile", "edit_profile", "publish", "manage_inquiries", "manage_recruitment"}),
    "analyst": frozenset({"view_profile", "view_analytics"}),
}

_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


def slugify_business_name(value: object) -> str:
    """Create a URL-safe slug candidate; callers must still check uniqueness."""
    if not isinstance(value, str):
        return ""
    normalized = unicodedata.normalize("NFKD", value)
    ascii_value = normalized.encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_value.casefold()).strip("-")
    return slug[:80].strip("-")


def normalize_business_profile(data: object) -> dict[str, str | None]:
    """Validate public business profile fields without guessing legal details."""
    if not isinstance(data, dict):
        raise ValueError("Business profile details must be provided.")

    name = str(data.get("name") or "").strip()
    if not name or len(name) > 120:
        raise ValueError("Business name must be between 1 and 120 characters.")

    description = str(data.get("description") or "").strip()
    if len(description) > 2000:
        raise ValueError("Business description must be 2,000 characters or fewer.")

    business_type = str(data.get("business_type") or "business").strip().casefold()
    if not business_type or len(business_type) > 40:
        raise ValueError("Choose a valid business category.")

    website = str(data.get("website") or "").strip()
    if website and (len(website) > 255 or not website.startswith(("https://", "http://"))):
        raise ValueError("Website must be a valid HTTP or HTTPS address.")

    contact_email = str(data.get("contact_email") or "").strip().casefold()
    if contact_email and (len(contact_email) > 254 or not _EMAIL_RE.fullmatch(contact_email)):
        raise ValueError("Enter a valid business contact email.")

    country_code = str(data.get("country_code") or "").strip().upper() or None
    if country_code and not re.fullmatch(r"[A-Z]{2}", country_code):
        raise ValueError("Country must be a two-letter country code.")
    # Syntax validation only: country codes must be checked against ISO registries
    # before they are used for legal, tax, payment, or compliance decisions.

    visibility = str(data.get("visibility") or "public").strip().casefold()
    if visibility not in {"public", "unlisted", "private"}:
        raise ValueError("Choose public, unlisted, or private visibility.")

    slug = slugify_business_name(data.get("slug") or name)
    if not slug or not _SLUG_RE.fullmatch(slug):
        raise ValueError("Business name must produce a valid profile address.")

    return {
        "name": name,
        "slug": slug,
        "business_type": business_type,
        "description": description,
        "website": website or None,
        "contact_email": contact_email or None,
        "country_code": country_code,
        "visibility": visibility,
    }


def normalize_business_role(value: object) -> str:
    role = str(value or "").strip().casefold()
    if role not in BUSINESS_ROLES:
        raise ValueError("Business team role must be owner, admin, editor, or analyst.")
    return role


def role_allows(role: object, permission: object) -> bool:
    """Return whether a persisted team role grants a named capability."""
    normalized_role = str(role or "").strip().casefold()
    normalized_permission = str(permission or "").strip().casefold()
    return normalized_permission in _ROLE_PERMISSIONS.get(normalized_role, frozenset())
