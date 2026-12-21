from io import BytesIO

import pytest

import app as app_module
from app import app, get_db, get_feed_posts, get_viewable_post, init_db, search_users


@pytest.fixture
def client(tmp_path, monkeypatch):
    app.config['TESTING'] = True
    app.config['DATABASE'] = str(tmp_path / 'preview-private-media.db')
    app.config['SECRET_KEY'] = 'preview-private-media-secret'
    upload_dir = tmp_path / 'uploads'
    upload_dir.mkdir()
    app.config['UPLOAD_FOLDER'] = str(upload_dir)
    monkeypatch.setattr(app_module, 'UPLOAD_FOLDER', upload_dir)
    init_db()
    with app.test_client() as test_client:
        yield test_client


def _user(username, privacy='public'):
    cursor = get_db().execute(
        '''INSERT INTO users
           (full_name, username, email, password_hash, privacy_default, is_suspended)
           VALUES (?, ?, ?, ?, ?, 0)''',
        (username.title(), username, username + '@example.test', 'test-hash', privacy),
    )
    get_db().commit()
    return cursor.lastrowid


def _login(client, user_id, username):
    with client.session_transaction() as session:
        session['user_id'] = user_id
        session['username'] = username


def test_private_account_posts_are_stored_in_private_bucket(client, monkeypatch):
    with app.app_context():
        owner = _user('privateowner', privacy='private')
    _login(client, owner, 'privateowner')
    scopes = []

    def fake_save(upload, scope, directory):
        scopes.append(scope)
        return 'private/private-account-post.jpg'

    monkeypatch.setattr(app_module.media_storage, 'enabled', True)
    monkeypatch.setattr(app_module, 'save_media_upload', fake_save)
    response = client.post(
        '/create-post',
        data={
            'caption': 'Public audience label on private account',
            'privacy': 'public',
            'media': (BytesIO(b'image bytes'), 'photo.jpg'),
        },
        content_type='multipart/form-data',
    )
    assert response.status_code == 302
    assert scopes == ['private']
    with app.app_context():
        post = get_db().execute(
            'SELECT id, media_path, privacy FROM posts WHERE user_id = ? ORDER BY id DESC LIMIT 1',
            (owner,),
        ).fetchone()
    assert post['media_path'] == 'private/private-account-post.jpg'
    assert post['privacy'] == 'public'


def test_private_account_post_asset_requires_follow_and_signed_url(client, monkeypatch):
    with app.app_context():
        owner = _user('assetowner', privacy='private')
        follower = _user('assetfollower')
        outsider = _user('assetoutsider')
        post_id = get_db().execute(
            '''INSERT INTO posts (user_id, caption, media_path, media_type, privacy, draft)
               VALUES (?, ?, ?, ?, ?, 0)''',
            (owner, 'Private account media', 'private/account-post.jpg', 'image', 'public'),
        ).lastrowid
        get_db().commit()

    monkeypatch.setattr(app_module.media_storage, 'enabled', True)
    monkeypatch.setattr(
        app_module.media_storage,
        'signed_private_url',
        lambda key: 'https://signed.example/' + key,
    )

    _login(client, outsider, 'assetoutsider')
    assert client.get(f'/post-asset/{post_id}/media').status_code == 404
    assert client.get('/uploads/private/account-post.jpg').status_code == 404

    with app.app_context():
        get_db().execute(
            'INSERT INTO follows (follower_id, followed_id) VALUES (?, ?)',
            (follower, owner),
        )
        get_db().commit()
    _login(client, follower, 'assetfollower')
    response = client.get(f'/post-asset/{post_id}/media')
    assert response.status_code == 302
    assert response.headers['Location'] == 'https://signed.example/private/account-post.jpg'

    _login(client, owner, 'assetowner')
    assert client.get(f'/post-asset/{post_id}/media').status_code == 302


def test_public_bucket_legacy_media_is_blocked_for_restricted_audience(client, monkeypatch):
    with app.app_context():
        owner = _user('legacyprivate', privacy='private')
        post_id = get_db().execute(
            '''INSERT INTO posts (user_id, caption, media_path, media_type, privacy, draft)
               VALUES (?, ?, ?, ?, ?, 0)''',
            (owner, 'Legacy public file', 'public/legacy.jpg', 'image', 'public'),
        ).lastrowid
        get_db().commit()
    monkeypatch.setattr(app_module.media_storage, 'enabled', True)
    monkeypatch.setattr(app_module.media_storage, 'public_url', lambda key: 'https://public.example/' + key)
    _login(client, owner, 'legacyprivate')
    assert client.get('/uploads/public/legacy.jpg').status_code == 404
    assert client.get(f'/post-asset/{post_id}/media').status_code == 404


