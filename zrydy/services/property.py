"""Validation for Zrydy Property listings and viewing requests."""
from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from zrydy.services.businesses import slugify_business_name

TRANSACTION_TYPES = frozenset({"sale", "rent", "shortlet"})
PROPERTY_TYPES = frozenset({"house", "apartment", "land", "commercial", "office", "warehouse", "other"})
AREA_UNITS = frozenset({"sqm", "sqft", "acres", "hectares"})
PROPERTY_STATUSES = frozenset({"draft", "published", "archived"})
VIEWING_STATUSES = frozenset({"requested", "confirmed", "declined", "cancelled", "completed"})


def _optional_integer(value, label: str, maximum: int) -> int | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        number = int(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} must be a whole number.") from exc
    if number < 0 or number > maximum:
        raise ValueError(f"{label} must be between 0 and {maximum}.")
    return number


def normalize_property_coordinates(data: object) -> tuple[Decimal | None, Decimal | None]:
    if not isinstance(data, Mapping):
        raise ValueError("Map location details must be provided.")
    raw_latitude = str(data.get("latitude") or "").strip()
    raw_longitude = str(data.get("longitude") or "").strip()
    if not raw_latitude and not raw_longitude:
        return None, None
    if not raw_latitude or not raw_longitude:
        raise ValueError("Enter both latitude and longitude, or leave both blank.")
    try:
        latitude = Decimal(raw_latitude)
        longitude = Decimal(raw_longitude)
    except InvalidOperation as exc:
        raise ValueError("Enter valid map coordinates.") from exc
    if not latitude.is_finite() or not longitude.is_finite():
        raise ValueError("Map coordinates must be finite numbers.")
    if latitude < Decimal("-90") or latitude > Decimal("90"):
        raise ValueError("Latitude must be between -90 and 90.")
    if longitude < Decimal("-180") or longitude > Decimal("180"):
        raise ValueError("Longitude must be between -180 and 180.")
    # Three decimal places intentionally reduce precision to an approximate area pin.
    return latitude.quantize(Decimal("0.001")), longitude.quantize(Decimal("0.001"))


