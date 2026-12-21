"""Validation and timezone-safe scheduling for Market service bookings."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_ALLOWED_DURATIONS = frozenset({30, 60, 90, 120})


def normalize_service_booking(data: object, now: datetime | None = None) -> dict[str, object]:
    if not hasattr(data, "get"):
        raise ValueError("Booking details must be provided.")

    raw_start = str(data.get("requested_start") or "").strip()
    timezone_name = str(data.get("timezone") or "").strip()
    message = str(data.get("message") or "").strip()
    try:
        duration = int(data.get("duration_minutes") or 60)
    except (TypeError, ValueError) as exc:
        raise ValueError("Choose a valid appointment duration.") from exc
    if duration not in _ALLOWED_DURATIONS:
        raise ValueError("Appointment duration must be 30, 60, 90 or 120 minutes.")
    if not message or len(message) > 1000:
        raise ValueError("Add a short booking note of up to 1,000 characters.")

    if len(timezone_name) > 64:
        raise ValueError("Enter a valid IANA time zone, such as Africa/Lagos.")
    try:
        zone = ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("Enter a valid IANA time zone, such as Africa/Lagos.") from exc

    try:
        local_start = datetime.fromisoformat(raw_start)
    except ValueError as exc:
        raise ValueError("Choose a valid appointment date and time.") from exc
    if local_start.tzinfo is not None:
        raise ValueError("Enter the local date and time without a UTC offset.")

    first = local_start.replace(tzinfo=zone, fold=0)
    second = local_start.replace(tzinfo=zone, fold=1)
    first_roundtrip = first.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None)
    second_roundtrip = second.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None)
    if first_roundtrip != local_start or second_roundtrip != local_start:
        raise ValueError("That local time does not exist because of a time-zone clock change.")
    if first.utcoffset() != second.utcoffset():
        raise ValueError("That local time occurs twice because of a time-zone clock change. Choose another time.")

    start_utc = first.astimezone(timezone.utc).replace(tzinfo=None)
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    if start_utc < current.astimezone(timezone.utc).replace(tzinfo=None) + timedelta(hours=2):
        raise ValueError("Choose a time at least two hours from now.")
    if start_utc > current.astimezone(timezone.utc).replace(tzinfo=None) + timedelta(days=90):
        raise ValueError("Choose a time within the next 90 days.")

    return {
        "requested_start_utc": start_utc,
        "customer_timezone": timezone_name,
        "duration_minutes": duration,
        "customer_message": message,
    }


def format_market_booking_time(value: object, timezone_name: str) -> str:
    """Render a stored UTC timestamp in the customer's explicitly supplied zone."""
    if isinstance(value, datetime):
        instant = value
    else:
        instant = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=timezone.utc)
    try:
        zone = ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError):
        zone = timezone.utc
    return instant.astimezone(zone).strftime("%a, %d %b %Y · %H:%M")
