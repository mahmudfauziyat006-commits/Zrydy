from io import BytesIO

import pytest

import app as app_module
from app import app, get_db, init_db


@pytest.fixture
def client(tmp_path, monkeypatch):
    app.config['TESTING'] = True
    app.config['DATABASE'] = str(tmp_path / 'private-media.db')
    app.config['SECRET_KEY'] = 'private-media-test-secret'
    upload_dir = tmp_path / 'uploads'
    upload_dir.mkdir()
    app.config['UPLOAD_FOLDER'] = str(upload_dir)
    monkeypatch.setattr(app_module, 'UPLOAD_FOLDER', upload_dir)
    init_db()
    with app.test_client() as test_client:
        yield test_client


def _user(username, privacy='public'):
    db = get_db()
    cursor = db.execute(
        '''INSERT INTO users
           (full_name, username, email, password_hash, privacy_default, is_suspended)
           VALUES (?, ?, ?, ?, ?, 0)''',
        (username.title(), username, username + '@example.test', 'test-hash', privacy),
    )
    db.commit()
    return cursor.lastrowid


def _login(client, user_id, username):
    with client.session_transaction() as session:
        session['user_id'] = user_id
        session['username'] = username


@pytest.mark.parametrize(
    ('account_privacy', 'post_privacy'),
    [('public', 'private'), ('private', 'public'), ('private', 'circle'), ('circle', 'public')],
)
def test_restricted_posts_are_uploaded_to_private_storage(
    client, monkeypatch, account_privacy, post_privacy
):
    with app.app_context():
        owner = _user('owner' + account_privacy + post_privacy, privacy=account_privacy)
    _login(client, owner, 'owner')

    scopes = []

    def fake_save(upload, scope, directory):
        scopes.append(scope)
        return 'private/test-media.jpg' if scope == 'private' else 'public/test-media.jpg'

    monkeypatch.setattr(app_module.media_storage, 'enabled', True)
    monkeypatch.setattr(app_module, 'save_media_upload', fake_save)
    response = client.post(
        '/create-post',
        data={
            'caption': 'A post with protected media',
            'privacy': post_privacy,
            'media': (BytesIO(b'image bytes'), 'photo.jpg'),
        },
        content_type='multipart/form-data',
    )
    assert response.status_code == 302
    assert scopes == ['private']
    with app.app_context():
        row = get_db().execute(
            'SELECT media_path, privacy FROM posts WHERE user_id = ? ORDER BY id DESC LIMIT 1',
            (owner,),
        ).fetchone()
    assert row['media_path'].startswith('private/')
    assert row['privacy'] == post_privacy


def test_private_post_media_url_requires_authorised_viewer(client, monkeypatch):
    with app.app_context():
        owner = _user('privateowner')
        viewer = _user('privateviewer')
        post_id = get_db().execute(
            '''INSERT INTO posts (user_id, caption, media_path, media_type, privacy, draft)
               VALUES (?, ?, ?, ?, ?, 0)''',
            (owner, 'Restricted media', 'private/post-image.jpg', 'image', 'circle'),
        ).lastrowid
        get_db().commit()

    monkeypatch.setattr(app_module.media_storage, 'enabled', True)
    monkeypatch.setattr(
        app_module.media_storage,
        'signed_private_url',
        lambda key: 'https://signed.example/' + key,
    )

    denied = client.get('/uploads/private/post-image.jpg')
    assert denied.status_code == 404

    _login(client, viewer, 'privateviewer')
    denied = client.get('/uploads/private/post-image.jpg')
    assert denied.status_code == 404

    with app.app_context():
        get_db().execute(
            'INSERT INTO follows (follower_id, followed_id) VALUES (?, ?)',
            (viewer, owner),
        )
        get_db().commit()
    allowed = client.get('/uploads/private/post-image.jpg')
    assert allowed.status_code == 302
    assert allowed.headers['Location'] == 'https://signed.example/private/post-image.jpg'

    _login(client, owner, 'privateowner')
    owner_access = client.get('/uploads/private/post-image.jpg')
    assert owner_access.status_code == 302


def test_legacy_public_media_is_not_served_for_restricted_posts(client, monkeypatch):
    with app.app_context():
        owner = _user('legacyowner')
        get_db().execute(
            '''INSERT INTO posts (user_id, caption, media_path, media_type, privacy, draft)
               VALUES (?, ?, ?, ?, ?, 0)''',
            (owner, 'Old restricted media', 'public/legacy-photo.jpg', 'image', 'private'),
        )
        get_db().commit()
    monkeypatch.setattr(app_module.media_storage, 'enabled', True)
    monkeypatch.setattr(
        app_module.media_storage,
        'public_url',
        lambda key: 'https://public.example/' + key,
    )
    _login(client, owner, 'legacyowner')
    response = client.get('/uploads/public/legacy-photo.jpg')
    assert response.status_code == 404


def test_private_account_stories_use_private_storage_and_expire_from_media_route(
    client, monkeypatch
):
    with app.app_context():
        owner = _user('storyowner', privacy='private')
        viewer = _user('storyviewer')
    _login(client, owner, 'storyowner')
    scopes = []

    def fake_save(upload, scope, directory):
        scopes.append(scope)
        return 'private/story-image.jpg'

    monkeypatch.setattr(app_module.media_storage, 'enabled', True)
    monkeypatch.setattr(app_module, 'save_media_upload', fake_save)
    monkeypatch.setattr(
        app_module.media_storage,
        'signed_private_url',
        lambda key: 'https://signed.example/' + key,
    )
    created = client.post(
        '/stories/create',
        data={'caption': 'Private story', 'media': (BytesIO(b'image bytes'), 'story.jpg')},
        content_type='multipart/form-data',
    )
    assert created.status_code == 302
    assert scopes == ['private']

    with app.app_context():
        story = get_db().execute(
            'SELECT id, media_path FROM stories WHERE user_id = ? ORDER BY id DESC LIMIT 1',
            (owner,),
        ).fetchone()
        story_id = story['id']
        assert story['media_path'] == 'private/story-image.jpg'

    _login(client, viewer, 'storyviewer')
    assert client.get('/uploads/private/story-image.jpg').status_code == 404
    with app.app_context():
        get_db().execute(
            'INSERT INTO follows (follower_id, followed_id) VALUES (?, ?)',
            (viewer, owner),
        )
        get_db().commit()
    assert client.get('/uploads/private/story-image.jpg').status_code == 302
    assert client.post(f'/stories/{story_id}/view').status_code == 200



def test_public_banner_picture_storage_remains_available(client, monkeypatch):
    with app.app_context():
        user = _user('banneruser')
        get_db().execute(
            'UPDATE users SET banner_picture = ? WHERE id = ?',
            ('public/banner.jpg', user),
        )
        get_db().commit()
    monkeypatch.setattr(app_module.media_storage, 'enabled', True)
    monkeypatch.setattr(
        app_module.media_storage,
        'public_url',
        lambda key: 'https://public.example/' + key,
    )
    response = client.get('/uploads/public/banner.jpg')
    assert response.status_code == 302
    assert response.headers['Location'] == 'https://public.example/public/banner.jpg'
