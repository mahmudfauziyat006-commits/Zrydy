from urllib.parse import parse_qs, urlsplit

import app as app_module
from app import app


def ask(client, message):
    response = client.post('/mall-ai/resolve', json={'query': message})
    assert response.status_code == 200
    return response.get_json()


def test_greeting_is_a_chat_reply_not_a_search():
    app.config['TESTING'] = True
    with app.test_client() as client:
        result = ask(client, "Hey dude, what's up?")
    assert result['kind'] == 'chat'
    assert 'Good to see you' in result['message']
    assert 'url' not in result


def test_general_feature_question_is_explained_not_searched():
    app.config['TESTING'] = True
    with app.test_client() as client:
        result = ask(client, "What is a business profile?")
    assert result['kind'] == 'chat'
    assert 'dedicated page' in result['message']
    assert 'url' not in result


def test_mentioning_settings_does_not_automatically_navigate():
    app.config['TESTING'] = True
    with app.test_client() as client:
        result = ask(client, "I was looking at settings earlier. How are you?")
    assert result['kind'] == 'chat'
    assert 'url' not in result


def test_explicit_search_returns_search_destination():
    app.config['TESTING'] = True
    with app.test_client() as client:
        result = ask(client, "Search for restaurants in Lagos")
    assert result['kind'] == 'search'
    assert result['url'].startswith('/search?q=')
    assert parse_qs(urlsplit(result['url']).query)['q'] == ['restaurants in Lagos']


def test_explicit_navigation_returns_exact_destination():
    app.config['TESTING'] = True
    with app.test_client() as client:
        result = ask(client, "Open my messages")
    assert result['kind'] == 'navigation'
    assert result['url'].endswith('/messages')


def test_password_question_gets_guidance_without_search():
    app.config['TESTING'] = True
    with app.test_client() as client:
        result = ask(client, "How do I change my password?")
    assert result['kind'] == 'chat'
    assert 'Settings' in result['message']
    assert 'url' not in result



def test_business_profile_navigation_is_explicit():
    app.config['TESTING'] = True
    with app.test_client() as client:
        result = ask(client, "Open my business profile")
    assert result['kind'] == 'navigation'
    assert result['url'].endswith('/business/manage')


def test_business_search_uses_business_directory():
    app.config['TESTING'] = True
    with app.test_client() as client:
        result = ask(client, "Search for businesses in Lagos")
    assert result['kind'] == 'search'
    assert result['url'].startswith('/businesses?q=')
    assert parse_qs(urlsplit(result['url']).query)['q'] == ['Lagos']


def test_contact_support_requests_open_the_real_contact_page():
    app.config['TESTING'] = True
    for message in (
        'I want to contact support',
        'contact support',
        'How can I talk to the support team?',
    ):
        with app.test_client() as client:
            result = ask(client, message)
        assert result['kind'] == 'navigation'
        assert result['url'].endswith('/contact')
        assert result['label'] == 'Contact Support'


def test_contact_page_exposes_phone_and_email_support_channels():
    app.config['TESTING'] = True
    with app.test_client() as client:
        response = client.get('/contact')
    assert response.status_code == 200
    assert b'tel:08113373935' in response.data
    assert b'mailto:mahmudhafeez001@gmail.com' in response.data


def test_other_member_account_deletion_is_redirected_to_account_reporting(monkeypatch):
    app.config['TESTING'] = True

    def provider_must_not_run(_query):
        raise AssertionError('Third-party account moderation requests must be handled locally.')

    monkeypatch.setattr(app_module, 'generate_mall_ai_reply', provider_must_not_run)
    with app.test_client() as client:
        result = ask(client, 'I want to delete another user account')

    assert result['kind'] == 'chat'
    assert result['url'].endswith('/friends')
    assert 'Report account' in result['message']
    assert 'moderation' in result['message'].lower()
    assert 'authorized' in result['message'].lower()


def test_yes_continues_the_previous_offer_to_contact_support():
    app.config['TESTING'] = True
    with app.test_client() as client:
        first = ask(client, 'I want to delete another user account')
        assert first['kind'] == 'chat'
        follow_up = ask(client, 'yeah')

    assert follow_up['kind'] == 'navigation'
    assert follow_up['url'].endswith('/contact')
    assert follow_up['label'] == 'Contact Support'


def test_own_account_deletion_uses_the_actual_profile_data_controls():
    app.config['TESTING'] = True
    with app.test_client() as client:
        result = ask(client, 'How do I delete my account?')

    assert result['kind'] == 'chat'
    assert result['url'].endswith('/profile')
    assert 'Your data' in result['message']
    assert 'current password' in result['message']
    assert 'permanently' in result['message'].lower()
