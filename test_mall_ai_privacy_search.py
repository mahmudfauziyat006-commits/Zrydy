from uuid import uuid4

from app import app, get_db, LEGAL_TERMS_VERSION, LEGAL_PRIVACY_VERSION


def test_global_search_renders_a_real_results_page():
    app.config["TESTING"] = True
    response = app.test_client().get("/search")
    assert response.status_code == 200
    assert b"Discover Zrydy" in response.data
    assert b"Search all of Zrydy" in response.data


def test_global_search_accepts_a_query_and_renders_empty_state():
    app.config["TESTING"] = True
    response = app.test_client().get("/search?q=not-a-real-result")
    assert response.status_code == 200
    assert b"not-a-real-result" in response.data


def test_mall_ai_routes_common_feature_requests():
    app.config["TESTING"] = True
    client = app.test_client()
    cases = [
        ("find jobs", "/careers"),
        ("open my settings", "/settings"),
        ("take me to market", "/market"),
        ("show my property", "/property"),
        ("open privacy policy", "/privacy"),
    ]
    for query, expected_path in cases:
        response = client.post("/mall-ai/resolve", json={"query": query})
        assert response.status_code == 200
        assert response.get_json()["url"] == expected_path


def test_mall_ai_turns_other_queries_into_global_search():
    app.config["TESTING"] = True
    response = app.test_client().post(
        "/mall-ai/resolve",
        json={"query": "search for renewable energy"},
    )
    assert response.status_code == 200
    assert response.get_json()["url"] == "/search?q=renewable+energy"


def test_terms_and_privacy_pages_are_detailed_and_linked():
    app.config["TESTING"] = True
    client = app.test_client()
    terms = client.get("/terms")
    privacy = client.get("/privacy")
    assert terms.status_code == 200
    assert privacy.status_code == 200
    assert b"Acceptable use and prohibited conduct" in terms.data
    assert b"Public, private and restricted information" in privacy.data
    assert b"Mall AI" in privacy.data



def test_signup_records_the_policy_versions_accepted():
    app.config["TESTING"] = True
    client = app.test_client()
    username = "legal" + uuid4().hex[:12]
    response = client.post(
        "/signup",
        data={
            "full_name": "Legal Acceptance User",
            "username": username,
            "email": username + "@example.test",
            "password": "StrongPass123",
            "confirm_password": "StrongPass123",
        },
    )
    assert response.status_code == 302
    with app.app_context():
        row = get_db().execute(
            "SELECT terms_version, privacy_version, accepted_at FROM user_legal_acceptances "
            "WHERE user_id = (SELECT id FROM users WHERE username = ?)",
            (username,),
        ).fetchone()
    assert row is not None
    assert row["terms_version"] == LEGAL_TERMS_VERSION
    assert row["privacy_version"] == LEGAL_PRIVACY_VERSION
    assert row["accepted_at"] is not None


def test_mall_ai_is_friendly_and_offers_practical_tips():
    client = app.test_client()
    hello = client.post("/mall-ai/resolve", json={"query": "hello"})
    assert hello.status_code == 200
    assert "glad you’re here" in hello.get_json()["message"]
    assert "tip" in hello.get_json()

    guidance = client.post("/mall-ai/resolve", json={"query": "give me tips"})
    assert guidance.status_code == 200
    assert guidance.get_json()["url"] == "/help"
    assert "password" in guidance.get_json()["tip"].lower()


def test_mall_ai_routes_exact_business_profile_and_account_security_requests():
    client = app.test_client()
    business = client.post("/mall-ai/resolve", json={"query": "open business profile"})
    assert business.status_code == 200
    assert business.get_json()["url"] == "/businesses"

    security = client.post("/mall-ai/resolve", json={"query": "change password"})
    assert security.status_code == 200
    assert security.get_json()["url"] == "/profile"
    assert "8 characters" in security.get_json()["tip"]


def test_mall_ai_gives_a_conversational_fallback_for_unknown_intent():
    client = app.test_client()
    response = client.post("/mall-ai/resolve", json={"query": "help me find a graphic designer"})
    data = response.get_json()
    assert response.status_code == 200
    assert "I’ll help you look for" in data["message"]
    assert data["url"].startswith("/search?q=")
