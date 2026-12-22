from urllib.parse import parse_qs, urlsplit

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
    assert 'Heyyy' in result['message']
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
