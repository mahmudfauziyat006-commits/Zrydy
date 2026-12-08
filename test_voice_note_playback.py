from io import BytesIO
from pathlib import Path

from werkzeug.datastructures import FileStorage

from app import inspect_message_media


def test_recorded_webm_is_stored_as_audio_even_without_browser_mime():
    recording = FileStorage(
        stream=BytesIO(b"\x1a\x45\xdf\xa3" + b"\x00" * 40),
        filename="voice-note.webm",
        content_type="application/octet-stream",
    )

    media_type, stored_name = inspect_message_media(recording, audio_hint=True)

    assert media_type == "audio"
    assert stored_name.endswith(".webm")


def test_unmarked_webm_remains_video():
    recording = FileStorage(
        stream=BytesIO(b"\x1a\x45\xdf\xa3" + b"\x00" * 40),
        filename="clip.webm",
        content_type="video/webm",
    )

    media_type, _ = inspect_message_media(recording)

    assert media_type == "video"


def test_conversation_renders_audio_controls_for_voice_notes():
    template = Path("templates/conversation.html").read_text(encoding="utf-8")

    assert 'name="voice_note"' in template
    assert 'preload="metadata"' in template
    assert "voiceNoteFlag.value = '1'" in template
    assert "voiceFlag.value = '0'" in template
