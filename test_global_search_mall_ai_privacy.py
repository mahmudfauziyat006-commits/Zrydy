import pytest

from app import (
    LEGAL_PRIVACY_VERSION,
    LEGAL_TERMS_VERSION,
    app,
    get_db,
    get_feed_posts,
    init_db,
)


@pytest.fixture
def client(tmp_path):
    app.config['TESTING'] = True
    app.config['DATABASE'] = str(tmp_path / 'search-privacy.db')
    app.config['SECRET_KEY'] = 'test-only-zrydy-secret'
    init_db()
    with app.test_client() as test_client:
        yield test_client


def _user(username, privacy='public', suspended=0):
    db = get_db()
    cursor = db.execute(
        '''INSERT INTO users
           (full_name, username, email, password_hash, bio, profile_picture,
            is_admin, privacy_default, is_suspended)
           VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?)''',
        (username.title(), username, username + '@example.test', 'test-hash',
         'Bio for ' + username, '', privacy, suspended),
    )
    db.commit()
    return cursor.lastrowid


def _post(user_id, caption, privacy='public', draft=0):
    db = get_db()
    cursor = db.execute(
        '''INSERT INTO posts (user_id, caption, media_path, media_type, draft, privacy)
           VALUES (?, ?, '', '', ?, ?)''',
        (user_id, caption, draft, privacy),
    )
    db.commit()
    return cursor.lastrowid


def _login_as(client, user_id, username='viewer'):
    with client.session_transaction() as session:
        session['user_id'] = user_id
        session['username'] = username


def test_global_search_returns_people_and_only_authorised_posts(client):
    with app.app_context():
        viewer = _user('viewer')
        public_user = _user('publicmaker')
        private_user = _user('privatecreator', privacy='private')
        blocked_user = _user('blockedmaker')
        _post(public_user, 'public search phrase')
        _post(public_user, 'followers search phrase', privacy='followers')
        _post(public_user, 'private search phrase', privacy='private')
        _post(private_user, 'private profile public search phrase')
        _post(blocked_user, 'blocked search phrase')
        db = get_db()
        db.execute(
            'INSERT INTO blocks (blocker_id, blocked_id) VALUES (?, ?)',
            (viewer, blocked_user),
        )
        db.commit()

    _login_as(client, viewer)
    response = client.get('/search?q=search+phrase')
    assert response.status_code == 200
    assert b'public search phrase' in response.data
    assert b'followers search phrase' not in response.data
    assert b'private search phrase' not in response.data
    assert b'private profile public search phrase' not in response.data
    assert b'blocked search phrase' not in response.data
    assert b'publicmaker' in response.data
    assert b'privatecreator' not in response.data
    assert b'blockedmaker' not in response.data


def test_feed_and_profile_respect_private_post_audiences(client):
    with app.app_context():
        viewer = _user('viewer')
        author = _user('author')
        private_author = _user('privateauthor', privacy='private')
        _post(author, 'visible public feed post')
        _post(author, 'hidden followers feed post', privacy='followers')
        _post(author, 'hidden private feed post', privacy='private')
        _post(private_author, 'hidden private account post')
        author_id = get_db().execute('SELECT id FROM users WHERE username=?', ('author',)).fetchone()['id']
        private_author_id = get_db().execute('SELECT id FROM users WHERE username=?', ('privateauthor',)).fetchone()['id']
    _login_as(client, viewer)

    with app.test_request_context('/dashboard'):
        from flask import session
        session['user_id'] = viewer
        posts, _ = get_feed_posts('', 'for_you')
        captions = {post['caption'] for post in posts}
    assert 'visible public feed post' in captions
    assert 'hidden followers feed post' not in captions
    assert 'hidden private feed post' not in captions
    assert 'hidden private account post' not in captions

    assert client.get(f'/profile/{private_author_id}').status_code == 404
    assert client.get(f'/profile/{author_id}').status_code == 200

    with app.app_context():
        db = get_db()
        db.execute('INSERT INTO follows (follower_id, followed_id) VALUES (?, ?)', (viewer, author_id))
        db.execute('INSERT INTO follows (follower_id, followed_id) VALUES (?, ?)', (viewer, private_author_id))
        db.commit()
    assert client.get(f'/profile/{private_author_id}').status_code == 200
    response = client.get('/search?q=hidden+followers+feed+post')
    assert response.status_code == 200
    assert b'hidden followers feed post' in response.data


def test_mall_ai_routes_common_requests_and_falls_back_to_search(client):
    client.get('/login')
    with client.session_transaction() as session:
        token = session.get('_csrf_token')
    response = client.post(
        '/mall-ai/resolve',
        json={'query': 'open my messages'},
        headers={'X-CSRFToken': token or ''},
    )
    assert response.status_code == 200
    assert response.get_json()['url'].endswith('/messages')
    assert response.get_json()['label'] == 'Messages'

    response = client.post(
        '/mall-ai/resolve',
        json={'query': 'find photographers in Lagos'},
        headers={'X-CSRFToken': token or ''},
    )
    assert response.status_code == 200
    assert '/search?q=photographers' in response.get_json()['url']


def test_terms_and_privacy_pages_are_real_policy_documents(client):
    terms = client.get('/terms')
    privacy = client.get('/privacy')
    assert terms.status_code == 200
    assert privacy.status_code == 200
    assert b'Terms and Conditions' in terms.data
    assert b'Privacy Policy' in privacy.data
    assert b'password hash' in privacy.data.lower()
    assert b'Mall AI' in privacy.data


def test_signup_requires_and_records_current_policy_acceptance(client):
    previous_testing = app.config['TESTING']
    app.config['TESTING'] = False
    try:
        client.get('/')
        with client.session_transaction() as session:
            token = session.get('_csrf_token')
        data = {
            'full_name': 'Policy User',
            'username': 'policyuser',
            'email': 'policyuser@example.test',
            'password': 'StrongPass123',
            'confirm_password': 'StrongPass123',
        }
        rejected = client.post(
            '/signup',
            data={**data, 'csrf_token': token},
            follow_redirects=False,
        )
        assert rejected.status_code == 400

        accepted = client.post(
            '/signup',
            data={**data, 'accept_terms': 'yes', 'csrf_token': token},
            follow_redirects=False,
        )
        assert accepted.status_code == 302
        with app.app_context():
            row = get_db().execute(
                '''SELECT terms_version, privacy_version, accepted_at
                   FROM user_legal_acceptances
                   WHERE user_id = (SELECT id FROM users WHERE username = ?)''',
                ('policyuser',),
            ).fetchone()
        assert row is not None
        assert row['terms_version'] == LEGAL_TERMS_VERSION
        assert row['privacy_version'] == LEGAL_PRIVACY_VERSION
        assert row['accepted_at'] is not None

        with app.app_context():
            get_db().execute(
                "UPDATE user_legal_acceptances SET terms_version = 'older-version' WHERE user_id = (SELECT id FROM users WHERE username = ?)",
                ('policyuser',),
            )
            get_db().commit()
        redirect = client.get('/dashboard', follow_redirects=False)
        assert redirect.status_code == 302
        assert redirect.headers['Location'].endswith('/legal/accept')
        accept_page = client.get('/legal/accept')
        assert accept_page.status_code == 200

        with client.session_transaction() as session:
            token = session.get('_csrf_token')
        reaccepted = client.post(
            '/legal/accept',
            data={'accept_terms': 'yes', 'csrf_token': token},
            follow_redirects=False,
        )
        assert reaccepted.status_code == 302
        assert reaccepted.headers['Location'].endswith('/dashboard')
    finally:
        app.config['TESTING'] = previous_testing
