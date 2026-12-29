from pathlib import Path

from playwright.sync_api import sync_playwright

from app import app


def test_creator_studio_has_live_camera_and_mobile_fallback():
    template = Path('templates/create_post.html').read_text(encoding='utf-8')
    stylesheet = Path('static/zrydy-futuristic.css').read_text(encoding='utf-8')

    assert 'navigator.mediaDevices.getUserMedia' in template
    assert 'facingMode' in template
    assert 'playsinline' in template
    assert 'creator-capture-photo' in template
    assert 'creator-switch-camera' in template
    assert 'capture="environment"' in template
    assert 'creator-camera-modal[hidden]' in stylesheet
    assert '@media (max-width: 520px)' in stylesheet


def test_live_camera_captures_a_photo_into_the_existing_upload_input():
    from flask import render_template

    with app.test_request_context('/create-post'):
        html = render_template('create_post.html', draft=None)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page()
        page.set_content(html, wait_until='domcontentloaded')
        page.evaluate("""
            () => {
                window.__cameraCalls = [];
                Object.defineProperty(window.navigator, 'mediaDevices', {
                    configurable: true,
                    value: {
                        getUserMedia: async (constraints) => {
                            window.__cameraCalls.push(constraints);
                            return { getTracks: () => [{ stop: () => {} }] };
                        }
                    }
                });
                Object.defineProperty(HTMLMediaElement.prototype, 'srcObject', {
                    configurable: true,
                    get() { return this.__mockSrcObject || null; },
                    set(value) { this.__mockSrcObject = value; }
                });
                HTMLMediaElement.prototype.play = function () {
                    if (this.id === 'creator-live-camera') {
                        Object.defineProperty(this, 'videoWidth', { configurable: true, value: 640 });
                        Object.defineProperty(this, 'videoHeight', { configurable: true, value: 480 });
                    }
                    return Promise.resolve();
                };
                HTMLCanvasElement.prototype.getContext = function () {
                    return { drawImage: () => {} };
                };
                HTMLCanvasElement.prototype.toBlob = function (callback) {
                    callback(new Blob([new Uint8Array([255, 216, 255])], { type: 'image/jpeg' }));
                };
            }
        """)

        page.locator('#creator-open-camera').click()
        assert page.locator('#creator-camera-modal').is_visible()
        assert page.locator('#creator-capture-photo').is_enabled()
        assert page.evaluate('window.__cameraCalls.length') == 1

        page.locator('#creator-capture-photo').click()
        assert page.locator('#camera-media').evaluate('(input) => input.files.length') == 1
        assert page.locator('#camera-media').evaluate('(input) => input.files[0].type') == 'image/jpeg'
        assert page.locator('#creator-image-preview').get_attribute('hidden') is None
        assert not page.locator('#creator-camera-modal').is_visible()
        browser.close()


def test_creator_studio_upload_controls_remain_readable_on_desktop_and_mobile():
    from flask import render_template

    template = Path('templates/create_post.html').read_text(encoding='utf-8')
    stylesheet = Path('static/zrydy-futuristic.css').read_text(encoding='utf-8')

    assert 'creator-media-choice-label' in template
    assert 'creator-media-choice-button' in template
    assert '.creator-media-choice-label' in stylesheet
    assert 'word-break:normal' in stylesheet
    assert 'creator-layout-fix1' in template

    with app.test_request_context('/create-post'):
        html = render_template('create_post.html', draft=None)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.set_content(html, wait_until='domcontentloaded')
        page.add_style_tag(content=stylesheet)

        upload_label = page.locator('.creator-media-choice-label').first
        label_box = upload_label.bounding_box()
        assert label_box and label_box['width'] > 150
        assert upload_label.evaluate("(el) => getComputedStyle(el).wordBreak") == "normal"

        soundtrack_label = page.locator('label[for="soundtrack"]')
        soundtrack_box = soundtrack_label.bounding_box()
        creator_box = page.locator('.creator-studio').bounding_box()
        assert soundtrack_box and creator_box
        assert soundtrack_box['width'] >= creator_box['width'] * 0.8

        toggle_row = page.locator('label.toggle-row')
        assert toggle_row.evaluate("(el) => getComputedStyle(el).display") == "flex"
        checkbox_width = toggle_row.locator('input[type="checkbox"]').evaluate(
            "(el) => parseFloat(getComputedStyle(el).width)"
        )
        assert 16 <= checkbox_width <= 28

        page.set_viewport_size({"width": 390, "height": 844})
        page.wait_for_timeout(50)
        columns = page.locator('.creator-media-actions').evaluate(
            "(el) => getComputedStyle(el).gridTemplateColumns"
        )
        assert len(columns.split()) == 1
        mobile_label_box = upload_label.bounding_box()
        assert mobile_label_box and mobile_label_box['width'] > 200
        browser.close()


