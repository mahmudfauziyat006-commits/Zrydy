import pytest
import re
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

from app import app, init_db
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine


@pytest.fixture
def client(tmp_path):
    app.config['TESTING'] = True
    app.config['DATABASE'] = str(tmp_path / 'zrydy.db')
    app.config['SECRET_KEY'] = 'test-secret-key'
    init_db()
    with app.test_client() as test_client:
        yield test_client


def login(client, username='zrydyuser'):
    client.post('/signup', data={
        'full_name': 'Zrydy User',
        'username': username,
        'email': f'{username}@example.com',
        'password': 'secure-password-2026',
        'confirm_password': 'secure-password-2026',
    }, follow_redirects=True)


def create_digest_data(posts, category_ids=()):
    from app import get_db

    db = get_db()
    author_ids = []
    for index in range(2):
        cursor = db.execute(
            '''INSERT INTO users (full_name, username, email, password_hash)
               VALUES (?, ?, ?, ?)''',
            (f'Feed Author {index}', f'feed_author_{index}', f'feed{index}@example.com', 'unused'),
        )
        author_ids.append(cursor.lastrowid)
    for caption, created_at, author_index, category_index in posts:
        cursor = db.execute(
            '''INSERT INTO posts (user_id, caption, privacy, created_at)
               VALUES (?, ?, 'public', ?)''',
            (author_ids[author_index], caption, created_at),
        )
        post_id = cursor.lastrowid
        if category_index is not None:
            db.execute(
                'INSERT INTO post_categories (post_id, category_id) VALUES (?, ?)',
                (post_id, category_ids[category_index]),
            )
    db.commit()
    return author_ids


def rendered_post_ids(response):
    return [int(value) for value in re.findall(
        rb'<article class="post-card card zrydy-post-card" data-post-id="(\d+)"',
        response.data,
    )]


def test_daily_digest_migration_is_reversible_and_preserves_users(tmp_path):
    migration_path = Path(app.root_path) / 'zrydy' / 'migrations' / 'versions' / '20261130_04_daily_digest.py'
    spec = spec_from_file_location('daily_digest_migration', migration_path)
    migration = module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = create_engine(f"sqlite:///{tmp_path / 'digest-migration.db'}")
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE users (id INTEGER PRIMARY KEY, feed_mode VARCHAR(32) NOT NULL DEFAULT 'digest')"
        )
        connection.exec_driver_sql(
            'CREATE TABLE posts (id INTEGER PRIMARY KEY, user_id INTEGER, created_at TIMESTAMP)'
        )
        connection.exec_driver_sql(
            'CREATE TABLE post_categories (post_id INTEGER, category_id INTEGER)'
        )
        connection.exec_driver_sql(
            'CREATE TABLE helpful_marks (comment_id INTEGER, user_id INTEGER)'
        )
        connection.exec_driver_sql(
            'CREATE TABLE comments (id INTEGER PRIMARY KEY, post_id INTEGER, created_at TIMESTAMP)'
        )
        connection.exec_driver_sql("INSERT INTO users (id, feed_mode) VALUES (17, 'digest')")

        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
        columns = {column[1]: column for column in connection.exec_driver_sql('PRAGMA table_info(users)')}
        indexes = {
            row[0] for row in connection.exec_driver_sql(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
            )
        }
        assert {'skills', 'languages'} <= columns.keys()
        assert columns['feed_mode'][4].strip("'") == 'recommended'
        assert {
            'ix_posts_created_at_id', 'ix_posts_user_created_at_id',
            'ix_post_categories_category_post', 'ix_helpful_marks_comment_user',
            'ix_comments_post_created_at_id',
        } <= indexes

        with Operations.context(MigrationContext.configure(connection)):
            migration.downgrade()
        columns = {column[1]: column for column in connection.exec_driver_sql('PRAGMA table_info(users)')}
        assert 'skills' not in columns and 'languages' not in columns
        assert columns['feed_mode'][4].strip("'") == 'digest'
        assert connection.exec_driver_sql('SELECT id FROM users').fetchone()[0] == 17


@pytest.mark.parametrize('feed', [
    'live_radar',
    'inner_circle',
    'living_drops',
    'following',
    'chronos',
    'saved',
])
def test_legacy_feed_bookmarks_redirect_to_digest(client, feed):
    response = client.get(f'/dashboard?feed={feed}')
    assert response.status_code == 302
    assert response.headers['Location'].endswith('/dashboard?feed=digest')


def test_chronological_digest_is_strictly_newest_first(client):
    login(client)
    with app.app_context():
        from app import get_db
        db = get_db()
        viewer_id = db.execute('SELECT id FROM users WHERE username = ?', ('zrydyuser',)).fetchone()['id']
        authors = create_digest_data([
            ('Older', '2025-01-01 09:00:00', 0, None),
            ('Newest', '2025-01-01 11:00:00', 1, None),
            ('Middle', '2025-01-01 10:00:00', 0, None),
        ])
        for author_id in authors:
            db.execute('INSERT INTO follows (follower_id, followed_id) VALUES (?, ?)', (viewer_id, author_id))
        db.execute("UPDATE users SET feed_mode = 'chronological' WHERE id = ?", (viewer_id,))
        expected = [row['id'] for row in db.execute(
            'SELECT id FROM posts ORDER BY created_at DESC, id DESC'
        ).fetchall()]
        db.commit()

    response = client.get('/dashboard?feed=digest')
    assert response.status_code == 200
    assert rendered_post_ids(response) == expected


def test_my_categories_digest_excludes_unfollowed_categories(client):
    login(client)
    with app.app_context():
        from app import get_db
        db = get_db()
        viewer_id = db.execute('SELECT id FROM users WHERE username = ?', ('zrydyuser',)).fetchone()['id']
        categories = db.execute('SELECT id, slug FROM categories ORDER BY id LIMIT 2').fetchall()
        category_ids = {row['slug']: row['id'] for row in categories}
        followed_slug, unfollowed_slug = category_ids.keys()
        db.execute(
            'INSERT INTO followed_categories (user_id, category_id) VALUES (?, ?)',
            (viewer_id, category_ids[followed_slug]),
        )
        db.execute("UPDATE users SET feed_mode = 'my_categories' WHERE id = ?", (viewer_id,))
        create_digest_data([
            ('Only followed topic', '2025-01-01 09:00:00', 0, 0),
            ('Unfollowed topic', '2025-01-01 10:00:00', 1, 1),
        ], [category_ids[followed_slug], category_ids[unfollowed_slug]])
        post_ids = {
            row['caption']: row['id'] for row in db.execute(
                "SELECT id, caption FROM posts WHERE caption IN ('Only followed topic', 'Unfollowed topic')"
            ).fetchall()
        }

    response = client.get('/dashboard?feed=digest')
    assert response.status_code == 200
    assert rendered_post_ids(response) == [post_ids['Only followed topic']]


def test_digest_mode_and_category_follow_preferences_persist(client):
    login(client)
    with app.app_context():
        from app import get_db
        db = get_db()
        user_id = db.execute('SELECT id FROM users WHERE username = ?', ('zrydyuser',)).fetchone()['id']
        category_id = db.execute('SELECT id FROM categories ORDER BY id LIMIT 1').fetchone()['id']

    mode_response = client.post('/dashboard/feed-mode', data={'feed_mode': 'chronological'})
    assert mode_response.status_code == 302
    category_response = client.post(f'/categories/{category_id}/follow', data={'page': '1'})
    assert category_response.status_code == 302

    with app.app_context():
        from app import get_db
        db = get_db()
        user = db.execute('SELECT feed_mode FROM users WHERE id = ?', (user_id,)).fetchone()
        followed = db.execute(
            'SELECT 1 FROM followed_categories WHERE user_id = ? AND category_id = ?',
            (user_id, category_id),
        ).fetchone()
        assert user['feed_mode'] == 'chronological'
        assert followed is not None


