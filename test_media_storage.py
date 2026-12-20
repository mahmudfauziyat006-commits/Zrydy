from io import BytesIO

import app as app_module
import pytest
from werkzeug.datastructures import FileStorage


def make_upload():
    return FileStorage(
        stream=BytesIO(b"sample image bytes"),
        filename="sample.jpg",
        content_type="image/jpeg",
    )


def test_production_upload_refuses_ephemeral_local_storage(monkeypatch, tmp_path):
    monkeypatch.setattr(app_module, "production_mode", True)
    monkeypatch.setattr(app_module.media_storage, "enabled", False)

    with pytest.raises(ValueError, match="Permanent media storage is not configured"):
        app_module.save_media_upload(make_upload(), "public", tmp_path)

    assert list(tmp_path.iterdir()) == []


def test_development_upload_keeps_local_storage_fallback(monkeypatch, tmp_path):
    monkeypatch.setattr(app_module, "production_mode", False)
    monkeypatch.setattr(app_module.media_storage, "enabled", False)

    stored_name = app_module.save_media_upload(make_upload(), "public", tmp_path)

    assert (tmp_path / stored_name).read_bytes() == b"sample image bytes"
