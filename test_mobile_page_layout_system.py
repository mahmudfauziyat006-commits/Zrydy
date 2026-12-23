from pathlib import Path


def test_mobile_page_layout_system_is_loaded_after_navigation_layers():
    base = Path("templates/base.html").read_text(encoding="utf-8")
    stylesheet = Path("static/zrydy-mobile-page-layouts-v1.css").read_text(encoding="utf-8")

    assert "zrydy-mobile-navigation-v2.css" in base
    assert "zrydy-mobile-page-layouts-v1.css" in base
    assert base.index("zrydy-mobile-navigation-v2.css") < base.index("zrydy-mobile-page-layouts-v1.css")
    assert "@media (max-width:760px)" in stylesheet
    assert "@media(max-width:420px)" in stylesheet
    assert "prefers-reduced-motion:reduce" in stylesheet
    assert ".creator-studio" in stylesheet
    assert ".settings-content" in stylesheet
    assert ".message-composer" in stylesheet


def test_mobile_page_layout_system_does_not_change_desktop_rules():
    stylesheet = Path("static/zrydy-mobile-page-layouts-v1.css").read_text(encoding="utf-8")

    assert "@media (max-width:760px)" in stylesheet
    assert "@media(min-width:761px)" not in stylesheet
    assert ".creator-studio{display:grid;grid-template-columns:minmax(0,1fr)" in stylesheet
    assert "width:100%;max-width:100%;min-width:0" in stylesheet
