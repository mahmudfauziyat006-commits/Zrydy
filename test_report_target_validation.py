import pytest

from app import app, get_db, init_db


@pytest.fixture
def clients(tmp_path):
    previous = {
        "testing": app.config["TESTING"],
        "database": app.config["DATABASE"],
        "rate_limits": app.config["AUTH_RATE_LIMITS_ENABLED"],
    }
    app.config["TESTING"] = True
    app.config["DATABASE"] = str(tmp_path / "report-validation.db")
    app.config["AUTH_RATE_LIMITS_ENABLED"] = False
    init_db()
    try:
        yield app.test_client(), app.test_client(), app.test_client()
    finally:
        app.config["TESTING"] = previous["testing"]
        app.config["DATABASE"] = previous["database"]
        app.config["AUTH_RATE_LIMITS_ENABLED"] = previous["rate_limits"]


def signup(client, username):
    response = client.post(
        "/signup",
        data={
            "full_name": username.title(),
            "username": username,
            "email": f"{username}@example.test",
            "password": "ReportTest123",
            "confirm_password": "ReportTest123",
            "accept_terms": "yes",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200


def user_id(username):
    with app.app_context():
        row = get_db().execute(
            "SELECT id FROM users WHERE username = ?", (username,)
        ).fetchone()
        assert row is not None
        return row["id"]


def report(client, target_type, target_id, reason="Please review this item."):
    return client.post(
        "/report",
        data={
            "target_type": target_type,
            "target_id": str(target_id),
            "reason": reason,
        },
        follow_redirects=False,
    )


def test_nonexistent_user_and_post_targets_are_rejected(clients):
    reporter, _, _ = clients
    signup(reporter, "reporter")

    assert report(reporter, "user", 999999).status_code == 404
    assert report(reporter, "post", 999999).status_code == 404

    with app.app_context():
        assert get_db().execute(
            "SELECT COUNT(*) FROM reports"
        ).fetchone()[0] == 0


def test_private_post_cannot_be_reported_by_an_unauthorised_viewer(clients):
    owner, viewer, _ = clients
    signup(owner, "privateowner")
    published = owner.post(
        "/create-post",
        data={"caption": "Members-only content", "privacy": "private"},
        follow_redirects=False,
    )
    assert published.status_code == 302

    with app.app_context():
        post_id = get_db().execute(
            "SELECT id FROM posts WHERE caption = ?",
            ("Members-only content",),
        ).fetchone()["id"]

    signup(viewer, "outsiderviewer")
    assert report(viewer, "post", post_id).status_code == 404

    with app.app_context():
        assert get_db().execute(
            "SELECT COUNT(*) FROM reports"
        ).fetchone()[0] == 0


def test_message_report_requires_sender_or_recipient(clients):
    sender, recipient, outsider = clients
    signup(sender, "messagesender")
    sender_id = user_id("messagesender")

    signup(recipient, "messagerecipient")
    recipient_id = user_id("messagerecipient")

    sent = sender.post(
        f"/messages/{recipient_id}",
        data={"body": "A private message for report-access testing."},
        follow_redirects=False,
    )
    assert sent.status_code == 302

    with app.app_context():
        message_id = get_db().execute(
            "SELECT id FROM messages WHERE body = ?",
            ("A private message for report-access testing.",),
        ).fetchone()["id"]

    signup(outsider, "outsider")
    assert report(outsider, "message", message_id).status_code == 404

    assert report(sender, "message", message_id).status_code == 302
    assert report(recipient, "message", message_id).status_code == 302

    with app.app_context():
        rows = get_db().execute(
            "SELECT reporter_id FROM reports WHERE target_type = 'message' AND target_id = ?",
            (message_id,),
        ).fetchall()
        assert {row["reporter_id"] for row in rows} == {sender_id, recipient_id}


def test_support_report_must_be_filed_against_the_signed_in_account(clients):
    reporter, _, _ = clients
    signup(reporter, "supportreporter")
    reporter_id = user_id("supportreporter")

    assert report(reporter, "problem", reporter_id).status_code == 302
    assert report(reporter, "problem", reporter_id + 100).status_code == 404
