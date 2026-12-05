import io
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine

from app import app, init_db


@pytest.fixture
def client(tmp_path):
    app.config['TESTING'] = True
    app.config['DATABASE'] = str(tmp_path / 'create-workflows.db')
    threshold = app.config['VERIFIED_INSIGHT_THRESHOLD']
    app.config['VERIFIED_INSIGHT_THRESHOLD'] = 2
    init_db()
    with app.test_client() as test_client:
        yield test_client
    app.config['VERIFIED_INSIGHT_THRESHOLD'] = threshold


def signup(client, username):
    return client.post('/signup', data={
        'full_name': username.title(),
        'username': username,
        'email': f'{username}@example.com',
        'password': 'secure-password-2026',
        'confirm_password': 'secure-password-2026',
    }, follow_redirects=True)


def category_id(slug='personal'):
    from app import get_db

    with app.app_context():
        return get_db().execute(
            'SELECT id FROM categories WHERE slug = ?', (slug,)
        ).fetchone()['id']


def publish_text(client, content, categories=None, **extra):
    return client.post('/create-post', data={
        'content': content,
        'post_type': 'text',
        'categories': [str(value) for value in (categories or [category_id()])],
        **extra,
    }, follow_redirects=True)


def test_publish_requires_a_category_and_research_source(client):
    signup(client, 'author')
    client.post('/create-post', data={
        'content': 'Uncategorized post',
        'post_type': 'text',
    }, follow_redirects=True)
    client.post('/create-post', data={
        'content': 'Research without a citation',
        'post_type': 'text',
        'categories': [str(category_id('research'))],
    }, follow_redirects=True)

    from app import get_db
    with app.app_context():
        assert get_db().execute('SELECT COUNT(*) FROM posts').fetchone()[0] == 0


def test_post_types_and_limits_are_rejected_server_side(client):
    signup(client, 'validator')
    for data in (
        {
            'content': 'Unsupported type',
            'post_type': 'audio',
            'categories': [str(category_id())],
        },
        {
            'content': 'x' * 5001,
            'post_type': 'text',
            'categories': [str(category_id())],
        },
        {
            'content': 'Invalid category',
            'post_type': 'text',
            'categories': ['999999'],
        },
    ):
        client.post('/create-post', data=data)

    from app import get_db
    with app.app_context():
        assert get_db().execute('SELECT COUNT(*) FROM posts').fetchone()[0] == 0


def test_link_posts_require_and_store_a_safe_https_url(client):
    signup(client, 'linkcreator')
    response = client.post('/create-post', data={
        'content': 'https://example.com/research',
        'post_type': 'link',
        'categories': [str(category_id())],
    }, follow_redirects=True)
    assert response.status_code == 200
    from app import get_db
    with app.app_context():
        post = get_db().execute('SELECT * FROM posts').fetchone()
        assert post['post_type'] == 'link'
        assert post['external_link'] == 'https://example.com/research'


def test_research_source_and_text_sanitization_are_saved(client):
    signup(client, 'researcher')
    research_id = category_id('research')
    content = '  Useful <script>alert(1)</script>\x00 finding  '
    response = client.post('/create-post', data={
        'content': content,
        'post_type': 'text',
        'categories': [str(research_id)],
        'source_citation': 'A peer-reviewed study, 2025',
    }, follow_redirects=True)

    assert response.status_code == 200
    assert b'&lt;script&gt;alert(1)&lt;/script&gt;' in response.data
    from app import get_db
    with app.app_context():
        post = get_db().execute('SELECT * FROM posts').fetchone()
        assert post['caption'] == 'Useful <script>alert(1)</script> finding'
        assert post['source_citation'] == 'A peer-reviewed study, 2025'
        assert post['draft'] == 0


