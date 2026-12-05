import pytest

from app import app


@pytest.fixture
def client(tmp_path):
    previous_testing = app.config['TESTING']
    previous_database = app.config['DATABASE']
    app.config['TESTING'] = True
    app.config['DATABASE'] = str(tmp_path / 'profile-mobile.db')
    from app import init_db
    init_db()
    try:
        with app.test_client() as test_client:
            yield test_client
    finally:
        app.config['TESTING'] = previous_testing
        app.config['DATABASE'] = previous_database


def test_public_footer_links_and_media_access(client):
    response = client.get('/')
    html = response.get_data(as_text=True)
    assert '/about' in html
    assert '/contact' in html
    assert '/help' in html
    assert 'navigator.mediaDevices.getUserMedia' in html or 'mediaDevices' in html


def test_shared_navigation_has_five_mobile_destinations_and_marks_current_page(client):
    client.post('/signup', data={
        'full_name': 'Navigation User',
        'username': 'navigationuser',
        'email': 'navigation@example.com',
        'password': 'secure-password-2026',
        'confirm_password': 'secure-password-2026',
    })

    home = client.get('/dashboard')
    assert home.status_code == 200
    assert home.data.count(b'class="dock-item') == 5
    assert b'class="dock-item dock-create"' in home.data
    assert b'aria-label="Primary navigation"' in home.data
    assert b'aria-current="page"' in home.data
    assert b'>Explore</small>' in home.data
    assert b'id="desktop-create"' in home.data

    explore = client.get('/dashboard?explore=1')
    assert explore.status_code == 200
    assert b'href="/dashboard?explore=1" aria-label="Explore" aria-current="page"' in explore.data


def test_profile_allows_username_and_account_updates(client):
    client.post('/signup', data={
        'full_name': 'Jane Doe',
        'username': 'janedoe',
        'email': 'jane@example.com',
        'password': 'secret123',
        'confirm_password': 'secret123',
    }, follow_redirects=True)

    response = client.get('/profile')
    html = response.get_data(as_text=True)
    assert 'name="full_name"' in html
    assert 'name="username"' in html
    assert 'name="email"' in html
    assert 'name="bio"' in html

    update = client.post('/profile', data={
        'full_name': 'Jane Updated',
        'username': 'janeupdated',
        'email': 'janeupdated@example.com',
        'bio': 'New bio',
    }, follow_redirects=True)
    assert update.status_code == 200
    assert b'Profile updated' in update.data
