from pathlib import Path

from playwright.sync_api import sync_playwright

from app import app, init_db


def test_feed_reactions_and_profile_light_mode_are_readable(tmp_path):
    app.config['TESTING'] = True
    app.config['DATABASE'] = str(tmp_path / 'feed-profile-visuals.db')
    app.config['AUTH_RATE_LIMITS_ENABLED'] = False
    init_db()

    client = app.test_client()
    signup = client.post('/signup', data={
        'full_name': 'Feed Profile Test',
        'username': 'feedprofiletest',
        'email': 'feedprofiletest@example.com',
        'password': 'secure-password-2026',
        'confirm_password': 'secure-password-2026',
    }, follow_redirects=True)
    assert signup.status_code == 200

    created = client.post('/create-post', data={
        'caption': 'Feed and Profile light mode regression test.',
        'privacy': 'public',
    }, follow_redirects=True)
    assert created.status_code == 200

    feed = client.get('/dashboard')
    profile = client.get('/profile')
    assert feed.status_code == 200
    assert profile.status_code == 200
    feed_html = feed.get_data(as_text=True)
    profile_html = profile.get_data(as_text=True)

    for required in [
        'aria-label="Like post"',
        'aria-label="View comments"',
        'aria-label="Save post"',
        'aria-label="Share post"',
        'Comment ·',
        'Repost ·',
        'feed-profile-visual-fix.css',
    ]:
        assert required in feed_html

    assert 'feed-profile-visual-fix.css' in profile_html
    assert 'dock-theme' not in feed_html
    assert 'dock-theme' not in profile_html
    assert '<small>Me</small>' in feed_html
    assert '<small>Inbox</small>' in profile_html

    base_stylesheet = Path('static/style.css').read_text(encoding='utf-8')
    futuristic_stylesheet = Path('static/zrydy-futuristic.css').read_text(encoding='utf-8')
    visual_stylesheet = Path('static/feed-profile-visual-fix.css').read_text(encoding='utf-8')

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)

        page = browser.new_page(viewport={'width': 1280, 'height': 900})
        page.set_content(feed_html, wait_until='domcontentloaded')
        page.add_style_tag(content=base_stylesheet)
        page.add_style_tag(content=futuristic_stylesheet)
        page.add_style_tag(content=visual_stylesheet)

        card = page.locator('.zrydy-post-card').first
        actions = card.locator(':scope > .post-actions')
        assert card.count() == 1
        assert actions.count() == 1
        assert card.evaluate("(el) => getComputedStyle(el).display") == 'grid'
        assert actions.evaluate("(el) => getComputedStyle(el).flexDirection") == 'column'
        assert 78 <= actions.bounding_box()['width'] <= 86

        action_labels = [
            actions.locator('button[aria-label="Like post"] small').inner_text(),
            actions.locator('a[aria-label="View comments"] small').inner_text(),
            actions.locator('button[aria-label="Share post"] small').inner_text(),
        ]
        assert action_labels[0] == 'Like'
        assert action_labels[1].startswith('Comment')
        assert action_labels[2] == 'Share'
        assert actions.locator('button[aria-label="Save post"] small').inner_text() == 'Save'

        page.locator('body').evaluate(
            "(el) => { el.classList.remove('dark-mode'); el.classList.add('light-mode'); }"
        )
        feed_caption_color = card.locator('.post-caption').evaluate(
            "(el) => getComputedStyle(el).color"
        )
        action_label_color = actions.locator('button[aria-label="Like post"] small').evaluate(
            "(el) => getComputedStyle(el).color"
        )
        assert feed_caption_color == 'rgb(41, 36, 62)'
        assert action_label_color == 'rgb(68, 59, 93)'

        page.set_viewport_size({'width': 390, 'height': 844})
        page.wait_for_timeout(50)
        assert actions.evaluate("(el) => getComputedStyle(el).display") == 'grid'
        mobile_columns = actions.evaluate(
            "(el) => getComputedStyle(el).gridTemplateColumns"
        )
        assert len(mobile_columns.split()) == 3
        for width in (320, 360, 375, 390, 414, 430):
            page.set_viewport_size({'width': width, 'height': 844})
            dock = page.locator('.zrydy-mobile-dock').bounding_box()
            create = page.locator('.zrydy-mobile-dock .dock-create').bounding_box()
            assert page.locator('.zrydy-mobile-dock .dock-item').count() == 5
            assert page.locator('.zrydy-mobile-dock a[href="/me"]').is_visible()
            assert page.locator('.zrydy-mobile-dock a[href="/messages"]').is_visible()
            assert dock and create
            dock_center = dock['x'] + dock['width'] / 2
            create_center = create['x'] + create['width'] / 2
            assert abs(dock_center - create_center) <= 1

        profile_page = browser.new_page(viewport={'width': 1280, 'height': 900})
        profile_page.set_content(profile_html, wait_until='domcontentloaded')
        profile_page.add_style_tag(content=base_stylesheet)
        profile_page.add_style_tag(content=futuristic_stylesheet)
        profile_page.add_style_tag(content=visual_stylesheet)
        profile_page.locator('body').evaluate(
            "(el) => { el.classList.remove('dark-mode'); el.classList.add('light-mode'); }"
        )
        profile_heading_color = profile_page.locator(
            '.profile-layout .dashboard-container h1'
        ).evaluate("(el) => getComputedStyle(el).color")
        profile_input_color = profile_page.locator('#full_name').evaluate(
            "(el) => getComputedStyle(el).color"
        )
        assert profile_heading_color == 'rgb(41, 36, 62)'
        assert profile_input_color == 'rgb(41, 36, 62)'
        assert profile_page.locator('.zrydy-mobile-dock .dock-item').count() == 5
        browser.close()
