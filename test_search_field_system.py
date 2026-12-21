from pathlib import Path

ROOT = Path(__file__).resolve().parent


def test_shared_shell_loads_global_search_stylesheet():
    shell = (ROOT / "templates" / "base.html").read_text(encoding="utf-8")
    assert "zrydy-search-system.css" in shell
    assert "zrydy-search-system-v1" in shell


def test_global_search_styles_cover_navigation_and_mobile_layouts():
    css = (ROOT / "static" / "zrydy-search-system.css").read_text(encoding="utf-8")
    for required in (
        'input[type="search"]',
        ".discovery-search",
        ".zrydy-search-form",
        ".search-form",
        ".friends-search",
        "max-width: 900px",
        "max-width: 600px",
        "body.light-mode",
        ":focus-visible",
    ):
        assert required in css


def test_global_and_people_search_controls_have_accessible_names():
    dashboard = (ROOT / "templates" / "dashboard.html").read_text(encoding="utf-8")
    friends = (ROOT / "templates" / "friends.html").read_text(encoding="utf-8")
    assert 'aria-label="Search Zrydy" enterkeyhint="search"' in dashboard
    assert 'aria-label="Find people" enterkeyhint="search"' in friends
    assert 'aria-label="Search friends by name or username" enterkeyhint="search"' in friends
