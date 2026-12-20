from __future__ import annotations

import io

import pytest
from PIL import Image

from test_market_workflows import app, get_db, init_db, signup


@pytest.fixture
def client(tmp_path):
    app.config["TESTING"] = True
    app.config["DATABASE_URL"] = ""
    app.config["DATABASE"] = str(tmp_path / "market-gallery.db")
    app.config["SECRET_KEY"] = "market-gallery-test-secret"
    app.config["PUBLIC_BASE_URL"] = "https://zrydy.example.test"
    app.config["UPLOAD_FOLDER"] = str(tmp_path / "uploads")
    init_db()
    with app.test_client() as test_client:
        yield test_client


def _jpeg_bytes(with_exif: bool = False) -> bytes:
    image = Image.new("RGB", (48, 32), (40, 120, 180))
    output = io.BytesIO()
    exif = Image.Exif()
    if with_exif:
        exif[315] = "Private camera owner"
    image.save(output, format="JPEG", quality=90, exif=exif)
    image.close()
    return output.getvalue()


def _create_public_market_listing(client):
    assert signup(client, "galleryowner", "galleryowner@example.com").status_code == 200
    client.post(
        "/businesses/new",
        data={"name": "Gallery Shop", "business_type": "retail", "visibility": "public"},
        follow_redirects=True,
    )
    created = client.post(
        "/businesses/gallery-shop/listings/new",
        data={
            "title": "Gallery test product", "listing_type": "product",
            "category": "Accessories",
            "description": "A useful product with clear specifications and customer support.",
            "price_type": "fixed", "price_amount": "2500",
            "price_currency": "NGN", "country_code": "NG", "city": "Lagos",
            "status": "published",
        },
        follow_redirects=True,
    )
    assert created.status_code == 200
    with app.app_context():
        listing_id = get_db().execute(
            "SELECT id FROM business_listings WHERE slug = 'gallery-test-product'"
        ).fetchone()["id"]
    return listing_id


def test_market_gallery_upload_cover_public_display_and_delete(client):
    listing_id = _create_public_market_listing(client)
    gallery_url = f"/businesses/gallery-shop/listings/{listing_id}/gallery"
    page = client.get(gallery_url)
    assert page.status_code == 200
    assert b"Add product or service photos" in page.data

    first = client.post(
        gallery_url,
        data={
            "listing_image": (io.BytesIO(_jpeg_bytes(with_exif=True)), "front.jpg", "image/jpeg"),
            "alt_text": "Front view of the product",
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert first.status_code == 200
    assert b"photo added to the public gallery" in first.data.lower()

    with app.app_context():
        images = get_db().execute(
            "SELECT id, storage_key, is_cover, size_bytes FROM business_listing_images WHERE listing_id = ?",
            (listing_id,),
        ).fetchall()
        assert len(images) == 1
        first_id = images[0]["id"]
        assert images[0]["is_cover"] == 1
        assert images[0]["storage_key"].startswith("market-listing-images/")
        assert 0 < images[0]["size_bytes"] <= 8 * 1024 * 1024

    public = client.get(f"/market/listings/{listing_id}")
    assert public.status_code == 200
    assert b"Front view of the product" in public.data
    assert b"/market/images/" in public.data

    index = client.get("/market")
    assert index.status_code == 200
    assert b"/market/images/" in index.data

    image_response = client.get(f"/market/images/{first_id}")
    assert image_response.status_code == 200
    assert image_response.mimetype == "image/jpeg"
    with Image.open(io.BytesIO(image_response.data)) as optimized:
        assert not optimized.getexif()

    second = client.post(
        gallery_url,
        data={
            "listing_image": (io.BytesIO(_jpeg_bytes()), "back.jpg", "image/jpeg"),
            "alt_text": "Back view",
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert second.status_code == 200
    with app.app_context():
        rows = get_db().execute(
            "SELECT id, is_cover FROM business_listing_images WHERE listing_id = ? ORDER BY id",
            (listing_id,),
        ).fetchall()
        assert len(rows) == 2
        second_id = rows[1]["id"]
        assert sum(int(row["is_cover"]) for row in rows) == 1

    make_cover = client.post(
        f"{gallery_url}/{second_id}/cover", follow_redirects=True,
    )
    assert make_cover.status_code == 200
    with app.app_context():
        covers = get_db().execute(
            "SELECT id FROM business_listing_images WHERE listing_id = ? AND is_cover = 1",
            (listing_id,),
        ).fetchall()
        assert [row["id"] for row in covers] == [second_id]

    removed = client.post(
        f"{gallery_url}/{second_id}/delete", follow_redirects=True,
    )
    assert removed.status_code == 200
    with app.app_context():
        remaining = get_db().execute(
            "SELECT id, is_cover FROM business_listing_images WHERE listing_id = ?",
            (listing_id,),
        ).fetchall()
        assert len(remaining) == 1
        assert remaining[0]["id"] == first_id
        assert remaining[0]["is_cover"] == 1


def test_market_gallery_rejects_invalid_images_and_limits_uploads(client):
    listing_id = _create_public_market_listing(client)
    gallery_url = f"/businesses/gallery-shop/listings/{listing_id}/gallery"
    invalid = client.post(
        gallery_url,
        data={"listing_image": (io.BytesIO(b"not a real image"), "fake.jpg", "image/jpeg")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert invalid.status_code == 200
    assert b"contents do not match" in invalid.data.lower()

    for index in range(8):
        response = client.post(
            gallery_url,
            data={"listing_image": (io.BytesIO(_jpeg_bytes()), f"photo-{index}.jpg", "image/jpeg")},
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        assert response.status_code == 200
    ninth = client.post(
        gallery_url,
        data={"listing_image": (io.BytesIO(_jpeg_bytes()), "ninth.jpg", "image/jpeg")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert b"up to eight photos" in ninth.data.lower()
    with app.app_context():
        count = get_db().execute(
            "SELECT COUNT(*) AS total FROM business_listing_images WHERE listing_id = ?",
            (listing_id,),
        ).fetchone()["total"]
        assert count == 8


def test_market_gallery_requires_published_public_listing_and_business_permission(client):
    assert signup(client, "galleryprivateowner", "galleryprivateowner@example.com").status_code == 200
    client.post(
        "/businesses/new",
        data={"name": "Private Gallery Shop", "business_type": "retail", "visibility": "private"},
        follow_redirects=True,
    )
    created = client.post(
        "/businesses/private-gallery-shop/listings/new",
        data={
            "title": "Private gallery item", "listing_type": "product",
            "category": "Accessories",
            "description": "A product that is not yet available publicly.",
            "price_type": "quote", "status": "draft",
        },
        follow_redirects=True,
    )
    assert created.status_code == 200
    with app.app_context():
        listing_id = get_db().execute(
            "SELECT id FROM business_listings WHERE slug = 'private-gallery-item'"
        ).fetchone()["id"]
    gallery_url = f"/businesses/private-gallery-shop/listings/{listing_id}/gallery"
    blocked = client.post(
        gallery_url,
        data={"listing_image": (io.BytesIO(_jpeg_bytes()), "draft.jpg", "image/jpeg")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert blocked.status_code == 200
    assert b"publish this listing" in blocked.data.lower()
    with app.app_context():
        assert get_db().execute(
            "SELECT COUNT(*) AS total FROM business_listing_images WHERE listing_id = ?",
            (listing_id,),
        ).fetchone()["total"] == 0

    client.post("/logout")
    assert signup(client, "galleryoutsider", "galleryoutsider@example.com").status_code == 200
    denied = client.get(gallery_url)
    assert denied.status_code in {403, 404}