def test_recommended_digest_uses_explainable_signals_not_engagement_counts(client):
    login(client)
    with app.app_context():
        from app import get_db
        db = get_db()
        viewer_id = db.execute('SELECT id FROM users WHERE username = ?', ('zrydyuser',)).fetchone()['id']
        categories = db.execute(
            "SELECT id, slug FROM categories WHERE slug IN ('arts', 'technology') ORDER BY slug"
        ).fetchall()
        category_ids = {row['slug']: row['id'] for row in categories}
        authors = create_digest_data([
            ('Popular but unrelated', '2025-01-01 11:00:00', 0, 1),
            ('Illustration in English', '2025-01-01 09:00:00', 1, 0),
        ], [category_ids['technology'], category_ids['arts']])
        posts = {
            row['caption']: row['id'] for row in db.execute(
                "SELECT id, caption FROM posts WHERE caption IN ('Popular but unrelated', 'Illustration in English')"
            ).fetchall()
        }
        db.execute(
            'INSERT INTO followed_categories (user_id, category_id) VALUES (?, ?)',
            (viewer_id, category_ids['arts']),
        )
        db.execute(
            "UPDATE users SET feed_mode = 'recommended', skills = 'illustration', languages = 'English' WHERE id = ?",
            (viewer_id,),
        )
        db.executemany(
            'INSERT INTO likes (user_id, post_id) VALUES (?, ?)',
            [(1000 + index, posts['Popular but unrelated']) for index in range(10)],
        )
        for index in range(10):
            db.execute(
                'INSERT INTO comments (post_id, user_id, body) VALUES (?, ?, ?)',
                (posts['Popular but unrelated'], authors[0], f'Reply {index}'),
            )
        helpful_comment = db.execute(
            'INSERT INTO comments (post_id, user_id, body) VALUES (?, ?, ?)',
            (posts['Illustration in English'], authors[1], 'A useful contribution'),
        ).lastrowid
        db.execute(
            'INSERT INTO helpful_marks (user_id, comment_id) VALUES (?, ?)',
            (viewer_id, helpful_comment),
        )
        db.commit()

    response = client.get('/dashboard?feed=digest')
    assert response.status_code == 200
    assert rendered_post_ids(response)[:2] == [
        posts['Illustration in English'],
        posts['Popular but unrelated'],
    ]
    assert b'Your categories' in response.data
    assert b'Matches your profile' in response.data
    assert b'Marked helpful' in response.data


def test_digest_paginates_twenty_posts_and_finishes_calmly(client):
    login(client)
    with app.app_context():
        from app import get_db
        db = get_db()
        viewer_id = db.execute('SELECT id FROM users WHERE username = ?', ('zrydyuser',)).fetchone()['id']
        authors = create_digest_data([
            (f'Pagination post {index}', f'2025-01-01 09:{index:02d}:00', 0, None)
            for index in range(21)
        ])
        db.execute('INSERT INTO follows (follower_id, followed_id) VALUES (?, ?)', (viewer_id, authors[0]))
        db.execute("UPDATE users SET feed_mode = 'chronological' WHERE id = ?", (viewer_id,))
        db.commit()

    first_page = client.get('/dashboard?feed=digest')
    assert first_page.status_code == 200
    assert len(rendered_post_ids(first_page)) == 20
    assert b'Next 20 posts' in first_page.data

    second_page = client.get('/dashboard?feed=digest&page=2')
    assert second_page.status_code == 200
    assert len(rendered_post_ids(second_page)) == 1
    assert b"You're all caught up" in second_page.data


def test_profile_presence_privacy_and_quiet_mode(client):
    login(client)
    response = client.post('/profile', data={
        'full_name': 'Zrydy User',
        'username': 'zrydyuser',
        'email': 'zrydyuser@example.com',
        'bio': 'Building with intention',
        'phone': '+2348000000000',
        'interests': 'Design, music',
        'skills': 'Illustration',
        'languages': 'English',
        'links': 'https://example.com/zrydy',
        'presence_state': 'Open to Link',
        'privacy_default': 'circle',
        'notification_preferences': 'essential',
        'quiet_mode': 'on',
    }, follow_redirects=True)

    assert response.status_code == 200
    assert b'Profile updated' in response.data

    with app.app_context():
        from app import get_db
        user = get_db().execute('SELECT * FROM users WHERE username = ?', ('zrydyuser',)).fetchone()
        assert user['presence_state'] == 'Open to Link'
        assert user['privacy_default'] == 'circle'
        assert user['quiet_mode'] == 1
        assert user['skills'] == 'Illustration'
        assert user['languages'] == 'English'


def test_pulse_can_be_published_and_opened(client):
    login(client)
    response = client.post('/pulses', data={
        'body': 'Looking for a design collaborator',
        'topic': 'Design',
        'zone': 'Lagos',
        'duration': '2',
    }, follow_redirects=True)

    assert response.status_code == 200
    assert b'Looking for a design collaborator' in response.data



def test_notifications_render_and_chat_css_has_theme_contrast(client):
    login(client, 'zrydyowner')
    with app.app_context():
        from app import get_db
        category_id = get_db().execute(
            "SELECT id FROM categories WHERE slug = 'personal'"
        ).fetchone()['id']
    client.post('/create-post', data={
        'content': 'A notification test post',
        'post_type': 'text',
        'categories': [str(category_id)],
    }, follow_redirects=True)

    with app.app_context():
        from app import get_db
        owner = get_db().execute('SELECT id FROM users WHERE username = ?', ('zrydyowner',)).fetchone()
        post = get_db().execute('SELECT id FROM posts WHERE user_id = ?', (owner['id'],)).fetchone()

    client.post('/logout')
    login(client, 'zrydyviewer')
    client.post(f"/user/{owner['id']}/follow", follow_redirects=True)
    client.post(f"/post/{post['id']}/like", follow_redirects=True)
    client.post(f"/post/{post['id']}/comment", data={'comment': '@zrydyowner Great update'}, follow_redirects=True)

    inbox = client.get('/messages')
    assert inbox.status_code == 200

    with app.app_context():
        from app import get_db
        kinds = {row['kind'] for row in get_db().execute('SELECT kind FROM notifications WHERE user_id = ?', (owner['id'],)).fetchall()}
        assert {'follow', 'like', 'reply', 'mention'} <= kinds

    css_path = app.root_path + '/static/style.css'
    with open(css_path, 'r', encoding='utf-8') as css_file:
        css = css_file.read()
    assert 'body.dark-mode .social-body .message-bubble.received' in css
    assert 'body.light-mode .social-body .message-bubble.received' in css


def test_create_studio_supports_post_types_categories_and_drafts(client):
    login(client)
    with app.app_context():
        from app import get_db
        category_id = get_db().execute(
            "SELECT id FROM categories WHERE slug = 'personal'"
        ).fetchone()['id']
    studio = client.get('/create-post')
    assert studio.status_code == 200
    assert b'Share a post' in studio.data
    assert b'Offer or request help' in studio.data
    assert b'id="image-preview"' in studio.data
    assert b'Categories' in studio.data
    assert b'value="draft"' in studio.data
    assert b'id="publish-post" type="submit" name="action" value="publish" disabled' in studio.data

    response = client.post('/create-post', data={
        'content': 'A studio post #Design, #music #design',
        'post_type': 'text',
        'categories': [str(category_id)],
    }, follow_redirects=True)
    assert response.status_code == 200

    with app.app_context():
        from app import get_db
        post = get_db().execute(
            "SELECT * FROM posts WHERE caption = ?",
            ('A studio post #Design, #music #design',),
        ).fetchone()
        assert post['hashtags'] == '#Design #music'
        assert post['post_type'] == 'text'
        assert get_db().execute(
            'SELECT 1 FROM post_categories WHERE post_id = ? AND category_id = ?',
            (post['id'], category_id),
        ).fetchone()


def test_admin_panel_and_moderation_actions_are_database_guarded(client):
    login(client, 'siteadmin')
    with app.app_context():
        from app import get_db
        db = get_db()
        admin_id = db.execute('SELECT id FROM users WHERE username = ?', ('siteadmin',)).fetchone()['id']
        db.execute('UPDATE users SET is_admin = 1 WHERE id = ?', (admin_id,))
        db.commit()

    page = client.get('/admin')
    assert page.status_code == 200
    assert b'Admin console' in page.data
    assert b'SAFETY QUEUE' in page.data

    login(client, 'memberone')
    denied = client.get('/admin')
    assert denied.status_code == 302

    with app.app_context():
        from app import get_db
        member_id = get_db().execute('SELECT id FROM users WHERE username = ?', ('memberone',)).fetchone()['id']

    denied_action = client.post('/admin/action', data={
        'action': 'suspend_user',
        'target_id': str(member_id),
    })
    assert denied_action.status_code == 403

    client.post('/logout')
    with client.session_transaction() as session:
        session['user_id'] = admin_id
        session['username'] = 'siteadmin'

    action = client.post('/admin/action', data={
        'action': 'suspend_user',
        'target_id': str(member_id),
    }, follow_redirects=True)
    assert action.status_code == 200

    with app.app_context():
        from app import get_db
        member = get_db().execute('SELECT is_suspended FROM users WHERE id = ?', (member_id,)).fetchone()
        assert member['is_suspended'] == 1
        audit = get_db().execute(
            '''SELECT target_type, target_id, action, reason
               FROM moderation_audit_log WHERE moderator_id = ? ORDER BY id DESC LIMIT 1''',
            (admin_id,),
        ).fetchone()
        assert audit['target_type'] == 'user'
        assert audit['target_id'] == member_id
        assert audit['action'] == 'suspend_user'
        assert audit['reason']


