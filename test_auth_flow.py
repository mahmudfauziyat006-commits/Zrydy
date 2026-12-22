import io
import re

import pytest

from app import app


@pytest.fixture
def client(tmp_path):
    app.config['TESTING'] = True
    app.config['DATABASE'] = str(tmp_path / 'users.db')
    app.config['SECRET_KEY'] = 'test-secret-key'
    from app import init_db
    init_db()
    with app.test_client() as client:
        yield client


def test_signup_and_login_flow(client):
    signup = client.post(
        '/signup',
        data={
            'full_name': 'Jane Doe',
            'username': 'janedoe',
            'email': 'jane@example.com',
            'password': 'secret123',
            'confirm_password': 'secret123',
        },
        follow_redirects=True,
    )

    assert signup.status_code == 200
    assert b'dashboard' in signup.data.lower()

    client.post('/logout')

    login = client.post(
        '/login',
        data={
            'username': 'janedoe',
            'password': 'secret123',
        },
        follow_redirects=True,
    )

    assert login.status_code == 200
    assert b'dashboard' in login.data.lower()


def test_logout_then_login_accepts_username_case(client):
    client.post(
        '/signup',
        data={
            'full_name': 'Case User',
            'username': 'caseuser',
            'email': 'case@example.com',
            'password': 'secret123',
            'confirm_password': 'secret123',
        },
        follow_redirects=True,
    )
    logout = client.post('/logout')
    assert logout.status_code == 302

    login = client.post(
        '/login',
        data={'username': 'CaseUser', 'password': 'secret123'},
        follow_redirects=True,
    )
    assert login.status_code == 200
    assert b'dashboard' in login.data.lower()


def test_stale_session_redirects_to_login_instead_of_server_error(client):
    with client.session_transaction() as session:
        session['user_id'] = 999999
        session['username'] = 'deleted-user'

    response = client.get('/dashboard', follow_redirects=True)
    assert response.status_code == 200
    assert b'session expired' in response.data.lower()


def test_admin_can_view_users_only_after_explicit_bootstrap(client, monkeypatch):
    monkeypatch.setenv('BOOTSTRAP_ADMIN_USERNAME', 'secureadmin')
    monkeypatch.setenv('BOOTSTRAP_ADMIN_EMAIL', 'secureadmin@example.com')
    monkeypatch.setenv('BOOTSTRAP_ADMIN_PASSWORD', 'test-only-bootstrap-password-2026')
    from app import init_db
    init_db()
    login = client.post(
        '/login',
        data={
            'username': 'secureadmin',
            'password': 'test-only-bootstrap-password-2026',
        },
        follow_redirects=True,
    )

    assert login.status_code == 200
    response = client.get('/admin')
    assert response.status_code == 200
    assert b'Admin' in response.data or b'admin' in response.data.lower()


def test_profile_page_shows_user_data(client):
    client.post('/signup', data={
        'full_name': 'Profile User',
        'username': 'profileuser',
        'email': 'profile@example.com',
        'password': 'profilepass123',
        'confirm_password': 'profilepass123',
    }, follow_redirects=True)

    response = client.get('/profile')
    assert response.status_code == 200
    assert b'Profile' in response.data
    assert b'Change password' in response.data
    assert b'Quiet / Decompression Mode' in response.data


def test_forgot_password_cannot_reset_password_by_username(client):
    client.post(
        '/signup',
        data={
            'full_name': 'Reset User',
            'username': 'resetuser',
            'email': 'reset@example.com',
            'password': 'oldpass123',
            'confirm_password': 'oldpass',
        },
        follow_redirects=True,
    )

    reset = client.post(
        '/forgot-password',
        data={
            'username': 'resetuser',
            'new_password': 'newpass123',
            'confirm_password': 'newpass123',
        },
        follow_redirects=True,
    )

    assert reset.status_code == 200
    assert b'verified email' in reset.data.lower()

    logout = client.post('/logout')
    assert logout.status_code == 302

    login = client.post(
        '/login',
        data={
            'username': 'resetuser',
            'password': 'oldpass123',
        },
        follow_redirects=True,
    )

    assert login.status_code == 200
    assert b'dashboard' in login.data.lower()


