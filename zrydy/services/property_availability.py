"""Timezone-safe generation and validation of Property viewing slots."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

WEEKDAYS = frozenset(range(7))


def _zone(value: object) -> ZoneInfo:
    name = str(value or "").strip()
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("Choose a valid IANA time zone, such as Africa/Lagos.") from exc


def normalize_availability_rules(data: object) -> dict:
    """Validate weekly local-time windows; each weekday may have multiple windows."""
    if not isinstance(data, dict):
        raise ValueError("Availability rules must be provided.")
    zone_name = str(data.get("timezone") or "").strip()
    _zone(zone_name)
    raw_rules = data.get("weekly")
    if not isinstance(raw_rules, dict):
        raise ValueError("Weekly availability must be provided.")
    weekly = {}
    for raw_day, windows in raw_rules.items():
        try:
            day = int(raw_day)
        except (TypeError, ValueError) as exc:
            raise ValueError("Weekdays must be numbered from 0 (Monday) to 6 (Sunday).") from exc
        if day not in WEEKDAYS or not isinstance(windows, list) or len(windows) > 4:
            raise ValueError("Each weekday can contain up to four availability windows.")
        normalized = []
        for window in windows:
            if not isinstance(window, dict):
                raise ValueError("Each availability window needs a start and end time.")
            try:
                start = time.fromisoformat(str(window.get("start") or ""))
                end = time.fromisoformat(str(window.get("end") or ""))
            except ValueError as exc:
                raise ValueError("Use valid 24-hour start and end times.") from exc
            if start.tzinfo or end.tzinfo or start.second or end.second or start >= end:
                raise ValueError("Availability windows must be same-day, whole-minute times with start before end.")
            normalized.append({"start": start.strftime("%H:%M"), "end": end.strftime("%H:%M")})
        normalized.sort(key=lambda item: item["start"])
        for previous, current in zip(normalized, normalized[1:]):
            if current["start"] < previous["end"]:
                raise ValueError("Availability windows on the same day cannot overlap.")
        weekly[day] = normalized
    duration = int(data.get("slot_minutes", 30))
    lead = int(data.get("minimum_notice_minutes", 60))
    horizon = int(data.get("booking_horizon_days", 60))
    if duration not in {15, 30, 45, 60, 90, 120}:
        raise ValueError("Choose a supported viewing slot duration.")
    if not 15 <= lead <= 10080 or not 1 <= horizon <= 90:
        raise ValueError("Notice must be 15 minutes to 7 days and booking horizon 1 to 90 days.")
    return {"timezone": zone_name, "weekly": weekly, "slot_minutes": duration,
            "minimum_notice_minutes": lead, "booking_horizon_days": horizon}


def _valid_local_instants(local_naive: datetime, zone: ZoneInfo) -> list[datetime]:
    """Return unique valid aware instants; skips DST gaps and de-duplicates folds."""
    values = {}
    for fold in (0, 1):
        candidate = local_naive.replace(tzinfo=zone, fold=fold)
        utc_value = candidate.astimezone(timezone.utc)
        if utc_value.astimezone(zone).replace(tzinfo=None) == local_naive:
            values[utc_value] = candidate
    return [values[key] for key in sorted(values)]


def generate_viewing_slots(rules: dict, start_date: date, end_date: date,
                           busy_utc: list[datetime] | tuple[datetime, ...] = (),
                           now: datetime | None = None,
                           unavailable_dates=()) -> list[dict]:
    """Generate available slots in the business timezone, returning UTC and local ISO values."""
    if end_date < start_date:
        raise ValueError("End date must not be before start date.")
    zone = _zone(rules["timezone"])
    if (end_date - start_date).days > int(rules["booking_horizon_days"]):
        raise ValueError("Requested date range exceeds the booking horizon.")
    now_utc = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    earliest = now_utc + timedelta(minutes=int(rules["minimum_notice_minutes"]))
    duration = timedelta(minutes=int(rules["slot_minutes"]))
    busy = []
    for item in busy_utc:
        if isinstance(item, tuple):
            appointment, busy_minutes = item
        elif isinstance(item, dict):
            appointment = item.get("starts_at")
            busy_minutes = item.get("duration_minutes", rules["slot_minutes"])
        else:
            appointment, busy_minutes = item, rules["slot_minutes"]
        if appointment.tzinfo is None:
            raise ValueError("Busy appointment times must include a timezone.")
        busy_start = appointment.astimezone(timezone.utc)
        busy.append((busy_start, busy_start + timedelta(minutes=int(busy_minutes))))
    result = []
    day = start_date
    while day <= end_date:
        for window in rules["weekly"].get(day.weekday(), []):
            start = datetime.combine(day, time.fromisoformat(window["start"]))
            end = datetime.combine(day, time.fromisoformat(window["end"]))
            cursor = start
            while cursor + duration <= end:
                instants = _valid_local_instants(cursor, zone)
                # Ambiguous wall-clock times are omitted to avoid confusing double slots.
                if len(instants) == 1:
                    utc_start = instants[0].astimezone(timezone.utc)
                    utc_end = utc_start + duration
                    if utc_start >= earliest and not any(utc_start < busy_end and busy_start < utc_end
                                            for busy_start, busy_end in busy):
                        result.append({"starts_at_utc": utc_start.isoformat(timespec="seconds"),
                                       "starts_at_local": instants[0].isoformat(timespec="minutes"),
                                       "timezone": rules["timezone"]})
                cursor += duration
        day += timedelta(days=1)
    blocked = {item if isinstance(item, date) else date.fromisoformat(str(item)) for item in unavailable_dates}
    if blocked:
        result = [slot for slot in result
                  if date.fromisoformat(slot["starts_at_local"][:10]) not in blocked]
    return result


def normalize_availability_form(form):
    """Convert the business calendar form into validated weekly availability rules."""
    weekly = {}
    for day in range(7):
        start = str(form.get(f"day_{day}_start") or "").strip()
        end = str(form.get(f"day_{day}_end") or "").strip()
        if bool(start) != bool(end):
            raise ValueError("For each open day, enter both opening and closing times.")
        if start:
            weekly[str(day)] = [{"start": start, "end": end}]
    return normalize_availability_rules({
        "timezone": form.get("timezone"),
        "weekly": weekly,
        "slot_minutes": form.get("slot_minutes", 30),
        "minimum_notice_minutes": form.get("minimum_notice_minutes", 60),
        "booking_horizon_days": form.get("booking_horizon_days", 30),
    })


def normalize_blackout_period(data):
    if not hasattr(data, "get"):
        raise ValueError("Blackout dates must be provided.")
    try:
        start = date.fromisoformat(str(data.get("start_date") or ""))
        end = date.fromisoformat(str(data.get("end_date") or ""))
    except ValueError as exc:
        raise ValueError("Enter valid blackout start and end dates.") from exc
    if end < start or (end - start).days > 365:
        raise ValueError("A blackout period must be valid and no longer than 366 days.")
    reason = str(data.get("reason") or "").strip()
    if len(reason) > 160:
        raise ValueError("Blackout reason must be 160 characters or fewer.")
    return {"start_date": start.isoformat(), "end_date": end.isoformat(), "reason": reason}
