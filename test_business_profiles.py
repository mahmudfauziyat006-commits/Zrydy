from app import app, get_db, init_db


def test_business_profile_can_be_created_and_viewed(tmp_path):
    original_database = app.config['DATABASE']
    original_database_url = app.config['DATABASE_URL']
    app.config['DATABASE'] = str(tmp_path / 'business-test.sqlite3')
    app.config['DATABASE_URL'] = ''
    app.config['TESTING'] = True
    try:
        init_db()
        with app.app_context():
            db = get_db()
            cursor = db.execute(
                "INSERT INTO users (full_name, username, email, password_hash, bio, profile_picture) VALUES (?, ?, ?, ?, ?, ?)",
                ('Test Owner', 'businessowner', 'owner@example.test', 'not-a-login-hash', '', ''),
            )
            owner_id = cursor.lastrowid
            db.commit()
        with app.test_client() as client:
            with client.session_transaction() as session:
                session['user_id'] = owner_id
                session['username'] = 'businessowner'
            response = client.post('/business/manage', data={
                'business_name': 'Bright Future Foods',
                'category': 'Food & Restaurants',
                'tagline': 'Fresh meals, made with care',
                'description': 'Local food and catering services.',
                'location': 'Lagos',
                'website': 'https://example.test',
                'contact_email': 'hello@example.test',
                'contact_phone': '+2348000000000',
            }, follow_redirects=True)
            assert response.status_code == 200
            assert b'Bright Future Foods' in response.data
            directory = client.get('/businesses?q=foods')
            assert directory.status_code == 200
            assert b'Bright Future Foods' in directory.data
    finally:
        app.config['DATABASE'] = original_database
        app.config['DATABASE_URL'] = original_database_url


def test_business_profile_workspace_requires_login():
    with app.test_client() as client:
        response = client.get('/business/manage')
        assert response.status_code in (302, 401)
