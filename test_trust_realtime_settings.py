import json
import sqlite3

import pytest

from app import app, get_db, init_db, socketio


@pytest.fixture
def clients(tmp_path):
    app.config['TESTING'] = True
    app.config['DATABASE'] = str(tmp_path / 'trust-realtime.db')
    app.config['AUTH_RATE_LIMITS_ENABLED'] = False
    init_db()
    yield app.test_client(), app.test_client()


def signup(client, username):
    return client.post('/signup', data={
        'full_name': username.title(),
        'username': username,
        'email': f'{username}@example.com',
        'password': 'secure-password-2026',
        'confirm_password': 'secure-password-2026',
    }, follow_redirects=True)


def user_id(username):
    with app.app_context():
        return get_db().execute(
            'SELECT id FROM users WHERE username = ?', (username,)
        ).fetchone()['id']


def create_help(client, request_type, estimate='30 minutes'):
    with app.app_context():
        category = get_db().execute(
            "SELECT id FROM categories WHERE slug = 'education'"
        ).fetchone()['id']
    return client.post('/create-help', data={
        'request_type': request_type,
        'skill_category_id': str(category),
        'description': 'I would like to exchange practical learning support.',
        'time_estimate': estimate,
        'location_mode': 'remote',
        'urgency': 'normal',
    }, follow_redirects=True)


def make_exchange(clients):
    requester, helper = clients
    signup(requester, 'requester')
    create_help(requester, 'request', '30 minutes')
    with app.app_context():
        help_id = get_db().execute(
            "SELECT id FROM help_posts WHERE request_type = 'request'"
        ).fetchone()['id']
    signup(helper, 'helper')
    helper.post(f'/help/{help_id}/exchange')
    with app.app_context():
        exchange_id = get_db().execute(
            'SELECT id FROM exchanges WHERE help_post_id = ?', (help_id,)
        ).fetchone()['id']
    requester.post(f'/exchanges/{exchange_id}/accept')
    helper.post(f'/exchanges/{exchange_id}/confirm')
    return requester, helper, exchange_id


def test_matches_explain_skill_language_and_city_relevance(clients):
    viewer, helper = clients
    signup(viewer, 'learner')
    signup(helper, 'mentor')
    with app.app_context():
        db = get_db()
        db.execute(
            "UPDATE users SET skills = 'Education', languages = 'Spanish', city = ?, settings_json = ? WHERE username = ?",
            ('Nairobi', json.dumps({'privacy': {'city_level_location': True, 'show_in_nearby': True}}), 'learner'),
        )
        db.execute(
            "UPDATE users SET skills = 'Tutoring', languages = 'Spanish', city = ?, settings_json = ? WHERE username = ?",
            ('Nairobi', json.dumps({'privacy': {'city_level_location': True, 'show_in_nearby': True}}), 'mentor'),
        )
        db.commit()
    create_help(helper, 'offer')

    response = viewer.get('/help/matches')
    assert response.status_code == 200
    assert b'skill area matches your profile' in response.data
    assert b'both list Spanish as a language' in response.data
    assert b'both in Nairobi' in response.data


def test_exchange_requires_both_completions_then_reviews_are_one_way_each(clients):
    requester, helper, exchange_id = make_exchange(clients)
    assert requester.post(f'/exchanges/{exchange_id}/review', data={'rating': '5'}).status_code == 302
    helper.post(f'/exchanges/{exchange_id}/complete')
    with app.app_context():
        row = get_db().execute(
            'SELECT status, helper_completed, requester_completed FROM exchanges WHERE id = ?',
            (exchange_id,),
        ).fetchone()
        assert row['status'] == 'matched'
        assert row['helper_completed'] == 1
        assert row['requester_completed'] == 0
        assert get_db().execute(
            'SELECT COUNT(*) FROM time_credit_ledger WHERE exchange_id = ?', (exchange_id,)
        ).fetchone()[0] == 0

    requester.post(f'/exchanges/{exchange_id}/complete')
    helper.post(f'/exchanges/{exchange_id}/complete')
    requester.post(f'/exchanges/{exchange_id}/review', data={'rating': '5', 'body': 'Clear and helpful.'})
    helper.post(f'/exchanges/{exchange_id}/review', data={'rating': '4', 'body': 'A good exchange.'})
    requester.post(f'/exchanges/{exchange_id}/review', data={'rating': '1', 'body': 'Duplicate.'})

    with app.app_context():
        db = get_db()
        row = db.execute(
            'SELECT status FROM exchanges WHERE id = ?', (exchange_id,)
        ).fetchone()
        assert row['status'] == 'completed'
        assert db.execute(
            'SELECT COUNT(*) FROM trust_reviews WHERE exchange_id = ?', (exchange_id,)
        ).fetchone()[0] == 2
        entries = db.execute(
            'SELECT entry_type, delta_minutes FROM time_credit_ledger WHERE exchange_id = ? ORDER BY entry_type',
            (exchange_id,),
        ).fetchall()
        assert [(entry['entry_type'], entry['delta_minutes']) for entry in entries] == [
            ('exchange_credit', 30), ('exchange_debit', -30),
        ]
        balances = {
            row['username']: row['balance']
            for row in db.execute(
                'SELECT u.username, a.balance FROM time_credit_accounts a JOIN users u ON u.id = a.user_id'
            ).fetchall()
        }
        assert balances['requester'] == 30
        assert balances['helper'] == 90