def test_reports_reject_missing_targets_and_nonparticipant_messages(client):
    login(client, 'reporter')
    response = client.post('/report', data={
        'target_type': 'user',
        'target_id': '999999',
        'reason': 'This account appears to be impersonating someone.',
    })
    assert response.status_code == 404

    with app.app_context():
        from app import get_db
        db = get_db()
        reporter_id = db.execute(
            'SELECT id FROM users WHERE username = ?', ('reporter',)
        ).fetchone()['id']
        other_id = db.execute(
            '''INSERT INTO users (full_name, username, email, password_hash)
               VALUES ('Other User', 'otheruser', 'other@example.com', 'unused')'''
        ).lastrowid
        outsider_id = db.execute(
            '''INSERT INTO users (full_name, username, email, password_hash)
               VALUES ('Outsider', 'outsider', 'outsider@example.com', 'unused')'''
        ).lastrowid
        message_id = db.execute(
            '''INSERT INTO messages (sender_id, recipient_id, body)
               VALUES (?, ?, 'private message')''',
            (other_id, outsider_id),
        ).lastrowid
        db.commit()

    response = client.post('/report', data={
        'target_type': 'message',
        'target_id': str(message_id),
        'reason': 'This message violates community rules.',
    })
    assert response.status_code == 404
    with app.app_context():
        from app import get_db
        assert get_db().execute(
            'SELECT 1 FROM reports WHERE reporter_id = ?', (reporter_id,)
        ).fetchone() is None


def test_safety_screen_flags_content_for_review_and_enforces_user_limit(client, monkeypatch):
    login(client, 'safetywriter')
    monkeypatch.setitem(app.config, 'CONTENT_RATE_LIMIT_USER_PER_HOUR', 1)
    with app.app_context():
        from app import get_db
        category_id = get_db().execute(
            "SELECT id FROM categories WHERE slug = 'personal'"
        ).fetchone()['id']

    flagged = client.post('/create-post', data={
        'content': 'I will hurt you if you do not send me money.',
        'post_type': 'text',
        'categories': [str(category_id)],
    })
    assert flagged.status_code == 302
    with app.app_context():
        from app import get_db
        db = get_db()
        post = db.execute(
            "SELECT id FROM posts WHERE caption = ?",
            ('I will hurt you if you do not send me money.',),
        ).fetchone()
        assert post is not None
        assert db.execute(
            '''SELECT 1 FROM moderation_queue
               WHERE source_type = 'post' AND source_id = ?
                 AND reason = 'harassment_review' ''',
            (post['id'],),
        ).fetchone() is not None

    limited = client.post('/create-post', data={
        'content': 'A second and distinct community post for testing limits.',
        'post_type': 'text',
        'categories': [str(category_id)],
    }, follow_redirects=True)
    assert b'hourly content limit' in limited.data.lower()
    with app.app_context():
        from app import get_db
        assert get_db().execute(
            'SELECT COUNT(*) FROM posts WHERE user_id = '
            '(SELECT id FROM users WHERE username = ?) AND caption = ?',
            ('safetywriter', 'A second and distinct community post for testing limits.'),
        ).fetchone()[0] == 0


def test_admin_moderation_queue_actions_are_audited(client):
    login(client, 'queueadmin')
    with app.app_context():
        from app import get_db
        db = get_db()
        admin_id = db.execute(
            'SELECT id FROM users WHERE username = ?', ('queueadmin',)
        ).fetchone()['id']
        db.execute('UPDATE users SET is_admin = 1 WHERE id = ?', (admin_id,))
        target_id = db.execute(
            '''INSERT INTO users (full_name, username, email, password_hash)
               VALUES ('Flagged Member', 'flaggedmember', 'flagged@example.com', 'unused')'''
        ).lastrowid
        post_id = db.execute(
            '''INSERT INTO posts (user_id, caption, privacy)
               VALUES (?, 'Flagged post body', 'public')''',
            (target_id,),
        ).lastrowid
        actions = [
            'dismiss_flag',
            'warn_user',
            'suspend_flagged_user',
            'ban_user',
            'remove_content',
        ]
        queue_ids = []
        for action in actions:
            queue_ids.append(db.execute(
                '''INSERT INTO moderation_queue (source_type, source_id, reason, details)
                   VALUES ('post', ?, ?, ?) RETURNING id''',
                (post_id, action, 'Automated test flag'),
            ).fetchone()['id'])
        db.commit()

    admin_page = client.get('/admin')
    assert admin_page.status_code == 200
    assert b'Moderation queue' in admin_page.data
    assert b'Flagged post body' in admin_page.data
    assert b'Automated test flag' in admin_page.data

    for action, queue_id in zip(actions, queue_ids):
        response = client.post('/admin/action', data={
            'action': action,
            'target_id': str(queue_id),
            'reason': f'Reviewed by test for {action}.',
        })
        assert response.status_code == 302

    with app.app_context():
        from app import get_db
        db = get_db()
        statuses = [
            row['status'] for row in db.execute(
                'SELECT status FROM moderation_queue WHERE id IN (%s) ORDER BY id' %
                ','.join('?' for _ in queue_ids),
                queue_ids,
            ).fetchall()
        ]
        assert statuses == ['dismissed', 'resolved', 'resolved', 'resolved', 'resolved']
        member = db.execute(
            'SELECT is_suspended, is_banned FROM users WHERE id = ?', (target_id,)
        ).fetchone()
        assert member['is_suspended'] == 1
        assert member['is_banned'] == 1
        assert db.execute('SELECT id FROM posts WHERE id = ?', (post_id,)).fetchone() is None
        audited_actions = {
            row['action'] for row in db.execute(
                'SELECT action FROM moderation_audit_log WHERE moderator_id = ?',
                (admin_id,),
            ).fetchall()
        }
        assert {'dismiss', 'warn', 'suspend', 'ban', 'remove_content'} <= audited_actions


def test_post_privacy_is_enforced_in_feed_profiles_actions_and_media(client, monkeypatch, tmp_path):
    login(client)
    from app import get_db

    with app.app_context():
        db = get_db()
        viewer_id = db.execute(
            'SELECT id FROM users WHERE username = ?', ('zrydyuser',)
        ).fetchone()['id']
        author_id = db.execute(
            '''INSERT INTO users (full_name, username, email, password_hash)
               VALUES ('Privacy Author', 'privacy_author', 'privacy-author@example.com', 'unused')'''
        ).lastrowid

        public_id = db.execute(
            '''INSERT INTO posts (user_id, caption, privacy)
               VALUES (?, 'Public privacy test post', 'public')''',
            (author_id,),
        ).lastrowid
        circle_id = db.execute(
            '''INSERT INTO posts (user_id, caption, privacy)
               VALUES (?, 'Circle privacy test post', 'circle')''',
            (author_id,),
        ).lastrowid
        private_id = db.execute(
            '''INSERT INTO posts (user_id, caption, privacy)
               VALUES (?, 'Private privacy test post', 'private')''',
            (author_id,),
        ).lastrowid
        db.commit()

    feed = client.get('/dashboard')
    assert feed.status_code == 200
    visible_before_follow = rendered_post_ids(feed)
    assert public_id in visible_before_follow
    assert circle_id not in visible_before_follow
    assert private_id not in visible_before_follow

    profile = client.get(f'/profile/{author_id}')
    assert profile.status_code == 200
    assert b'Public privacy test post' in profile.data
    assert b'Circle privacy test post' not in profile.data
    assert b'Private privacy test post' not in profile.data

    assert client.post(f'/post/{private_id}/like').status_code == 404
    assert client.post(f'/post/{private_id}/react', json={'reaction': '❤️'}).status_code == 404
    assert client.post(f'/post/{private_id}/comment', data={'comment': 'Should not be accepted'}).status_code == 404
    assert client.post(f'/post/{private_id}/save').status_code == 404
    assert client.post(f'/post/{private_id}/repost').status_code == 404
    assert client.get(f'/post-asset/{private_id}/media').status_code == 404

    with app.app_context():
        db = get_db()
        db.execute(
            'INSERT INTO follows (follower_id, followed_id) VALUES (?, ?)',
            (viewer_id, author_id),
        )
        db.commit()

    feed_after_follow = client.get('/dashboard')
    visible_after_follow = rendered_post_ids(feed_after_follow)
    assert circle_id in visible_after_follow
    assert private_id not in visible_after_follow

    profile_after_follow = client.get(f'/profile/{author_id}')
    assert b'Circle privacy test post' in profile_after_follow.data
    assert b'Private privacy test post' not in profile_after_follow.data

    upload_dir = tmp_path / 'uploads'
    upload_dir.mkdir()
    (upload_dir / 'legacy-private-test.jpg').write_bytes(b'private-media-test')
    monkeypatch.setitem(app.config, 'UPLOAD_FOLDER', str(upload_dir))
    with app.app_context():
        db = get_db()
        db.execute(
            '''UPDATE posts SET media_path = 'legacy-private-test.jpg'
               WHERE id = ?''',
            (private_id,),
        )
        db.commit()

    # Even an old local upload is not available through the public uploads route.
    assert client.get('/uploads/legacy-private-test.jpg').status_code == 404
    # Following someone does not grant access to posts marked Only me.
    assert client.get(f'/post-asset/{private_id}/media').status_code == 404