def test_password_reset_email_uses_configured_origin(client, monkeypatch):
    from zrydy.services import auth as auth_service

    client.post(
        '/signup',
        data={
            'full_name': 'Reset Link User',
            'username': 'resetlinkuser',
            'email': 'reset-link@example.com',
            'password': 'old-password-123',
            'confirm_password': 'old-password-123',
        },
        follow_redirects=True,
    )
    monkeypatch.setitem(app.config, 'PUBLIC_BASE_URL', 'https://social.example.test')
    monkeypatch.setitem(app.config, 'SMTP_HOST', 'smtp.example.test')
    monkeypatch.setitem(app.config, 'MAIL_FROM', 'no-reply@example.test')
    delivered = []
    monkeypatch.setattr(
        auth_service,
        '_send_email',
        lambda recipient, subject, body: delivered.append((recipient, subject, body)),
    )

    response = client.post(
        '/forgot-password',
        base_url='http://attacker.example',
        data={'email': 'reset-link@example.com'},
    )

    assert response.status_code == 200
    assert len(delivered) == 1
    assert 'https://social.example.test/reset-password/' in delivered[0][2]
    assert 'attacker.example' not in delivered[0][2]


def test_password_change_requires_current_password(client):
    client.post('/signup', data={
        'full_name': 'Password User',
        'username': 'passworduser',
        'email': 'password@example.com',
        'password': 'old-password-123',
        'confirm_password': 'old-password-123',
    })
    rejected = client.post('/change-password', data={
        'current_password': 'wrong-password',
        'new_password': 'new-password-1234',
        'confirm_password': 'new-password-1234',
    }, follow_redirects=True)
    assert b'Current password is incorrect.' in rejected.data

    changed = client.post('/change-password', data={
        'current_password': 'old-password-123',
        'new_password': 'new-password-1234',
        'confirm_password': 'new-password-1234',
    }, follow_redirects=True)
    assert b'Password changed successfully.' in changed.data

    client.post('/logout')
    login = client.post('/login', data={
        'username': 'passworduser',
        'password': 'new-password-1234',
    }, follow_redirects=True)
    assert login.status_code == 200
    assert b'dashboard' in login.data.lower()


def test_csrf_rejects_missing_tokens_and_accepts_valid_form_token(client):
    login_page = client.get('/login')
    match = re.search(rb'name="csrf_token" value="([^"]+)"', login_page.data)
    assert match
    token = match.group(1).decode()
    app.config['TESTING'] = False
    try:
        rejected = client.post('/login', data={'username': 'missing', 'password': 'wrong'})
        accepted = client.post('/login', data={
            'username': 'missing',
            'password': 'wrong',
            'csrf_token': token,
        })
        assert rejected.status_code == 400
        assert accepted.status_code == 200
    finally:
        app.config['TESTING'] = True


def test_user_can_create_post_in_feed(client):
    client.post(
        '/signup',
        data={
            'full_name': 'Social User',
            'username': 'socialuser',
            'email': 'social@example.com',
            'password': 'socialpass',
            'confirm_password': 'socialpass',
        },
        follow_redirects=True,
    )

    with app.app_context():
        from app import get_db
        category_id = get_db().execute(
            "SELECT id FROM categories WHERE slug = 'personal'"
        ).fetchone()['id']
    image = (io.BytesIO(b'\xff\xd8\xff\xe0' + b'valid-jpeg-test-data'), 'profile.jpg')
    response = client.post(
        '/create-post',
        data={
            'content': 'A new social post',
            'post_type': 'image',
            'categories': [str(category_id)],
            'media': image,
        },
        content_type='multipart/form-data',
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert b'A new social post' in response.data
    assert b'class="post-media' in response.data


def test_signup_requires_at_least_eight_password_characters(client):
    short = client.post('/signup', data={
        'full_name': 'Short Password',
        'username': 'shortpassword',
        'email': 'short-password@example.com',
        'password': '1234567',
        'confirm_password': '1234567',
    }, follow_redirects=True)
    assert short.status_code == 200
    assert b'at least 8 characters' in short.data

    valid = client.post('/signup', data={
        'full_name': 'Eight Character',
        'username': 'eightcharacter',
        'email': 'eight-character@example.com',
        'password': '12345678',
        'confirm_password': '12345678',
    }, follow_redirects=True)
    assert valid.status_code == 200
    assert b'dashboard' in valid.data.lower()


def test_change_password_requires_eight_characters(client):
    client.post('/signup', data={
        'full_name': 'Password Change',
        'username': 'passwordchange',
        'email': 'password-change@example.com',
        'password': 'oldpass123',
        'confirm_password': 'oldpass123',
    }, follow_redirects=True)
    response = client.post('/change-password', data={
        'current_password': 'oldpass123',
        'new_password': '1234567',
        'confirm_password': '1234567',
    }, follow_redirects=True)
    assert response.status_code == 200
    assert b'at least 8 characters' in response.data
