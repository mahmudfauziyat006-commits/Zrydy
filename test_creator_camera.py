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
    assert 'data-theme-toggle' in profile
    assert 'const profileBody' not in profile
    assert '.zrydy-post-card .post-actions' in stylesheet
    assert 'body.light-mode.zrydy-unified' in stylesheet
    assert '@media(max-width:640px)' in stylesheet


def test_creator_studio_story_mode_uses_the_real_story_endpoint():
    from flask import render_template

    template = Path('templates/create_post.html').read_text(encoding='utf-8')
    assert "data-story-action-url=\"{{ url_for('create_story') }}\"" in template
    assert "form.action = mode === 'story' ? storyUrl : postUrl" in template
    assert "caption.maxLength = mode === 'story' ? 500 : 5000" in template
    assert "Share to Story" in template

    with app.test_request_context('/create-post'):
        html = render_template('create_post.html', draft=None, post=None)
    assert 'data-story-action-url="/stories/create"' in html
    assert 'data-post-action-url="/create-post"' in html


def test_creator_studio_audio_mode_allows_audio_only_posts():
    template = Path('templates/create_post.html').read_text(encoding='utf-8')
    application = Path('app.py').read_text(encoding='utf-8')
    assert 'mode === \'audio\' ? \'Publish audio\'' in template
    assert 'const hasAudio = soundtrackInput.files && soundtrackInput.files.length > 0' in template
    assert 'and not has_soundtrack_upload' in application
    assert 'accept="audio/*"' in template


def test_creator_studio_uses_distinct_tool_canvas_and_settings_panels():
    template = Path('templates/create_post.html').read_text(encoding='utf-8')
    editor_css = Path('static/creator-studio-pro.css').read_text(encoding='utf-8')
    assert 'creator-workspace-grid' in template
    assert 'creator-tools-panel' in template
    assert 'creator-canvas-panel' in template
    assert 'creator-settings-panel' in template
    assert 'grid-template-areas:"tools canvas settings"' in editor_css
    assert '@media(max-width:700px)' in editor_css
    assert '#creator-preview[hidden]' in editor_css


def test_story_creator_accepts_camera_capture_input():
    application = Path('app.py').read_text(encoding='utf-8')
    assert "request.files.get('media') or request.files.get('camera_media')" in application




def test_creator_story_tab_switches_to_story_endpoint_and_back_to_post():
    from flask import render_template

    with app.test_request_context('/create-post'):
        html = render_template('create_post.html', draft=None, post=None)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page()
        page.set_content(html, wait_until='domcontentloaded')
        page.evaluate("""
            () => {
                HTMLInputElement.prototype.click = function () {
                    this.dataset.mockedClick = 'true';
                };
            }
        """)

        story_tab = page.locator('[data-creator-mode="story"]')
        story_tab.click()
        form = page.locator('.create-post-card form')
        assert form.get_attribute('action') == '/stories/create'
        assert page.locator('#caption').get_attribute('maxlength') == '500'
        assert page.locator('#creator-publish-button').inner_text() == 'Share to Story'
        assert page.locator('.creator-save-draft').evaluate('(el) => el.hidden') is True
        assert page.locator('#media').get_attribute('accept') == 'image/*,video/*'

        page.locator('[data-creator-mode="photo"]').click()
        assert form.get_attribute('action') == '/create-post'
        assert page.locator('#caption').get_attribute('maxlength') == '5000'
        assert page.locator('#creator-publish-button').inner_text() == 'Post'
        assert page.locator('.creator-save-draft').evaluate('(el) => el.hidden') is False
        browser.close()



def test_creator_studio_reference_tools_include_stickers_effects_and_draw():
    template = Path('templates/create_post.html').read_text(encoding='utf-8')
    editor_css = Path('static/creator-studio-pro.css').read_text(encoding='utf-8')
    for tool in ('crop', 'rotate', 'resize', 'filters', 'adjust', 'text',
                 'stickers', 'effects', 'draw', 'music', 'more'):
        assert f'data-creator-tool="{tool}"' in template
    for control in ('creator-sticker-picker', 'creator-effect', 'creator-draw-canvas',
                    'creator-toggle-draw', 'creator-clear-drawing', 'drawDrawingOverlay'):
        assert control in template
    assert 'data-creator-sticker' in template
    assert 'creator-draw-canvas' in editor_css
    assert 'pointer-events:auto' in editor_css



def test_creator_studio_sticker_buttons_insert_editable_overlay_text():
    from flask import render_template

    with app.test_request_context('/create-post'):
        html = render_template('create_post.html', draft=None, post=None)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page()
        page.set_content(html, wait_until='domcontentloaded')
        # The sticker panel is inside the media editor and is hidden until a
        # creator selects an image. Simulate that editor-ready state here.
        page.evaluate("""
            () => {
                document.getElementById('creator-preview').hidden = false;
                document.getElementById('creator-image-preview').hidden = false;
                document.querySelector('.creator-overlay-tools').hidden = false;
                document.querySelector('.creator-overlay-tools').style.display = 'block';
            }
        """)
        page.locator('[data-creator-sticker="✨"]').click()
        assert page.locator('#creator-overlay-text').input_value() == '✨'
        page.locator('[data-creator-sticker="👑"]').click()
        assert page.locator('#creator-overlay-text').input_value() == '✨ 👑'
        browser.close()
