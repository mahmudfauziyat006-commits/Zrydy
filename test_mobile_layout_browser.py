import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest


@pytest.fixture(scope="module")
def mobile_app(tmp_path_factory):
    project_dir = Path(__file__).resolve().parent
    database_path = tmp_path_factory.mktemp("zrydy-mobile") / "mobile.sqlite"
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    base_url = f"http://127.0.0.1:{port}"
    environment = os.environ.copy()
    environment.update({
        "APP_ENV": "development",
        "AUTH_RATE_LIMITS_ENABLED": "false",
        "DATABASE_PATH": str(database_path),
        "PORT": str(port),
        "SECRET_KEY": "zrydy-mobile-browser-test-secret",
    })
    process = subprocess.Popen(
        [sys.executable, "app.py"],
        cwd=project_dir,
        env=environment,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
    )
    try:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError(f"Flask mobile test server exited with {process.returncode}.")
            try:
                with urllib.request.urlopen(f"{base_url}/health", timeout=1) as response:
                    if response.status == 200:
                        break
            except (OSError, urllib.error.URLError):
                time.sleep(0.25)
        else:
            raise RuntimeError("Flask mobile test server did not become ready.")
        yield base_url
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


# A module-scoped test server is shared by both browser journeys; use unique handles.
def create_account(page, base_url, username="mobile_layout_tester"):
    page.goto(f"{base_url}/signup")
    page.locator("#full_name").fill("Mobile Layout Tester")
    page.locator("#username").fill(username)
    page.locator("#email").fill(f"{username}@example.test")
    page.locator("#password").fill("MobileLayoutTest123!")
    page.locator("#confirm_password").fill("MobileLayoutTest123!")
    page.locator('input[name="accept_terms"]').check()
    page.get_by_role("button", name="Create account").click()
    page.wait_for_url("**/dashboard**")


def test_signup_has_independent_show_hide_controls_on_small_phones(mobile_app):
    from playwright.sync_api import sync_playwright

    base_url = mobile_app
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        for width in (320, 360, 390):
            page = browser.new_page(
                viewport={"width": width, "height": 780},
                is_mobile=True,
                has_touch=True,
                device_scale_factor=1,
            )
            page.goto(f"{base_url}/signup")
            auth_visuals = page.evaluate("""() => {
                const card = document.querySelector('.auth-container');
                const input = document.querySelector('#password');
                return {
                    cardRadius: getComputedStyle(card).borderRadius,
                    cardBackground: getComputedStyle(card).backgroundImage,
                    inputBorder: getComputedStyle(input).borderTopColor
                };
            }""")
            assert int(auth_visuals["cardRadius"].replace("px", "")) >= 16, auth_visuals
            assert "linear-gradient" in auth_visuals["cardBackground"], auth_visuals
            page.locator("#password").fill("MobileLayoutTest123!")
            page.locator("#confirm_password").fill("MobileLayoutTest123!")

            page.locator('[data-password-visibility="password"]').click()
            assert page.locator("#password").get_attribute("type") == "text"
            assert page.locator("#confirm_password").get_attribute("type") == "password"
            assert page.locator('[data-password-visibility="password"]').get_attribute("aria-pressed") == "true"

            page.locator('[data-password-visibility="password"]').click()
            page.locator('[data-password-visibility="confirm_password"]').click()
            assert page.locator("#password").get_attribute("type") == "password"
            assert page.locator("#confirm_password").get_attribute("type") == "text"
            assert page.locator('[data-password-visibility="confirm_password"]').get_attribute("aria-pressed") == "true"

            geometry = page.evaluate("""() => {
                const input = document.querySelector('#confirm_password');
                const toggle = document.querySelector('[data-password-visibility="confirm_password"]');
                const field = input.closest('.zrydy-password-field');
                const inputRect = input.getBoundingClientRect();
                const toggleRect = toggle.getBoundingClientRect();
                return {
                    viewport: window.innerWidth,
                    page: document.documentElement.scrollWidth,
                    field: field.getBoundingClientRect().width,
                    toggleInsideField: toggleRect.left >= field.getBoundingClientRect().left
                        && toggleRect.right <= field.getBoundingClientRect().right,
                    toggleVisible: toggleRect.width > 0 && toggleRect.height > 0,
                    inputRightPadding: getComputedStyle(input).paddingRight
                };
            }""")
            assert geometry["page"] <= geometry["viewport"], geometry
            assert geometry["toggleInsideField"] and geometry["toggleVisible"], geometry
            assert int(geometry["inputRightPadding"].replace("px", "")) >= 80, geometry
            page.close()
        browser.close()