def test_creator_studio_pro_editor_and_voice_recording_controls_exist():
    template = Path('templates/create_post.html').read_text(encoding='utf-8')
    editor_css = Path('static/creator-studio-pro.css').read_text(encoding='utf-8')

    for control in (
        'creator-rotate-left', 'creator-rotate-right', 'creator-brightness',
        'creator-contrast', 'creator-saturation', 'creator-record-audio',
        'creator-stop-audio', 'creator-recorded-preview', 'creator-location',
    ):
        assert control in template

    assert 'MediaRecorder' in template
    assert 'sessionStorage.setItem(recoveryKey' in template
    assert 'context.rotate(rotation * Math.PI / 180)' in template
    assert 'creator-adjustments' in editor_css
    assert '@media(max-width:620px)' in editor_css
    assert 'creator-studio-pro.css' in template


def test_creator_studio_pro_editor_and_voice_recording_controls_exist():
    template = Path('templates/create_post.html').read_text(encoding='utf-8')
    editor_css = Path('static/creator-studio-pro.css').read_text(encoding='utf-8')

    for control in (
        'creator-rotate-left', 'creator-rotate-right', 'creator-brightness',
        'creator-contrast', 'creator-saturation', 'creator-record-audio',
        'creator-stop-audio', 'creator-recorded-preview', 'creator-location',
    ):
        assert control in template

    assert 'MediaRecorder' in template
    assert 'sessionStorage.setItem(recoveryKey' in template
    assert 'context.rotate(rotation * Math.PI / 180)' in template
    assert 'creator-adjustments' in editor_css
    assert '@media(max-width:620px)' in editor_css
    assert 'creator-studio-pro.css' in template


def test_creator_studio_video_trim_exports_a_new_media_file():
    template = Path('templates/create_post.html').read_text(encoding='utf-8')
    editor_css = Path('static/creator-studio-pro.css').read_text(encoding='utf-8')

    assert 'creator-video-trim' in template
    assert 'creator-trim-start' in template
    assert 'creator-trim-end' in template
    assert 'creator-apply-trim' in template
    assert 'captureStream' in template
    assert 'new File([blob], \'zrydy-trimmed.webm\'' in template
    assert 'creator-video-trim' in editor_css



def test_creator_studio_supports_draggable_text_overlay_and_image_resize():
    template = Path('templates/create_post.html').read_text(encoding='utf-8')
    editor_css = Path('static/creator-studio-pro.css').read_text(encoding='utf-8')

    for control in (
        'creator-overlay-text', 'creator-overlay-size', 'creator-overlay-color',
        'creator-text-overlay', 'creator-output-width', 'creator-output-height',
        'creator-apply-resize', 'setPointerCapture', 'drawTextOverlay',
    ):
        assert control in template

    assert 'creator-canvas-stage' in editor_css
    assert 'touch-action:none' in editor_css



def test_creator_studio_slideshow_builder_and_expanded_filters_exist():
    template = Path('templates/create_post.html').read_text(encoding='utf-8')
    editor_css = Path('static/creator-studio-pro.css').read_text(encoding='utf-8')

    for control in (
        'creator-slideshow-files', 'creator-slide-duration',
        'creator-slide-transition', 'creator-build-slideshow',
        'creator-slideshow-status', 'captureStream(30)',
        'new File([blob], \'zrydy-slideshow.webm\'',
    ):
        assert control in template

    for preset in ('Cinematic', 'Noir', 'Golden', 'Rose'):
        assert preset in template
    assert 'creator-slideshow-tools' in editor_css


def test_feed_profile_and_story_creator_overhaul_controls_exist():
    dashboard = Path('templates/dashboard.html').read_text(encoding='utf-8')
    profile = Path('templates/profile.html').read_text(encoding='utf-8')
    stylesheet = Path('static/feed-profile-overhaul.css').read_text(encoding='utf-8')

    for control in ('story-filter', 'story-overlay-text', 'story-overlay-color',
                    'story-overlay-size', 'story-apply-edits'):
        assert control in dashboard
    assert 'DataTransfer' in dashboard
    assert 'data-theme-toggle' not in profile
    assert 'dark-mode' in profile
    assert 'const profileBody' not in profile
    assert '.zrydy-post-card .post-actions' in stylesheet
    assert 'body.light-mode.zrydy-unified' in stylesheet
    assert '@media(max-width:640px)' in stylesheet