def test_story_reactions_replies_and_expiry_protection(client, monkeypatch, tmp_path):
    from datetime import datetime, timedelta
    from app import get_db
    import app as app_module

    login(client)
    private_dir = tmp_path / 'private-story-media'
    private_dir.mkdir()
    (private_dir / 'active-story.jpg').write_bytes(b'story-image-test')
    monkeypatch.setattr(app_module, 'PRIVATE_UPLOAD_FOLDER', private_dir)

    expires = (datetime.utcnow() + timedelta(hours=24)).strftime('%Y-%m-%d %H:%M:%S')
    expired = (datetime.utcnow() - timedelta(hours=1)).strftime('%Y-%m-%d %H:%M:%S')

    with app.app_context():
        db = get_db()
        viewer_id = db.execute(
            'SELECT id FROM users WHERE username = ?', ('zrydyuser',)
        ).fetchone()['id']
        author_id = db.execute(
            '''INSERT INTO users (full_name, username, email, password_hash)
               VALUES ('Story Author', 'story_author', 'story-author@example.com', 'unused')'''
        ).lastrowid
        active_story_id = db.execute(
            '''INSERT INTO stories (user_id, caption, media_path, media_type, expires_at)
               VALUES (?, 'A story to interact with', 'active-story.jpg', 'image', ?)''',
            (author_id, expires),
        ).lastrowid
        expired_story_id = db.execute(
            '''INSERT INTO stories (user_id, caption, media_path, media_type, expires_at)
               VALUES (?, 'An expired story', 'active-story.jpg', 'image', ?)''',
            (author_id, expired),
        ).lastrowid
        db.commit()

    asset = client.get(f'/story-asset/{active_story_id}')
    assert asset.status_code == 200
    assert asset.data == b'story-image-test'
    assert 'private' in asset.headers.get('Cache-Control', '')

    reaction = client.post(
        f'/stories/{active_story_id}/react',
        json={'reaction': '❤️'},
    )
    assert reaction.status_code == 200
    assert reaction.get_json()['reaction'] == '❤️'
    assert reaction.get_json()['total'] == 1

    reply = client.post(
        f'/stories/{active_story_id}/reply',
        data={'body': 'This looks great!'},
    )
    assert reply.status_code == 200
    assert reply.get_json()['sent'] is True

    viewed = client.post(f'/stories/{active_story_id}/view')
    assert viewed.status_code == 200
    assert viewed.get_json()['viewCount'] == 1

    with app.app_context():
        db = get_db()
        assert db.execute(
            'SELECT reaction FROM story_reactions WHERE story_id = ? AND user_id = ?',
            (active_story_id, viewer_id),
        ).fetchone()['reaction'] == '❤️'
        assert db.execute(
            'SELECT body FROM story_replies WHERE story_id = ? AND user_id = ?',
            (active_story_id, viewer_id),
        ).fetchone()['body'] == 'This looks great!'

    assert client.get(f'/story-asset/{expired_story_id}').status_code == 404
    assert client.post(f'/stories/{expired_story_id}/view').status_code == 404
    assert client.post(
        f'/stories/{expired_story_id}/react',
        json={'reaction': '🔥'},
    ).status_code == 404
    assert client.post(
        f'/stories/{expired_story_id}/reply',
        data={'body': 'Too late'},
    ).status_code == 404


def test_story_polls_can_be_created_voted_and_expire(client):
    from datetime import datetime, timedelta
    from app import get_db

    login(client)
    response = client.post('/stories/create', data={
        'caption': 'Choose what we should build next',
        'poll_question': 'Which feature should come first?',
        'poll_options': 'Studio | Communities | Live video',
    })
    assert response.status_code == 302
    dashboard = client.get('/dashboard')
    assert dashboard.status_code == 200

    with app.app_context():
        db = get_db()
        user_id = db.execute(
            'SELECT id FROM users WHERE username = ?', ('zrydyuser',)
        ).fetchone()['id']
        story = db.execute(
            'SELECT id FROM stories WHERE user_id = ? ORDER BY id DESC LIMIT 1',
            (user_id,),
        ).fetchone()
        assert story is not None
        poll = db.execute(
            'SELECT id, question, options FROM polls WHERE story_id = ?',
            (story['id'],),
        ).fetchone()
        assert poll is not None
        assert poll['question'] == 'Which feature should come first?'

    assert f'data-story-poll-url="/stories/{story["id"]}/poll"'.encode() in dashboard.data

    initial = client.get(f"/stories/{story['id']}/poll")
    assert initial.status_code == 200
    assert initial.get_json()['options'] == ['Studio', 'Communities', 'Live video']
    assert initial.get_json()['totals'] == [0, 0, 0]
    assert initial.get_json()['my_vote'] is None

    first_vote = client.post(
        f"/stories/{story['id']}/poll",
        json={'option_index': 0},
    )
    assert first_vote.status_code == 200
    assert first_vote.get_json()['totals'] == [1, 0, 0]
    assert first_vote.get_json()['my_vote'] == 0

    changed_vote = client.post(
        f"/stories/{story['id']}/poll",
        json={'option_index': 2},
    )
    assert changed_vote.status_code == 200
    assert changed_vote.get_json()['totals'] == [0, 0, 1]
    assert changed_vote.get_json()['my_vote'] == 2

    invalid_vote = client.post(
        f"/stories/{story['id']}/poll",
        json={'option_index': 9},
    )
    assert invalid_vote.status_code == 400

    expired = (datetime.utcnow() - timedelta(minutes=1)).strftime('%Y-%m-%d %H:%M:%S')
    with app.app_context():
        db = get_db()
        db.execute('UPDATE stories SET expires_at = ? WHERE id = ?', (expired, story['id']))
        db.execute('UPDATE polls SET expires_at = ? WHERE story_id = ?', (expired, story['id']))
        db.commit()

    assert client.get(f"/stories/{story['id']}/poll").status_code == 404
    assert client.post(
        f"/stories/{story['id']}/poll",
        json={'option_index': 1},
    ).status_code == 404