def test_credit_ledger_is_append_only_nonnegative_and_exchange_credit_is_unique(clients):
    requester, helper, exchange_id = make_exchange(clients)
    helper.post(f'/exchanges/{exchange_id}/complete')
    requester.post(f'/exchanges/{exchange_id}/complete')
    helper.post(f'/exchanges/{exchange_id}/complete')
    with app.app_context():
        db = get_db()
        assert db.execute(
            'SELECT COUNT(*) FROM time_credit_ledger WHERE exchange_id = ?', (exchange_id,)
        ).fetchone()[0] == 2
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                'INSERT INTO time_credit_ledger (user_id, exchange_id, entry_type, delta_minutes) '
                'VALUES (?, ?, ?, ?)',
                (user_id('helper'), exchange_id, 'exchange_credit', 30),
            )
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                "UPDATE time_credit_ledger SET delta_minutes = 900 WHERE entry_type = 'opening'"
            )
        assert db.execute(
            'SELECT MIN(balance) FROM time_credit_accounts'
        ).fetchone()[0] >= 0


def test_insufficient_credit_rolls_back_second_completion(clients):
    requester, helper, exchange_id = make_exchange(clients)
    helper.post(f'/exchanges/{exchange_id}/complete')
    with app.app_context():
        db = get_db()
        db.execute(
            'UPDATE time_credit_accounts SET balance = 0 WHERE user_id = ?',
            (user_id('requester'),),
        )
        db.commit()
    requester.post(f'/exchanges/{exchange_id}/complete')
    with app.app_context():
        row = get_db().execute(
            'SELECT status, requester_completed, helper_completed FROM exchanges WHERE id = ?',
            (exchange_id,),
        ).fetchone()
        assert row['status'] == 'matched'
        assert row['requester_completed'] == 0
        assert row['helper_completed'] == 1
        assert get_db().execute(
            'SELECT balance FROM time_credit_accounts WHERE user_id = ?',
            (user_id('requester'),),
        ).fetchone()['balance'] == 0


def test_cancellation_requires_and_stores_a_reason(clients):
    requester, helper, exchange_id = make_exchange(clients)
    invalid = helper.post(
        f'/exchanges/{exchange_id}/cancel', data={'reason': 'No'}
    )
    assert invalid.status_code == 302
    helper.post(
        f'/exchanges/{exchange_id}/cancel',
        data={'reason': 'Our schedules no longer overlap.'},
    )
    with app.app_context():
        row = get_db().execute(
            'SELECT status, cancel_reason FROM exchanges WHERE id = ?', (exchange_id,)
        ).fetchone()
        assert row['status'] == 'cancelled'
        assert row['cancel_reason'] == 'Our schedules no longer overlap.'


