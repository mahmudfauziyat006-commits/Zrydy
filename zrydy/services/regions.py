"""User-selected regional preferences for Zrydy's international experience.

This module validates syntax without guessing a person's country, currency, or
language from their IP address. Registries, translation catalogues, and
account-level persistence are separate concerns.
"""
from __future__ import annotations

import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_LANGUAGE_TAG = "en"
DEFAULT_TIMEZONE = "UTC"

_COUNTRY_RE = re.compile(r"^[A-Za-z]{2}$")
_LANGUAGE_RE = re.compile(r"^[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8})*$")
_CURRENCY_RE = re.compile(r"^[A-Za-z]{3}$")


def _normalise_code(value: object, pattern: re.Pattern[str]) -> str | None:
    if not isinstance(value, str):
        return None
    candidate = value.strip()
    if not pattern.fullmatch(candidate):
        return None
    return candidate.upper()


def normalize_language_tag(value: object) -> str:
    """Return a syntactically valid language tag, or the English fallback."""
    if not isinstance(value, str):
        return DEFAULT_LANGUAGE_TAG
    candidate = value.strip()
    if not _LANGUAGE_RE.fullmatch(candidate):
        return DEFAULT_LANGUAGE_TAG
    parts = candidate.split("-")
    return "-".join(
        [parts[0].lower()]
        + [
            part.upper() if len(part) == 2 and part.isalpha()
            else part.title() if len(part) == 4 and part.isalpha()
            else part.lower()
            for part in parts[1:]
        ]
    )


def normalize_timezone(value: object) -> str:
    """Return an installed IANA timezone name, falling back to UTC."""
    if not isinstance(value, str) or not value.strip():
        return DEFAULT_TIMEZONE
    candidate = value.strip()
    try:
        ZoneInfo(candidate)
    except (ZoneInfoNotFoundError, ValueError):
        return DEFAULT_TIMEZONE
    return candidate


def normalize_region_preferences(
    *,
    country_code: object = None,
    language_tag: object = None,
    currency_code: object = None,
    timezone_name: object = None,
) -> dict[str, str | None]:
    """Normalize explicit preferences without inferring missing user choices.

    Country and currency values are checked for ISO-style shape only. Callers
    must validate them against maintained ISO registries before transactions,
    tax calculations, or country-specific compliance decisions.
    """
    return {
        "country_code": _normalise_code(country_code, _COUNTRY_RE),
        "language_tag": normalize_language_tag(language_tag),
        "currency_code": _normalise_code(currency_code, _CURRENCY_RE),
        "timezone": normalize_timezone(timezone_name),
    }