def test_account_deletion_removes_story_poll_relations(client, monkeypatch, tmp_path):
    from datetime import datetime, timedelta
    import app as app_module
    from app import get_db

    login(client)
    public_dir = tmp_path / 'account-public-media'
    private_dir = tmp_path / 'account-private-media'
    public_dir.mkdir()
    private_dir.mkdir()
    for filename in ('profile-photo.jpg', 'banner-photo.jpg', 'account-post.jpg', 'account-track.mp3'):
        (public_dir / filename).write_bytes(b'account-public-test')
    for filename in ('account-message.jpg', 'account-story.jpg'):
        (private_dir / filename).write_bytes(b'account-private-test')
    monkeypatch.setattr(app_module, 'UPLOAD_FOLDER', public_dir)
    monkeypatch.setattr(app_module, 'PRIVATE_UPLOAD_FOLDER', private_dir)
    monkeypatch.setitem(app.config, 'UPLOAD_FOLDER', str(public_dir))
    expires = (datetime.utcnow() + timedelta(hours=24)).strftime('%Y-%m-%d %H:%M:%S')
    with app.app_context():
        db = get_db()
        user_id = db.execute(
            'SELECT id FROM users WHERE username = ?', ('zrydyuser',)
        ).fetchone()['id']
        peer_id = db.execute(
            '''INSERT INTO users (full_name, username, email, password_hash)
               VALUES ('Account Retention Peer', 'account_peer', 'account-peer@example.com', 'unused')
               RETURNING id'''
        ).fetchone()['id']
        db.execute(
            'UPDATE users SET profile_picture = ?, banner_picture = ? WHERE id = ?',
            ('profile-photo.jpg', 'banner-photo.jpg', user_id),
        )
        post_id = db.execute(
            '''INSERT INTO posts (user_id, caption, media_path, media_type, music_path, privacy)
               VALUES (?, 'Account-owned media post', 'account-post.jpg', 'image', 'account-track.mp3', 'public')
               RETURNING id''',
            (user_id,),
        ).fetchone()['id']
        db.execute('INSERT INTO likes (user_id, post_id) VALUES (?, ?)', (peer_id, post_id))
        db.execute(
            'INSERT INTO post_reactions (user_id, post_id, reaction) VALUES (?, ?, ?)',
            (peer_id, post_id, '🔥'),
        )
        db.execute(
            'INSERT INTO comments (post_id, user_id, body) VALUES (?, ?, ?)',
            (post_id, peer_id, 'Comment on deleted account post'),
        )
        db.execute('INSERT INTO saved_posts (user_id, post_id) VALUES (?, ?)', (peer_id, post_id))
        db.execute('INSERT INTO reposts (user_id, post_id) VALUES (?, ?)', (peer_id, post_id))
        db.execute('INSERT INTO pinned_posts (user_id, post_id) VALUES (?, ?)', (user_id, post_id))
        story_id = db.execute(
            '''INSERT INTO stories (user_id, caption, media_path, media_type, expires_at)
               VALUES (?, 'Delete account story', 'account-story.jpg', 'image', ?) RETURNING id''',
            (user_id, expires),
        ).fetchone()['id']
        db.execute(
            'INSERT INTO story_views (story_id, user_id) VALUES (?, ?)',
            (story_id, user_id),
        )
        db.execute(
            'INSERT INTO story_reactions (story_id, user_id, reaction) VALUES (?, ?, ?)',
            (story_id, user_id, '❤️'),
        )
        db.execute(
            'INSERT INTO story_replies (story_id, user_id, body) VALUES (?, ?, ?)',
            (story_id, user_id, 'My own story reply'),
        )
        poll_id = db.execute(
            '''INSERT INTO polls (user_id, story_id, question, options, expires_at)
               VALUES (?, ?, 'Delete this poll?', '["Yes", "No"]', ?) RETURNING id''',
            (user_id, story_id, expires),
        ).fetchone()['id']
        db.execute(
            'INSERT INTO poll_votes (poll_id, user_id, option_index) VALUES (?, ?, ?)',
            (poll_id, user_id, 0),
        )

        # A group with another active member survives and transfers ownership.
        owned_group_id = db.execute(
            'INSERT INTO groups (name, owner_id) VALUES (?, ?) RETURNING id',
            ('Keep this group', user_id),
        ).fetchone()['id']
        db.executemany(
            'INSERT INTO group_members (group_id, user_id) VALUES (?, ?)',
            [(owned_group_id, user_id), (owned_group_id, peer_id)],
        )
        db.execute(
            'INSERT INTO group_messages (group_id, sender_id, body) VALUES (?, ?, ?)',
            (owned_group_id, user_id, 'Remove this authored group message'),
        )
        db.execute(
            'INSERT INTO group_messages (group_id, sender_id, body) VALUES (?, ?, ?)',
            (owned_group_id, peer_id, 'Keep the peer group message'),
        )
        empty_group_id = db.execute(
            'INSERT INTO groups (name, owner_id) VALUES (?, ?) RETURNING id',
            ('Remove this empty group', user_id),
        ).fetchone()['id']
        db.execute(
            'INSERT INTO group_members (group_id, user_id) VALUES (?, ?)',
            (empty_group_id, user_id),
        )

        owned_pulse_id = db.execute(
            '''INSERT INTO pulses (user_id, body, expires_at)
               VALUES (?, 'Owned Pulse', ?) RETURNING id''',
            (user_id, expires),
        ).fetchone()['id']
        peer_pulse_id = db.execute(
            '''INSERT INTO pulses (user_id, body, expires_at)
               VALUES (?, 'Peer Pulse', ?) RETURNING id''',
            (peer_id, expires),
        ).fetchone()['id']
        db.executemany(
            'INSERT INTO pulse_members (pulse_id, user_id) VALUES (?, ?)',
            [(owned_pulse_id, user_id), (owned_pulse_id, peer_id),
             (peer_pulse_id, user_id), (peer_pulse_id, peer_id)],
        )
        db.execute(
            'INSERT INTO pulse_messages (pulse_id, user_id, body) VALUES (?, ?, ?)',
            (owned_pulse_id, user_id, 'Delete owned pulse message'),
        )
        db.execute(
            'INSERT INTO pulse_messages (pulse_id, user_id, body) VALUES (?, ?, ?)',
            (peer_pulse_id, user_id, 'Delete member pulse message'),
        )
        db.execute(
            'INSERT INTO pulse_messages (pulse_id, user_id, body) VALUES (?, ?, ?)',
            (peer_pulse_id, peer_id, 'Keep peer pulse message'),
        )
        db.execute(
            '''INSERT INTO messages (sender_id, recipient_id, body, media_path, media_type, is_read)
               VALUES (?, ?, 'Attachment to remove', 'account-message.jpg', 'image', 0)''',
            (peer_id, user_id),
        )
        db.execute(
            '''INSERT INTO notifications (user_id, actor_id, kind, body)
               VALUES (?, ?, 'message', 'Remove this account notification')''',
            (user_id, peer_id),
        )
        peer_notification_id = db.execute(
            '''INSERT INTO notifications (user_id, actor_id, kind, body)
               VALUES (?, ?, 'follow', 'Keep notification but anonymize actor') RETURNING id''',
            (peer_id, user_id),
        ).fetchone()['id']
        db.execute(
            '''INSERT INTO reports (reporter_id, target_type, target_id, reason)
               VALUES (?, 'problem', 0, 'Remove report submitted by deleted account')''',
            (user_id,),
        )
        db.commit()

    deleted = client.post('/account/delete', data={
        'password': 'secure-password-2026',
    })
    assert deleted.status_code == 302

    with app.app_context():
        db = get_db()
        assert db.execute('SELECT id FROM users WHERE id = ?', (user_id,)).fetchone() is None
        assert db.execute('SELECT id FROM stories WHERE id = ?', (story_id,)).fetchone() is None
        assert db.execute('SELECT story_id FROM story_views WHERE story_id = ?', (story_id,)).fetchone() is None
        assert db.execute('SELECT story_id FROM story_reactions WHERE story_id = ?', (story_id,)).fetchone() is None
        assert db.execute('SELECT id FROM story_replies WHERE story_id = ?', (story_id,)).fetchone() is None
        assert db.execute('SELECT id FROM polls WHERE id = ?', (poll_id,)).fetchone() is None
        assert db.execute('SELECT poll_id FROM poll_votes WHERE poll_id = ?', (poll_id,)).fetchone() is None

        assert db.execute('SELECT id FROM posts WHERE id = ?', (post_id,)).fetchone() is None
        for table in ('likes', 'post_reactions', 'comments', 'saved_posts', 'reposts', 'pinned_posts'):
            assert db.execute(
                'SELECT 1 FROM ' + table + ' WHERE post_id = ?', (post_id,)
            ).fetchone() is None

        surviving_group = db.execute(
            'SELECT owner_id FROM groups WHERE id = ?', (owned_group_id,)
        ).fetchone()
        assert surviving_group and surviving_group['owner_id'] == peer_id
        assert db.execute('SELECT id FROM groups WHERE id = ?', (empty_group_id,)).fetchone() is None
        assert db.execute(
            'SELECT id FROM group_messages WHERE group_id = ? AND sender_id = ?',
            (owned_group_id, user_id),
        ).fetchone() is None
        assert db.execute(
            'SELECT id FROM group_messages WHERE group_id = ? AND sender_id = ?',
            (owned_group_id, peer_id),
        ).fetchone() is not None
        assert db.execute(
            'SELECT 1 FROM group_members WHERE group_id = ? AND user_id = ?',
            (owned_group_id, user_id),
        ).fetchone() is None

        assert db.execute('SELECT id FROM pulses WHERE id = ?', (owned_pulse_id,)).fetchone() is None
        assert db.execute('SELECT id FROM pulses WHERE id = ?', (peer_pulse_id,)).fetchone() is not None
        assert db.execute(
            'SELECT 1 FROM pulse_members WHERE pulse_id = ? AND user_id = ?',
            (peer_pulse_id, user_id),
        ).fetchone() is None
        assert db.execute(
            'SELECT id FROM pulse_messages WHERE pulse_id = ? AND user_id = ?',
            (peer_pulse_id, user_id),
        ).fetchone() is None
        assert db.execute(
            'SELECT id FROM pulse_messages WHERE pulse_id = ? AND user_id = ?',
            (peer_pulse_id, peer_id),
        ).fetchone() is not None
        assert db.execute('SELECT id FROM reports WHERE reporter_id = ?', (user_id,)).fetchone() is None
        assert db.execute('SELECT id FROM notifications WHERE user_id = ?', (user_id,)).fetchone() is None
        assert db.execute(
            'SELECT actor_id FROM notifications WHERE id = ?', (peer_notification_id,)
        ).fetchone()['actor_id'] is None

    for filename in (
        'profile-photo.jpg', 'banner-photo.jpg', 'account-post.jpg',
        'account-track.mp3', 'account-message.jpg', 'account-story.jpg',
    ):
        directory = private_dir if filename in {'account-message.jpg', 'account-story.jpg'} else public_dir
        assert not (directory / filename).exists()


