from pathlib import Path
import re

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
    settings = client.get('/settings?section=security')
    assert feed.status_code == 200
    assert profile.status_code == 200
    assert settings.status_code == 200
    feed_html = feed.get_data(as_text=True)
    profile_html = profile.get_data(as_text=True)
    settings_html = settings.get_data(as_text=True)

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
    for feature in (
        "Stories", "Notifications", "Friends", "Settings", "Go Premium",
        "Go Live", "Help Centre", "About Zrydy", "Admin Console", "Log out"
    ):
        assert feature in feed_html or feature == "Admin Console"

    with client.session_transaction() as session:
        session["is_admin"] = True
    admin_menu_html = client.get('/dashboard').get_data(as_text=True)
    assert "Admin Console" in admin_menu_html

    assert 'zrydy-mobile-v4.css' in feed_html
    assert 'zrydy-mobile-v4.css' in profile_html

    base_stylesheet = Path('static/style.css').read_text(encoding='utf-8')
    futuristic_stylesheet = Path('static/zrydy-futuristic.css').read_text(encoding='utf-8')
    visual_stylesheet = Path('static/feed-profile-visual-fix.css').read_text(encoding='utf-8')
    mobile_feed_stylesheet = Path('static/zrydy-mobile-v4.css').read_text(encoding='utf-8')
    mobile_shell_script = Path('static/zrydy-mobile-shell.js').read_text(encoding='utf-8')

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)

        page = browser.new_page(viewport={'width': 1280, 'height': 900})
        page.set_content(feed_html, wait_until='domcontentloaded')
        page.add_style_tag(content=base_stylesheet)
        page.add_style_tag(content=futuristic_stylesheet)
        page.add_style_tag(content=visual_stylesheet)
        page.add_style_tag(content=mobile_feed_stylesheet)
        page.add_script_tag(content=mobile_shell_script)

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

        for width in (320, 360, 375, 390, 414, 430):
            page.set_viewport_size({'width': width, 'height': 844})
            page.wait_for_timeout(20)
            assert actions.evaluate("(el) => getComputedStyle(el).display") == 'grid'
            action_columns = actions.evaluate("(el) => getComputedStyle(el).gridTemplateColumns.split(' ').length")
            assert action_columns == 3
            card_box = card.bounding_box()
            main_box = card.locator(':scope > .post-main').bounding_box()
            actions_box = actions.bounding_box()
            assert card_box and main_box and actions_box
            assert abs(actions_box['x'] - main_box['x']) <= 1
            assert actions_box['y'] >= main_box['y'] + main_box['height'] - 1
            assert actions_box['width'] >= card_box['width'] - 2
            assert actions_box['x'] + actions_box['width'] <= card_box['x'] + card_box['width'] + 1
            story_form = page.locator('.stories-rail > .story-create')
            if story_form.count():
                story_box = story_form.bounding_box()
                assert story_box and story_box['width'] <= 80
                assert not story_form.locator('.story-caption-input').is_visible()
                assert not story_form.locator('.story-creator-tools').is_visible()
                assert not story_form.locator('.story-composer-actions').is_visible()
            dock = page.locator('.zrydy-mobile-dock').bounding_box()
            create = page.locator('.zrydy-mobile-dock .dock-create').bounding_box()
            assert page.locator('.zrydy-mobile-dock .dock-item').count() == 5
            assert page.locator('.zrydy-mobile-dock a[href="/me"]').is_visible()
            assert page.locator('.zrydy-mobile-dock a[href="/messages"]').is_visible()
            assert page.locator('.zrydy-mobile-feature-menu').is_visible()
            assert dock and create
            dock_center = dock['x'] + dock['width'] / 2
            create_center = create['x'] + create['width'] / 2
            assert abs(dock_center - create_center) <= 1
            assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 1')

        profile_page = browser.new_page(viewport={'width': 1280, 'height': 900})
        profile_page.set_content(profile_html, wait_until='domcontentloaded')
        profile_page.add_style_tag(content=base_stylesheet)
        profile_page.add_style_tag(content=futuristic_stylesheet)
        profile_page.add_style_tag(content=visual_stylesheet)
        profile_page.add_style_tag(content=mobile_feed_stylesheet)
        profile_page.add_script_tag(content=mobile_shell_script)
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

        for width in (320, 360, 375, 390, 414, 430):
            profile_page.set_viewport_size({'width': width, 'height': 844})
            profile_page.wait_for_timeout(15)
            fields = profile_page.locator(
                '.profile-layout .zrydy-password-field'
            )
            assert fields.count() == 4
            for index in range(fields.count()):
                field = fields.nth(index)
                field_box = field.bounding_box()
                input_box = field.locator('input').bounding_box()
                show_box = field.locator('.zrydy-password-toggle').bounding_box()
                assert field_box and input_box and show_box
                assert input_box['x'] + input_box['width'] <= show_box['x'] + 1
                assert show_box['x'] + show_box['width'] <= field_box['x'] + field_box['width'] + 1
                assert abs(input_box['y'] - show_box['y']) <= 1
            assert profile_page.evaluate(
                'document.documentElement.scrollWidth <= window.innerWidth + 1'
            )

        admin_page = browser.new_page(viewport={'width': 390, 'height': 844})
        admin_page.set_content(
            '<body class="zrydy-unified social-body dark-mode admin-page zrydy-shell-page">'
            '<main class="admin-workspace"><header class="admin-heading"><div><h1>Command center</h1>'
            '<p>Community operations</p></div><span class="admin-live-indicator">Administrator session</span></header>'
            '<section class="admin-metrics"><article><span>Total members</span><strong>100</strong></article>'
            '<article><span>Published posts</span><strong>200</strong></article></section>'
            '<section class="admin-section"><div class="admin-section-heading"><div><h2>Member accounts</h2></div></div>'
            '<div class="admin-toolbar"><input placeholder="Search accounts"><select><option>All statuses</option></select></div>'
            '<div class="admin-user-row"><div><strong>Long member name</strong><small>@member · member@example.com</small></div>'
            '<span class="admin-user-meta">12 posts</span><div class="admin-actions"><form><button>Open account</button></form>'
            '<form><button>Suspend</button></form><form><button>Delete account</button></form></div></div>'
            '</section></main></body>',
            wait_until='domcontentloaded'
        )
        admin_page.add_style_tag(content=base_stylesheet)
        admin_page.add_style_tag(content=futuristic_stylesheet)
        admin_page.add_style_tag(content=mobile_feed_stylesheet)
        for width in (320, 360, 390, 430):
            admin_page.set_viewport_size({'width': width, 'height': 844})
            admin_page.wait_for_timeout(15)
            assert admin_page.evaluate(
                'document.documentElement.scrollWidth <= window.innerWidth + 1'
            )
            assert admin_page.locator('.admin-workspace').bounding_box()['width'] <= width
            assert admin_page.locator('.admin-metrics').evaluate(
                '(el) => getComputedStyle(el).gridTemplateColumns.split(" ").length'
            ) == 2
            assert admin_page.locator('.admin-user-row').evaluate(
                '(el) => getComputedStyle(el).display'
            ) == 'grid'
            assert admin_page.locator('.admin-actions button').count() == 3
        settings_page = browser.new_page(viewport={'width': 390, 'height': 844})
        settings_page.set_content(settings_html, wait_until='domcontentloaded')
        settings_page.add_style_tag(content=base_stylesheet)
        settings_page.add_style_tag(content=futuristic_stylesheet)
        settings_page.add_style_tag(content=mobile_feed_stylesheet)
        settings_page.add_script_tag(content=mobile_shell_script)
        for width in (320, 360, 375, 390, 414, 430):
            settings_page.set_viewport_size({'width': width, 'height': 844})
            settings_page.wait_for_timeout(15)
            fields = settings_page.locator('.settings-content .zrydy-password-field')
            assert fields.count() == 3
            for index in range(fields.count()):
                field = fields.nth(index)
                field_box = field.bounding_box()
                input_box = field.locator('input').bounding_box()
                show_box = field.locator('.zrydy-password-toggle').bounding_box()
                assert field_box and input_box and show_box
                assert input_box['x'] + input_box['width'] <= show_box['x'] + 1
                assert show_box['x'] + show_box['width'] <= field_box['x'] + field_box['width'] + 1
                assert abs(input_box['y'] - show_box['y']) <= 1
            assert settings_page.evaluate(
                'document.documentElement.scrollWidth <= window.innerWidth + 1'
            )
        browser.close()
