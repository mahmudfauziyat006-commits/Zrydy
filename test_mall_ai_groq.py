import httpx

import app as app_module


class FakeGroqResponse:
    def raise_for_status(self):
        return None

    def json(self):
        return {'choices': [{'message': {'content': 'Here is a practical plan: start with your audience, offer, and launch message.'}}]}


def test_open_ended_chat_uses_groq_without_sending_account_context(monkeypatch):
    app_module.app.config['TESTING'] = True
    monkeypatch.setenv('GROQ_API_KEY', 'test-key-only')
    captured = {}

    def fake_post(url, **kwargs):
        captured['url'] = url
        captured.update(kwargs)
        return FakeGroqResponse()

    monkeypatch.setattr(app_module.httpx, 'post', fake_post)
    with app_module.app.test_client() as client:
        response = client.post('/mall-ai/resolve', json={'query': 'Can you help me plan a business launch?'})
    assert response.status_code == 200
    assert response.get_json()['kind'] == 'chat'
    assert 'practical plan' in response.get_json()['message']
    assert captured['json']['messages'][-1] == {'role': 'user', 'content': 'Can you help me plan a business launch?'}
    assert len(captured['json']['messages']) == 2
    assert captured['json']['max_tokens'] <= 350


def test_groq_failure_uses_local_fallback(monkeypatch):
    app_module.app.config['TESTING'] = True
    monkeypatch.setenv('GROQ_API_KEY', 'test-key-only')

    def failed_post(*args, **kwargs):
        raise httpx.ConnectError('offline')

    monkeypatch.setattr(app_module.httpx, 'post', failed_post)
    with app_module.app.test_client() as client:
        response = client.post('/mall-ai/resolve', json={'query': 'Can you help me plan a business launch?'})
    assert response.status_code == 200
    assert response.get_json()['kind'] == 'chat'
    assert 'I’m listening' in response.get_json()['message']


def test_explicit_search_stays_local_and_does_not_call_groq(monkeypatch):
    app_module.app.config['TESTING'] = True
    monkeypatch.setenv('GROQ_API_KEY', 'test-key-only')

    def unexpected_post(*args, **kwargs):
        raise AssertionError('Groq must not run for explicit search intent')

    monkeypatch.setattr(app_module.httpx, 'post', unexpected_post)
    with app_module.app.test_client() as client:
        response = client.post('/mall-ai/resolve', json={'query': 'Search for restaurants in Lagos'})
    assert response.status_code == 200
    assert response.get_json()['kind'] == 'search'
    assert response.get_json()['url'].startswith('/search?q=')