def test_profile_pinned_post_can_be_set_replaced_and_removed(client):
    login(client)
    from app import get_db

    with app.app_context():
        db = get_db()
        user_id = db.execute(
            'SELECT id FROM users WHERE username = ?', ('zrydyuser',)
        ).fetchone()['id']
        first_post_id = db.execute(
            '''INSERT INTO posts (user_id, caption, privacy, created_at)
               VALUES (?, 'Pinned first post', 'public', '2026-01-01 09:00:00')
               RETURNING id''',
            (user_id,),
        ).fetchone()['id']
        second_post_id = db.execute(
            '''INSERT INTO posts (user_id, caption, privacy, created_at)
               VALUES (?, 'Regular newer post', 'public', '2026-01-02 09:00:00')
               RETURNING id''',
            (user_id,),
        ).fetchone()['id']
        private_post_id = db.execute(
            '''INSERT INTO posts (user_id, caption, privacy, created_at)
               VALUES (?, 'Private post cannot be pinned', 'private', '2026-01-03 09:00:00')
               RETURNING id''',
            (user_id,),
        ).fetchone()['id']
        db.commit()

    pin_first = client.post(f'/post/{first_post_id}/pin')
    assert pin_first.status_code == 302
    with app.app_context():
        from app import get_db
        assert get_db().execute(
            'SELECT post_id FROM pinned_posts WHERE user_id = ?', (user_id,)
        ).fetchone()['post_id'] == first_post_id

    profile = client.get(f'/profile/{user_id}')
    assert profile.status_code == 200
    page = profile.get_data(as_text=True)
    assert 'PINNED POST' in page
    assert page.index('Pinned first post') < page.index('Regular newer post')

    me_page = client.get('/me')
    assert me_page.status_code == 200
    assert b'Unpin from profile' in me_page.data
    assert b'PINNED' in me_page.data

    replace_pin = client.post(f'/post/{second_post_id}/pin')
    assert replace_pin.status_code == 302
    with app.app_context():
        from app import get_db
        assert get_db().execute(
            'SELECT post_id FROM pinned_posts WHERE user_id = ?', (user_id,)
        ).fetchone()['post_id'] == second_post_id

    reject_private = client.post(f'/post/{private_post_id}/pin')
    assert reject_private.status_code == 302
    with app.app_context():
        from app import get_db
        assert get_db().execute(
            'SELECT post_id FROM pinned_posts WHERE user_id = ?', (user_id,)
        ).fetchone()['post_id'] == second_post_id

    unpin = client.post(f'/post/{second_post_id}/pin')
    assert unpin.status_code == 302
    with app.app_context():
        from app import get_db
        assert get_db().execute(
            'SELECT post_id FROM pinned_posts WHERE user_id = ?', (user_id,)
        ).fetchone() is None


def test_story_highlights_keep_expired_stories_and_can_be_deleted(client, monkeypatch, tmp_path):
    from datetime import datetime, timedelta
    import app as app_module
    from app import get_db

    login(client)
    private_dir = tmp_path / 'highlight-media'
    private_dir.mkdir()
    (private_dir / 'highlight-one.jpg').write_bytes(b'highlight-photo-one')
    (private_dir / 'highlight-two.jpg').write_bytes(b'highlight-photo-two')
    monkeypatch.setattr(app_module, 'PRIVATE_UPLOAD_FOLDER', private_dir)

    expired = (datetime.utcnow() - timedelta(hours=2)).strftime('%Y-%m-%d %H:%M:%S')
    with app.app_context():
        db = get_db()
        user_id = db.execute(
            'SELECT id FROM users WHERE username = ?', ('zrydyuser',)
        ).fetchone()['id']
        first_story_id = db.execute(
            '''INSERT INTO stories (user_id, caption, media_path, media_type, expires_at)
               VALUES (?, 'First saved travel memory', 'highlight-one.jpg', 'image', ?)
               RETURNING id''',
            (user_id, expired),
        ).fetchone()['id']
        second_story_id = db.execute(
            '''INSERT INTO stories (user_id, caption, media_path, media_type, expires_at)
               VALUES (?, 'Second saved travel memory', 'highlight-two.jpg', 'image', ?)
               RETURNING id''',
            (user_id, expired),
        ).fetchone()['id']
        db.commit()

    first = client.post(
        f'/stories/{first_story_id}/highlight',
        data={'title': 'Travel'},
    )
    assert first.status_code == 200
    highlight_id = first.get_json()['highlight_id']
    assert first.get_json()['saved'] is True

    second = client.post(
        f'/stories/{second_story_id}/highlight',
        data={'title': 'Travel'},
    )
    assert second.status_code == 200
    assert second.get_json()['highlight_id'] == highlight_id

    duplicate = client.post(
        f'/stories/{first_story_id}/highlight',
        data={'title': 'Travel'},
    )
    assert duplicate.status_code == 200
    assert duplicate.get_json()['already_saved'] is True

    profile = client.get(f'/profile/{user_id}')
    assert profile.status_code == 200
    assert b'Story Highlights' in profile.data
    assert b'Travel' in profile.data
    assert f'/highlights/{highlight_id}'.encode() in profile.data

    page = client.get(f'/highlights/{highlight_id}')
    assert page.status_code == 200
    assert b'First saved travel memory' in page.data
    assert b'Second saved travel memory' in page.data

    old_media = client.get(f'/story-asset/{first_story_id}')
    assert old_media.status_code == 200
    assert old_media.data == b'highlight-photo-one'
    assert 'private' in old_media.headers.get('Cache-Control', '')
    assert client.get('/uploads/highlight-one.jpg').status_code == 404

    # Highlighted stories remain visible to guests, but blocking still hides them.
    guest = app.test_client()
    assert guest.get(f'/highlights/{highlight_id}').status_code == 200
    with app.app_context():
        db = get_db()
        blocker_id = db.execute(
            '''INSERT INTO users (full_name, username, email, password_hash)
               VALUES ('Highlight Blocker', 'highlight_blocker', 'highlight-blocker@example.com', 'unused')
               RETURNING id'''
        ).fetchone()['id']
        db.execute(
            'INSERT INTO blocks (blocker_id, blocked_id) VALUES (?, ?)',
            (blocker_id, user_id),
        )
        db.commit()
    blocked_client = app.test_client()
    with blocked_client.session_transaction() as session:
        session['user_id'] = blocker_id
        session['username'] = 'highlight_blocker'
    assert blocked_client.get(f'/highlights/{highlight_id}').status_code == 404
    assert blocked_client.get(f'/story-asset/{first_story_id}').status_code == 404

    deleted = client.post(f'/highlights/{highlight_id}/delete')
    assert deleted.status_code == 302
    assert client.get(f'/highlights/{highlight_id}').status_code == 404
    assert client.get(f'/story-asset/{first_story_id}').status_code == 404


