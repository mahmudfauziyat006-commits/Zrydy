from io import BytesIO

from PIL import Image

from app import app, get_db, init_db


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


def make_jpeg_with_metadata():
    image = Image.new("RGB", (32, 24), color=(20, 80, 120))
    exif = Image.Exif()
    exif[0x010E] = "PRIVATE LOCATION METADATA"
    output = BytesIO()
    image.save(output, format="JPEG", exif=exif)
    image.close()
    output.seek(0)
    return output


def create_published_property(client):
    response = client.post(
        "/businesses/new",
        data={"name": "Map Gallery Homes", "business_type": "real_estate", "visibility": "public"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    response = client.post(
        "/businesses/map-gallery-homes/properties/new",
        data={
            "title": "Map gallery test home",
            "transaction_type": "sale",
            "property_type": "house",
            "description": "A comfortable family home with a garden and nearby transport.",
            "country_code": "NG",
            "city": "Lagos",
            "price_amount": "85000000",
            "price_currency": "NGN",
            "price_period": "one_time",
            "latitude": "6.60241",
            "longitude": "3.35151",
            "status": "published",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    with app.app_context():
        return get_db().execute(
            "SELECT id FROM property_listings WHERE slug = 'map-gallery-test-home'"
        ).fetchone()["id"]


def test_property_photo_gallery_strips_metadata_and_is_public_only_when_listing_is_public(tmp_path):
    app.config["TESTING"] = True
    app.config["DATABASE_URL"] = ""
    app.config["DATABASE"] = str(tmp_path / "property-gallery.db")
    app.config["SECRET_KEY"] = "property-gallery-test-secret"
    app.config["UPLOAD_FOLDER"] = str(tmp_path / "public-uploads")
    app.config["CAREER_PRIVATE_UPLOAD_FOLDER"] = str(tmp_path / "private-uploads")
    app.config["PRODUCTION_MODE"] = False
    init_db()
    with app.test_client() as client:
        assert signup(client, "galleryowner", "gallery@example.com").status_code == 200
        property_id = create_published_property(client)
        gallery_url = f"/businesses/map-gallery-homes/properties/{property_id}/gallery"
        gallery = client.get(gallery_url)
        assert gallery.status_code == 200
        assert b"Approximate map location" in gallery.data

        invalid = client.post(
            gallery_url,
            data={"property_image": (BytesIO(b"not an image"), "fake.jpg", "image/jpeg")},
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        assert invalid.status_code == 200
        assert b"do not match" in invalid.data.lower()

        uploaded = client.post(
            gallery_url,
            data={
                "alt_text": "Front exterior of the home",
                "make_cover": "1",
                "property_image": (make_jpeg_with_metadata(), "front.jpg", "image/jpeg"),
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        assert uploaded.status_code == 200
        assert b"added to the public gallery" in uploaded.data.lower()

        with app.app_context():
            photo = get_db().execute(
                "SELECT * FROM property_images WHERE property_id = ?",
                (property_id,),
            ).fetchone()
            listing = get_db().execute(
                "SELECT latitude, longitude FROM property_listings WHERE id = ?",
                (property_id,),
            ).fetchone()
            assert photo["is_cover"] == 1
            assert str(listing["latitude"]) == "6.602"
            assert str(listing["longitude"]) == "3.352"
            storage_key = photo["storage_key"]
            image_id = photo["id"]
            stored_path = tmp_path / "public-uploads" / storage_key

        assert stored_path.is_file()
        with Image.open(stored_path) as stored:
            assert stored.getexif().get(0x010E) is None
            assert "exif" not in stored.info

        public_page = client.get(f"/property/{property_id}")
        assert public_page.status_code == 200
        assert b"Front exterior of the home" in public_page.data
        assert b"openstreetmap.org" in public_page.data
        image_response = client.get(f"/property/images/{image_id}")
        assert image_response.status_code == 200
        assert image_response.mimetype == "image/jpeg"
        assert image_response.headers["Cache-Control"] == "public, max-age=3600"

        discovery = client.get("/property")
        assert discovery.status_code == 200
        assert b"Explore on the map" in discovery.data
        assert b"6.602" in discovery.data

        moved = client.post(
            f"/businesses/map-gallery-homes/properties/{property_id}/map-location",
            data={"latitude": "6.611", "longitude": "3.355"},
            follow_redirects=True,
        )
        assert moved.status_code == 200
        with app.app_context():
            coordinates = get_db().execute(
                "SELECT latitude, longitude FROM property_listings WHERE id = ?",
                (property_id,),
            ).fetchone()
            assert str(coordinates["latitude"]) == "6.611"
            assert str(coordinates["longitude"]) == "3.355"

        invalid_coordinates = client.post(
            f"/businesses/map-gallery-homes/properties/{property_id}/map-location",
            data={"latitude": "95", "longitude": "3"},
            follow_redirects=True,
        )
        assert invalid_coordinates.status_code == 200
        assert b"Latitude must be between" in invalid_coordinates.data

        removed = client.post(
            f"/businesses/map-gallery-homes/properties/{property_id}/gallery/{image_id}/delete",
            follow_redirects=True,
        )
        assert removed.status_code == 200
        assert not stored_path.exists()
        assert client.get(f"/property/images/{image_id}").status_code == 404
