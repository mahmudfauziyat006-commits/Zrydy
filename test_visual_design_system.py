from pathlib import Path

ROOT = Path(__file__).resolve().parent


def test_unified_visual_system_is_loaded_on_auth_and_authenticated_pages():
    base = (ROOT / "templates" / "base.html").read_text(encoding="utf-8")
    signup = (ROOT / "templates" / "index.html").read_text(encoding="utf-8")
    login = (ROOT / "templates" / "login.html").read_text(encoding="utf-8")

    expected_link = "zrydy-visual-system.css"
    assert expected_link in base
    assert expected_link in signup
    assert expected_link in login
    assert "20261223-visual-system-v1" in base
    assert "20261223-visual-system-v1" in signup
    assert "20261223-visual-system-v1" in login


def test_visual_system_has_consistent_dark_and_light_surfaces():
    css = (ROOT / "static" / "zrydy-visual-system.css").read_text(encoding="utf-8")

    for required in (
        "--zr-ink-950",
        "--zr-purple-500",
        "--zr-card-radius",
        "body.zrydy-unified.dark-mode",
        "body.zrydy-unified.light-mode",
        ".auth-container",
        ".zrydy-quick-composer",
        ".post-card",
        ".settings-menu",
        ".settings-content",
        ".conversation-panel",
        ".message-bubble.sent",
        ".me-profile-card",
        ".zrydy-mobile-dock",
        "@media (max-width:760px)",
    ):
        assert required in css


def test_visual_system_uses_shared_control_and_card_hierarchy():
    css = (ROOT / "static" / "zrydy-visual-system.css").read_text(encoding="utf-8")

    assert "border-radius:var(--zr-card-radius)" in css
    assert "border:1px solid var(--zr-border)" in css
    assert "linear-gradient(115deg,#895bea,#5743cb)" in css
    assert "box-shadow:0 0 0 4px rgba(133,99,235,.16)" in css
