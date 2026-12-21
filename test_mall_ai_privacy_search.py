from app import app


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
