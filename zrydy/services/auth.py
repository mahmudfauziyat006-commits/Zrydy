import secrets
import smtplib
from email.message import EmailMessage

from flask import current_app, url_for

from zrydy.repositories.auth import (
    consume_auth_token,
    create_auth_token,
    set_email_verified,
    set_password,
)


class EmailDeliveryError(RuntimeError):
    pass


def _auth_link(endpoint, token):
    base_url = current_app.config["PUBLIC_BASE_URL"].rstrip("/")
    return f"{base_url}{url_for(endpoint, token=token)}"


def _send_email(recipient, subject, body):
    config = current_app.config
    if not config["SMTP_HOST"] or not config["MAIL_FROM"]:
        raise EmailDeliveryError("Email delivery is not configured. Set SMTP_HOST and MAIL_FROM.")
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = config["MAIL_FROM"]
    message["To"] = recipient
    message.set_content(body)
    try:
        with smtplib.SMTP(config["SMTP_HOST"], config["SMTP_PORT"], timeout=10) as smtp:
            if config["SMTP_USE_TLS"]:
                smtp.starttls()
            if config["SMTP_USERNAME"]:
                smtp.login(config["SMTP_USERNAME"], config["SMTP_PASSWORD"])
            smtp.send_message(message)
    except (OSError, smtplib.SMTPException) as exc:
        current_app.logger.exception("Unable to deliver authentication email.")
        raise EmailDeliveryError("Authentication email could not be delivered.") from exc


def send_verification(db, user):
    raw_token = secrets.token_urlsafe(32)
    create_auth_token(db, user["id"], "email_verification", raw_token, current_app.config["AUTH_TOKEN_TTL_SECONDS"])
    link = _auth_link("verify_email_route", raw_token)
    _send_email(user["email"], "Verify your Zrydy email", f"Verify your email address:\n\n{link}\n")


def request_password_reset(db, user):
    raw_token = secrets.token_urlsafe(32)
    create_auth_token(db, user["id"], "password_reset", raw_token, current_app.config["AUTH_TOKEN_TTL_SECONDS"])
    link = _auth_link("reset_password_route", raw_token)
    _send_email(user["email"], "Reset your Zrydy password", f"Reset your password:\n\n{link}\n")


def verify_email(db, raw_token):
    user_id = consume_auth_token(db, raw_token, "email_verification")
    if user_id is None:
        return False
    set_email_verified(db, user_id)
    return True


def reset_password(db, raw_token, password):
    user_id = consume_auth_token(db, raw_token, "password_reset")
    if user_id is None:
        return False
    set_password(db, user_id, password)
    return True