def test_discovery_hides_suspended_blocked_and_muted_accounts(client):
    from datetime import datetime, timedelta
    from app import get_db

    login(client)
    expires = (datetime.utcnow() + timedelta(hours=24)).strftime('%Y-%m-%d %H:%M:%S')
    with app.app_context():
        db = get_db()
        viewer_id = db.execute(
            'SELECT id FROM users WHERE username = ?', ('zrydyuser',)
        ).fetchone()['id']
        author_ids = {}
        for username in ('lookup_visible', 'lookup_blocked', 'lookup_suspended', 'lookup_muted'):
            author_ids[username] = db.execute(
                '''INSERT INTO users (full_name, username, email, password_hash)
                   VALUES (?, ?, ?, 'unused') RETURNING id''',
                (username.replace('_', ' ').title(), username, f'{username}@example.com'),
            ).fetchone()['id']

        db.execute('UPDATE users SET is_suspended = 1 WHERE id = ?', (author_ids['lookup_suspended'],))
        # This member has blocked the viewer, so the relationship is deliberately reverse-direction.
        db.execute(
            'INSERT INTO blocks (blocker_id, blocked_id) VALUES (?, ?)',
            (author_ids['lookup_blocked'], viewer_id),
        )
        db.execute(
            'INSERT INTO mutes (muter_id, muted_id) VALUES (?, ?)',
            (viewer_id, author_ids['lookup_muted']),
        )

        for username, author_id in author_ids.items():
            db.execute(
                '''INSERT INTO posts (user_id, caption, privacy)
                   VALUES (?, ?, 'public')''',
                (author_id, f'Discovery post by {username}'),
            )
            db.execute(
                '''INSERT INTO stories (user_id, caption, expires_at)
                   VALUES (?, ?, ?)''',
                (author_id, f'Story by {username}', expires),
            )
        db.commit()

    search = client.get('/dashboard?q=lookup_')
    assert search.status_code == 200
    assert b'lookup_visible' in search.data
    assert b'lookup_muted' in search.data
    assert b'lookup_blocked' not in search.data
    assert b'lookup_suspended' not in search.data

    feed = client.get('/dashboard?feed=for_you')
    assert feed.status_code == 200
    assert b'Discovery post by lookup_visible' in feed.data
    assert b'Discovery post by lookup_muted' not in feed.data
    assert b'Discovery post by lookup_blocked' not in feed.data
    assert b'Discovery post by lookup_suspended' not in feed.data

    assert b'Story by lookup_visible' in feed.data
    assert b'Story by lookup_blocked' not in feed.data
    assert b'Story by lookup_suspended' not in feed.data
    assert b'Story by lookup_muted' not in feed.data


def test_blocked_users_cannot_open_send_forward_or_fetch_direct_messages(client, monkeypatch, tmp_path):
    import app as app_module
    from app import get_db

    login(client)
    private_dir = tmp_path / 'private-blocked-chat'
    private_dir.mkdir()
    (private_dir / 'blocked-chat.jpg').write_bytes(b'blocked-chat-image')
    monkeypatch.setattr(app_module, 'PRIVATE_UPLOAD_FOLDER', private_dir)

    with app.app_context():
        db = get_db()
        viewer_id = db.execute(
            'SELECT id FROM users WHERE username = ?', ('zrydyuser',)
        ).fetchone()['id']
        peer_id = db.execute(
            '''INSERT INTO users (full_name, username, email, password_hash)
               VALUES ('Blocked Peer', 'blocked_peer', 'blocked-peer@example.com', 'unused')
               RETURNING id'''
        ).fetchone()['id']
        safe_peer_id = db.execute(
            '''INSERT INTO users (full_name, username, email, password_hash)
               VALUES ('Safe Peer', 'safe_peer', 'safe-peer@example.com', 'unused')
               RETURNING id'''
        ).fetchone()['id']
        message_id = db.execute(
            '''INSERT INTO messages
               (sender_id, recipient_id, body, media_path, media_type, is_read)
               VALUES (?, ?, 'Blocked incoming message', 'blocked-chat.jpg', 'image', 0)
               RETURNING id''',
            (peer_id, viewer_id),
        ).fetchone()['id']
        db.execute(
            'INSERT INTO blocks (blocker_id, blocked_id) VALUES (?, ?)',
            (peer_id, viewer_id),
        )
        db.commit()

    assert client.get(f'/messages/{peer_id}').status_code == 404
    assert client.post(
        f'/messages/{peer_id}',
        data={'body': 'This must not be delivered'},
    ).status_code == 404
    assert client.get(f'/messages/{peer_id}/updates').status_code == 404
    assert client.get(f'/messages/{peer_id}/receipts').status_code == 404
    assert client.get(f'/presence/status/{peer_id}').status_code == 404
    assert client.get('/message-uploads/blocked-chat.jpg').status_code == 404

    inbox = client.get('/messages')
    assert inbox.status_code == 200
    assert b'blocked_peer' not in inbox.data

    forward = client.post(
        f'/messages/{message_id}/forward',
        data={'recipient_id': safe_peer_id},
    )
    assert forward.status_code == 404

    follow = client.post(f'/user/{peer_id}/follow')
    assert follow.status_code == 302
    with app.app_context():
        db = get_db()
        assert db.execute(
            'SELECT 1 FROM follows WHERE follower_id = ? AND followed_id = ?',
            (viewer_id, peer_id),
        ).fetchone() is None
        assert db.execute(
            'SELECT COUNT(*) FROM messages WHERE sender_id = ? AND recipient_id = ? AND body = ?',
            (viewer_id, peer_id, 'This must not be delivered'),
        ).fetchone()[0] == 0


def test_group_creation_rejects_blocked_and_suspended_invitees(client):
    login(client)
    from app import get_db

    with app.app_context():
        db = get_db()
        owner_id = db.execute(
            'SELECT id FROM users WHERE username = ?', ('zrydyuser',)
        ).fetchone()['id']
        blocked_by_owner = db.execute(
            '''INSERT INTO users (full_name, username, email, password_hash)
               VALUES ('Blocked by owner', 'group_blocked_by_owner', 'group-blocked-owner@example.com', 'unused')
               RETURNING id'''
        ).fetchone()['id']
        blocked_owner = db.execute(
            '''INSERT INTO users (full_name, username, email, password_hash)
               VALUES ('Blocked owner', 'group_blocked_owner', 'group-blocked-viewer@example.com', 'unused')
               RETURNING id'''
        ).fetchone()['id']
        suspended = db.execute(
            '''INSERT INTO users (full_name, username, email, password_hash)
               VALUES ('Suspended', 'group_suspended', 'group-suspended@example.com', 'unused')
               RETURNING id'''
        ).fetchone()['id']
        active = db.execute(
            '''INSERT INTO users (full_name, username, email, password_hash)
               VALUES ('Active invite', 'group_active', 'group-active@example.com', 'unused')
               RETURNING id'''
        ).fetchone()['id']
        db.execute('UPDATE users SET is_suspended = 1 WHERE id = ?', (suspended,))
        db.execute(
            'INSERT INTO blocks (blocker_id, blocked_id) VALUES (?, ?)',
            (owner_id, blocked_by_owner),
        )
        db.execute(
            'INSERT INTO blocks (blocker_id, blocked_id) VALUES (?, ?)',
            (blocked_owner, owner_id),
        )
        db.commit()

    response = client.post('/groups/create', data={
        'name': 'Safe group',
        'member_ids': [
            str(blocked_by_owner),
            str(blocked_owner),
            str(suspended),
            str(active),
            '99999999',
        ],
    })
    assert response.status_code == 302
    assert '/groups/' in response.headers['Location']
    group_id = int(response.headers['Location'].rstrip('/').split('/')[-1])

    with app.app_context():
        db = get_db()
        members = {
            row['user_id'] for row in db.execute(
                'SELECT user_id FROM group_members WHERE group_id = ?',
                (group_id,),
            ).fetchall()
        }
        assert members == {owner_id, active}

    group_page = client.get(f'/groups/{group_id}')
    assert group_page.status_code == 200
    assert b'group_active' in group_page.data
    assert b'group_suspended' not in group_page.data
    assert b'group_blocked_by_owner' not in group_page.data
    assert b'group_blocked_owner' not in group_page.data


