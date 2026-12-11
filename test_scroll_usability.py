from pathlib import Path

from playwright.sync_api import sync_playwright


def test_feed_uses_natural_document_scrolling_on_desktop_and_mobile():
    stylesheet = Path("static/zrydy-futuristic.css").read_text(encoding="utf-8")

    assert "overscroll-behavior-y:auto" in stylesheet
    assert "touch-action:pan-y pinch-zoom" in stylesheet
    assert "overflow-y:visible" in stylesheet
    assert "height:auto" in stylesheet
    assert "scroll-behavior:auto" in stylesheet  # reduced-motion support

    markup = """
      <body class="zrydy-unified zrydy-shell-page">
        <main class="zrydy-feed-layout">
          <section class="feed-column">
            <div class="post-grid">Feed content</div>
          </section>
        </main>
        <div class="long-feed-content" style="height:1200px"></div>
        <nav class="zrydy-mobile-dock"></nav>
      </body>
    """
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        page.set_content(markup)
        page.add_style_tag(content=stylesheet)

        for width, height in [(1280, 800), (390, 844), (320, 700)]:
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

            page.evaluate("window.scrollTo({top: 500, behavior: 'instant'})")
            assert page.evaluate("window.scrollY") > 0

        browser.close()
