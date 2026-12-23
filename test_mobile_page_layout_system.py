from pathlib import Path


def test_mobile_v4_is_the_single_canonical_layout_system():
    base = Path("templates/base.html").read_text(encoding="utf-8")
    stylesheet = Path("static/zrydy-mobile-v4.css").read_text(encoding="utf-8")
    script = Path("static/zrydy-mobile-shell.js").read_text(encoding="utf-8")

    assert "zrydy-mobile-v4.css" in base
    assert "zrydy-mobile-shell.js" in base
    assert "mountMobileFeatureMenu" in script
    assert "header.appendChild(menu)" in script

    assert "@media (max-width: 760px)" in stylesheet
    assert "@media (max-width: 420px)" in stylesheet
    assert "prefers-reduced-motion" in stylesheet
    assert ".creator-studio" in stylesheet
    assert ".settings-content" in stylesheet
    assert ".message-composer" in stylesheet
    assert ".admin-workspace" in stylesheet
    assert ".zrydy-mobile-dock > .dock-create" in stylesheet
    assert "grid-template-columns: repeat(5, minmax(0, 1fr))" in stylesheet


def test_mobile_v4_does_not_define_desktop_layout_rules():
    stylesheet = Path("static/zrydy-mobile-v4.css").read_text(encoding="utf-8")

    # Every layout override is scoped to phone/tablet widths.
    assert stylesheet.count("@media") == 3
    assert "@media (min-width" not in stylesheet
    assert "body.zrydy-shell-page .zrydy-shell-rail" in stylesheet
    assert "body.zrydy-shell-page .zrydy-feed-layout" in stylesheet
