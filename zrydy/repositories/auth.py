import hashlib
from datetime import datetime, timedelta

from werkzeug.security import generate_password_hash


def create_auth_token(db, user_id, purpose, raw_token, ttl_seconds):
    expires_at = (datetime.utcnow() + timedelta(seconds=ttl_seconds)).isoformat(timespec="seconds")
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    db.execute(
        "INSERT INTO auth_tokens (user_id, purpose, token_hash, expires_at) VALUES (?, ?, ?, ?)",
        (user_id, purpose, token_hash, expires_at),
    )
    db.commit()


def consume_auth_token(db, raw_token, purpose):
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    now = datetime.utcnow().isoformat(timespec="seconds")
    token = db.execute(
        """SELECT id, user_id FROM auth_tokens
           WHERE token_hash = ? AND purpose = ? AND consumed_at IS NULL
             AND expires_at > ?""",
        (token_hash, purpose, now),
    ).fetchone()
    if token is None:
        return None
    db.execute("UPDATE auth_tokens SET consumed_at = ? WHERE id = ?", (now, token["id"]))
    db.commit()
    return token["user_id"]


def set_password(db, user_id, password):
    db.execute(
        "UPDATE users SET password_hash = ? WHERE id = ?",
        (generate_password_hash(password), user_id),
    )
    db.execute(
        """UPDATE auth_tokens SET consumed_at = CURRENT_TIMESTAMP
           WHERE user_id = ? AND purpose = 'password_reset' AND consumed_at IS NULL""",
        (user_id,),
    )
    db.commit()


def set_email_verified(db, user_id):
    db.execute("UPDATE users SET email_verified = 1 WHERE id = ?", (user_id,))
    db.commit()
