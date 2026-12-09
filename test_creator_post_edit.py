import pytest

from app import app, get_db, init_db


@pytest.fixture
def client(tmp_path):
    previous = {
        key: app.config.get(key)
        for key in ('TESTING', 'DATABASE', 'DATABASE_URL', 'SECRET_KEY')
    }
    app.config.update(
        TESTING=True,
        DATABASE=str(tmp_path / 'creator-post-edit.db'),
        DATABASE_URL='',
        SECRET_KEY='creator-post-edit-test-secret',
    )
    init_db()
    with app.test_client() as test_client:
        yield test_client
    app.config.update(previous)


def signup(client, username):
    response = client.post('/signup', data={
        'full_name': username.title(),
        'username': username,
        'email': f'{username}@example.com',
        'password': 'secure-password-2026',
        'confirm_password': 'secure-password-2026',
    }, follow_redirects=True)
    assert response.status_code == 200


def create_post(client, caption='Original published caption'):
    response = client.post('/create-post', data={
        'caption': caption,
        'privacy': 'public',
        'post_action': 'publish',
    }, follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        return get_db().execute(
            '''SELECT id FROM posts
               WHERE user_id = (SELECT id FROM users ORDER BY id DESC LIMIT 1)
               ORDER BY id DESC LIMIT 1'''
        ).fetchone()['id']


def test_owner_can_edit_published_post_without_unpublishing_or_dropping_media(client):
    signup(client, 'creator')
    post_id = create_post(client)

    with app.app_context():
        db = get_db()
        db.execute(
            "UPDATE posts SET media_path = ?, media_type = ? WHERE id = ?",
            ('existing-cover.jpg', 'image', post_id),
        )
        db.commit()

    editor = client.get(f'/post/{post_id}/edit')
    assert editor.status_code == 200
    assert b'Edit post' in editor.data
    assert b'Original published caption' in editor.data
    assert f'/post/{post_id}/edit'.encode() in client.get('/me?section=posts').data

    saved = client.post('/create-post', data={
        'post_id': str(post_id),
        'caption': 'Updated published caption',
        'privacy': 'private',
        'post_action': 'draft',
    }, follow_redirects=True)
    assert saved.status_code == 200

    with app.app_context():
        post = get_db().execute(
            'SELECT caption, privacy, draft, media_path, media_type FROM posts WHERE id = ?',
            (post_id,),
        ).fetchone()
        assert post['caption'] == 'Updated published caption'
        assert post['privacy'] == 'private'
        assert post['draft'] == 0
        assert post['media_path'] == 'existing-cover.jpg'
        assert post['media_type'] == 'image'


def test_other_account_cannot_open_or_change_a_published_post(client):
    signup(client, 'firstcreator')
    post_id = create_post(client, 'Do not modify this post')

    client.post('/logout', follow_redirects=True)
    signup(client, 'secondcreator')

    assert client.get(f'/post/{post_id}/edit').status_code == 404
    assert client.post('/create-post', data={
        'post_id': str(post_id),
        'caption': 'Attempted takeover',
        'privacy': 'public',
        'post_action': 'publish',
    }).status_code == 404

    with app.app_context():
        post = get_db().execute(
            'SELECT caption, draft FROM posts WHERE id = ?', (post_id,)
        ).fetchone()
        assert post['caption'] == 'Do not modify this post'
        assert post['draft'] == 0
