from pathlib import Path

from playwright.sync_api import sync_playwright

from app import app, init_db


def test_feed_profile_light_mode_and_post_actions_are_readable(tmp_path):
    app.config['TESTING'] = True
    app.config['DATABASE'] = str(tmp_path / 'feed-profile-light-actions.db')
    app.config['AUTH_RATE_LIMITS_ENABLED'] = False
    init_db()

    client = app.test_client()
    signup = client.post('/signup', data={
        'full_name': 'Feed Theme User',
        'username': 'feedthemeuser',
        'email': 'feedtheme@example.com',
        'password': 'secure-password-2026',
        'confirm_password': 'secure-password-2026',
    }, follow_redirects=True)
    assert signup.status_code == 200

    created = client.post('/create-post', data={
        'caption': 'Checking the Zrydy post action bar.',
        'privacy': 'public',
    }, follow_redirects=True)
    assert created.status_code == 200

    feed = client.get('/dashboard')
    profile = client.get('/profile')
    assert feed.status_code == 200
    assert profile.status_code == 200
    feed_html = feed.get_data(as_text=True)
    profile_html = profile.get_data(as_text=True)

    assert 'Comment ·' in feed_html
    assert 'Repost ·' in feed_html
    assert 'data-share-url="' in feed_html
    assert 'dashboard#post-' in feed_html
    assert 'dock-theme' in feed_html
    assert 'dock-theme' in profile_html

    base_stylesheet = Path('static/style.css').read_text(encoding='utf-8')
    futuristic_stylesheet = Path('static/zrydy-futuristic.css').read_text(encoding='utf-8')

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)

        page = browser.new_page(viewport={'width': 1440, 'height': 900})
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
        assert action_buttons.count() == 6
        for index in range(action_buttons.count()):
            box = action_buttons.nth(index).bounding_box()
            assert box and box['width'] >= 75 and box['height'] >= 55

        nav = page.locator('body > nav.zrydy-topbar .nav-actions').first
        assert nav.evaluate("(el) => getComputedStyle(el).display") == 'flex'
        assert nav.evaluate("(el) => getComputedStyle(el).gap") == '10px'

        page.locator('body').evaluate(
            "(el) => { el.classList.remove('dark-mode'); el.classList.add('light-mode'); }"
        )
        light_action_text = actions.locator('button small, a small').first.evaluate(
            "(el) => getComputedStyle(el).color"
        )
        assert light_action_text == 'rgb(81, 69, 104)'

        light_card_background = page.locator('.zrydy-post-card').evaluate(
            "(el) => getComputedStyle(el).backgroundColor"
        )
        assert light_card_background in ('rgb(255, 255, 255)', 'rgba(0, 0, 0, 0)') or 'linear-gradient' in light_card_background

        page.set_viewport_size({'width': 390, 'height': 844})
        page.wait_for_timeout(50)
        mobile_columns = actions.evaluate(
            "(el) => getComputedStyle(el).gridTemplateColumns"
        )
        assert len(mobile_columns.split()) == 3
        theme_button = page.locator('.zrydy-mobile-dock .dock-theme')
        assert theme_button.is_visible()
        assert theme_button.evaluate("(el) => getComputedStyle(el).display") == 'grid'
        overflow_details = page.evaluate("""() => ({
            viewport: window.innerWidth,
            documentWidth: document.documentElement.scrollWidth,
            offenders: [...document.querySelectorAll('body *')]
                .map(el => {
                    const rect = el.getBoundingClientRect();
                    return {
                        tag: el.tagName,
                        className: String(el.className || ''),
                        id: el.id,
                        left: Math.round(rect.left),
                        right: Math.round(rect.right),
                        width: Math.round(rect.width),
                        display: getComputedStyle(el).display
                    };
                })
                .filter(el => el.width > 0 && (el.left < -1 || el.right > window.innerWidth + 1))
                .slice(0, 20)
        })""")
        assert overflow_details['documentWidth'] <= overflow_details['viewport'] + 1, overflow_details

        profile_page = browser.new_page(viewport={'width': 1280, 'height': 900})
        profile_page.set_content(profile_html, wait_until='domcontentloaded')
        profile_page.add_style_tag(content=base_stylesheet)
        profile_page.add_style_tag(content=futuristic_stylesheet)
        profile_nav = profile_page.locator('body > nav.zrydy-topbar .nav-actions').first
        assert profile_nav.evaluate("(el) => getComputedStyle(el).display") == 'flex'
        profile_page.locator('body').evaluate(
            "(el) => { el.classList.remove('dark-mode'); el.classList.add('light-mode'); }"
        )
        profile_heading = profile_page.locator('.profile-layout .dashboard-container h1').evaluate(
            "(el) => getComputedStyle(el).color"
        )
        assert profile_heading == 'rgb(48, 41, 69)'
        profile_input = profile_page.locator('#full_name').evaluate(
            "(el) => getComputedStyle(el).color"
        )
        assert profile_input == 'rgb(48, 41, 69)'

        profile_page.set_viewport_size({'width': 390, 'height': 844})
        profile_page.wait_for_timeout(50)
        assert profile_page.locator('.zrydy-mobile-dock .dock-theme').is_visible()
        assert profile_page.evaluate(
            'document.documentElement.scrollWidth <= window.innerWidth + 1'
        )

        browser.close()
