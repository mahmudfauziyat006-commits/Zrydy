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


def test_creator_studio_pro_editor_and_voice_recording_controls_exist():
    template = Path('templates/create_post.html').read_text(encoding='utf-8')
    editor_css = Path('static/creator-studio-pro.css').read_text(encoding='utf-8')

    for control in (
        'creator-rotate-left',
        'creator-rotate-right',
        'creator-brightness',
        'creator-contrast',
        'creator-saturation',
        'creator-record-audio',
        'creator-stop-audio',
        'creator-recorded-preview',
        'creator-location',
    ):
        assert control in template

    assert 'MediaRecorder' in template
    assert 'sessionStorage.setItem(recoveryKey' in template
    assert 'context.rotate(rotation * Math.PI / 180)' in template
    assert 'creator-adjustments' in editor_css
    assert '@media(max-width:620px)' in editor_css
    assert 'creator-studio-pro.css' in template
