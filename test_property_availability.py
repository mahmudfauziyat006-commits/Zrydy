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


def test_business_form_normalizes_weekly_hours_and_settings():
    from zrydy.services.property_availability import normalize_availability_form
    form = {
        "timezone": "Africa/Lagos",
        "day_0_start": "09:00", "day_0_end": "17:00",
        "day_1_start": "", "day_1_end": "",
        "slot_minutes": "45", "minimum_notice_minutes": "120",
        "booking_horizon_days": "60",
    }
    result = normalize_availability_form(form)
    assert result["weekly"] == {0: [{"start": "09:00", "end": "17:00"}]}
    assert result["slot_minutes"] == 45
    assert result["minimum_notice_minutes"] == 120
    assert result["booking_horizon_days"] == 60


def test_business_form_rejects_half_filled_day_and_invalid_hours():
    from zrydy.services.property_availability import normalize_availability_form
    with pytest.raises(ValueError, match="both opening and closing"):
        normalize_availability_form({
            "timezone": "Africa/Lagos", "day_0_start": "09:00",
            "day_0_end": "", "slot_minutes": "30",
            "minimum_notice_minutes": "60", "booking_horizon_days": "30",
        })
    with pytest.raises(ValueError, match="start before end"):
        normalize_availability_form({
            "timezone": "Africa/Lagos", "day_0_start": "17:00",
            "day_0_end": "09:00", "slot_minutes": "30",
            "minimum_notice_minutes": "60", "booking_horizon_days": "30",
        })


def test_blackout_period_validation():
    from zrydy.services.property_availability import normalize_blackout_period
    assert normalize_blackout_period({
        "start_date": "2026-12-24", "end_date": "2026-12-26",
        "reason": "Holiday",
    }) == {
        "start_date": "2026-12-24", "end_date": "2026-12-26",
        "reason": "Holiday",
    }
    with pytest.raises(ValueError, match="no longer than"):
        normalize_blackout_period({
            "start_date": "2026-01-01", "end_date": "2027-01-05",
        })


def test_generated_slots_exclude_business_blackout_dates():
    normalized = normalize_availability_rules({
        "timezone": "Africa/Lagos",
        "weekly": {str(day): [{"start": "09:00", "end": "10:00"}] for day in range(7)},
        "slot_minutes": 30, "minimum_notice_minutes": 60,
        "booking_horizon_days": 7,
    })
    now = datetime(2026, 12, 20, 6, 0, tzinfo=timezone.utc)
    slots = generate_viewing_slots(
        normalized, date(2026, 12, 21), date(2026, 12, 22),
        now=now, unavailable_dates={date(2026, 12, 21)},
    )
    assert slots
    assert all(item["starts_at_local"].startswith("2026-12-22") for item in slots)


def test_busy_slot_uses_original_duration_after_calendar_duration_changes():
    normalized = normalize_availability_rules({
        "timezone": "Africa/Lagos",
        "weekly": {"0": [{"start": "09:00", "end": "11:00"}]},
        "slot_minutes": 30, "minimum_notice_minutes": 15,
        "booking_horizon_days": 7,
    })
    now = datetime(2026, 12, 20, 6, 0, tzinfo=timezone.utc)
    slots = generate_viewing_slots(
        normalized, date(2026, 12, 21), date(2026, 12, 21),
        busy_utc=[(datetime(2026, 12, 21, 8, 0, tzinfo=timezone.utc), 60)],
        now=now,
    )
    assert [item["starts_at_utc"] for item in slots] == [
        "2026-12-21T09:00:00+00:00",
        "2026-12-21T09:30:00+00:00",
    ]
