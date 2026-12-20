from pathlib import Path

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
        DATABASE=str(tmp_path / 'creator-analytics.db'),
        DATABASE_URL='',
        SECRET_KEY='creator-analytics-test-secret',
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


def create_post(client, username, caption, action='publish'):
    response = client.post('/create-post', data={
        'caption': caption,
        'privacy': 'public',
        'post_action': action,
    }, follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        return get_db().execute(
            '''SELECT id FROM posts
               WHERE user_id = (SELECT id FROM users WHERE username = ?)
               ORDER BY id DESC LIMIT 1''',
            (username,),
        ).fetchone()['id']


def test_login_has_full_width_password_field_and_working_reveal_control():
    response = app.test_client().get('/login')
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert 'id="password" name="password" type="password"' in html or (
        'type="password" id="password" name="password"' in html
    )
    assert 'data-password-toggle="password"' in html
    assert 'password-visibility-help' in html

    stylesheet = Path('static/zrydy-futuristic.css').read_text(encoding='utf-8')
    script = Path('static/theme.js').read_text(encoding='utf-8')
    assert 'width:min(560px,100%)' in stylesheet
    assert 'padding:14px 94px 14px 16px' in stylesheet
    assert "input.type = show ? 'text' : 'password'" in script


def test_creator_analytics_counts_only_owner_published_post_engagement(client):
    signup(client, 'creator')
    published_id = create_post(client, 'creator', 'My published creator post')
    draft_id = create_post(client, 'creator', 'My private draft', action='draft')

    client.post('/logout', follow_redirects=True)
    signup(client, 'viewer')
    viewer_post_id = create_post(client, 'viewer', 'Another account post')

    with app.app_context():
        db = get_db()
        creator_id = db.execute(
            "SELECT id FROM users WHERE username = 'creator'"
        ).fetchone()['id']
        viewer_id = db.execute(
            "SELECT id FROM users WHERE username = 'viewer'"
        ).fetchone()['id']

        # The creator's published post gets one of each supported interaction.
        db.execute('INSERT INTO likes (user_id, post_id) VALUES (?, ?)', (viewer_id, published_id))
        db.execute(
            'INSERT INTO comments (post_id, user_id, body) VALUES (?, ?, ?)',
            (published_id, viewer_id, 'Helpful comment'),
        )
        db.execute('INSERT INTO reposts (user_id, post_id) VALUES (?, ?)', (viewer_id, published_id))

        # Draft engagement is excluded from creator analytics.
        db.execute('INSERT INTO likes (user_id, post_id) VALUES (?, ?)', (viewer_id, draft_id))
        db.execute(
            'INSERT INTO comments (post_id, user_id, body) VALUES (?, ?, ?)',
            (draft_id, viewer_id, 'Draft comment'),
        )
        db.execute('INSERT INTO reposts (user_id, post_id) VALUES (?, ?)', (viewer_id, draft_id))

        # Interactions on somebody else's post must not enter the creator's totals.
        db.execute('INSERT INTO likes (user_id, post_id) VALUES (?, ?)', (creator_id, viewer_post_id))
        db.execute(
            'INSERT INTO comments (post_id, user_id, body) VALUES (?, ?, ?)',
            (viewer_post_id, creator_id, 'Other account comment'),
        )
        db.execute('INSERT INTO reposts (user_id, post_id) VALUES (?, ?)', (creator_id, viewer_post_id))
        db.commit()

    client.post('/logout', follow_redirects=True)
    client.post('/login', data={
        'username': 'creator',
        'password': 'secure-password-2026',
    }, follow_redirects=True)

    response = client.get('/me?section=analytics')
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert 'Creator analytics' in html
    assert 'My published creator post' in html
    assert 'Views and impressions are not included' in html
    assert 'Another account post' not in html
    assert 'My private draft' not in html
    assert 'data-metric="engagement"><span>Total interactions</span><strong>3</strong>' in html
    assert 'data-metric="likes"><span>Likes</span><strong>1</strong>' in html
    assert 'data-metric="comments"><span>Comments</span><strong>1</strong>' in html
    assert 'data-metric="reposts"><span>Reposts</span><strong>1</strong>' in html
