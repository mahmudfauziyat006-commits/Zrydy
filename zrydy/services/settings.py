import copy
import json


DEFAULT_SETTINGS = {
    "appearance": {
        "theme": "dark",
        "high_contrast": False,
        "reduce_motion": False,
        "larger_text": False,
        "low_data_mode": False,
    },
    "notifications": {
        "in_app_alerts": True,
        "email_digest": False,
        "quiet_hours": False,
        "quiet_start": "22:00",
        "quiet_end": "08:00",
        "orbit_announcements": True,
        "types": {"messages": True, "exchanges": True, "social": True},
    },
    "focus": {
        "focus_mode": False,
        "session_timer": "25",
        "digest_size": 20,
    },
    "privacy": {
        "city_level_location": True,
        "show_in_nearby": False,
    },
    "safety": {
        "safety_tips_before_meetings": True,
        "trusted_contact": "",
    },
}


def load_user_settings(raw_value):
    settings = copy.deepcopy(DEFAULT_SETTINGS)
    try:
        incoming = json.loads(raw_value or "{}")
    except (TypeError, ValueError):
        incoming = {}
    if not isinstance(incoming, dict):
        return settings
    for section, defaults in settings.items():
        values = incoming.get(section)
        if not isinstance(values, dict):
            continue
        for key, default in defaults.items():
            if isinstance(default, dict):
                nested = values.get(key)
                if isinstance(nested, dict):
                    settings[section][key].update(
                        {name: value for name, value in nested.items() if name in default}
                    )
            elif key in values:
                settings[section][key] = values[key]
    return settings


def dump_user_settings(settings):
    return json.dumps(settings, sort_keys=True, separators=(",", ":"))