def test_create_studio_exposes_post_story_live_and_help_destinations():
    creator = Path('templates/create_post.html').read_text(encoding='utf-8')
    dashboard = Path('templates/dashboard.html').read_text(encoding='utf-8')

    for label in ('Post', 'Story', 'Go live', 'Help'):
        assert label in creator
    assert 'id="story-create"' in dashboard
    assert 'event.preventDefault();' in dashboard
    assert 'mobileCreate.setAttribute(\'aria-expanded\'' in dashboard
    assert "url_for('dashboard') }}#story-create" in dashboard
    assert "url_for('live')" in dashboard


def test_dashboard_story_viewer_initializes_after_dark_only_theme_change():
    dashboard = Path('templates/dashboard.html').read_text(encoding='utf-8')

    assert "document.getElementById('theme-toggle').textContent" not in dashboard
    assert "const catchUpButton = document.getElementById('copilot-catch-up')" in dashboard
    assert "document.querySelectorAll('[data-story-id]')" in dashboard
    assert "function openStory(story)" in dashboard
    assert "function closeStoryViewer()" in dashboard
    assert "storyViewer.querySelector('.story-close')?.addEventListener" in dashboard


def test_feed_media_is_larger_and_action_rail_does_not_shrink_post_column():
    feed = Path('static/zrydy-phase1-feed.css').read_text(encoding='utf-8')

    assert 'height:min(76dvh,780px)!important' in feed
    assert 'display:block!important;min-height:0!important' in feed
    assert 'position:absolute!important;z-index:8!important' in feed
    assert 'width:100%!important;max-width:100%!important' in feed


def test_ai_replies_scroll_to_latest_visible_message():
    ai = Path('static/mall-ai.js').read_text(encoding='utf-8')
    polish = Path('static/mall-ai-polish.css').read_text(encoding='utf-8')

    assert "log.scrollTop = log.scrollHeight" in ai
    assert "answer.scrollIntoView({block: 'end'" in ai
    assert '.mall-ai-latest-response' in polish
    assert 'grid-template-rows:auto minmax(0,1fr) auto auto' in polish


def test_story_creator_has_a_wide_mobile_composer_and_viewer_layout():
    mobile = Path('static/zrydy-mobile-experience.css').read_text(encoding='utf-8')

    assert 'body.zrydy-shell-page #story-create' in mobile
    assert 'grid-template-columns:58px minmax(0,1fr)' in mobile
    assert 'body.zrydy-shell-page .story-viewer[hidden]{display:none!important}' in mobile
    assert 'body.zrydy-shell-page .creator-quick-actions' in mobile



def test_explore_more_stays_collapsed_and_opens_without_shifting_the_feed():
    dashboard = Path('templates/dashboard.html').read_text(encoding='utf-8')
    mobile = Path('static/zrydy-mobile-experience.css').read_text(encoding='utf-8')

    assert '<details class="feed-more-menu">' in dashboard
    assert "feed_mode not in ['for_you', 'following', 'saved']" not in dashboard
    assert 'position:absolute!important;top:calc(100% + 6px)!important' in mobile
    assert 'max-height:min(48dvh,360px)!important' in mobile


def test_story_add_control_is_forced_to_a_true_circle():
    mobile = Path('static/zrydy-mobile-experience.css').read_text(encoding='utf-8')

    assert 'body.zrydy-shell-page #story-create .story-add-avatar' in mobile
    assert 'width:64px!important;height:64px!important' in mobile
    assert 'aspect-ratio:1/1!important' in mobile
    assert 'border-radius:50%!important' in mobile


def test_android_gallery_mime_types_are_accepted_for_posts_and_stories():
    source = Path('app.py').read_text(encoding='utf-8')

    for mime in ('image/jpeg', 'image/png', 'image/heic', 'image/avif', 'video/quicktime'):
        assert mime in source
    assert "if not media_type and media.mimetype in mime_extensions" in source
    assert "if not media_type and media.mimetype in story_mime_extensions" in source