def test_authenticated_mobile_pages_do_not_overflow_or_cover_the_navigation(mobile_app):
    from playwright.sync_api import sync_playwright

    base_url = mobile_app
    pages = (
        "/dashboard",
        "/create-post",
        "/messages",
        "/profile",
        "/settings?section=appearance",
        "/me",
    )
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(
            viewport={"width": 375, "height": 812},
            is_mobile=True,
            has_touch=True,
            device_scale_factor=1,
        )
        create_account(page, base_url)

        for width in (320, 375, 430):
            page.set_viewport_size({"width": width, "height": 812})
            for path in pages:
                response = page.goto(f"{base_url}{path}")
                assert response is not None and response.status == 200, path
                assert page.locator('link[href*="zrydy-visual-system.css"]').count() == 1, path
                visual = page.evaluate("""(path) => {
                    const selector = path.startsWith('/dashboard') ? '.zrydy-quick-composer'
                        : path.startsWith('/create-post') ? '.create-post-card'
                        : path.startsWith('/messages') ? '.message-panel'
                        : path.startsWith('/profile') ? '.profile-layout .dashboard-container'
                        : path.startsWith('/settings') ? '.settings-content'
                        : '.me-profile-card';
                    const surface = document.querySelector(selector);
                    if (!surface) return {selector, found: false};
                    const style = getComputedStyle(surface);
                    return {
                        selector,
                        found: true,
                        radius: style.borderRadius,
                        border: style.borderTopWidth,
                        background: style.backgroundImage
                    };
                }""", path)
                assert visual["found"], (path, visual)
                assert visual["radius"] not in ("0px", "0px 0px 0px 0px"), (path, visual)
                assert "linear-gradient" in visual["background"] or float(visual["border"].replace("px", "")) >= 1, (path, visual)
                assert page.locator(".zrydy-mobile-dock").is_visible(), path
                assert page.locator(".zrydy-mobile-dock .dock-item").count() == 5, path
                geometry = page.evaluate("""() => {
                    const dock = document.querySelector('.zrydy-mobile-dock');
                    const ai = document.querySelector('#mall-ai-launcher');
                    const dockRect = dock.getBoundingClientRect();
                    const aiRect = ai && !ai.hidden ? ai.getBoundingClientRect() : null;
                    const overlap = aiRect
                        ? !(aiRect.right <= dockRect.left || aiRect.left >= dockRect.right
                            || aiRect.bottom <= dockRect.top || aiRect.top >= dockRect.bottom)
                        : false;
                    return {
                        viewport: window.innerWidth,
                        document: document.documentElement.scrollWidth,
                        body: document.body.scrollWidth,
                        dockWidth: dockRect.width,
                        dockWithinViewport: dockRect.left >= 0 && dockRect.right <= window.innerWidth,
                        aiDockOverlap: overlap
                    };
                }""")
                assert geometry["document"] <= geometry["viewport"], (path, geometry)
                assert geometry["body"] <= geometry["viewport"], (path, geometry)
                assert geometry["dockWithinViewport"], (path, geometry)
                assert not geometry["aiDockOverlap"], (path, geometry)

        browser.close()



