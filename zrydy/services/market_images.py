"""Safe public image processing and storage for Market listing galleries."""
from __future__ import annotations

import io
import secrets
import shutil
from pathlib import Path

from flask import current_app
from PIL import Image, ImageOps, UnidentifiedImageError
from werkzeug.utils import secure_filename

from zrydy_storage import MediaStorageError, media_storage

MAX_MARKET_IMAGE_BYTES = 8 * 1024 * 1024
MAX_IMAGE_PIXELS = 25_000_000
_FORMATS = {
    ".jpg": ("JPEG", "image/jpeg", b"\xff\xd8\xff"),
    ".jpeg": ("JPEG", "image/jpeg", b"\xff\xd8\xff"),
    ".png": ("PNG", "image/png", b"\x89PNG\r\n\x1a\n"),
    ".webp": ("WEBP", "image/webp", b"RIFF"),
}


def store_public_market_image(upload) -> dict[str, object]:
    original_name = secure_filename(upload.filename or "")[:180]
    suffix = Path(original_name).suffix.lower()
    if not original_name or suffix not in _FORMATS:
        raise ValueError("Upload a JPG, PNG or WebP Market listing photo.")
    stream = upload.stream
    try:
        stream.seek(0)
        header = stream.read(16)
        stream.seek(0, 2)
        original_size = stream.tell()
        stream.seek(0)
    except (AttributeError, OSError) as exc:
        raise ValueError("The Market listing photo could not be read.") from exc
    if original_size < 1 or original_size > MAX_MARKET_IMAGE_BYTES:
        raise ValueError("Market listing photos must be between 1 byte and 8 MB.")
    image_format, mime_type, signature = _FORMATS[suffix]
    if suffix == ".webp":
        signature_valid = header.startswith(b"RIFF") and header[8:12] == b"WEBP"
    else:
        signature_valid = header.startswith(signature)
    if not signature_valid:
        raise ValueError("The photo contents do not match its file extension.")
    supplied_type = (getattr(upload, "mimetype", "") or "").casefold()
    if supplied_type and supplied_type not in {mime_type, "application/octet-stream"}:
        raise ValueError("The uploaded photo type does not match its extension.")

    try:
        Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
        with Image.open(stream) as probe:
            if probe.format != image_format or getattr(probe, "is_animated", False):
                raise ValueError("Upload a valid, non-animated JPG, PNG or WebP image.")
            if probe.width * probe.height > MAX_IMAGE_PIXELS:
                raise ValueError("Market listing photos may contain no more than 25 million pixels.")
            probe.verify()
        stream.seek(0)
        with Image.open(stream) as source:
            image = ImageOps.exif_transpose(source)
            if image_format == "JPEG":
                image = image.convert("RGB")
            elif image_format == "PNG":
                image = image.convert("RGBA" if "A" in image.getbands() else "RGB")
            else:
                image = image.convert("RGBA" if "A" in image.getbands() else "RGB")
            output = io.BytesIO()
            options = {"format": image_format}
            if image_format == "JPEG":
                options.update({"quality": 86, "optimize": True})
            elif image_format == "PNG":
                options.update({"optimize": True})
            else:
                options.update({"quality": 86, "method": 4})
            image.save(output, **options)
            image.close()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError("The uploaded file is not a safe, readable image.") from exc
    finally:
        stream.seek(0)

    output_size = output.tell()
    if output_size < 1 or output_size > MAX_MARKET_IMAGE_BYTES:
        raise ValueError("The optimized Market listing photo must be 8 MB or smaller.")
    output.seek(0)
    if media_storage.enabled:
        key = media_storage.make_key("public", original_name)
        media_storage.upload("public", key, output, mime_type)
    else:
        if current_app.config.get("PRODUCTION_MODE"):
            raise MediaStorageError("Public Supabase Storage must be configured before accepting Market listing photos.")
        folder = Path(current_app.config["UPLOAD_FOLDER"]).resolve()
        folder.mkdir(parents=True, exist_ok=True)
        key = f"market-listing-images/{secrets.token_hex(24)}{suffix}"
        destination = (folder / Path(key)).resolve()
        if folder not in destination.parents:
            raise ValueError("Invalid public Market listing image path.")
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("xb") as target:
            shutil.copyfileobj(output, target, length=1024 * 1024)
    return {
        "storage_key": key,
        "original_filename": original_name,
        "mime_type": mime_type,
        "size_bytes": output_size,
    }


def public_market_image_path(storage_key: str) -> Path:
    folder = Path(current_app.config["UPLOAD_FOLDER"]).resolve()
    relative = Path(storage_key)
    if relative.is_absolute() or ".." in relative.parts or relative.parts[:1] != ("market-listing-images",):
        raise ValueError("Invalid public Market listing image reference.")
    target = (folder / relative).resolve()
    if folder not in target.parents:
        raise ValueError("Invalid public Market listing image reference.")
    return target
