from pathlib import Path

from playwright.sync_api import sync_playwright


def test_feed_uses_natural_document_scrolling_on_desktop_and_mobile():
    base_css = Path("static/style.css").read_text(encoding="utf-8")
    feed_css = Path("static/zrydy-futuristic.css").read_text(encoding="utf-8")
    responsive_css = Path("static/zrydy-responsive-overrides.css").read_text(encoding="utf-8")
    theme_js = Path("static/theme.js").read_text(encoding="utf-8")

    assert "overflow-y:auto!important" in responsive_css
    assert "touch-action:pan-y pinch-zoom" in responsive_css
    assert "overflow-y:visible!important" in responsive_css
    assert "scroll-snap-type:y proximity" in responsive_css
    # Wheel and touch gestures must remain native; only keyboard shortcuts may
    # offer optional post-to-post navigation.
    assert "addEventListener('wheel'" not in theme_js
    assert "addEventListener('touchend'" not in theme_js

    markup = """
      <body class="zrydy-unified social-body dark-mode zrydy-shell-page">
        <main id="main-content" class="feed-layout zrydy-feed-layout">
          <section class="feed-column">
            <div class="post-grid">
              <article class="post-card"><div style="min-height:900px">Post one</div></article>
              <article class="post-card"><div style="min-height:900px">Post two</div></article>
              <article class="post-card"><div style="min-height:900px">Post three</div></article>
            </div>
          </section>
        </main>
        <nav class="zrydy-mobile-dock"></nav>
      </body>
    """
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        page.set_content(markup)
        page.add_style_tag(content=base_css)
        page.add_style_tag(content=feed_css)
        page.add_style_tag(content=responsive_css)
        page.add_style_tag(content="html { scroll-behavior:auto !important; }")
        page.add_script_tag(content=theme_js)

        for width, height in [(1280, 800), (768, 900), (390, 844), (320, 700)]:
            page.set_viewport_size({"width": width, "height": height})
            metrics = page.locator("main").evaluate("""el => ({
              overflowY: getComputedStyle(el).overflowY,
              inlineHeight: el.style.height,
              touchAction: getComputedStyle(el).touchAction,
              documentHeight: document.documentElement.scrollHeight,
              viewportHeight: window.innerHeight
            })""")
            assert metrics["overflowY"] == "visible"
            assert metrics["inlineHeight"] == ""
            assert "pan-y" in metrics["touchAction"]
            assert metrics["documentHeight"] > metrics["viewportHeight"]

            page.evaluate("window.scrollTo(0, 0)")
            page.mouse.wheel(0, 450)
            page.wait_for_timeout(80)
            first_scroll = page.evaluate("window.scrollY")
            page.mouse.wheel(0, 450)
            page.wait_for_timeout(80)
            second_scroll = page.evaluate("window.scrollY")
            assert first_scroll > 0
            assert second_scroll > first_scroll

        browser.close()
