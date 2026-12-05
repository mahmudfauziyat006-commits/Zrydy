from zrydy.services.auth import _send_email


def send_notification_email(recipient, subject, body):
    from app import app

    with app.app_context():
        _send_email(recipient, subject, body)
