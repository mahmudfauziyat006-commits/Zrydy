from pathlib import Path

from playwright.sync_api import sync_playwright

from app import app, init_db


def test_settings_switches_keep_compact_width_and_readable_labels(tmp_path):
    app.config['TESTING'] = True
    app.config['DATABASE'] = str(tmp_path / 'settings-layout.db')
    app.config['AUTH_RATE_LIMITS_ENABLED'] = False
    init_db()

    client = app.test_client()
    signup = client.post('/signup', data={
        'full_name': 'Settings Layout',
        'username': 'settingslayout',
        'email': 'settingslayout@example.com',
        'password': 'secure-password-2026',
        'confirm_password': 'secure-password-2026',
    }, follow_redirects=True)
    assert signup.status_code == 200

    response = client.get('/settings?section=appearance')
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    base_stylesheet = Path('static/style.css').read_text(encoding='utf-8')
    futuristic_stylesheet = Path('static/zrydy-futuristic.css').read_text(encoding='utf-8')

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(viewport={'width': 1280, 'height': 900})
        page.set_content(html, wait_until='domcontentloaded')
        page.add_style_tag(content=base_stylesheet)
        page.add_style_tag(content=futuristic_stylesheet)

        toggle_rows = page.locator('.settings-content label.toggle-row')
        assert toggle_rows.count() >= 3

        for index in range(toggle_rows.count()):
            row = toggle_rows.nth(index)
            checkbox = row.locator('input[type="checkbox"]')
            text_span = row.locator('span').first
            checkbox_box = checkbox.bounding_box()
            text_box = text_span.bounding_box()
            assert checkbox_box and 18 <= checkbox_box['width'] <= 26
            assert text_box and text_box['width'] > 180
            assert row.evaluate("(el) => getComputedStyle(el).display") == 'flex'
            assert text_span.evaluate(
                "(el) => getComputedStyle(el).overflowWrap"
            ) == 'normal'

        page.set_viewport_size({'width': 390, 'height': 844})
        page.wait_for_timeout(50)
        mobile_checkbox = page.locator(
            '.settings-content label.toggle-row input[type="checkbox"]'
        ).first
        mobile_text = page.locator(
            '.settings-content label.toggle-row > span'
        ).first
        mobile_checkbox_box = mobile_checkbox.bounding_box()
        mobile_text_box = mobile_text.bounding_box()
        assert mobile_checkbox_box and 18 <= mobile_checkbox_box['width'] <= 26
        assert mobile_text_box and mobile_text_box['width'] > 130
        assert page.evaluate(
            'document.documentElement.scrollWidth <= window.innerWidth + 1'
        )
        browser.close()
