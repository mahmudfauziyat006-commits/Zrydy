from app import app, get_db, init_db
from zrydy.services.property import normalize_saved_property_search, property_search_matches


def signup(client, username, email):
    return client.post(
        "/signup",
        data={
            "full_name": username.title(),
            "username": username,
            "email": email,
            "password": "ZrydyTestPass2026!",
            "confirm_password": "ZrydyTestPass2026!",
        },
        follow_redirects=True,
    )


def create_matching_listing(client):
    response = client.post(
        "/businesses/new",
        data={"name": "Property Search Homes", "business_type": "real_estate", "visibility": "public"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    response = client.post(
        "/businesses/property-search-homes/properties/new",
        data={
            "title": "Two bedroom house near Ikeja",
            "transaction_type": "sale",
            "property_type": "house",
            "description": "A comfortable two bedroom family house near Ikeja transport and shopping.",
            "country_code": "NG",
            "city": "Lagos",
            "neighborhood": "Ikeja",
            "price_amount": "75000000",
            "price_currency": "NGN",
            "price_period": "one_time",
            "status": "published",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    with app.app_context():
        return get_db().execute(
            "SELECT id FROM property_listings WHERE slug = 'two-bedroom-house-near-ikeja'"
        ).fetchone()["id"]


def test_saved_property_search_and_new_listing_alert_are_user_owned(tmp_path):
    app.config["TESTING"] = True
    app.config["DATABASE_URL"] = ""
    app.config["DATABASE"] = str(tmp_path / "property-searches.db")
    app.config["SECRET_KEY"] = "property-search-test-secret"
    app.config["UPLOAD_FOLDER"] = str(tmp_path / "public-uploads")
    app.config["CAREER_PRIVATE_UPLOAD_FOLDER"] = str(tmp_path / "private-uploads")
    app.config["PRODUCTION_MODE"] = False
    init_db()
    with app.test_client() as client:
        assert signup(client, "propertybuyer", "buyer@example.com").status_code == 200
        saved = client.post(
            "/property/saved-searches",
            data={
                "name": "Ikeja family homes",
                "search": "Ikeja",
                "transaction_type": "sale",
                "property_type": "house",
                "country_code": "NG",
                "city": "Lagos",
                "min_price": "70000000",
                "max_price": "90000000",
                "price_currency": "NGN",
                "alert_enabled": "1",
            },
            follow_redirects=True,
        )
        assert saved.status_code == 200
        assert b"Ikeja family homes" in saved.data
        assert b"Alerts on" in saved.data

        with app.app_context():
            search = get_db().execute(
                "SELECT id FROM property_saved_searches WHERE user_id = (SELECT id FROM users WHERE username = 'propertybuyer')"
            ).fetchone()
            search_id = search["id"]

        client.post("/logout")
        assert signup(client, "propertyseller", "seller@example.com").status_code == 200
        property_id = create_matching_listing(client)

        with app.app_context():
            buyer_id = get_db().execute(
                "SELECT id FROM users WHERE username = 'propertybuyer'"
            ).fetchone()["id"]
            alerts = get_db().execute(
                "SELECT * FROM notifications WHERE user_id = ? AND kind = 'property'",
                (buyer_id,),
            ).fetchall()
            assert len(alerts) == 1
            assert "Ikeja family homes" in alerts[0]["body"]
            assert alerts[0]["target_url"] == f"/property/{property_id}"
            assert get_db().execute(
                "SELECT COUNT(*) AS total FROM property_search_alert_events WHERE saved_search_id = ? AND property_id = ?",
                (search_id, property_id),
            ).fetchone()["total"] == 1

        # Re-publishing the same listing must not generate duplicate alert events.
        client.post(
            f"/businesses/property-search-homes/properties/{property_id}/status",
            data={"status": "published"},
            follow_redirects=True,
        )
        with app.app_context():
            assert get_db().execute(
                "SELECT COUNT(*) AS total FROM property_search_alert_events WHERE saved_search_id = ? AND property_id = ?",
                (search_id, property_id),
            ).fetchone()["total"] == 1
            assert get_db().execute(
                "SELECT COUNT(*) AS total FROM notifications WHERE user_id = ? AND kind = 'property'",
                (buyer_id,),
            ).fetchone()["total"] == 1

        # A different account cannot modify or delete the buyer's saved search.
        assert client.post(
            f"/property/saved-searches/{search_id}/alerts",
            data={"enabled": "0"},
        ).status_code == 404
        assert client.post(
            f"/property/saved-searches/{search_id}/delete"
        ).status_code == 404

        client.post("/logout")
        client.post("/login", data={"username": "propertybuyer", "password": "ZrydyTestPass2026!"})
        searches = client.get("/property/saved-searches")
        assert searches.status_code == 200
        assert b"Ikeja family homes" in searches.data
        disabled = client.post(
            f"/property/saved-searches/{search_id}/alerts",
            data={"enabled": "0"},
            follow_redirects=True,
        )
        assert disabled.status_code == 200
        assert b"Alerts off" in disabled.data
        deleted = client.post(
            f"/property/saved-searches/{search_id}/delete",
            follow_redirects=True,
        )
        assert deleted.status_code == 200
        assert b"No saved searches yet" in deleted.data


def test_saved_search_validation_and_currency_safe_matching():
    normalized = normalize_saved_property_search({
        "name": "Lagos rentals",
        "city": "Lagos",
        "transaction_type": "rent",
        "min_price": "100000",
        "max_price": "200000",
        "price_currency": "NGN",
        "alert_enabled": "1",
    })
    assert normalized["price_currency"] == "NGN"
    assert normalized["alert_enabled"] is True
    listing = {
        "title": "Apartment in Ikeja",
        "description": "Two bedroom flat",
        "city": "Lagos",
        "neighborhood": "Ikeja",
        "business_name": "Homes Ltd",
        "transaction_type": "rent",
        "property_type": "apartment",
        "country_code": "NG",
        "price_currency": "NGN",
        "price_amount": "150000",
    }
    saved = {
        "search_text": "",
        "transaction_type": "rent",
        "property_type": "apartment",
        "country_code": "NG",
        "city": "Lagos",
        "min_price": "100000",
        "max_price": "200000",
        "price_currency": "NGN",
    }
    assert property_search_matches(saved, listing)
    assert not property_search_matches({**saved, "price_currency": "USD"}, listing)
    try:
        normalize_saved_property_search({
            "name": "Broken price filter", "min_price": "100", "max_price": "200",
        })
    except ValueError as exc:
        assert "currency" in str(exc).lower()
    else:
        raise AssertionError("Price filter without currency must be rejected")
