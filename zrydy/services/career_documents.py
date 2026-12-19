"""Private CV validation and storage for Zrydy Careers."""
from __future__ import annotations

import os
import secrets
import shutil
import zipfile
from pathlib import Path

from flask import current_app
from werkzeug.utils import secure_filename

from zrydy_storage import MediaStorageError, media_storage

MAX_CV_BYTES = 10 * 1024 * 1024
_ALLOWED = {".pdf": "application/pdf", ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}


def store_private_cv(upload) -> dict[str, object]:
    original_name = secure_filename(upload.filename or "")[:180]
    suffix = Path(original_name).suffix.lower()
    if not original_name or suffix not in _ALLOWED:
        raise ValueError("Upload a PDF or DOCX CV/resume.")
    stream = upload.stream
    try:
        stream.seek(0)
        header = stream.read(8)
        stream.seek(0, os.SEEK_END)
        size = stream.tell()
        stream.seek(0)
    except (AttributeError, OSError) as exc:
        raise ValueError("The uploaded CV could not be read.") from exc
    if size < 1 or size > MAX_CV_BYTES:
        raise ValueError("CV files must be between 1 byte and 10 MB.")
    mime_type = _ALLOWED[suffix]
    if suffix == ".pdf":
        if not header.startswith(b"%PDF-"):
            raise ValueError("The file contents do not match a valid PDF.")
    else:
        try:
            with zipfile.ZipFile(stream) as archive:
                names = set(archive.namelist())
                if "[Content_Types].xml" not in names or "word/document.xml" not in names:
                    raise ValueError("The file contents do not match a valid DOCX document.")
                if any(name.lower().endswith("vbaproject.bin") for name in names):
                    raise ValueError("Macro-enabled documents are not accepted.")
        except (zipfile.BadZipFile, OSError) as exc:
            raise ValueError("The file contents do not match a valid DOCX document.") from exc
        finally:
            stream.seek(0)

    if media_storage.enabled:
        key = media_storage.make_key("private", original_name)
        media_storage.upload("private", key, stream, mime_type)
    else:
        if current_app.config.get("PRODUCTION_MODE"):
            raise MediaStorageError("Private Supabase Storage must be configured before accepting CV uploads.")
        folder = Path(current_app.config["CAREER_PRIVATE_UPLOAD_FOLDER"]).resolve()
        folder.mkdir(parents=True, exist_ok=True)
        key = f"career-cvs/{secrets.token_hex(24)}{suffix}"
        destination = (folder / Path(key)).resolve()
        if folder not in destination.parents:
            raise ValueError("Invalid private document path.")
        destination.parent.mkdir(parents=True, exist_ok=True)
        stream.seek(0)
        with destination.open("xb") as target:
            shutil.copyfileobj(stream, target, length=1024 * 1024)
    stream.seek(0)
    return {
        "storage_key": key,
        "original_filename": original_name,
        "mime_type": mime_type,
        "size_bytes": size,
    }


def private_cv_local_path(storage_key: str) -> Path:
    folder = Path(current_app.config["CAREER_PRIVATE_UPLOAD_FOLDER"]).resolve()
    relative = Path(storage_key)
    if relative.is_absolute() or ".." in relative.parts or relative.parts[:1] != ("career-cvs",):
        raise ValueError("Invalid private document reference.")
    target = (folder / relative).resolve()
    if folder not in target.parents:
        raise ValueError("Invalid private document reference.")
    return target