def normalize_property_listing(data: object) -> dict[str, object]:
    if not isinstance(data, Mapping):
        raise ValueError("Property details must be provided.")
    title = str(data.get("title") or "").strip()
    if not title or len(title) > 160:
        raise ValueError("Property title must be between 1 and 160 characters.")
    transaction_type = str(data.get("transaction_type") or "sale").strip().casefold()
    property_type = str(data.get("property_type") or "house").strip().casefold()
    if transaction_type not in TRANSACTION_TYPES:
        raise ValueError("Choose sale, rent, or short-let.")
    if property_type not in PROPERTY_TYPES:
        raise ValueError("Choose a valid property type.")
    description = str(data.get("description") or "").strip()
    if len(description) < 40 or len(description) > 8000:
        raise ValueError("Property description must be between 40 and 8,000 characters.")
    country_code = str(data.get("country_code") or "").strip().upper() or None
    if country_code and not re.fullmatch(r"[A-Z]{2}", country_code):
        raise ValueError("Country must be a two-letter country code.")
    region = str(data.get("region") or "").strip()
    city = str(data.get("city") or "").strip()
    neighborhood = str(data.get("neighborhood") or "").strip()
    if len(region) > 120 or not city or len(city) > 100 or len(neighborhood) > 120:
        raise ValueError("Enter a city and check the region and neighbourhood lengths.")
    raw_price = str(data.get("price_amount") or "").strip()
    try:
        price = Decimal(raw_price)
    except InvalidOperation as exc:
        raise ValueError("Enter a valid property price.") from exc
    if not price.is_finite() or price < 0 or price > Decimal("999999999999.99"):
        raise ValueError("Property price must be non-negative and within the supported limit.")
    currency = str(data.get("price_currency") or "").strip().upper()
    if not re.fullmatch(r"[A-Z]{3}", currency):
        raise ValueError("Choose a three-letter currency code.")
    price_period = str(data.get("price_period") or "").strip().casefold()
    expected_periods = {
        "sale": {"one_time"},
        "rent": {"monthly", "weekly"},
        "shortlet": {"nightly", "weekly"},
    }
    if price_period not in expected_periods[transaction_type]:
        raise ValueError("Choose a price period that matches the property transaction type.")
    raw_area = str(data.get("area_value") or "").strip()
    try:
        area = Decimal(raw_area) if raw_area else None
    except InvalidOperation as exc:
        raise ValueError("Enter a valid floor or land area.") from exc
    if area is not None and (not area.is_finite() or area <= 0 or area > Decimal("999999999999.99")):
        raise ValueError("Property area must be a positive number within the supported limit.")
    area_unit = str(data.get("area_unit") or "").strip().casefold() or None
    if area is not None and area_unit not in AREA_UNITS:
        raise ValueError("Choose sqm, sqft, acres, or hectares for the area.")
    if area is None:
        area_unit = None
    bedrooms = _optional_integer(data.get("bedrooms"), "Bedrooms", 100)
    bathrooms = _optional_integer(data.get("bathrooms"), "Bathrooms", 100)
    parking_spaces = _optional_integer(data.get("parking_spaces"), "Parking spaces", 500)
    latitude, longitude = normalize_property_coordinates(data)
    status = str(data.get("status") or "draft").strip().casefold()
    if status not in PROPERTY_STATUSES:
        raise ValueError("Choose draft, published, or archived.")
    if property_type == "land" and (bedrooms is not None or bathrooms is not None):
        raise ValueError("Land listings should not include bedroom or bathroom counts.")
    return {
        "title": title, "slug": slugify_business_name(title) or "property",
        "transaction_type": transaction_type, "property_type": property_type,
        "description": description, "country_code": country_code,
        "region": region or None, "city": city, "neighborhood": neighborhood or None,
        "bedrooms": bedrooms, "bathrooms": bathrooms, "parking_spaces": parking_spaces,
        "latitude": latitude, "longitude": longitude,
        "area_value": area, "area_unit": area_unit,
        "price_amount": price, "price_currency": currency,
        "price_period": price_period, "status": status,
    }


def normalize_saved_property_search(data: object) -> dict[str, object]:
    if not isinstance(data, Mapping):
        raise ValueError("Saved search details must be provided.")
    name = str(data.get("name") or "").strip()
    if not name or len(name) > 80:
        raise ValueError("Saved search name must be between 1 and 80 characters.")
    search = str(data.get("search") or "").strip()[:100]
    transaction_type = str(data.get("transaction_type") or "").strip().casefold()
    property_type = str(data.get("property_type") or "").strip().casefold()
    country_code = str(data.get("country_code") or "").strip().upper()
    city = str(data.get("city") or "").strip()[:100]
    currency = str(data.get("price_currency") or "").strip().upper()
    if transaction_type and transaction_type not in TRANSACTION_TYPES:
        raise ValueError("Choose a valid property transaction filter.")
    if property_type and property_type not in PROPERTY_TYPES:
        raise ValueError("Choose a valid property type filter.")
    if country_code and not re.fullmatch(r"[A-Z]{2}", country_code):
        raise ValueError("Country must be a two-letter country code.")
    if currency and not re.fullmatch(r"[A-Z]{3}", currency):
        raise ValueError("Price currency must be a three-letter currency code.")
    if len(city) > 100:
        raise ValueError("City filter must be 100 characters or fewer.")
    raw_min = str(data.get("min_price") or "").strip()
    raw_max = str(data.get("max_price") or "").strip()
    try:
        minimum = Decimal(raw_min) if raw_min else None
        maximum = Decimal(raw_max) if raw_max else None
    except InvalidOperation as exc:
        raise ValueError("Enter valid minimum and maximum prices.") from exc
    for amount in (minimum, maximum):
        if amount is not None and (not amount.is_finite() or amount < 0 or amount > Decimal("999999999999.99")):
            raise ValueError("Price filters must be non-negative and within the supported limit.")
    if minimum is not None or maximum is not None:
        if not currency:
            raise ValueError("Choose a currency when saving a price range.")
    if minimum is not None and maximum is not None and minimum > maximum:
        raise ValueError("Minimum price cannot exceed maximum price.")
    if not any((search, transaction_type, property_type, country_code, city, minimum, maximum)):
        raise ValueError("Add at least one filter before saving a search.")
    alerts_enabled = str(data.get("alert_enabled") or "").strip().casefold() in {"1", "true", "on", "yes"}
    return {
        "name": name, "search": search, "transaction_type": transaction_type,
        "property_type": property_type, "country_code": country_code,
        "city": city, "min_price": minimum, "max_price": maximum,
        "price_currency": currency, "alert_enabled": alerts_enabled,
    }


