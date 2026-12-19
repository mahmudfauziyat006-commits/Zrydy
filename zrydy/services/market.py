"""Validation rules for Zrydy Market listings and customer enquiries."""
from __future__ import annotations

import re
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation

_LISTING_TYPES = frozenset({"product", "service"})
_PRICE_TYPES = frozenset({"fixed", "from", "quote", "negotiable", "free"})
_LISTING_STATUSES = frozenset({"draft", "published", "archived"})


def normalize_listing(data: object) -> dict[str, object]:
    if not isinstance(data, Mapping):
        raise ValueError("Listing details must be provided.")

    title = str(data.get("title") or "").strip()
    if not title or len(title) > 160:
        raise ValueError("Listing title must be between 1 and 160 characters.")

    listing_type = str(data.get("listing_type") or "product").strip().casefold()
    if listing_type not in _LISTING_TYPES:
        raise ValueError("Choose product or service.")

    category = str(data.get("category") or "").strip()
    if not category or len(category) > 80:
        raise ValueError("Choose a category of 1 to 80 characters.")

    description = str(data.get("description") or "").strip()
    if not description or len(description) > 4000:
        raise ValueError("Description must be between 1 and 4,000 characters.")

    price_type = str(data.get("price_type") or "quote").strip().casefold()
    if price_type not in _PRICE_TYPES:
        raise ValueError("Choose a valid pricing type.")

    raw_amount = str(data.get("price_amount") or "").strip()
    amount = None
    if raw_amount:
        try:
            amount = Decimal(raw_amount)
        except InvalidOperation as exc:
            raise ValueError("Enter a valid price amount.") from exc
        if not amount.is_finite() or amount < 0 or amount > Decimal("999999999999.99"):
            raise ValueError("Price must be a non-negative amount within the supported limit.")
        if price_type == "free" and amount != 0:
            raise ValueError("A free listing cannot have a non-zero price.")
    if price_type in {"fixed", "from"} and amount is None:
        raise ValueError("Enter an amount for fixed or from pricing.")

    currency = str(data.get("price_currency") or "").strip().upper()
    if amount is not None and price_type != "free" and not re.fullmatch(r"[A-Z]{3}", currency):
        raise ValueError("Choose a three-letter currency code for the price.")

    country_code = str(data.get("country_code") or "").strip().upper() or None
    if country_code and not re.fullmatch(r"[A-Z]{2}", country_code):
        raise ValueError("Country must be a two-letter country code.")
    city = str(data.get("city") or "").strip()
    if len(city) > 100:
        raise ValueError("City must be 100 characters or fewer.")

    status = str(data.get("status") or "draft").strip().casefold()
    if status not in _LISTING_STATUSES:
        raise ValueError("Choose draft, published, or archived.")

    return {
        "title": title,
        "listing_type": listing_type,
        "category": category,
        "description": description,
        "price_type": price_type,
        "price_amount": str(amount) if amount is not None else None,
        "price_currency": currency or None,
        "country_code": country_code,
        "city": city or None,
        "status": status,
    }


def normalize_enquiry_message(value: object) -> str:
    message = str(value or "").strip()
    if len(message) < 10 or len(message) > 2000:
        raise ValueError("Your enquiry must be between 10 and 2,000 characters.")
    return message


def normalize_enquiry_response(data: object) -> dict[str, str | None]:
    if not isinstance(data, dict):
        raise ValueError("Response details must be provided.")
    response = str(data.get("response") or "").strip()
    if len(response) < 2 or len(response) > 2000:
        raise ValueError("Your response must be between 2 and 2,000 characters.")
    raw_amount = str(data.get("quote_amount") or "").strip()
    amount = None
    if raw_amount:
        try:
            amount = Decimal(raw_amount)
        except InvalidOperation as exc:
            raise ValueError("Enter a valid quote amount.") from exc
        if not amount.is_finite() or amount < 0 or amount > Decimal("999999999999.99"):
            raise ValueError("Quote amount must be a non-negative amount within the supported limit.")
    currency = str(data.get("quote_currency") or "").strip().upper()
    if amount is not None and not re.fullmatch(r"[A-Z]{3}", currency):
        raise ValueError("Choose a three-letter currency code for the quote.")
    return {"response": response, "quote_amount": str(amount) if amount is not None else None,
            "quote_currency": currency or None}
