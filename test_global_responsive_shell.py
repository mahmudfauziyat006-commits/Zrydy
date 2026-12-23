from pathlib import Path


def test_single_canonical_mobile_stylesheet_loads_for_all_shell_pages():
    base = Path("templates/base.html").read_text(encoding="utf-8")
    dashboard = Path("templates/dashboard.html").read_text(encoding="utf-8")
    stylesheet = Path("static/zrydy-mobile-v4.css").read_text(encoding="utf-8")

    assert "zrydy-mobile-v4.css" in base
    assert "20261223-mobile-v4" in base
    assert "zrydy-mobile-shell.js" in base
    assert "zrydy-mobile-v4.css" not in dashboard

    # The old overlapping cascade is no longer loaded by the shared shell.
    for legacy_layer in (
        "zrydy-responsive-overrides.css",
        "mobile-ux-layer.css",
        "zrydy-mobile-redesign.css",
        "zrydy-mobile-world-class.css",
    ):
        assert legacy_layer not in base

    assert ".zrydy-shell-rail" in stylesheet
    assert ".zrydy-mobile-dock" in stylesheet
    assert ".zrydy-mobile-feature-menu" in stylesheet
    assert ".zrydy-feed-layout .post-grid" in stylesheet
    assert "overflow-y: auto" in stylesheet
    assert "@media (max-width: 760px)" in stylesheet
    assert "@media (max-width: 420px)" in stylesheet
