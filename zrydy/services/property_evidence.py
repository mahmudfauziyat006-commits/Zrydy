"""Private evidence validation and storage for Zrydy Property review."""
from __future__ import annotations

import os
import secrets
import shutil
from pathlib import Path

from flask import current_app
from werkzeug.utils import secure_filename

from zrydy_storage import MediaStorageError, media_storage

MAX_PROPERTY_EVIDENCE_BYTES = 15 * 1024 * 1024
_ALLOWED = {
    ".pdf": ("application/pdf", lambda header: header.startswith(b"%PDF-")),
    ".png": ("image/png", lambda header: header.startswith(b"\x89PNG\r\n\x1a\n")),
    ".jpg": ("image/jpeg", lambda header: header.startswith(b"\xff\xd8\xff")),
    ".jpeg": ("image/jpeg", lambda header: header.startswith(b"\xff\xd8\xff")),
}
EVIDENCE_TYPES = frozenset({
    "ownership_document", "agent_authority", "identity_document",
    "business_registration", "other",
})


def normalize_evidence_type(value: object) -> str:
    evidence_type = str(value or "").strip().casefold()
    if evidence_type not in EVIDENCE_TYPES:
        raise ValueError("Choose a valid evidence category.")
    return evidence_type


def store_private_property_evidence(upload) -> dict[str, object]:
    original_name = secure_filename(upload.filename or "")[:180]
    suffix = Path(original_name).suffix.lower()
    if not original_name or suffix not in _ALLOWED:
        raise ValueError("Upload a PDF, PNG or JPEG evidence document.")
    stream = upload.stream
    try:
        stream.seek(0)
        header = stream.read(32)
        stream.seek(0, os.SEEK_END)
        size = stream.tell()
        stream.seek(0)
    except (AttributeError, OSError) as exc:
        raise ValueError("The evidence file could not be read.") from exc
    if size < 1 or size > MAX_PROPERTY_EVIDENCE_BYTES:
        raise ValueError("Evidence files must be between 1 byte and 15 MB.")
    mime_type, signature_check = _ALLOWED[suffix]
    if not signature_check(header):
        raise ValueError("The file contents do not match its extension.")
    supplied_type = (getattr(upload, "mimetype", "") or "").casefold()
    if supplied_type and supplied_type not in {mime_type, "application/octet-stream"}:
        raise ValueError("The uploaded file type does not match its file extension.")

    if media_storage.enabled:
        key = media_storage.make_key("private", original_name)
        media_storage.upload("private", key, stream, mime_type)
    else:
        if current_app.config.get("PRODUCTION_MODE"):
            raise MediaStorageError("Private Supabase Storage must be configured before accepting property evidence.")
        folder = Path(current_app.config["CAREER_PRIVATE_UPLOAD_FOLDER"]).resolve()
        folder.mkdir(parents=True, exist_ok=True)
        key = f"property-evidence/{secrets.token_hex(24)}{suffix}"
        destination = (folder / Path(key)).resolve()
        if folder not in destination.parents:
            raise ValueError("Invalid private evidence path.")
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


def private_property_evidence_path(storage_key: str) -> Path:
    folder = Path(current_app.config["CAREER_PRIVATE_UPLOAD_FOLDER"]).resolve()
    relative = Path(storage_key)
    if relative.is_absolute() or ".." in relative.parts or relative.parts[:1] != ("property-evidence",):
        raise ValueError("Invalid private evidence reference.")
    target = (folder / relative).resolve()
    if folder not in target.parents:
        raise ValueError("Invalid private evidence reference.")
    return target