@pytest.mark.parametrize(
    'post_type,content,filename,payload',
    [
        ('link', 'javascript:alert(1)', None, None),
        ('image', 'Picture', 'bad.jpg', b'not an image'),
        ('video', 'Clip', 'picture.jpg', b'\xff\xd8\xff\xe0wrong type'),
    ],
)
def test_post_media_and_link_inputs_are_validated(
    client, post_type, content, filename, payload
):
    signup(client, 'creator')
    data = {
        'content': content,
        'post_type': post_type,
        'categories': [str(category_id())],
    }
    if filename:
        data['media'] = (io.BytesIO(payload), filename)
    client.post('/create-post', data=data, content_type='multipart/form-data')

    from app import get_db
    with app.app_context():
        assert get_db().execute('SELECT COUNT(*) FROM posts').fetchone()[0] == 0


def test_draft_can_be_incomplete_and_is_not_in_the_feed(client):
    signup(client, 'drafter')
    response = client.post('/create-post', data={
        'content': '',
        'post_type': 'text',
        'action': 'draft',
    }, follow_redirects=True)
    assert response.status_code == 200
    assert b'Your drafts' in response.data

    from app import get_db
    with app.app_context():
        draft = get_db().execute('SELECT * FROM posts').fetchone()
        assert draft['draft'] == 1
        assert get_db().execute(
            'SELECT COUNT(*) FROM post_categories WHERE post_id = ?', (draft['id'],)
        ).fetchone()[0] == 0
    assert b'Untitled text draft' not in client.get('/dashboard?feed=digest').data
    assert client.get(f"/create-post?draft={draft['id']}").status_code == 200


def test_study_group_posts_require_membership_and_stay_group_scoped(client):
    signup(client, 'groupowner')
    client.post('/groups/create', data={'name': 'Study Circle'}, follow_redirects=True)
    from app import get_db
    with app.app_context():
        group_id = get_db().execute(
            "SELECT id FROM groups WHERE name = 'Study Circle'"
        ).fetchone()['id']

    client.post('/create-post', data={
        'content': 'Forged group post',
        'post_type': 'text',
        'categories': [str(category_id())],
        'post_to': 'study_group',
        'group_id': str(group_id + 100),
    }, follow_redirects=True)
    with app.app_context():
        assert get_db().execute('SELECT COUNT(*) FROM posts').fetchone()[0] == 0

    publish_text(
        client,
        'Members-only study note',
        post_to='study_group',
        group_id=str(group_id),
    )
    client.post('/logout')
    signup(client, 'outsider')
    assert b'Members-only study note' not in client.get('/dashboard?feed=digest').data
    assert 'Members-only study note' not in client.get('/copilot/catch-up').json['summary']
    assert b'Members-only study note' not in client.get('/profile/1').data


def test_help_posts_validate_fields_and_appear_on_help_board(client):
    signup(client, 'helper')
    invalid = client.post('/create-help', data={
        'request_type': 'mentor',
        'skill_category_id': str(category_id()),
        'description': 'I can help with this',
        'time_estimate': '30 minutes',
        'location_mode': 'remote',
        'urgency': 'normal',
    }, follow_redirects=True)
    assert b'Choose whether you are offering or requesting help.' in invalid.data

    response = client.post('/create-help', data={
        'request_type': 'offer',
        'skill_category_id': str(category_id()),
        'description': 'I can review your Python project and explain the next steps.',
        'time_estimate': '30 minutes',
        'location_mode': 'remote',
        'urgency': 'normal',
    }, follow_redirects=True)
    assert response.status_code == 200
    assert b'I can review your Python project' in response.data

    from app import get_db
    with app.app_context():
        help_post = get_db().execute('SELECT * FROM help_posts').fetchone()
        assert help_post['request_type'] == 'offer'
        assert help_post['location_mode'] == 'remote'