def test_private_account_stories_are_stored_and_served_privately(client, monkeypatch):
    with app.app_context():
        owner = _user('storyprivate', privacy='private')
        follower = _user('storyfollower')
        outsider = _user('storyoutsider')
    _login(client, owner, 'storyprivate')
    scopes = []

    def fake_save(upload, scope, directory):
        scopes.append(scope)
        return 'private/private-account-story.jpg'

    monkeypatch.setattr(app_module.media_storage, 'enabled', True)
    monkeypatch.setattr(app_module, 'save_media_upload', fake_save)
    monkeypatch.setattr(
        app_module.media_storage,
        'signed_private_url',
        lambda key: 'https://signed.example/' + key,
    )
    response = client.post(
        '/stories/create',
        data={'caption': 'Private story', 'media': (BytesIO(b'image bytes'), 'story.jpg')},
        content_type='multipart/form-data',
    )
    assert response.status_code == 302
    assert scopes == ['private']
    with app.app_context():
        story = get_db().execute(
            'SELECT id, media_path FROM stories WHERE user_id = ? ORDER BY id DESC LIMIT 1',
            (owner,),
        ).fetchone()
        story_id = story['id']
        assert story['media_path'] == 'private/private-account-story.jpg'

    _login(client, outsider, 'storyoutsider')
    assert client.get(f'/story-asset/{story_id}').status_code == 404
    assert client.post(f'/stories/{story_id}/view').status_code == 404

    with app.app_context():
        get_db().execute(
            'INSERT INTO follows (follower_id, followed_id) VALUES (?, ?)',
            (follower, owner),
        )
        get_db().commit()
    _login(client, follower, 'storyfollower')
    asset = client.get(f'/story-asset/{story_id}')
    assert asset.status_code == 302
    assert asset.headers['Location'] == 'https://signed.example/private/private-account-story.jpg'
    assert client.post(f'/stories/{story_id}/view').status_code == 200


def test_feed_and_people_search_hide_private_accounts_from_nonfollowers(client):
    with app.app_context():
        viewer = _user('privacyviewer')
        private_author = _user('privateauthor', privacy='private')
        public_author = _user('publicauthor')
        get_db().execute(
            '''INSERT INTO posts (user_id, caption, media_path, media_type, privacy, draft)
               VALUES (?, ?, '', '', 'public', 0)''',
            (private_author,),
        )
        get_db().execute(
            '''INSERT INTO posts (user_id, caption, media_path, media_type, privacy, draft)
               VALUES (?, ?, '', '', 'public', 0)''',
            (public_author,),
        )
        get_db().commit()
    _login(client, viewer, 'privacyviewer')

    with app.test_request_context('/dashboard'):
        from flask import session
        session['user_id'] = viewer
        posts, _ = get_feed_posts('', 'for_you')
        assert private_author not in {post['user_id'] for post in posts}
        assert public_author in {post['user_id'] for post in posts}
        assert 'privateauthor' not in {person['username'] for person in search_users('private')}

    with app.app_context():
        get_db().execute(
            'INSERT INTO follows (follower_id, followed_id) VALUES (?, ?)',
            (viewer, private_author),
        )
        get_db().commit()
    with app.test_request_context('/dashboard'):
        from flask import session
        session['user_id'] = viewer
        posts, _ = get_feed_posts('', 'for_you')
        assert private_author in {post['user_id'] for post in posts}
        assert 'privateauthor' in {person['username'] for person in search_users('private')}



def test_public_account_drafts_are_stored_in_private_storage(client, monkeypatch):
    with app.app_context():
        owner = _user('draftowner')
    _login(client, owner, 'draftowner')
    scopes = []

    def fake_save(upload, scope, directory):
        scopes.append(scope)
        return 'private/draft-media.jpg'

    monkeypatch.setattr(app_module.media_storage, 'enabled', True)
    monkeypatch.setattr(app_module, 'save_media_upload', fake_save)
    response = client.post(
        '/create-post',
        data={
            'caption': 'Unpublished draft',
            'privacy': 'public',
            'post_action': 'draft',
            'media': (BytesIO(b'image bytes'), 'draft.jpg'),
        },
        content_type='multipart/form-data',
    )
    assert response.status_code == 302
    assert scopes == ['private']
    with app.app_context():
        row = get_db().execute(
            'SELECT media_path, draft FROM posts WHERE user_id = ? ORDER BY id DESC LIMIT 1',
            (owner,),
        ).fetchone()
    assert row['media_path'] == 'private/draft-media.jpg'
    assert row['draft'] == 1


def test_public_profile_picture_storage_remains_available(client, monkeypatch):
    with app.app_context():
        user = _user('avataruser')
        get_db().execute(
            'UPDATE users SET profile_picture = ? WHERE id = ?',
            ('public/avatar.jpg', user),
        )
        get_db().commit()
    monkeypatch.setattr(app_module.media_storage, 'enabled', True)
    monkeypatch.setattr(
        app_module.media_storage,
        'public_url',
        lambda key: 'https://public.example/' + key,
    )
    response = client.get('/uploads/public/avatar.jpg')
    assert response.status_code == 302
    assert response.headers['Location'] == 'https://public.example/public/avatar.jpg'
