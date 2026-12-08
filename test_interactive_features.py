import io

import pytest

from app import app


@pytest.fixture
def client(tmp_path):
    app.config['TESTING'] = True
    app.config['DATABASE'] = str(tmp_path / 'interactive.db')
    with app.test_client() as client:
        from app import init_db
        init_db()
        yield client


def signup(client, full_name, username, email):
    return client.post('/signup', data={
        'full_name': full_name,
        'username': username,
        'email': email,
        'password': 'secret123',
        'confirm_password': 'secret123',
    }, follow_redirects=True)


def user_id(username):
    from app import get_db
    with app.app_context():
        return get_db().execute('SELECT id FROM users WHERE username = ?', (username,)).fetchone()['id']


def test_search_finds_people_and_posts(client):
    signup(client, 'Jane Doe', 'janedoe', 'jane@example.com')
    from app import get_db
    with app.app_context():
        category_id = get_db().execute(
            "SELECT id FROM categories WHERE slug = 'personal'"
        ).fetchone()['id']
    client.post('/create-post', data={
        'content': 'Jane community post',
        'post_type': 'text',
        'categories': [str(category_id)],
    }, follow_redirects=True)
    client.post('/logout')
    signup(client, 'John Smith', 'johnsmith', 'john@example.com')
    with app.app_context():
        from app import get_db
        jane_id = get_db().execute(
            "SELECT id FROM users WHERE username = 'janedoe'"
        ).fetchone()['id']
    client.post(f'/user/{jane_id}/follow', follow_redirects=True)

    response = client.get('/dashboard?q=Jane')
    assert response.status_code == 200
    assert b'Jane Doe' in response.data
    assert b'Jane community post' in response.data
    assert b'/messages/' in response.data


def test_user_can_create_and_use_group_chat(client):
    signup(client, 'Owner User', 'owner', 'owner@example.com')
    client.post('/logout')
    signup(client, 'Member User', 'member', 'member@example.com')

    messages = client.get('/messages')
    assert b'Create a group chat' in messages.data
    group = client.post('/groups/create', data={
        'name': 'Project Team',
        'member_ids': ['1'],
    }, follow_redirects=True)
    assert group.status_code == 200
    assert b'Project Team' in group.data

    response = client.post('/groups/1', data={'body': 'Hello team'}, follow_redirects=True)
    assert response.status_code == 200
    assert b'Hello team' in response.data