def test_help_board_rejects_invalid_fields(client):
        signup(client, 'helpvalidator')
        valid = {
            'request_type': 'request',
            'skill_category_id': str(category_id()),
            'description': 'I need help understanding a small project.',
            'time_estimate': '45 minutes',
            'location_mode': 'remote',
            'urgency': 'normal',
        }
        invalid_cases = (
            {'skill_category_id': '999999'},
            {'description': 'Too short'},
            {'time_estimate': ''},
            {'location_mode': 'virtual'},
            {'urgency': 'immediate'},
        )
        for changes in invalid_cases:
            client.post('/create-help', data={**valid, **changes})

        from app import get_db
        with app.app_context():
            assert get_db().execute('SELECT COUNT(*) FROM help_posts').fetchone()[0] == 0


def test_replies_are_threaded_and_helpful_marks_use_trusted_threshold(client):
    signup(client, 'insightauthor')
    publish_text(client, 'A useful insight')
    from app import get_db
    with app.app_context():
        db = get_db()
        post_id = db.execute('SELECT id FROM posts').fetchone()['id']
        author_id = db.execute('SELECT user_id FROM posts WHERE id = ?', (post_id,)).fetchone()['user_id']
    client.post(f'/post/{post_id}/comment', data={'comment': 'A root comment'})
    with app.app_context():
        root_id = get_db().execute('SELECT id FROM comments').fetchone()['id']

    client.post(f'/post/{post_id}/comment', data={
        'comment': 'A threaded reply',
        'parent_comment_id': str(root_id),
    })
    with app.app_context():
        reply = get_db().execute(
            'SELECT parent_comment_id FROM comments WHERE body = ?',
            ('A threaded reply',),
        ).fetchone()
        assert reply['parent_comment_id'] == root_id

    publish_text(client, 'A different post')
    with app.app_context():
        second_post_id = get_db().execute(
            "SELECT id FROM posts WHERE caption = 'A different post'"
        ).fetchone()['id']
        comment_count = get_db().execute('SELECT COUNT(*) FROM comments').fetchone()[0]
    client.post(f'/post/{second_post_id}/comment', data={
        'comment': 'A reply to the wrong post',
        'parent_comment_id': str(root_id),
    })
    with app.app_context():
        assert get_db().execute('SELECT COUNT(*) FROM comments').fetchone()[0] == comment_count

    client.post('/logout')
    signup(client, 'trustedone')
    with app.app_context():
        db = get_db()
        trusted_id = db.execute(
            "SELECT id FROM users WHERE username = 'trustedone'"
        ).fetchone()['id']
        db.execute(
            'INSERT INTO follows (follower_id, followed_id) VALUES (?, ?)',
            (trusted_id, author_id),
        )
        db.commit()
    first_mark = client.post(
        f'/post/{post_id}/helpful', headers={'X-Requested-With': 'fetch'}
    )
    assert first_mark.json == {
        'helpful': True,
        'trustedCount': 1,
        'verifiedInsight': False,
    }
    comment_mark = client.post(
        f'/comment/{root_id}/helpful', headers={'X-Requested-With': 'fetch'}
    )
    assert comment_mark.json['helpful'] is True
    assert comment_mark.json['helpfulCount'] == 1

    client.post('/logout')
    signup(client, 'trustedtwo')
    with app.app_context():
        db = get_db()
        trusted_id = db.execute(
            "SELECT id FROM users WHERE username = 'trustedtwo'"
        ).fetchone()['id']
        db.execute(
            'INSERT INTO follows (follower_id, followed_id) VALUES (?, ?)',
            (trusted_id, author_id),
        )
        db.commit()
    second_mark = client.post(
        f'/post/{post_id}/helpful', headers={'X-Requested-With': 'fetch'}
    )
    assert second_mark.json['verifiedInsight'] is True
    assert b'Verified insight' in client.get('/dashboard?feed=digest').data


