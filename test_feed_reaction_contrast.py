from pathlib import Path

from playwright.sync_api import sync_playwright

from app import app, init_db


def test_feed_reactions_and_profile_theme_are_readable_on_desktop_and_mobile(tmp_path):
    app.config['TESTING'] = True
    app.config['DATABASE'] = str(tmp_path / 'feed-reaction-contrast.db')
    app.config['AUTH_RATE_LIMITS_ENABLED'] = False
    init_db()

    client = app.test_client()
    signup = client.post('/signup', data={
        'full_name': 'Feed Contrast',
        'username': 'feedcontrast',
        'email': 'feedcontrast@example.com',
        'password': 'secure-password-2026',
        'confirm_password': 'secure-password-2026',
    }, follow_redirects=True)
    assert signup.status_code == 200

    created = client.post('/create-post', data={
        'caption': 'Testing the feed reaction bar contrast.',
        'privacy': 'public',
    }, follow_redirects=True)
    assert created.status_code == 200

    feed = client.get('/dashboard')
    profile = client.get('/profile')
    assert feed.status_code == 200
    assert profile.status_code == 200
    feed_html = feed.get_data(as_text=True)
    profile_html = profile.get_data(as_text=True)
    assert 'data-reaction-toggle' in feed_html
    assert 'aria-label="View comments"' in feed_html
    assert 'aria-label="Save post"' in feed_html

    base_stylesheet = Path('static/style.css').read_text(encoding='utf-8')
    futuristic_stylesheet = Path('static/zrydy-futuristic.css').read_text(encoding='utf-8')

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)

        page = browser.new_page(viewport={'width': 1280, 'height': 900})
        page.set_content(feed_html, wait_until='domcontentloaded')
        page.add_style_tag(content=base_stylesheet)
        page.add_style_tag(content=futuristic_stylesheet)

        actions = page.locator('aside.post-actions').first
        assert actions.count() == 1
        assert actions.evaluate("(el) => getComputedStyle(el).display") == 'grid'
        desktop_columns = actions.evaluate(
            "(el) => getComputedStyle(el).gridTemplateColumns"
        )
        assert len(desktop_columns.split()) == 6

        action_buttons = actions.locator('button:visible, a:visible')
        assert action_buttons.count() >= 6
        for index in range(action_buttons.count()):
            box = action_buttons.nth(index).bounding_box()
            assert box and box['width'] > 55 and box['height'] >= 50

        page.locator('body').evaluate(
            "(el) => { el.classList.remove('dark-mode'); el.classList.add('light-mode'); }"
        )
        light_action_text = actions.locator('button small, a small').first.evaluate(
            "(el) => getComputedStyle(el).color"
        )
        assert light_action_text == 'rgb(69, 59, 97)'

        page.set_viewport_size({'width': 390, 'height': 844})
        page.wait_for_timeout(50)
        mobile_columns = actions.evaluate(
            "(el) => getComputedStyle(el).gridTemplateColumns"
        )
        assert len(mobile_columns.split()) == 3
        overflow_details = page.evaluate("""() => ({
            viewport: window.innerWidth,
            documentWidth: document.documentElement.scrollWidth,
            offenders: [...document.querySelectorAll('body *')]
                .map(el => ({tag: el.tagName, className: String(el.className || ''),
                    id: el.id, left: Math.round(el.getBoundingClientRect().left),
                    right: Math.round(el.getBoundingClientRect().right),
                    width: Math.round(el.getBoundingClientRect().width)}))
                .filter(el => el.width > 0 && (el.left < -1 || el.right > window.innerWidth + 1))
                .slice(0, 12)
        })""")
        assert overflow_details['documentWidth'] <= overflow_details['viewport'] + 1, overflow_details

        profile_page = browser.new_page(viewport={'width': 1280, 'height': 900})
        profile_page.set_content(profile_html, wait_until='domcontentloaded')
        profile_page.add_style_tag(content=base_stylesheet)
        profile_page.add_style_tag(content=futuristic_stylesheet)
        profile_page.locator('body').evaluate(
            "(el) => { el.classList.remove('dark-mode'); el.classList.add('light-mode'); }"
        )
        profile_text = profile_page.locator('.profile-layout .dashboard-container h1').evaluate(
            "(el) => getComputedStyle(el).color"
        )
        assert profile_text == 'rgb(39, 34, 60)'
        profile_input = profile_page.locator('#full_name').evaluate(
            "(el) => getComputedStyle(el).color"
        )
        assert profile_input == 'rgb(40, 36, 61)'

        browser.close()
