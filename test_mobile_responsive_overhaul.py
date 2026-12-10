from pathlib import Path

from playwright.sync_api import sync_playwright


def test_mobile_shell_is_five_item_and_fits_common_phone_widths():
    base = Path("templates/base.html").read_text(encoding="utf-8")
    css = Path("static/zrydy-futuristic.css").read_text(encoding="utf-8")

    assert '<small>Me</small>' in base
    assert 'grid-template-columns:repeat(5,minmax(0,1fr))' in css
    assert 'body.zrydy-shell-page .zrydy-topbar .nav-actions,' in css
    assert 'display:none!important' in css

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.set_content("""
          <body class="zrydy-unified social-body dark-mode zrydy-shell-page">
            <aside class="zrydy-shell-rail">Desktop rail</aside>
            <nav class="zrydy-mobile-dock">
              <a class="dock-item" href="/dashboard"><span>⌂</span><small>Home</small></a>
              <a class="dock-item" href="/dashboard?feed=trending"><span>⌕</span><small>Explore</small></a>
              <button class="dock-item dock-create"><span>＋</span><small>Create</small></button>
              <a class="dock-item" href="/messages"><span>▤</span><small>Inbox</small></a>
              <a class="dock-item" href="/me"><span>◯</span><small>Me</small></a>
            </nav>
            <nav class="topbar zrydy-topbar"><a class="brand">Zrydy</a><form class="search-form"><input></form><div class="nav-actions"><a>Desktop link</a></div></nav>
            <main id="main-content"><article class="post-card"><div class="post-main">Post</div></article></main>
          </body>
        """)
        page.add_style_tag(content=css)
        for width in (320, 360, 375, 390, 414, 430):
            page.set_viewport_size({"width": width, "height": 844})
            page.wait_for_timeout(20)
            assert page.locator(".zrydy-mobile-dock .dock-item").count() == 5
            assert page.locator(".zrydy-mobile-dock").is_visible()
            assert page.locator(".zrydy-shell-rail").is_hidden()
            assert page.locator(".zrydy-topbar .nav-actions").evaluate(
                "(el) => getComputedStyle(el).display === 'none'"
            )
            dock = page.locator(".zrydy-mobile-dock").bounding_box()
            assert dock and dock["x"] >= 0 and dock["x"] + dock["width"] <= width
            assert page.locator("body").evaluate("(el) => el.scrollWidth <= window.innerWidth")
        browser.close()
