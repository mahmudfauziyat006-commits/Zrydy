from zrydy.services.regions import (
    DEFAULT_LANGUAGE_TAG,
    DEFAULT_TIMEZONE,
    normalize_language_tag,
    normalize_region_preferences,
    normalize_timezone,
)


def test_region_preferences_normalize_explicit_values():
    assert normalize_region_preferences(
        country_code=" ng ",
        language_tag="EN-ng",
        currency_code=" ngn ",
        timezone_name="Africa/Lagos",
    ) == {
        "country_code": "NG",
        "language_tag": "en-NG",
        "currency_code": "NGN",
        "timezone": "Africa/Lagos",
    }


def test_missing_country_and_currency_are_not_guessed():
    preferences = normalize_region_preferences()
    assert preferences["country_code"] is None
    assert preferences["currency_code"] is None
    assert preferences["language_tag"] == DEFAULT_LANGUAGE_TAG
    assert preferences["timezone"] == DEFAULT_TIMEZONE


def test_invalid_values_fall_back_safely():
    preferences = normalize_region_preferences(
        country_code="NGA",
        language_tag="not a locale",
        currency_code="US D",
        timezone_name="Mars/Olympus",
    )
    assert preferences == {
        "country_code": None,
        "language_tag": DEFAULT_LANGUAGE_TAG,
        "currency_code": None,
        "timezone": DEFAULT_TIMEZONE,
    }


def test_language_tag_casing_is_canonicalized():
    # BCP 47 region subtags are uppercase; script subtags are title case.
    assert normalize_language_tag("ZH-hant-tw") == "zh-Hant-TW"
    assert normalize_language_tag("fr") == "fr"


def test_timezone_requires_a_known_iana_zone():
    assert normalize_timezone("Europe/London") == "Europe/London"
    assert normalize_timezone("Not/AZone") == DEFAULT_TIMEZONE
