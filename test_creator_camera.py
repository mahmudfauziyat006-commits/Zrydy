from pathlib import Path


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