def test_settings_are_saved_per_user_and_loaded_on_return(clients):
    client, _ = clients
    signup(client, 'settingsuser')
    saved = client.post('/settings?section=profile', data={
        'section': 'profile', 'city': 'Accra', 'show_in_nearby': 'on',
    })
    assert saved.status_code == 302
    client.post('/settings?section=appearance', data={
        'section': 'appearance', 'theme': 'light', 'high_contrast': 'on',
        'reduce_motion': 'on', 'larger_text': 'on',
    })
    client.post('/settings?section=focus', data={
        'section': 'focus', 'focus_mode': 'on', 'session_timer': '45',
        'digest_size': '10',
    })
    client.post('/settings?section=notifications', data={
        'section': 'notifications', 'in_app_alerts': 'on', 'email_digest': 'on',
        'quiet_hours': 'on', 'quiet_start': '21:30', 'quiet_end': '07:30',
        'orbit_announcements': 'on', 'type_messages': 'on', 'type_exchanges': 'on',
    })
    client.post('/settings?section=safety', data={
        'section': 'safety', 'safety_tips_before_meetings': 'on',
        'trusted_contact': 'trusted@example.com',
    })
    client.post('/settings?section=accessibility', data={
        'section': 'accessibility', 'high_contrast': 'on', 'reduce_motion': 'on',
        'larger_text': 'on',
    })
    client.post('/settings?section=low-data', data={
        'section': 'low-data', 'low_data_mode': 'on',
    })
    with app.app_context():
        row = get_db().execute(
            'SELECT city, settings_json FROM users WHERE username = ?',
            ('settingsuser',),
        ).fetchone()
        settings = json.loads(row['settings_json'])
        assert row['city'] == 'Accra'
        assert settings['privacy']['show_in_nearby'] is True
        assert settings['appearance']['theme'] == 'light'
        assert settings['appearance']['high_contrast'] is True
        assert settings['focus']['digest_size'] == 10
        assert settings['focus']['focus_mode'] is True
        assert settings['focus']['session_timer'] == '45'
        assert settings['notifications']['email_digest'] is True
        assert settings['notifications']['quiet_start'] == '21:30'
        assert settings['notifications']['types']['social'] is False
        assert settings['safety']['trusted_contact'] == 'trusted@example.com'
        assert settings['safety']['safety_tips_before_meetings'] is True
        assert settings['appearance']['low_data_mode'] is True
        assert settings['appearance']['reduce_motion'] is True
    loaded = client.get('/settings?section=appearance')
    assert loaded.status_code == 200
    assert b'value="light" selected' in loaded.data
    assert b'name="reduce_motion" checked' in loaded.data
    assert b'data-auto-save' in loaded.data
    assert b'zrydy-shell-rail' in loaded.data
    assert b'data-theme="light"' in loaded.data
    safety_page = client.get('/settings?section=safety')
    assert b'value="trusted@example.com"' in safety_page.data


def test_theme_toggle_saves_for_current_user_and_shell_uses_saved_theme(clients):
    client, _ = clients
    signup(client, 'themeuser')

    saved = client.post('/settings/theme', json={'theme': 'light'})
    assert saved.status_code == 200
    assert saved.json == {'theme': 'light'}
    page = client.get('/settings?section=appearance')
    assert b'data-theme="light"' in page.data
    assert b'light-mode' in page.data

    with app.app_context():
        own = get_db().execute(
            'SELECT settings_json FROM users WHERE username = ?', ('themeuser',)
        ).fetchone()
        assert json.loads(own['settings_json'])['appearance']['theme'] == 'light'


def test_websocket_requires_authenticated_session():
    client = socketio.test_client(app, flask_test_client=app.test_client())
    assert not client.is_connected()


def test_websocket_limits_history_to_chat_members(clients):
    owner, outsider = clients
    signup(owner, 'chatowner')
    owner.post('/groups/create', data={'name': 'Small group'})
    with app.app_context():
        group_id = get_db().execute(
            'SELECT id FROM groups WHERE name = ?', ('Small group',)
        ).fetchone()['id']
    signup(outsider, 'outsider')
    outsider_socket = socketio.test_client(app, flask_test_client=outsider)
    result = outsider_socket.emit(
        'chat:join', {'mode': 'group', 'group_id': group_id}, callback=True
    )
    assert result['ok'] is False
    assert 'authorized' in result['error']


def test_blocked_people_cannot_join_or_send_websocket_messages(clients):
    alice, bob = clients
    signup(alice, 'alice')
    signup(bob, 'bob')
    alice_id = user_id('alice')
    bob_id = user_id('bob')
    alice_socket = socketio.test_client(app, flask_test_client=alice)
    bob_socket = socketio.test_client(app, flask_test_client=bob)
    assert alice_socket.emit(
        'chat:join', {'mode': 'direct', 'peer_id': bob_id}, callback=True
    )['ok'] is True
    alice.post(f'/user/{bob_id}/block')
    blocked_join = alice_socket.emit(
        'chat:join', {'mode': 'direct', 'peer_id': bob_id}, callback=True
    )
    blocked_send = bob_socket.emit(
        'chat:send',
        {'mode': 'direct', 'peer_id': alice_id, 'body': 'Can you see this?'},
        callback=True,
    )
    assert blocked_join['ok'] is False
    assert blocked_send['ok'] is False
    assert 'Blocked' in blocked_send['error']