def test_create_flow_migration_backfills_personal_and_rolls_back_reversibly(tmp_path):
    migration_path = (
        Path(app.root_path) / 'zrydy' / 'migrations' / 'versions'
        / '20261201_05_create_flows.py'
    )
    spec = spec_from_file_location('create_flows_migration', migration_path)
    migration = module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = create_engine(f"sqlite:///{tmp_path / 'create-flow-migration.db'}")

    with engine.begin() as connection:
        connection.exec_driver_sql(
            'CREATE TABLE users (id INTEGER PRIMARY KEY, full_name TEXT, username TEXT, email TEXT)'
        )
        connection.exec_driver_sql(
            'CREATE TABLE groups (id INTEGER PRIMARY KEY, name TEXT, owner_id INTEGER)'
        )
        connection.exec_driver_sql(
            'CREATE TABLE categories (id INTEGER PRIMARY KEY, name TEXT UNIQUE, slug TEXT UNIQUE)'
        )
        connection.exec_driver_sql(
            'CREATE TABLE posts (id INTEGER PRIMARY KEY, user_id INTEGER, caption TEXT, '
            'media_type TEXT, external_link TEXT, created_at TIMESTAMP)'
        )
        connection.exec_driver_sql(
            'CREATE TABLE post_categories (post_id INTEGER, category_id INTEGER, '
            'PRIMARY KEY(post_id, category_id))'
        )
        connection.exec_driver_sql(
            'CREATE TABLE comments (id INTEGER PRIMARY KEY, post_id INTEGER, '
            'parent_id INTEGER, parent_comment_id INTEGER)'
        )
        connection.exec_driver_sql(
            "INSERT INTO users (id, username, email) VALUES (9, 'existing', 'existing@example.com')"
        )
        connection.exec_driver_sql(
            "INSERT INTO categories (id, name, slug) VALUES (1, 'Science', 'science')"
        )
        connection.exec_driver_sql(
            "INSERT INTO posts (id, user_id, caption, media_type, external_link) "
            "VALUES (5, 9, 'Existing link', 'text', 'https://example.com')"
        )
        connection.exec_driver_sql(
            "INSERT INTO posts (id, user_id, caption, media_type, external_link) "
            "VALUES (6, 9, 'Existing categorized post', 'image', '')"
        )
        connection.exec_driver_sql(
            'INSERT INTO post_categories (post_id, category_id) VALUES (6, 1)'
        )
        connection.exec_driver_sql(
            'INSERT INTO comments (id, post_id, parent_id) VALUES (7, 5, 3)'
        )

        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
        columns = {
            column[1] for column in connection.exec_driver_sql('PRAGMA table_info(posts)')
        }
        assert {'source_citation', 'post_type', 'group_id', 'draft'} <= columns
        assert connection.exec_driver_sql(
            "SELECT post_type FROM posts WHERE id = 5"
        ).fetchone()[0] == 'link'
        personal_id = connection.exec_driver_sql(
            "SELECT id FROM categories WHERE slug = 'personal'"
        ).fetchone()[0]
        assert connection.exec_driver_sql(
            'SELECT COUNT(*) FROM post_categories WHERE category_id = ?',
            (personal_id,),
        ).fetchone()[0] == 2
        assert connection.exec_driver_sql(
            'SELECT parent_comment_id FROM comments WHERE id = 7'
        ).fetchone()[0] == 3
        assert {'help_posts', 'post_helpful_marks'} <= {
            row[0] for row in connection.exec_driver_sql(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }

        with Operations.context(MigrationContext.configure(connection)):
            migration.downgrade()
        columns = {
            column[1] for column in connection.exec_driver_sql('PRAGMA table_info(posts)')
        }
        assert not {'source_citation', 'post_type', 'group_id', 'draft'} & columns
        assert connection.exec_driver_sql('SELECT id FROM users').fetchone()[0] == 9
        assert connection.exec_driver_sql(
            'SELECT caption FROM posts WHERE id = 5'
        ).fetchone()[0] == 'Existing link'
        assert connection.exec_driver_sql(
            'SELECT COUNT(*) FROM post_categories WHERE category_id = ?',
            (personal_id,),
        ).fetchone()[0] == 2
