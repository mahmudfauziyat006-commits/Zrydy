from pathlib import Path


def test_creator_studio_keeps_advanced_tools_collapsed_by_default():
    template = Path("templates/create_post.html").read_text(encoding="utf-8")
    stylesheet = Path("static/creator-studio-pro.css").read_text(encoding="utf-8")

    assert '<details class="creator-tool-group creator-slideshow-group">' in template
    assert '<details class="creator-tool-group creator-overlay-group">' in template
    assert '<details class="creator-tool-group creator-audio-group">' in template
    assert '<summary>Make a slideshow</summary>' in template
    assert '<summary>Advanced image tools</summary>' in template
    assert '<summary>Record a voice track</summary>' in template

    # Keep the existing controls and their IDs intact for the editor JavaScript.
    for control_id in (
        "creator-slideshow-files",
        "creator-build-slideshow",
        "creator-overlay-text",
        "creator-apply-resize",
        "creator-record-audio",
        "creator-stop-audio",
    ):
        assert f'id="{control_id}"' in template

    assert ".creator-tool-group > summary" in stylesheet
    assert ".creator-tool-group[open]" in stylesheet
