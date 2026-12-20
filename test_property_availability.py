from datetime import date, datetime, timezone
import pytest

from zrydy.services.property_availability import (
    generate_viewing_slots, normalize_availability_rules,
)


def rules(**overrides):
    value = {"timezone": "Africa/Lagos",
             "weekly": {"0": [{"start": "09:00", "end": "11:00"}]},
             "slot_minutes": 30, "minimum_notice_minutes": 60,
             "booking_horizon_days": 30}
    value.update(overrides)
    return normalize_availability_rules(value)


def test_normalizes_weekly_windows_and_rejects_overlap():
    normalized = rules()
    assert normalized["weekly"][0] == [{"start": "09:00", "end": "11:00"}]
    with pytest.raises(ValueError, match="cannot overlap"):
        rules(weekly={"0": [{"start": "09:00", "end": "10:00"},
                            {"start": "09:30", "end": "11:00"}]})


def test_rejects_invalid_timezone_and_duration():
    with pytest.raises(ValueError, match="IANA"):
        rules(timezone="Not/A_Timezone")
    with pytest.raises(ValueError, match="duration"):
        rules(slot_minutes=17)


def test_generates_local_slots_as_utc_and_skips_busy_slot():
    normalized = rules()
    now = datetime(2026, 12, 20, 6, 0, tzinfo=timezone.utc)
    slots = generate_viewing_slots(
        normalized, date(2026, 12, 21), date(2026, 12, 21),
        busy_utc=[datetime(2026, 12, 21, 8, 30, tzinfo=timezone.utc)], now=now)
    assert [item["starts_at_utc"] for item in slots] == [
        "2026-12-21T08:00:00+00:00",
        "2026-12-21T09:00:00+00:00",
        "2026-12-21T09:30:00+00:00",
    ]
    assert all(item["timezone"] == "Africa/Lagos" for item in slots)


def test_rejects_naive_busy_appointment_and_long_range():
    normalized = rules()
    with pytest.raises(ValueError, match="include a timezone"):
        generate_viewing_slots(normalized, date(2026, 12, 21), date(2026, 12, 21),
                               busy_utc=[datetime(2026, 12, 21, 8, 0)])
    with pytest.raises(ValueError, match="booking horizon"):
        generate_viewing_slots(normalized, date(2026, 12, 21), date(2027, 2, 1))