def test_mobile_v4_shell_has_one_aligned_header_and_bottom_navigation(mobile_app):
    from playwright.sync_api import sync_playwright

    base_url = mobile_app
    pages = (
        "/dashboard",
        "/create-post",
        "/messages",
        "/profile",
        "/settings?section=appearance",
        "/me",
        "/friends",
    )
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(
            viewport={"width": 375, "height": 812},
            is_mobile=True,
            has_touch=True,
            device_scale_factor=1,
        )
        create_account(page, base_url, username="mobile_layout_tester_v4")

        for width in (320, 360, 375, 390, 430):
            page.set_viewport_size({"width": width, "height": 812})
            for path in pages:
                response = page.goto(f"{base_url}{path}")
                assert response is not None and response.status == 200, path
                assert page.locator('link[href*="zrydy-mobile-v4.css"]').count() == 1, path

                layout = page.evaluate("""() => {
                    const header = document.querySelector('.topbar');
                    const menu = document.querySelector('.zrydy-mobile-feature-menu');
                    const menuButton = menu?.querySelector(':scope > summary');
                    const dock = document.querySelector('.zrydy-mobile-dock');
                    const create = dock?.querySelector('.dock-create');
                    const search = header?.querySelector('.search-form');
                    const feed = document.querySelector('.zrydy-feed-layout');
                    const storyRail = document.querySelector('.stories-rail');
                    const dockRect = dock?.getBoundingClientRect();
                    const createRect = create?.getBoundingClientRect();
                    const menuRect = menuButton?.getBoundingClientRect();
                    const headerRect = header?.getBoundingClientRect();
                    return {
                        viewport: window.innerWidth,
                        documentWidth: document.documentElement.scrollWidth,
                        bodyWidth: document.body.scrollWidth,
                        headerFound: Boolean(header),
                        headerHeight: headerRect?.height || 0,
                        menuInsideHeader: Boolean(menu && header && menu.parentElement === header),
                        menuVisible: Boolean(menuRect && menuRect.width > 0 && menuRect.height > 0),
                        menuInsideHeaderBounds: Boolean(menuRect && headerRect
                            && menuRect.left >= headerRect.left
                            && menuRect.right <= headerRect.right
                            && menuRect.top >= headerRect.top
                            && menuRect.bottom <= headerRect.bottom),
                        searchVisible: Boolean(search && getComputedStyle(search).display !== 'none'),
                        dockVisible: Boolean(dock && getComputedStyle(dock).display !== 'none'),
                        dockCount: dock?.querySelectorAll(':scope > .dock-item').length || 0,
                        dockBoundsValid: Boolean(dockRect && dockRect.left >= 0
                            && dockRect.right <= window.innerWidth && dockRect.height >= 60),
                        createCentered: Boolean(dockRect && createRect
                            && Math.abs((createRect.left + createRect.right) / 2
                                - (dockRect.left + dockRect.right) / 2) <= 16),
                        feedColumns: feed ? getComputedStyle(feed).gridTemplateColumns : null,
                        storyRailScrolls: storyRail
                            ? getComputedStyle(storyRail).overflowX === 'auto' : true
                    };
                }""")

                assert layout["documentWidth"] <= layout["viewport"], (path, layout)
                assert layout["bodyWidth"] <= layout["viewport"], (path, layout)
                assert layout["headerFound"], (path, layout)
                assert layout["menuInsideHeader"], (path, layout)
                assert layout["menuVisible"] and layout["menuInsideHeaderBounds"], (path, layout)
                assert layout["dockVisible"] and layout["dockCount"] == 5, (path, layout)
                assert layout["dockBoundsValid"] and layout["createCentered"], (path, layout)
                if path == "/dashboard":
                    assert layout["searchVisible"], layout
                    assert layout["storyRailScrolls"], layout
                    assert len(layout["feedColumns"].split()) == 1, layout

        browser.close()


def test_login_password_visibility_control_stays_inside_field_on_small_phones(mobile_app):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        for width in (320, 360, 390, 430):
            page = browser.new_page(
                viewport={"width": width, "height": 780},
                is_mobile=True,
                has_touch=True,
                device_scale_factor=1,
            )
            response = page.goto(f"{mobile_app}/login")
            assert response is not None and response.status == 200
            password = page.locator("#password")
            toggle = page.locator('[data-password-toggle="password"]')
            field = password.locator("xpath=..")
            password.fill("LoginVisibility123!")
            toggle.click()
            assert password.get_attribute("type") == "text"
            assert toggle.get_attribute("aria-pressed") == "true"
            toggle.click()
            assert password.get_attribute("type") == "password"

            geometry = page.evaluate("""() => {
                const input = document.querySelector('#password');
                const toggle = document.querySelector('[data-password-toggle="password"]');
                const field = input.closest('.zrydy-password-field');
                const fieldRect = field.getBoundingClientRect();
                const inputRect = input.getBoundingClientRect();
                const toggleRect = toggle.getBoundingClientRect();
                return {
                    viewport: window.innerWidth,
                    document: document.documentElement.scrollWidth,
                    field: fieldRect.width,
                    inputInsideField: inputRect.left >= fieldRect.left
                        && inputRect.right <= fieldRect.right,
                    toggleInsideField: toggleRect.left >= fieldRect.left
                        && toggleRect.right <= fieldRect.right
                        && toggleRect.top >= fieldRect.top
                        && toggleRect.bottom <= fieldRect.bottom,
                    togglePosition: getComputedStyle(toggle).position,
                    inputPaddingRight: getComputedStyle(input).paddingRight
                };
            }""")
            assert geometry["document"] <= geometry["viewport"], geometry
            assert geometry["inputInsideField"], geometry
            assert geometry["toggleInsideField"], geometry
            assert geometry["togglePosition"] == "absolute", geometry
            assert int(geometry["inputPaddingRight"].replace("px", "")) >= 80, geometry
            page.close()
        browser.close()