def property_search_matches(saved_search: Mapping, listing: Mapping) -> bool:
    term = str(saved_search["search_text"] or "").strip().casefold()
    if term:
        searchable = " ".join(str(listing[key] or "") for key in (
            "title", "description", "city", "neighborhood", "business_name"
        )).casefold()
        if term not in searchable:
            return False
    if saved_search["transaction_type"] and saved_search["transaction_type"] != listing["transaction_type"]:
        return False
    if saved_search["property_type"] and saved_search["property_type"] != listing["property_type"]:
        return False
    if saved_search["country_code"] and saved_search["country_code"] != listing["country_code"]:
        return False
    if saved_search["city"] and saved_search["city"].casefold() != str(listing["city"] or "").casefold():
        return False
    minimum = saved_search["min_price"]
    maximum = saved_search["max_price"]
    if minimum is not None or maximum is not None:
        if saved_search["price_currency"] != listing["price_currency"]:
            return False
        amount = Decimal(str(listing["price_amount"]))
        if minimum is not None and amount < Decimal(str(minimum)):
            return False
        if maximum is not None and amount > Decimal(str(maximum)):
            return False
    return True


def normalize_viewing_request(data: object, minimum_notice_minutes: int = 60,
                              booking_horizon_days: int = 90) -> dict[str, object]:
    if not isinstance(data, Mapping):
        raise ValueError("Viewing request details must be provided.")
    local_value = str(data.get("preferred_at") or "").strip()
    timezone_name = str(data.get("timezone") or "").strip()
    try:
        zone = ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("Choose a valid IANA time zone, such as Africa/Lagos.") from exc
    try:
        local_time = datetime.strptime(local_value, "%Y-%m-%dT%H:%M")
    except ValueError as exc:
        raise ValueError("Enter a valid preferred viewing date and time.") from exc
    aware = local_time.replace(tzinfo=zone, fold=0)
    if aware.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None) != local_time:
        raise ValueError("That local time does not exist because of a clock change. Choose another time.")
    utc_value = aware.astimezone(timezone.utc)
    now = datetime.now(timezone.utc)
    if (utc_value < now + timedelta(minutes=minimum_notice_minutes)
            or utc_value > now + timedelta(days=booking_horizon_days)):
        raise ValueError("Choose a viewing time within the business's notice and booking window.")
    message = str(data.get("message") or "").strip()
    if len(message) > 1500:
        raise ValueError("Viewing message must be 1,500 characters or fewer.")
    return {
        "preferred_at_utc": utc_value.isoformat(timespec="seconds"),
        "timezone": timezone_name,
        "message": message,
    }


def normalize_viewing_response(data: object) -> dict[str, str]:
    if not isinstance(data, Mapping):
        raise ValueError("Viewing response details must be provided.")
    status = str(data.get("status") or "").strip().casefold()
    response = str(data.get("business_response") or "").strip()
    if status not in {"confirmed", "declined", "completed"}:
        raise ValueError("Choose confirmed, declined, or completed.")
    if len(response) > 1500:
        raise ValueError("Response must be 1,500 characters or fewer.")
    return {"status": status, "business_response": response}