def test_profile_picture_is_saved_and_rendered(client):
    signup(client, 'Picture User', 'pictureuser', 'picture@example.com')
    response = client.post(
        '/profile',
        data={
            'full_name': 'Picture User',
            'username': 'pictureuser',
            'email': 'picture@example.com',
            'bio': 'Has a picture',
            'profile_picture': (io.BytesIO(b'\xff\xd8\xff\xe0valid-jpeg-test-data'), 'avatar.jpg'),
        },
        content_type='multipart/form-data',
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b'profile-image' in response.data
    with app.app_context():
        from app import get_db
        image_path = get_db().execute(
            "SELECT profile_picture FROM users WHERE username = 'pictureuser'"
        ).fetchone()['profile_picture']
    assert image_path != 'avatar.jpg'
    assert image_path.endswith('.jpg')
    uploaded = client.get(f'/uploads/{image_path}')
    assert uploaded.status_code == 200
    assert uploaded.mimetype == 'image/jpeg'
    assert 'sandbox' in uploaded.headers['Content-Security-Policy']


@pytest.mark.parametrize(
    'filename,payload',
    [
        ('profile.html', b'<script>alert(document.cookie)</script>'),
        ('profile.jpg', b'<html><script>alert(1)</script></html>'),
    ],
)
def test_profile_upload_rejects_active_or_mismatched_content(client, filename, payload):
    signup(client, 'Upload User', 'uploaduser', 'upload@example.com')
    response = client.post(
        '/profile',
        data={
            'full_name': 'Upload User',
            'username': 'uploaduser',
            'email': 'upload@example.com',
            'profile_picture': (io.BytesIO(payload), filename),
        },
        content_type='multipart/form-data',
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b'not supported' in response.data.lower() or b'must be image files' in response.data.lower()
    with app.app_context():
        from app import get_db
        saved = get_db().execute(
            "SELECT profile_picture FROM users WHERE username = 'uploaduser'"
        ).fetchone()['profile_picture']
    assert not saved


def test_unread_notification_and_media_message(client):
    signup(client, 'Sender User', 'sender', 'sender@example.com')
    client.post('/logout')
    signup(client, 'Receiver User', 'receiver', 'receiver@example.com')
    client.post('/logout')
    sender_id = user_id('sender')
    receiver_id = user_id('receiver')
    client.post('/login', data={'username': 'sender', 'password': 'secret123'})

    response = client.post(
        f'/messages/{receiver_id}',
        data={'body': 'Photo for you', 'media': (io.BytesIO(b'\xff\xd8\xff\xe0' + b'valid-jpeg-test-data'), 'photo.jpg')},
        content_type='multipart/form-data',
        follow_redirects=True,
    )
    assert response.status_code == 200

    client.post('/logout')
    client.post('/login', data={'username': 'receiver', 'password': 'secret123'})
    notification = client.get('/notifications')
    assert notification.status_code == 200
    assert notification.json['count'] == 1
    chat = client.get(f'/messages/{sender_id}')
    assert b'Photo for you' in chat.data
    assert b'Shared image' in chat.data


def test_follow_notification_and_block(client):
    signup(client, 'Creator User', 'creator', 'creator@example.com')
    from app import get_db
    with app.app_context():
        category_id = get_db().execute(
            "SELECT id FROM categories WHERE slug = 'personal'"
        ).fetchone()['id']
    client.post('/create-post', data={
        'content': 'Creator only post',
        'post_type': 'text',
        'categories': [str(category_id)],
    }, follow_redirects=True)
    client.post('/logout')
    signup(client, 'Follower User', 'follower', 'follower@example.com')
    creator_id = user_id('creator')

    follow = client.post(f'/user/{creator_id}/follow', follow_redirects=True)
    assert follow.status_code == 200
    client.post('/logout')
    client.post('/login', data={'username': 'creator', 'password': 'secret123'})
    alerts = client.get('/notifications').json
    assert alerts['count'] == 1
    assert 'following' in alerts['notifications'][0]['body']

    client.post('/logout')
    client.post('/login', data={'username': 'follower', 'password': 'secret123'})
    blocked = client.post(f'/user/{creator_id}/block', follow_redirects=True)
    assert blocked.status_code == 200


def test_active_pulses_hide_users_blocked_in_either_direction(monkeypatch):
    import sqlite3
    import app as app_module
    from flask import session

    db = sqlite3.connect(':memory:')
    db.row_factory = sqlite3.Row
    db.executescript('''
        CREATE TABLE users (
            id INTEGER PRIMARY KEY, full_name TEXT, username TEXT, profile_picture TEXT,
            is_suspended INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE pulses (
            id INTEGER PRIMARY KEY, user_id INTEGER, body TEXT, topic TEXT, zone TEXT,
            expires_at TEXT, status TEXT, created_at TEXT
        );
        CREATE TABLE pulse_members (pulse_id INTEGER);
        CREATE TABLE blocks (blocker_id INTEGER, blocked_id INTEGER);
        INSERT INTO users (id, full_name, username, profile_picture) VALUES
            (1, 'Viewer', 'viewer', ''), (2, 'Blocked', 'blocked', ''),
            (3, 'Blocker', 'blocker', ''), (4, 'Visible', 'visible', '');
        INSERT INTO pulses VALUES
            (1, 2, 'hidden by viewer', '', '', '2099-01-01 00:00:00', 'live', CURRENT_TIMESTAMP),
            (2, 3, 'hidden by author', '', '', '2099-01-01 00:00:00', 'live', CURRENT_TIMESTAMP),
            (3, 4, 'visible', '', '', '2099-01-01 00:00:00', 'live', CURRENT_TIMESTAMP);
        INSERT INTO blocks VALUES (1, 2), (3, 1);
    ''')
    monkeypatch.setattr(app_module, 'get_db', lambda: db)
    with app.test_request_context():
        session['user_id'] = 1
        active_ids = {pulse['id'] for pulse in app_module.get_active_pulses()}
    db.close()

    assert active_ids == {3}


def test_conversation_can_be_deleted(client):
    signup(client, 'First User', 'first', 'first@example.com')
    client.post('/logout')
    signup(client, 'Second User', 'second', 'second@example.com')
    client.post('/messages/2', data={'body': 'Remove this chat'}, follow_redirects=True)
    deleted = client.post('/messages/2/delete', follow_redirects=True)
    assert deleted.status_code == 200
    assert b'Remove this chat' not in deleted.data


def test_search_users_hides_mutually_blocked_and_suspended_members(client):
    signup(client, 'Viewer Member', 'viewer_member', 'viewer-member@example.com')
    viewer_id = user_id('viewer_member')
    client.post('/logout')
    signup(client, 'Blocking Member', 'blocking_member', 'blocking-member@example.com')
    blocking_id = user_id('blocking_member')
    client.post('/logout')
    signup(client, 'Suspended Member', 'suspended_member', 'suspended-member@example.com')
    suspended_id = user_id('suspended_member')

    with app.app_context():
        from app import get_db
        db = get_db()
        db.execute(
            'INSERT INTO blocks (blocker_id, blocked_id) VALUES (?, ?)',
            (blocking_id, viewer_id),
        )
        db.execute(
            'UPDATE users SET is_suspended = 1 WHERE id = ?',
            (suspended_id,),
        )
        db.commit()

    client.post('/logout')
    client.post('/login', data={'username': 'viewer_member', 'password': 'secret123'})
    response = client.get('/dashboard?q=Member')
    assert response.status_code == 200
    assert b'blocking_member' not in response.data
    assert b'suspended_member' not in response.data
