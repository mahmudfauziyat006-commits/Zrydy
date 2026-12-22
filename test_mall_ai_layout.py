from pathlib import Path


def test_mall_ai_layout_is_contained_and_responsive():
    root = Path(__file__).parent
    css = (root / "static" / "mall-ai-polish.css").read_text(encoding="utf-8")
    template = (root / "templates" / "base.html").read_text(encoding="utf-8")

    assert "#mall-ai-widget .mall-ai-panel" in css
    assert "max-height:min(520px,calc(100dvh - 112px))" in css
    assert "@media(max-width:760px)" in css
    assert "mall-ai-polish.css" in template


def test_mall_ai_disclaimer_is_inside_the_panel():
    template = (Path(__file__).parent / "templates" / "base.html").read_text(encoding="utf-8")
    panel_start = template.index('id="mall-ai-panel"')
    panel_end = template.index("</section>", panel_start)
    panel = template[panel_start:panel_end]

    assert 'class="mall-ai-disclaimer"' in panel
    assert 'id="mall-ai-form"' in panel
