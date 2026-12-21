from pathlib import Path


def test_shared_responsive_overrides_load_for_all_shell_pages():
    base = Path("templates/base.html").read_text(encoding="utf-8")
    dashboard = Path("templates/dashboard.html").read_text(encoding="utf-8")
    stylesheet = Path("static/zrydy-responsive-overrides.css").read_text(encoding="utf-8")

    assert "zrydy-responsive-overrides.css" in base
    assert "20261221-app-wide-responsive-v1" in base
    assert "zrydy-responsive-overrides.css" not in dashboard
    assert ":is(body.zrydy-unified,body.zrydy-shell-page)" in stylesheet
    assert "overflow-y:auto!important" in stylesheet
    assert "overflow-y:visible!important" in stylesheet
    assert "@media(max-width:760px)" in stylesheet
    assert "@media(max-width:380px)" in stylesheet
