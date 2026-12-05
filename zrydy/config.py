import os
import secrets
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv


def _boolean(name, default):
    value = os.environ.get(name)
    if value is None:
        return default
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise RuntimeError(f"{name} must be a boolean value.")


def _integer(name, default, minimum=1):
    value = os.environ.get(name)
    try:
        result = default if value is None else int(value)
    except ValueError as exc:
        raise RuntimeError(f"{name} must be an integer.") from exc
    if result < minimum:
        raise RuntimeError(f"{name} must be at least {minimum}.")
    return result


def load_settings(app_dir):
    app_dir = Path(app_dir)
    load_dotenv(app_dir / ".env")

    app_env = os.environ.get("APP_ENV", "development").strip().lower()
    production_mode = app_env == "production" or os.environ.get("RENDER", "").lower() in {
        "1",
        "true",
        "yes",
    }
    secret_key = os.environ.get("SECRET_KEY", "").strip()
    if production_mode and not secret_key:
        raise RuntimeError("SECRET_KEY must be configured in production.")
    port = _integer("PORT", 5000)
    public_base_url = os.environ.get("PUBLIC_BASE_URL", "").strip().rstrip("/")
    if not public_base_url:
        if production_mode:
            raise RuntimeError("PUBLIC_BASE_URL must be configured in production.")
        public_base_url = f"http://127.0.0.1:{port}"
    parsed_public_url = urlsplit(public_base_url)
    if (
        parsed_public_url.scheme not in {"http", "https"}
        or not parsed_public_url.netloc
        or parsed_public_url.username
        or parsed_public_url.password
        or parsed_public_url.query
        or parsed_public_url.fragment
    ):
        raise RuntimeError("PUBLIC_BASE_URL must be an absolute HTTP(S) origin.")
    if production_mode and parsed_public_url.scheme != "https":
        raise RuntimeError("PUBLIC_BASE_URL must use HTTPS in production.")

    return {
        "APP_ENV": app_env,
        "PRODUCTION_MODE": production_mode,
        "SECRET_KEY": secret_key or secrets.token_urlsafe(32),
        "PUBLIC_BASE_URL": public_base_url,
        "DATABASE": os.environ.get("DATABASE_PATH", str(app_dir / "social_media.db")),
        "DATABASE_URL": os.environ.get("DATABASE_URL", "").strip(),
        "UPLOAD_FOLDER": os.environ.get("UPLOAD_PATH", str(app_dir / "uploads")),
        "PRIVATE_UPLOAD_FOLDER": os.environ.get(
            "PRIVATE_UPLOAD_PATH", str(app_dir / "private_uploads")
        ),
        "MAX_CONTENT_LENGTH": _integer("MAX_CONTENT_LENGTH_BYTES", 200 * 1024 * 1024),
        "MAX_VIDEO_MINUTES": _integer("MAX_VIDEO_MINUTES", 10),
        "VERIFIED_INSIGHT_THRESHOLD": _integer("VERIFIED_INSIGHT_THRESHOLD", 5),
        "TIME_CREDIT_STARTING_BALANCE": _integer(
            "TIME_CREDIT_STARTING_BALANCE", 60
        ),
        "CHAT_MESSAGE_RATE_LIMIT": _integer("CHAT_MESSAGE_RATE_LIMIT", 60),
        "CHAT_MESSAGE_RATE_WINDOW_SECONDS": _integer(
            "CHAT_MESSAGE_RATE_WINDOW_SECONDS", 60
        ),
        "CONTENT_RATE_LIMIT_USER_PER_HOUR": _integer(
            "CONTENT_RATE_LIMIT_USER_PER_HOUR", 30
        ),
        "CONTENT_RATE_LIMIT_IP_PER_HOUR": _integer(
            "CONTENT_RATE_LIMIT_IP_PER_HOUR", 100
        ),
        "NEW_ACCOUNT_CONTENT_LIMIT_PER_DAY": _integer(
            "NEW_ACCOUNT_CONTENT_LIMIT_PER_DAY", 10
        ),
        "REPORT_RATE_LIMIT_PER_DAY": _integer("REPORT_RATE_LIMIT_PER_DAY", 20),
        "REDIS_URL": os.environ.get("REDIS_URL", "").strip(),
        "CSRF_ENABLED": _boolean("CSRF_ENABLED", True),
        "AUTH_RATE_LIMITS_ENABLED": _boolean("AUTH_RATE_LIMITS_ENABLED", True),
        "LOGIN_RATE_LIMIT_PER_ACCOUNT": _integer("LOGIN_RATE_LIMIT_PER_ACCOUNT", 10),
        "LOGIN_RATE_LIMIT_PER_IP": _integer("LOGIN_RATE_LIMIT_PER_IP", 30),
        "LOGIN_RATE_LIMIT_WINDOW_SECONDS": _integer(
            "LOGIN_RATE_LIMIT_WINDOW_SECONDS", 900
        ),
        "SIGNUP_RATE_LIMIT_PER_IP": _integer("SIGNUP_RATE_LIMIT_PER_IP", 20),
        "SIGNUP_RATE_LIMIT_WINDOW_SECONDS": _integer(
            "SIGNUP_RATE_LIMIT_WINDOW_SECONDS", 3600
        ),
        "EMAIL_VERIFICATION_REQUIRED": _boolean("EMAIL_VERIFICATION_REQUIRED", False),
        "AUTH_TOKEN_TTL_SECONDS": _integer("AUTH_TOKEN_TTL_SECONDS", 3600),
        "SMTP_HOST": os.environ.get("SMTP_HOST", "").strip(),
        "SMTP_PORT": _integer("SMTP_PORT", 587),
        "SMTP_USERNAME": os.environ.get("SMTP_USERNAME", ""),
        "SMTP_PASSWORD": os.environ.get("SMTP_PASSWORD", ""),
        "SMTP_USE_TLS": _boolean("SMTP_USE_TLS", True),
        "MAIL_FROM": os.environ.get("MAIL_FROM", "").strip(),
        "AI_API_KEY": os.environ.get("AI_API_KEY", "").strip(),
        "PORT": port,
        "FLASK_DEBUG": _boolean("FLASK_DEBUG", False),
        "BOOTSTRAP_ADMIN_USERNAME": os.environ.get(
            "BOOTSTRAP_ADMIN_USERNAME", ""
        ).strip(),
        "BOOTSTRAP_ADMIN_EMAIL": os.environ.get("BOOTSTRAP_ADMIN_EMAIL", "").strip(),
        "BOOTSTRAP_ADMIN_PASSWORD": os.environ.get("BOOTSTRAP_ADMIN_PASSWORD", ""),
    }
