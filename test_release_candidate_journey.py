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
    app.config["DATABASE"] = str(tmp_path / "release-candidate.db")
    app.config["AUTH_RATE_LIMITS_ENABLED"] = False
    init_db()
    try:
        with app.test_client() as first, app.test_client() as second:
            yield first, second
    finally:
        app.config["TESTING"] = previous["testing"]
        app.config["DATABASE"] = previous["database"]
        app.config["AUTH_RATE_LIMITS_ENABLED"] = previous["rate_limits"]


def signup(client, name, username):
    response = client.post(
        "/signup",
        data={
            "full_name": name,
            "username": username,
            "email": f"{username}@example.test",
            "password": "ReleaseCandidate123",
            "confirm_password": "ReleaseCandidate123",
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


def test_two_members_can_publish_search_follow_and_message(clients):
    author, viewer = clients
    signup(author, "Release Author", "releaseauthor")

    published = author.post(
        "/create-post",
        data={
            "caption": "Release candidate public journey post",
            "privacy": "public",
        },
        follow_redirects=False,
    )
    assert published.status_code == 302
    author_id = user_id("releaseauthor")

    signup(viewer, "Release Viewer", "releaseviewer")
    search = viewer.get("/search?q=Release+candidate+public+journey")
    assert search.status_code == 200
    assert b"Release candidate public journey post" in search.data
    assert b"releaseauthor" in search.data

    followed = viewer.post(f"/user/{author_id}/follow", follow_redirects=False)
    assert followed.status_code == 302
    with app.app_context():
        relationship = get_db().execute(
            "SELECT 1 FROM follows WHERE follower_id = ? AND followed_id = ?",
            (user_id("releaseviewer"), author_id),
        ).fetchone()
        assert relationship is not None

    sent = viewer.post(
        f"/messages/{author_id}",
        data={"body": "Release candidate direct-message check."},
        follow_redirects=False,
    )
    assert sent.status_code == 302
    viewer_id = user_id("releaseviewer")

    conversation = author.get(f"/messages/{viewer_id}")
    assert conversation.status_code == 200
    assert b"Release candidate direct-message check." in conversation.data

    with app.app_context():
        message = get_db().execute(
            "SELECT sender_id, recipient_id, body FROM messages WHERE body = ?",
            ("Release candidate direct-message check.",),
        ).fetchone()
        assert message is not None
        assert message["sender_id"] == viewer_id
        assert message["recipient_id"] == author_id


def test_member_can_submit_a_report_for_moderation(clients):
    reporter, target = clients
    signup(reporter, "Report Author", "reportauthor")
    signup(target, "Report Target", "reporttarget")
    target_id = user_id("reporttarget")
    reporter_id = user_id("reportauthor")

    response = reporter.post(
        "/report",
        data={
            "target_type": "user",
            "target_id": str(target_id),
            "reason": "Release candidate moderation workflow check.",
        },
        follow_redirects=False,
    )
    assert response.status_code == 302

    with app.app_context():
        report = get_db().execute(
            "SELECT reporter_id, target_type, target_id, reason "
            "FROM reports WHERE reporter_id = ?",
            (reporter_id,),
        ).fetchone()
        assert report is not None
        assert report["target_type"] == "user"
        assert report["target_id"] == target_id
        assert report["reason"] == "Release candidate moderation workflow check."
