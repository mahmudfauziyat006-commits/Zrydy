from pathlib import Path

ROOT = Path(__file__).resolve().parent


def test_shared_shell_loads_global_search_stylesheet():
    shell = (ROOT / "templates" / "base.html").read_text(encoding="utf-8")
    assert "zrydy-search-system.css" in shell
    assert "zrydy-search-system-v1" in shell


def test_global_search_styles_cover_feature_filters_and_mobile_layouts():
    css = (ROOT / "static" / "zrydy-search-system.css").read_text(encoding="utf-8")
    for required in (
        'input[type="search"]',
        ".discovery-search",
        ".search-form",
        ".friends-search",
        ".zrydy-search-form",
        ".page-shell > form.glass-card:has(input[type=\"search\"])",
        "max-width: 900px",
        "max-width: 600px",
        "body.light-mode",
        ":focus-visible",
    ):
        assert required in css


def test_market_careers_and_property_searches_have_accessible_names():
    templates = {
        "market": "Search products, services and businesses",
        "careers": "Search job titles, skills and employers",
        "property": "Search property, area or business",
    }
    for module, accessible_name in templates.items():
        template = (ROOT / "templates" / module / "index.html").read_text(encoding="utf-8")
        assert f'aria-label="{accessible_name}"' in template
        assert 'enterkeyhint="search"' in template


def test_global_and_people_search_controls_have_accessible_mobile_hints():
    dashboard = (ROOT / "templates" / "dashboard.html").read_text(encoding="utf-8")
    friends = (ROOT / "templates" / "friends.html").read_text(encoding="utf-8")
    assert 'aria-label="Search Zrydy" enterkeyhint="search"' in dashboard
    assert 'aria-label="Find people" enterkeyhint="search"' in friends
    assert 'aria-label="Search friends by name or username" enterkeyhint="search"' in friends
