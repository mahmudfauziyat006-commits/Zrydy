from app import app


def test_like_and_comment_are_supported():
    client = app.test_client()
    client.post(
        '/signup',
        data={
            'full_name': 'Tester User',
            'username': 'tester',
            'email': 'tester@example.com',
            'password': 'secret123',
            'confirm_password': 'secret123',
        },
        follow_redirects=True,
    )

    from app import get_db
    with app.app_context():
        category_id = get_db().execute(
            "SELECT id FROM categories WHERE slug = 'personal'"
        ).fetchone()['id']

    client.post(
        '/create-post',
        data={
            'content': 'Hello world',
            'post_type': 'text',
            'categories': [str(category_id)],
        },
        follow_redirects=True,
    )

    with app.app_context():
        post_id = get_db().execute(
            "SELECT id FROM posts WHERE user_id = (SELECT id FROM users WHERE username = 'tester') "
            "ORDER BY id DESC LIMIT 1"
        ).fetchone()['id']
    like_response = client.post(f'/post/{post_id}/like', follow_redirects=True)
    assert like_response.status_code == 200
    assert b'like' in like_response.data.lower()

    comment_response = client.post(
        f'/post/{post_id}/comment',
        data={'comment': 'Nice post!'},
        follow_redirects=True,
    )
    assert comment_response.status_code == 200
    assert b'Nice post!' in comment_response.data


def test_dashboard_mentions_share_and_video_duration_limit():
    client = app.test_client()
    response = client.get('/dashboard')
    assert response.status_code == 200
    html = response.get_data(as_text=True).lower()
    assert 'share' in html
    assert '10 minutes' in html or '10-minute' in html
    assert 'navigator.share' in html or 'share via' in html
