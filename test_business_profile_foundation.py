import pytest

from zrydy.services.businesses import (
    normalize_business_profile,
    normalize_business_role,
    role_allows,
    slugify_business_name,
)


def test_business_profile_normalizes_safe_public_fields():
    profile = normalize_business_profile({
        "name": "  Café North & Co. ",
        "business_type": "Retail",
        "description": " Local goods ",
        "website": "https://example.com",
        "contact_email": " HELLO@example.com ",
        "country_code": " ng ",
        "visibility": "PUBLIC",
    })
    assert profile == {
        "name": "Café North & Co.",
        "slug": "cafe-north-co",
        "business_type": "retail",
        "description": "Local goods",
        "website": "https://example.com",
        "contact_email": "hello@example.com",
        "country_code": "NG",
        "visibility": "public",
    }


def test_business_profile_does_not_guess_country():
    profile = normalize_business_profile({"name": "Global Studio"})
    assert profile["country_code"] is None


@pytest.mark.parametrize("data", [
    {},
    {"name": "x" * 121},
    {"name": "Valid", "website": "javascript:alert(1)"},
    {"name": "Valid", "contact_email": "not-an-email"},
    {"name": "Valid", "country_code": "NGA"},
    {"name": "Valid", "visibility": "everyone"},
    {"name": "!!!"},
])
def test_invalid_business_profile_is_rejected(data):
    with pytest.raises(ValueError):
        normalize_business_profile(data)


def test_slugify_business_name_handles_unicode_and_punctuation():
    assert slugify_business_name("Zrydy — Global Business!") == "zrydy-global-business"


def test_team_roles_have_explicit_least_privilege_permissions():
    assert role_allows("owner", "delete_business")
    assert role_allows("admin", "manage_members")
    assert role_allows("editor", "publish")
    assert role_allows("analyst", "view_analytics")
    assert not role_allows("editor", "manage_members")
    assert not role_allows("analyst", "publish")
    assert not role_allows("admin", "delete_business")
    assert not role_allows("unknown", "view_profile")


def test_team_role_normalization_rejects_unknown_roles():
    assert normalize_business_role(" Admin ") == "admin"
    with pytest.raises(ValueError):
        normalize_business_role("superuser")
