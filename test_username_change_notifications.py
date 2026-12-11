import sqlite3

from app import app, init_db


def test_username_change_notifies_all_followers(tmp_path):
    database = tmp_path / "username-notifications.db"
    app.config.update(TESTING=True, DATABASE=str(database), SECRET_KEY="test-secret-key")
    init_db()

    with app.test_client() as client:
        client.post("/signup", data={
            "full_name": "Creator One",
            "username": "creatorone",
            "email": "creator@example.com",
            "password": "test-password-123",
            "confirm_password": "test-password-123",
        }, follow_redirects=True)
        with client.session_transaction() as session:
            creator_id = session["user_id"]

        client.post("/logout")
        client.post("/signup", data={
            "full_name": "Follower One",
            "username": "followerone",
            "email": "follower@example.com",
            "password": "test-password-123",
            "confirm_password": "test-password-123",
        }, follow_redirects=True)
        with client.session_transaction() as session:
            follower_id = session["user_id"]

        with sqlite3.connect(database) as db:
            db.execute(
                "INSERT INTO follows (follower_id, followed_id) VALUES (?, ?)",
                (follower_id, creator_id),
            )
            db.commit()

        client.post("/logout")
        client.post("/login", data={
            "username": "creatorone",
            "password": "test-password-123",
        }, follow_redirects=True)
        response = client.post("/profile", data={
            "full_name": "Creator One",
            "username": "creator_new",
            "email": "creator@example.com",
        }, follow_redirects=True)

        assert response.status_code == 200
        assert b"followers have been notified" in response.data.lower()

    with sqlite3.connect(database) as db:
        notification = db.execute(
            "SELECT user_id, actor_id, kind, body, target_url FROM notifications WHERE user_id = ?",
            (follower_id,),
        ).fetchone()

    assert notification is not None
    assert notification[1] == creator_id
    assert notification[2] == "username_changed"
    assert "@creatorone" in notification[3]
    assert "@creator_new" in notification[3]
    assert f"/user/{creator_id}" in notification[4] or f"/profile/{creator_id}" in notification[4]


def test_profile_password_visibility_controls_are_present(tmp_path):
    database = tmp_path / "profile-password-controls.db"
    app.config.update(TESTING=True, DATABASE=str(database), SECRET_KEY="test-secret-key")
    init_db()
    with app.test_client() as client:
        client.post("/signup", data={
            "full_name": "Password User",
            "username": "passworduser",
            "email": "password@example.com",
            "password": "test-password-123",
            "confirm_password": "test-password-123",
        }, follow_redirects=True)
        response = client.get("/profile")
    assert response.status_code == 200
    assert response.data.count(b"data-password-toggle=") == 4
