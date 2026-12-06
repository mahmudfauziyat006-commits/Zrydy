"""Optional Supabase Storage adapter for Zrydy media.

Neon remains the application database. This module is enabled only when all
Supabase Storage settings are present; otherwise the app can keep its legacy
local-file behavior during development and migration.
"""
from __future__ import annotations

import os
import secrets
from pathlib import Path
from urllib.parse import quote

import httpx
from werkzeug.utils import secure_filename


class MediaStorageError(RuntimeError):
    """Raised when a configured remote media operation fails."""


class SupabaseMediaStorage:
    def __init__(self) -> None:
        self.url = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
        self.key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()
        self.public_bucket = os.environ.get("SUPABASE_PUBLIC_MEDIA_BUCKET", "zrydy-public").strip()
        self.private_bucket = os.environ.get("SUPABASE_PRIVATE_MEDIA_BUCKET", "zrydy-private").strip()
        configured = (bool(self.url), bool(self.key))
        if any(configured) and not all(configured):
            raise RuntimeError(
                "Set both SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY, or leave both unset."
            )
        self.enabled = all(configured)
        self.timeout = httpx.Timeout(180.0, connect=15.0)

    @staticmethod
    def make_key(scope: str, filename: str) -> str:
        if scope not in {"public", "private"}:
            raise ValueError("Unknown media scope.")
        safe_name = secure_filename(filename or "upload")
        suffix = Path(safe_name).suffix.lower()[:12]
        return f"{scope}/{secrets.token_hex(16)}{suffix}"

    def _bucket(self, scope: str) -> str:
        if scope == "public":
            return self.public_bucket
        if scope == "private":
            return self.private_bucket
        raise ValueError("Unknown media scope.")

    def _object_url(self, bucket: str, key: str) -> str:
        return (
            f"{self.url}/storage/v1/object/"
            f"{quote(bucket, safe='')}/{quote(key, safe='/')}"
        )

    def upload(self, scope: str, key: str, file_obj, content_type: str) -> None:
        if not self.enabled:
            raise MediaStorageError("Supabase Storage is not configured.")
        bucket = self._bucket(scope)
        try:
            position = file_obj.tell()
            file_obj.seek(0, os.SEEK_END)
            size = file_obj.tell()
            file_obj.seek(position)
            file_obj.seek(0)
            stream = iter(lambda: file_obj.read(1024 * 1024), b"")
            headers = {
                "apikey": self.key,
                "Authorization": f"Bearer {self.key}",
                "Content-Type": content_type or "application/octet-stream",
                "Cache-Control": "public, max-age=3600" if scope == "public" else "private, no-store",
                "x-upsert": "false",
                "Content-Length": str(size),
            }
            with httpx.Client(timeout=self.timeout) as client:
                response = client.post(
                    self._object_url(bucket, key),
                    content=stream,
                    headers=headers,
                )
                response.raise_for_status()
        except (httpx.HTTPError, OSError) as exc:
            raise MediaStorageError("Media upload to Supabase Storage failed.") from exc
        finally:
            try:
                file_obj.seek(0)
            except (AttributeError, OSError):
                pass

    def public_url(self, key: str) -> str:
        if not self.enabled:
            raise MediaStorageError("Supabase Storage is not configured.")
        return (
            f"{self.url}/storage/v1/object/public/"
            f"{quote(self.public_bucket, safe='')}/{quote(key, safe='/')}"
        )

    def signed_private_url(self, key: str, expires_in: int = 300) -> str:
        if not self.enabled:
            raise MediaStorageError("Supabase Storage is not configured.")
        endpoint = (
            f"{self.url}/storage/v1/object/sign/"
            f"{quote(self.private_bucket, safe='')}/{quote(key, safe='/')}"
        )
        try:
            with httpx.Client(timeout=self.timeout) as client:
                response = client.post(
                    endpoint,
                    json={"expiresIn": max(60, min(int(expires_in), 900))},
                    headers={
                        "apikey": self.key,
                        "Authorization": f"Bearer {self.key}",
                    },
                )
                response.raise_for_status()
                signed_path = response.json().get("signedURL") or response.json().get("signedUrl")
                if not signed_path:
                    raise MediaStorageError("Supabase did not return a signed media URL.")
                if signed_path.startswith("http://") or signed_path.startswith("https://"):
                    return signed_path
                return f"{self.url}{signed_path if signed_path.startswith('/') else '/' + signed_path}"
        except httpx.HTTPError as exc:
            raise MediaStorageError("Could not create a private media link.") from exc

    def delete(self, scope: str, key: str) -> None:
        if not self.enabled:
            return
        endpoint = f"{self.url}/storage/v1/object/{quote(self._bucket(scope), safe='')}"
        try:
            with httpx.Client(timeout=self.timeout) as client:
                response = client.delete(
                    endpoint,
                    json={"prefixes": [key]},
                    headers={
                        "apikey": self.key,
                        "Authorization": f"Bearer {self.key}",
                    },
                )
                response.raise_for_status()
        except httpx.HTTPError as exc:
            raise MediaStorageError("Could not delete media from Supabase Storage.") from exc


media_storage = SupabaseMediaStorage()
