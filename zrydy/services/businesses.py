"""Validation helpers for Zrydy business profiles."""
import re
import unicodedata
from urllib.parse import urlsplit


def slugify_business_name(value):
    value = unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug[:64].strip("-")


def validate_business_profile(name, slug, category, description="", website=""):
    name = " ".join(str(name or "").split())
    slug = str(slug or "").strip().lower()
    category = " ".join(str(category or "").split())
    description = str(description or "").strip()
    website = str(website or "").strip()

    if not 2 <= len(name) <= 80:
        raise ValueError("Business name must be between 2 and 80 characters.")
    if not 2 <= len(slug) <= 64 or not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])", slug):
        raise ValueError("Choose a profile address using 2–64 lowercase letters, numbers, or hyphens.")
    if not 2 <= len(category) <= 60:
        raise ValueError("Choose a business category between 2 and 60 characters.")
    if len(description) > 600:
        raise ValueError("Description must be 600 characters or fewer.")
    if len(website) > 300:
        raise ValueError("Website address must be 300 characters or fewer.")
    if website:
        parsed = urlsplit(website)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.username or parsed.password or any(ch.isspace() for ch in website):
            raise ValueError("Website must be a complete http:// or https:// address.")
    return {
        "name": name,
        "slug": slug,
        "category": category,
        "description": description,
        "website": website,
    }


def validate_team_role(role):
    role = str(role or "").strip().lower()
    if role not in {"admin", "member"}:
        raise ValueError("Team members can be assigned Admin or Member access.")
    return role