def test_account_closure_anonymizes_identity_but_preserves_exchange_ledger(client):
    login(client)
    from app import get_db

    with app.app_context():
        db = get_db()
        user_id = db.execute(
            'SELECT id FROM users WHERE username = ?', ('zrydyuser',)
        ).fetchone()['id']
        peer_id = db.execute(
            '''INSERT INTO users (full_name, username, email, password_hash)
               VALUES ('Credit History Peer', 'credit_peer', 'credit-peer@example.com', 'unused')
               RETURNING id'''
        ).fetchone()['id']

        db.execute('''CREATE TABLE IF NOT EXISTS help_posts (
            id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            request_type TEXT NOT NULL, skill_category_id INTEGER NOT NULL, description TEXT NOT NULL,
            time_estimate TEXT NOT NULL, location_mode TEXT NOT NULL, urgency TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'open'
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS exchanges (
            id INTEGER PRIMARY KEY, help_post_id INTEGER NOT NULL REFERENCES help_posts(id) ON DELETE RESTRICT,
            requester_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            helper_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            initiator_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS time_credit_accounts (
            user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            balance INTEGER NOT NULL CHECK (balance >= 0),
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS time_credit_ledger (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            exchange_id INTEGER REFERENCES exchanges(id) ON DELETE RESTRICT,
            entry_type TEXT NOT NULL,
            delta_minutes INTEGER NOT NULL CHECK (delta_minutes != 0),
            UNIQUE(user_id, exchange_id, entry_type)
        )''')
        help_post_id = db.execute(
            '''INSERT INTO help_posts
               (user_id, request_type, skill_category_id, description, time_estimate, location_mode, urgency)
               VALUES (?, 'offer', 1, 'Private identifying request text', '45 minutes', 'in_person', 'normal')
               RETURNING id''',
            (user_id,),
        ).fetchone()['id']
        exchange_id = db.execute(
            '''INSERT INTO exchanges (help_post_id, requester_id, helper_id, initiator_id)
               VALUES (?, ?, ?, ?) RETURNING id''',
            (help_post_id, user_id, peer_id, user_id),
        ).fetchone()['id']
        db.execute('INSERT INTO time_credit_accounts (user_id, balance) VALUES (?, ?)', (user_id, 20))
        db.execute('INSERT INTO time_credit_accounts (user_id, balance) VALUES (?, ?)', (peer_id, 60))
        db.execute(
            '''INSERT INTO time_credit_ledger (user_id, exchange_id, entry_type, delta_minutes)
               VALUES (?, ?, 'earned', 20)''',
            (peer_id, exchange_id),
        )
        db.execute(
            '''INSERT INTO time_credit_ledger (user_id, exchange_id, entry_type, delta_minutes)
               VALUES (?, ?, 'exchange_spent', -20)''',
            (user_id, exchange_id),
        )
        db.commit()

    response = client.post('/account/delete', data={'password': 'secure-password-2026'})
    assert response.status_code == 302

    with app.app_context():
        db = get_db()
        anonymized = db.execute(
            'SELECT * FROM users WHERE id = ?', (user_id,)
        ).fetchone()
        assert anonymized is not None
        assert anonymized['full_name'] == 'Deleted member'
        assert anonymized['username'] == f'deleted_member_{user_id}'
        assert anonymized['email'] == f'deleted_member_{user_id}@deleted.invalid'
        assert anonymized['bio'] == ''
        assert anonymized['profile_picture'] == ''
        assert anonymized['is_suspended'] == 1
        assert anonymized['is_admin'] == 0
        assert db.execute(
            'SELECT id FROM exchanges WHERE id = ?', (exchange_id,)
        ).fetchone() is not None
        help_post = db.execute(
            'SELECT description, status FROM help_posts WHERE id = ?', (help_post_id,)
        ).fetchone()
        assert help_post['description'] == 'This request is no longer available.'
        assert help_post['status'] == 'closed'
        assert db.execute(
            '''SELECT id FROM time_credit_ledger
               WHERE user_id = ? AND exchange_id = ? AND entry_type = 'earned' ''',
            (peer_id, exchange_id),
        ).fetchone() is not None
        assert db.execute(
            '''SELECT delta_minutes FROM time_credit_ledger
               WHERE user_id = ? AND exchange_id IS NULL AND entry_type = 'account_closure' ''',
            (user_id,),
        ).fetchone()['delta_minutes'] == -20
        assert db.execute(
            'SELECT balance FROM time_credit_accounts WHERE user_id = ?', (user_id,)
        ).fetchone()['balance'] == 0

    assert client.get(f'/profile/{user_id}').status_code == 404
    with client.session_transaction() as session:
        assert 'user_id' not in session

    # A separate, previously signed-in browser session must also be revoked.
    import app as app_module
    stale_client = app_module.app.test_client()
    with stale_client.session_transaction() as stale_session:
        stale_session['user_id'] = user_id
        stale_session['username'] = f'deleted_member_{user_id}'
    stale_dashboard = stale_client.get('/dashboard')
    assert stale_dashboard.status_code == 302
    assert stale_dashboard.headers['Location'].endswith('/login')
    with stale_client.session_transaction() as stale_session:
        assert 'user_id' not in stale_session


def test_group_chat_hides_blocked_members_and_skips_their_notifications(client):
    login(client)
    from app import get_db

    with app.app_context():
        db = get_db()
        viewer_id = db.execute(
            'SELECT id FROM users WHERE username = ?', ('zrydyuser',)
        ).fetchone()['id']
        blocked_id = db.execute(
            '''INSERT INTO users (full_name, username, email, password_hash)
               VALUES ('Blocked Group Member', 'group_hidden_member', 'group-hidden@example.com', 'unused')
               RETURNING id'''
        ).fetchone()['id']
        active_id = db.execute(
            '''INSERT INTO users (full_name, username, email, password_hash)
               VALUES ('Visible Group Member', 'group_visible_member', 'group-visible@example.com', 'unused')
               RETURNING id'''
        ).fetchone()['id']
        group_id = db.execute(
            'INSERT INTO groups (name, owner_id) VALUES (?, ?) RETURNING id',
            ('Block-aware group', viewer_id),
        ).fetchone()['id']
        db.executemany(
            'INSERT INTO group_members (group_id, user_id) VALUES (?, ?)',
            [(group_id, viewer_id), (group_id, blocked_id), (group_id, active_id)],
        )
        db.execute(
            'INSERT INTO group_messages (group_id, sender_id, body) VALUES (?, ?, ?)',
            (group_id, blocked_id, 'Hidden blocked message'),
        )
        db.execute(
            'INSERT INTO group_messages (group_id, sender_id, body) VALUES (?, ?, ?)',
            (group_id, active_id, 'Visible group message'),
        )
        # The other member blocked the viewer, so this is a reverse-direction block.
        db.execute(
            'INSERT INTO blocks (blocker_id, blocked_id) VALUES (?, ?)',
            (blocked_id, viewer_id),
        )
        db.commit()

    page = client.get(f'/groups/{group_id}')
    assert page.status_code == 200
    assert b'Visible group message' in page.data
    assert b'Hidden blocked message' not in page.data
    assert b'group_visible_member' in page.data
    assert b'group_hidden_member' not in page.data

    sent = client.post(
        f'/groups/{group_id}',
        data={'body': 'New group message from viewer'},
    )
    assert sent.status_code == 302
    with app.app_context():
        db = get_db()
        assert db.execute(
            '''SELECT 1 FROM notifications
               WHERE user_id = ? AND kind = 'message'
                 AND body LIKE 'New group message in Block-aware group.%' ''',
            (blocked_id,),
        ).fetchone() is None
        assert db.execute(
            '''SELECT 1 FROM notifications
               WHERE user_id = ? AND kind = 'message'
                 AND body LIKE 'New group message in Block-aware group.%' ''',
            (active_id,),
        ).fetchone() is not None


def test_admin_hard_delete_is_disabled(client):
    login(client, 'siteadmin')
    with app.app_context():
        from app import get_db
        db = get_db()
        admin_id = db.execute(
            'SELECT id FROM users WHERE username = ?', ('siteadmin',)
        ).fetchone()['id']
        db.execute('UPDATE users SET is_admin = 1 WHERE id = ?', (admin_id,))
        target_id = db.execute(
            '''INSERT INTO users (full_name, username, email, password_hash)
               VALUES ('Admin Delete Target', 'admin_delete_target', 'admin-delete-target@example.com', 'unused')
               RETURNING id'''
        ).fetchone()['id']
        db.commit()

    response = client.post('/admin/action', data={
        'action': 'delete_user',
        'target_id': str(target_id),
    }, follow_redirects=True)
    assert response.status_code == 200
    assert b'Admin hard deletion is disabled' in response.data

    with app.app_context():
        from app import get_db
        target = get_db().execute(
            'SELECT id, is_suspended FROM users WHERE id = ?', (target_id,)
        ).fetchone()
        assert target is not None
        assert target['is_suspended'] == 0


