"""Persistence operations for Zrydy Market listings and enquiries."""
from __future__ import annotations

import sqlite3
from decimal import Decimal

sqlite3.register_adapter(Decimal, str)

from zrydy.services.businesses import slugify_business_name


def create_market_listing(db, organisation_id: int, user_id: int, listing: dict[str, object]) -> int:
    base = slugify_business_name(str(listing["title"])) or "listing"
    slug = base
    suffix = 2
    while db.execute(
        "SELECT 1 FROM business_listings WHERE organisation_id = ? AND slug = ?",
        (organisation_id, slug),
    ).fetchone():
        tail = f"-{suffix}"
        slug = f"{base[:160 - len(tail)].rstrip('-')}{tail}"
        suffix += 1
    row = db.execute(
        """INSERT INTO business_listings
           (organisation_id, created_by, title, slug, listing_type, category, description,
            price_type, price_amount, price_currency, country_code, city, status, published_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                   CASE WHEN ? = 'published' THEN CURRENT_TIMESTAMP ELSE NULL END)
           RETURNING id""",
        (organisation_id, user_id, listing["title"], slug, listing["listing_type"],
         listing["category"], listing["description"], listing["price_type"],
         listing["price_amount"], listing["price_currency"], listing["country_code"],
         listing["city"], listing["status"], listing["status"]),
    ).fetchone()
    db.commit()
    return int(row["id"] if hasattr(row, "keys") else row[0])


def list_public_market_listings(db, search: str = "", listing_type: str = "", country_code: str = ""):
    clauses = ["l.status = 'published'", "o.visibility = 'public'"]
    params: list[object] = []
    if search:
        clauses.append("(lower(l.title) LIKE ? OR lower(l.description) LIKE ? OR lower(l.category) LIKE ? OR lower(o.name) LIKE ?)")
        term = f"%{search.casefold()}%"
        params.extend([term, term, term, term])
    if listing_type in {"product", "service"}:
        clauses.append("l.listing_type = ?")
        params.append(listing_type)
    if country_code:
        clauses.append("l.country_code = ?")
        params.append(country_code.upper())
    return db.execute(
        """SELECT l.id, l.title, l.slug, l.listing_type, l.category, l.description,
                  l.price_type, l.price_amount, l.price_currency, l.country_code, l.city,
                  l.created_at, o.name AS business_name, o.slug AS business_slug,
                  (SELECT i.id FROM business_listing_images i
                   WHERE i.listing_id = l.id AND i.is_cover = 1 ORDER BY i.id LIMIT 1) AS cover_image_id,
                  (SELECT i.storage_key FROM business_listing_images i
                   WHERE i.listing_id = l.id AND i.is_cover = 1 ORDER BY i.id LIMIT 1) AS cover_storage_key,
                  (SELECT COUNT(*) FROM business_listing_images i
                   WHERE i.listing_id = l.id) AS image_count
           FROM business_listings l
           JOIN business_organisations o ON o.id = l.organisation_id
           WHERE """ + " AND ".join(clauses) + """
           ORDER BY l.published_at DESC, l.id DESC LIMIT 60""",
        tuple(params),
    ).fetchall()


def get_public_market_listing(db, listing_id: int):
    return db.execute(
        """SELECT l.*, o.name AS business_name, o.slug AS business_slug,
                  o.country_code AS business_country,
                  (SELECT i.id FROM business_listing_images i
                   WHERE i.listing_id = l.id AND i.is_cover = 1 ORDER BY i.id LIMIT 1) AS cover_image_id,
                  (SELECT i.storage_key FROM business_listing_images i
                   WHERE i.listing_id = l.id AND i.is_cover = 1 ORDER BY i.id LIMIT 1) AS cover_storage_key
           FROM business_listings l
           JOIN business_organisations o ON o.id = l.organisation_id
           WHERE l.id = ? AND l.status = 'published' AND o.visibility = 'public'
           LIMIT 1""",
        (listing_id,),
    ).fetchone()


def list_business_listings(db, organisation_id: int):
    return db.execute(
        """SELECT l.*,
                  (SELECT COUNT(*) FROM business_listing_images i WHERE i.listing_id = l.id) AS image_count,
                  (SELECT i.id FROM business_listing_images i
                   WHERE i.listing_id = l.id AND i.is_cover = 1 ORDER BY i.id LIMIT 1) AS cover_image_id
           FROM business_listings l
           WHERE l.organisation_id = ?
           ORDER BY CASE l.status WHEN 'published' THEN 0 WHEN 'draft' THEN 1 ELSE 2 END,
                    l.updated_at DESC, l.id DESC""",
        (organisation_id,),
    ).fetchall()


def get_business_listing(db, organisation_id: int, listing_id: int):
    return db.execute(
        "SELECT * FROM business_listings WHERE organisation_id = ? AND id = ?",
        (organisation_id, listing_id),
    ).fetchone()


def count_market_listing_images(db, listing_id: int) -> int:
    row = db.execute(
        "SELECT COUNT(*) AS total FROM business_listing_images WHERE listing_id = ?",
        (listing_id,),
    ).fetchone()
    return int(row["total"])


def create_market_listing_image(db, organisation_id: int, listing_id: int,
                                uploaded_by: int, image: dict[str, object],
                                alt_text: str = "") -> int | None:
    # Lock the listing row and recheck the gallery cap to prevent concurrent ninth uploads.
    db.execute(
        "UPDATE business_listings SET id = id WHERE id = ? AND organisation_id = ?",
        (listing_id, organisation_id),
    )
    sort_order = count_market_listing_images(db, listing_id)
    if sort_order >= 8:
        db.rollback()
        return None
    row = db.execute(
        """INSERT INTO business_listing_images
           (listing_id, organisation_id, uploaded_by, storage_key,
            original_filename, mime_type, size_bytes, alt_text, sort_order)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING id""",
        (listing_id, organisation_id, uploaded_by, image["storage_key"],
         image["original_filename"], image["mime_type"], image["size_bytes"],
         alt_text[:250], sort_order),
    ).fetchone()
    db.commit()
    return int(row["id"] if hasattr(row, "keys") else row[0])


def list_market_listing_images(db, organisation_id: int, listing_id: int):
    return db.execute(
        """SELECT id, listing_id, storage_key, original_filename, mime_type,
                  size_bytes, alt_text, is_cover, sort_order, created_at
           FROM business_listing_images
           WHERE organisation_id = ? AND listing_id = ?
           ORDER BY is_cover DESC, sort_order, id""",
        (organisation_id, listing_id),
    ).fetchall()


def list_public_market_listing_images(db, listing_id: int):
    return db.execute(
        """SELECT i.id, i.listing_id, i.storage_key, i.original_filename,
                  i.mime_type, i.alt_text, i.is_cover, i.sort_order
           FROM business_listing_images i
           JOIN business_listings l ON l.id = i.listing_id
           JOIN business_organisations o ON o.id = l.organisation_id
           WHERE i.listing_id = ? AND l.status = 'published' AND o.visibility = 'public'
           ORDER BY i.is_cover DESC, i.sort_order, i.id""",
        (listing_id,),
    ).fetchall()


def get_market_listing_image(db, image_id: int):
    return db.execute(
        "SELECT * FROM business_listing_images WHERE id = ?", (image_id,)
    ).fetchone()


def set_market_listing_image_cover(db, organisation_id: int, listing_id: int,
                                   image_id: int) -> bool:
    image = db.execute(
        """SELECT id FROM business_listing_images
           WHERE id = ? AND organisation_id = ? AND listing_id = ?""",
        (image_id, organisation_id, listing_id),
    ).fetchone()
    if image is None:
        return False
    db.execute(
        "UPDATE business_listing_images SET is_cover = 0 WHERE organisation_id = ? AND listing_id = ?",
        (organisation_id, listing_id),
    )
    db.execute(
        "UPDATE business_listing_images SET is_cover = 1 WHERE id = ? AND organisation_id = ?",
        (image_id, organisation_id),
    )
    db.commit()
    return True


def delete_market_listing_image(db, organisation_id: int, listing_id: int,
                                image_id: int) -> bool:
    cursor = db.execute(
        """DELETE FROM business_listing_images
           WHERE id = ? AND organisation_id = ? AND listing_id = ?""",
        (image_id, organisation_id, listing_id),
    )
    db.commit()
    return cursor.rowcount > 0


def update_market_listing(db, organisation_id: int, listing_id: int,
                         listing: dict[str, object]) -> bool:
    current = get_business_listing(db, organisation_id, listing_id)
    if current is None:
        return False
    base = slugify_business_name(str(listing["title"])) or "listing"
    slug = base
    suffix = 2
    while db.execute(
        """SELECT 1 FROM business_listings
           WHERE organisation_id = ? AND slug = ? AND id <> ?""",
        (organisation_id, slug, listing_id),
    ).fetchone():
        tail = f"-{suffix}"
        slug = f"{base[:160 - len(tail)].rstrip('-')}{tail}"
        suffix += 1
    cursor = db.execute(
        """UPDATE business_listings
           SET title = ?, slug = ?, listing_type = ?, category = ?, description = ?,
               price_type = ?, price_amount = ?, price_currency = ?, country_code = ?,
               city = ?, status = ?,
               published_at = CASE WHEN ? = 'published'
                   THEN COALESCE(published_at, CURRENT_TIMESTAMP) ELSE published_at END,
               updated_at = CURRENT_TIMESTAMP
           WHERE organisation_id = ? AND id = ?""",
        (listing["title"], slug, listing["listing_type"], listing["category"],
         listing["description"], listing["price_type"], listing["price_amount"],
         listing["price_currency"], listing["country_code"], listing["city"],
         listing["status"], listing["status"], organisation_id, listing_id),
    )
    db.commit()
    return cursor.rowcount > 0


def set_market_listing_status(db, organisation_id: int, listing_id: int, status: str) -> bool:
    cursor = db.execute(
        """UPDATE business_listings
           SET status = ?, published_at = CASE WHEN ? = 'published'
               THEN COALESCE(published_at, CURRENT_TIMESTAMP) ELSE published_at END,
               updated_at = CURRENT_TIMESTAMP
           WHERE organisation_id = ? AND id = ?""",
        (status, status, organisation_id, listing_id),
    )
    db.commit()
    return cursor.rowcount > 0


def create_market_enquiry(db, listing, sender_user_id: int, message: str) -> int:
    row = db.execute(
        """INSERT INTO business_inquiries
           (listing_id, organisation_id, sender_user_id, message)
           VALUES (?, ?, ?, ?) RETURNING id""",
        (listing["id"], listing["organisation_id"], sender_user_id, message),
    ).fetchone()
    db.commit()
    return int(row["id"] if hasattr(row, "keys") else row[0])


def list_business_enquiries(db, organisation_id: int):
    return db.execute(
        """SELECT q.*, l.title AS listing_title, u.username AS sender_username,
                  u.full_name AS sender_name, u.email AS sender_email
           FROM business_inquiries q
           JOIN business_listings l ON l.id = q.listing_id
           JOIN users u ON u.id = q.sender_user_id
           WHERE q.organisation_id = ?
           ORDER BY CASE q.status WHEN 'open' THEN 0 WHEN 'responded' THEN 1 ELSE 2 END,
                    q.created_at DESC, q.id DESC""",
        (organisation_id,),
    ).fetchall()


def list_user_market_enquiries(db, user_id: int):
    return db.execute(
        """SELECT q.*, l.title AS listing_title, o.name AS business_name,
                  o.slug AS business_slug
           FROM business_inquiries q
           JOIN business_listings l ON l.id = q.listing_id
           JOIN business_organisations o ON o.id = q.organisation_id
           WHERE q.sender_user_id = ?
           ORDER BY q.created_at DESC, q.id DESC""",
        (user_id,),
    ).fetchall()


def get_business_enquiry(db, organisation_id: int, enquiry_id: int):
    return db.execute(
        "SELECT * FROM business_inquiries WHERE organisation_id = ? AND id = ?",
        (organisation_id, enquiry_id),
    ).fetchone()


def respond_to_market_enquiry(db, organisation_id: int, enquiry_id: int, user_id: int,
                              response: str, quote_amount: Decimal | None, quote_currency: str | None) -> bool:
    cursor = db.execute(
        """UPDATE business_inquiries
           SET business_response = ?, quote_amount = ?, quote_currency = ?,
               status = 'responded', responded_by = ?, responded_at = CURRENT_TIMESTAMP,
               updated_at = CURRENT_TIMESTAMP
           WHERE organisation_id = ? AND id = ? AND status <> 'closed'""",
        (response, quote_amount, quote_currency, user_id, organisation_id, enquiry_id),
    )
    db.commit()
    return cursor.rowcount > 0


def create_market_notification(db, user_id: int, actor_id: int,
                            body: str, target_url: str = "") -> None:
    if user_id == actor_id:
        return
    preferences = db.execute(
        "SELECT notification_preferences, quiet_mode FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()
    if preferences and (
        preferences["quiet_mode"]
        or preferences["notification_preferences"] in {"none", "essential"}
    ):
        return
    db.execute(
        "INSERT INTO notifications (user_id, actor_id, kind, body, target_url) "
        "VALUES (?, ?, 'market', ?, ?)",
        (user_id, actor_id, body, target_url),
    )
    db.commit()


def list_market_business_notification_recipients(db, organisation_id: int):
    return db.execute(
        """SELECT user_id FROM business_memberships
           WHERE organisation_id = ? AND role IN ('owner', 'admin', 'editor')""",
        (organisation_id,),
    ).fetchall()


def create_market_service_booking(db, listing, customer_id: int,
                                  booking: dict[str, object]) -> int:
    row = db.execute(
        """INSERT INTO business_service_bookings
           (listing_id, organisation_id, customer_id, requested_start_utc,
            customer_timezone, duration_minutes, customer_message)
           VALUES (?, ?, ?, ?, ?, ?, ?) RETURNING id""",
        (listing["id"], listing["organisation_id"], customer_id,
         booking["requested_start_utc"], booking["customer_timezone"],
         booking["duration_minutes"], booking["customer_message"]),
    ).fetchone()
    db.commit()
    return int(row["id"] if hasattr(row, "keys") else row[0])


def list_market_service_bookings_for_business(db, organisation_id: int):
    return db.execute(
        """SELECT b.*, l.title AS listing_title, l.slug AS listing_slug,
                  u.username AS customer_username, u.full_name AS customer_name
           FROM business_service_bookings b
           JOIN business_listings l ON l.id = b.listing_id
           JOIN users u ON u.id = b.customer_id
           WHERE b.organisation_id = ?
           ORDER BY CASE b.status WHEN 'pending' THEN 0 WHEN 'confirmed' THEN 1
                    WHEN 'completed' THEN 2 ELSE 3 END,
                    b.requested_start_utc, b.id DESC""",
        (organisation_id,),
    ).fetchall()


def list_market_service_bookings_for_customer(db, customer_id: int):
    return db.execute(
        """SELECT b.*, l.title AS listing_title, l.slug AS listing_slug,
                  o.name AS business_name, o.slug AS business_slug
           FROM business_service_bookings b
           JOIN business_listings l ON l.id = b.listing_id
           JOIN business_organisations o ON o.id = b.organisation_id
           WHERE b.customer_id = ?
           ORDER BY b.requested_start_utc DESC, b.id DESC""",
        (customer_id,),
    ).fetchall()


def get_market_service_booking_for_business(db, organisation_id: int, booking_id: int):
    return db.execute(
        """SELECT b.*, l.title AS listing_title
           FROM business_service_bookings b
           JOIN business_listings l ON l.id = b.listing_id
           WHERE b.organisation_id = ? AND b.id = ?""",
        (organisation_id, booking_id),
    ).fetchone()


def get_market_service_booking_for_customer(db, customer_id: int, booking_id: int):
    return db.execute(
        """SELECT b.*, l.title AS listing_title, o.slug AS business_slug
           FROM business_service_bookings b
           JOIN business_listings l ON l.id = b.listing_id
           JOIN business_organisations o ON o.id = b.organisation_id
           WHERE b.customer_id = ? AND b.id = ?""",
        (customer_id, booking_id),
    ).fetchone()


def update_market_service_booking_status(db, organisation_id: int, booking_id: int,
                                         actor_id: int, new_status: str) -> str:
    booking = get_market_service_booking_for_business(db, organisation_id, booking_id)
    if booking is None or booking["status"] != "pending":
        return "unavailable"
    # Lock the listing row before checking for overlapping confirmed appointments.
    db.execute(
        "UPDATE business_listings SET id = id WHERE id = ? AND organisation_id = ?",
        (booking["listing_id"], organisation_id),
    )
    if new_status == "confirmed":
        rows = db.execute(
            """SELECT id, requested_start_utc, duration_minutes
               FROM business_service_bookings
               WHERE listing_id = ? AND organisation_id = ? AND status = 'confirmed'
               AND id <> ?""",
            (booking["listing_id"], organisation_id, booking_id),
        ).fetchall()
        from datetime import datetime, timedelta, timezone
        requested = booking["requested_start_utc"]
        if isinstance(requested, str):
            requested = datetime.fromisoformat(requested.replace("Z", "+00:00"))
        if requested.tzinfo is None:
            requested = requested.replace(tzinfo=timezone.utc)
        requested = requested.astimezone(timezone.utc)
        requested_end = requested + timedelta(minutes=int(booking["duration_minutes"]))
        for existing in rows:
            existing_start = existing["requested_start_utc"]
            if isinstance(existing_start, str):
                existing_start = datetime.fromisoformat(existing_start.replace("Z", "+00:00"))
            if existing_start.tzinfo is None:
                existing_start = existing_start.replace(tzinfo=timezone.utc)
            existing_start = existing_start.astimezone(timezone.utc)
            existing_end = existing_start + timedelta(minutes=int(existing["duration_minutes"]))
            if requested < existing_end and existing_start < requested_end:
                db.rollback()
                return "conflict"
    cursor = db.execute(
        """UPDATE business_service_bookings
           SET status = ?, responded_by = ?, responded_at = CURRENT_TIMESTAMP,
               confirmed_at = CASE WHEN ? = 'confirmed' THEN CURRENT_TIMESTAMP ELSE confirmed_at END,
               updated_at = CURRENT_TIMESTAMP
           WHERE id = ? AND organisation_id = ? AND status = 'pending'""",
        (new_status, actor_id, new_status, booking_id, organisation_id),
    )
    db.commit()
    return new_status if cursor.rowcount else "unavailable"


def cancel_market_service_booking(db, customer_id: int, booking_id: int) -> bool:
    cursor = db.execute(
        """UPDATE business_service_bookings
           SET status = 'cancelled', updated_at = CURRENT_TIMESTAMP
           WHERE id = ? AND customer_id = ? AND status IN ('pending', 'confirmed')""",
        (booking_id, customer_id),
    )
    db.commit()
    return cursor.rowcount > 0


def complete_market_service_booking(db, organisation_id: int, booking_id: int,
                                    actor_id: int) -> bool:
    from datetime import datetime, timedelta, timezone
    booking = get_market_service_booking_for_business(db, organisation_id, booking_id)
    if booking is None or booking["status"] != "confirmed":
        return False
    start = booking["requested_start_utc"]
    if isinstance(start, str):
        start = datetime.fromisoformat(start.replace("Z", "+00:00"))
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    if start.astimezone(timezone.utc) + timedelta(minutes=int(booking["duration_minutes"])) > datetime.now(timezone.utc):
        return False
    cursor = db.execute(
        """UPDATE business_service_bookings
           SET status = 'completed', responded_by = ?, responded_at = CURRENT_TIMESTAMP,
               updated_at = CURRENT_TIMESTAMP
           WHERE id = ? AND organisation_id = ? AND status = 'confirmed'""",
        (actor_id, booking_id, organisation_id),
    )
    db.commit()
    return cursor.rowcount > 0


def get_completed_market_booking_for_review(db, customer_id: int, booking_id: int):
    return db.execute(
        """SELECT b.id, b.listing_id, b.organisation_id, b.customer_id,
                  l.title AS listing_title, o.name AS business_name, o.slug AS business_slug
           FROM business_service_bookings b
           JOIN business_listings l ON l.id = b.listing_id
           JOIN business_organisations o ON o.id = b.organisation_id
           WHERE b.id = ? AND b.customer_id = ? AND b.status = 'completed'
             AND l.listing_type = 'service' AND o.visibility = 'public'""",
        (booking_id, customer_id),
    ).fetchone()


def get_market_review_for_booking(db, customer_id: int, booking_id: int):
    return db.execute(
        "SELECT * FROM business_service_reviews WHERE booking_id = ? AND customer_id = ?",
        (booking_id, customer_id),
    ).fetchone()


def create_market_service_review(db, booking, customer_id: int, review: dict[str, object]) -> int:
    row = db.execute(
        """INSERT INTO business_service_reviews
           (booking_id, listing_id, organisation_id, customer_id, rating, body)
           VALUES (?, ?, ?, ?, ?, ?) RETURNING id""",
        (booking["id"], booking["listing_id"], booking["organisation_id"],
         customer_id, review["rating"], review["body"]),
    ).fetchone()
    db.commit()
    return int(row["id"] if hasattr(row, "keys") else row[0])


def update_market_service_review(db, customer_id: int, review_id: int,
                                 review: dict[str, object]) -> bool:
    cursor = db.execute(
        """UPDATE business_service_reviews
           SET rating = ?, body = ?, updated_at = CURRENT_TIMESTAMP
           WHERE id = ? AND customer_id = ?""",
        (review["rating"], review["body"], review_id, customer_id),
    )
    db.commit()
    return cursor.rowcount > 0


def list_public_market_reviews(db, listing_id: int):
    return db.execute(
        """SELECT r.id, r.customer_id, r.rating, r.body, r.business_response, r.created_at,
                  u.username AS customer_username, u.full_name AS customer_name
           FROM business_service_reviews r
           JOIN users u ON u.id = r.customer_id
           JOIN business_listings l ON l.id = r.listing_id
           JOIN business_organisations o ON o.id = r.organisation_id
           WHERE r.listing_id = ? AND r.moderation_status = 'published' AND l.status = 'published' AND o.visibility = 'public'
           ORDER BY r.created_at DESC, r.id DESC LIMIT 50""",
        (listing_id,),
    ).fetchall()


def get_market_review_summary(db, listing_id: int):
    row = db.execute(
        """SELECT COUNT(*) AS review_count, AVG(r.rating) AS average_rating
           FROM business_service_reviews r
           JOIN business_listings l ON l.id = r.listing_id
           JOIN business_organisations o ON o.id = r.organisation_id
           WHERE r.listing_id = ? AND l.status = 'published' AND o.visibility = 'public'""",
        (listing_id,),
    ).fetchone()
    return {"review_count": int(row["review_count"] or 0),
            "average_rating": float(row["average_rating"] or 0)}


def list_business_market_reviews(db, organisation_id: int):
    return db.execute(
        """SELECT r.*, l.title AS listing_title, u.username AS customer_username,
                  u.full_name AS customer_name
           FROM business_service_reviews r
           JOIN business_listings l ON l.id = r.listing_id
           JOIN users u ON u.id = r.customer_id
           WHERE r.organisation_id = ?
           ORDER BY r.created_at DESC, r.id DESC""",
        (organisation_id,),
    ).fetchall()


def respond_to_market_review(db, organisation_id: int, review_id: int,
                             actor_id: int, response: str) -> bool:
    cursor = db.execute(
        """UPDATE business_service_reviews
           SET business_response = ?, responded_by = ?, responded_at = CURRENT_TIMESTAMP,
               updated_at = CURRENT_TIMESTAMP
           WHERE id = ? AND organisation_id = ?""",
        (response, actor_id, review_id, organisation_id),
    )
    db.commit()
    return cursor.rowcount > 0


def create_market_review_report(db, review_id: int, reporter_id: int,
                                  reason: str, details: str = "") -> bool:
    try:
        db.execute(
            """INSERT INTO business_service_review_reports
               (review_id, reporter_id, reason, details)
               VALUES (?, ?, ?, ?)""",
            (review_id, reporter_id, reason, details),
        )
        db.commit()
        return True
    except Exception as exc:
        db.rollback()
        # Duplicate report is a normal conflict; re-raise unexpected database errors.
        if "UNIQUE" in str(exc).upper() or "unique" in str(exc).lower():
            return False
        raise


def list_market_review_moderation_queue(db):
    return db.execute(
        """SELECT r.id, r.listing_id, r.organisation_id, r.customer_id,
                  r.rating, r.body, r.business_response, r.moderation_status,
                  r.created_at, l.title AS listing_title, o.name AS business_name,
                  u.username AS customer_username,
                  (SELECT COUNT(*) FROM business_service_review_reports q
                   WHERE q.review_id = r.id AND q.status = 'open') AS open_report_count,
                  (SELECT GROUP_CONCAT(q.reason, ', ') FROM business_service_review_reports q
                   WHERE q.review_id = r.id AND q.status = 'open') AS report_reasons
           FROM business_service_reviews r
           JOIN business_listings l ON l.id = r.listing_id
           JOIN business_organisations o ON o.id = r.organisation_id
           JOIN users u ON u.id = r.customer_id
           WHERE r.moderation_status = 'hidden'
              OR EXISTS (SELECT 1 FROM business_service_review_reports q
                         WHERE q.review_id = r.id AND q.status = 'open')
           ORDER BY open_report_count DESC, r.created_at DESC, r.id DESC
           LIMIT 200"""
    ).fetchall()


def list_market_review_reports(db, review_id: int):
    return db.execute(
        """SELECT q.*, u.username AS reporter_username
           FROM business_service_review_reports q
           JOIN users u ON u.id = q.reporter_id
           WHERE q.review_id = ?
           ORDER BY CASE q.status WHEN 'open' THEN 0 ELSE 1 END, q.created_at DESC""",
        (review_id,),
    ).fetchall()


def moderate_market_review(db, review_id: int, admin_id: int,
                           action: str, note: str = "") -> bool:
    if action not in {"hide", "restore", "dismiss_reports"}:
        return False
    review = db.execute(
        "SELECT id, customer_id, moderation_status FROM business_service_reviews WHERE id = ?",
        (review_id,),
    ).fetchone()
    if review is None:
        return False
    if action in {"hide", "restore"}:
        status = "hidden" if action == "hide" else "published"
        db.execute(
            """UPDATE business_service_reviews
               SET moderation_status = ?, updated_at = CURRENT_TIMESTAMP
               WHERE id = ?""",
            (status, review_id),
        )
    if action in {"restore", "dismiss_reports", "hide"}:
        db.execute(
            """UPDATE business_service_review_reports
               SET status = 'resolved', resolved_by = ?, resolved_at = CURRENT_TIMESTAMP
               WHERE review_id = ? AND status = 'open'""",
            (admin_id, review_id),
        )
    db.execute(
        """INSERT INTO admin_audit_logs
           (admin_id, target_user_id, action, details)
           VALUES (?, ?, ?, ?)""",
        (admin_id, review["customer_id"], "market_review_" + action,
         (note or "")[:500] + f" [review_id={review_id}]"),
    )
    db.commit()
    return True


def ensure_market_schema(db, postgres: bool = False) -> None:
    identity = "SERIAL PRIMARY KEY" if postgres else "INTEGER PRIMARY KEY AUTOINCREMENT"
    db.execute(
        f"""CREATE TABLE IF NOT EXISTS business_listings (
            id {identity},
            organisation_id INTEGER NOT NULL REFERENCES business_organisations(id) ON DELETE CASCADE,
            created_by INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            title VARCHAR(160) NOT NULL, slug VARCHAR(160) NOT NULL,
            listing_type VARCHAR(12) NOT NULL CHECK (listing_type IN ('product', 'service')),
            category VARCHAR(80) NOT NULL, description TEXT NOT NULL,
            price_type VARCHAR(16) NOT NULL CHECK (price_type IN ('fixed', 'from', 'quote', 'negotiable', 'free')),
            price_amount NUMERIC(14,2), price_currency VARCHAR(3),
            country_code VARCHAR(2), city VARCHAR(100),
            status VARCHAR(12) NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'published', 'archived')),
            published_at TIMESTAMP, created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (organisation_id, slug)
        )"""
    )
    db.execute(
        f"""CREATE TABLE IF NOT EXISTS business_inquiries (
            id {identity},
            listing_id INTEGER NOT NULL REFERENCES business_listings(id) ON DELETE CASCADE,
            organisation_id INTEGER NOT NULL REFERENCES business_organisations(id) ON DELETE CASCADE,
            sender_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            message TEXT NOT NULL,
            status VARCHAR(12) NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'responded', 'closed')),
            business_response TEXT NOT NULL DEFAULT '',
            quote_amount NUMERIC(14,2), quote_currency VARCHAR(3),
            responded_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            responded_at TIMESTAMP, created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        )"""
    )
    db.execute(
        f"""CREATE TABLE IF NOT EXISTS business_service_bookings (
            id {identity},
            listing_id INTEGER NOT NULL REFERENCES business_listings(id) ON DELETE CASCADE,
            organisation_id INTEGER NOT NULL REFERENCES business_organisations(id) ON DELETE CASCADE,
            customer_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            requested_start_utc TIMESTAMP NOT NULL,
            customer_timezone VARCHAR(64) NOT NULL,
            duration_minutes INTEGER NOT NULL CHECK (duration_minutes IN (30, 60, 90, 120)),
            customer_message VARCHAR(1000) NOT NULL,
            status VARCHAR(12) NOT NULL DEFAULT 'pending'
              CHECK (status IN ('pending', 'confirmed', 'declined', 'cancelled', 'completed')),
            responded_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            responded_at TIMESTAMP,
            confirmed_at TIMESTAMP,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        )"""
    )
    db.execute(
        f"""CREATE TABLE IF NOT EXISTS business_service_reviews (
            id {identity},
            booking_id INTEGER NOT NULL UNIQUE REFERENCES business_service_bookings(id) ON DELETE CASCADE,
            listing_id INTEGER NOT NULL REFERENCES business_listings(id) ON DELETE CASCADE,
            organisation_id INTEGER NOT NULL REFERENCES business_organisations(id) ON DELETE CASCADE,
            customer_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            rating INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
            body VARCHAR(2000) NOT NULL DEFAULT '',
            business_response VARCHAR(2000) NOT NULL DEFAULT '',
            responded_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            responded_at TIMESTAMP,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            moderation_status VARCHAR(12) NOT NULL DEFAULT 'published'
              CHECK (moderation_status IN ('published', 'hidden'))
        )"""
    )
    if postgres:
        db.execute("ALTER TABLE business_service_reviews ADD COLUMN IF NOT EXISTS moderation_status VARCHAR(12) NOT NULL DEFAULT 'published'")
    else:
        review_columns = {row["name"] for row in db.execute("PRAGMA table_info(business_service_reviews)").fetchall()}
        if "moderation_status" not in review_columns:
            db.execute("ALTER TABLE business_service_reviews ADD COLUMN moderation_status VARCHAR(12) NOT NULL DEFAULT 'published'")
    db.execute(
        f"""CREATE TABLE IF NOT EXISTS business_service_review_reports (
            id {identity},
            review_id INTEGER NOT NULL REFERENCES business_service_reviews(id) ON DELETE CASCADE,
            reporter_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            reason VARCHAR(32) NOT NULL,
            details VARCHAR(1000) NOT NULL DEFAULT '',
            status VARCHAR(12) NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'resolved')),
            resolved_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            resolved_at TIMESTAMP,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (review_id, reporter_id)
        )"""
    )
    db.execute(
        f"""CREATE TABLE IF NOT EXISTS business_listing_images (
            id {identity},
            listing_id INTEGER NOT NULL REFERENCES business_listings(id) ON DELETE CASCADE,
            organisation_id INTEGER NOT NULL REFERENCES business_organisations(id) ON DELETE CASCADE,
            uploaded_by INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            storage_key VARCHAR(500) NOT NULL UNIQUE,
            original_filename VARCHAR(180) NOT NULL,
            mime_type VARCHAR(100) NOT NULL,
            size_bytes INTEGER NOT NULL CHECK (size_bytes > 0 AND size_bytes <= 8388608),
            alt_text VARCHAR(250) NOT NULL DEFAULT '',
            is_cover INTEGER NOT NULL DEFAULT 0,
            sort_order INTEGER NOT NULL DEFAULT 0,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        )"""
    )
    for statement in (
        "CREATE INDEX IF NOT EXISTS ix_business_listing_images_gallery ON business_listing_images (listing_id, is_cover, sort_order, id)",
        "CREATE INDEX IF NOT EXISTS ix_business_listing_images_org ON business_listing_images (organisation_id, listing_id)",
        "CREATE INDEX IF NOT EXISTS ix_business_listings_org_status ON business_listings (organisation_id, status, updated_at)",
        "CREATE INDEX IF NOT EXISTS ix_business_listings_public ON business_listings (status, published_at)",
        "CREATE INDEX IF NOT EXISTS ix_business_inquiries_org_status ON business_inquiries (organisation_id, status, created_at)",
        "CREATE INDEX IF NOT EXISTS ix_business_inquiries_sender ON business_inquiries (sender_user_id, created_at)",
        "CREATE INDEX IF NOT EXISTS ix_market_service_bookings_org_status_time ON business_service_bookings (organisation_id, status, requested_start_utc)",
        "CREATE INDEX IF NOT EXISTS ix_market_service_bookings_customer_time ON business_service_bookings (customer_id, requested_start_utc)",
        "CREATE INDEX IF NOT EXISTS ix_market_service_bookings_listing_status_time ON business_service_bookings (listing_id, status, requested_start_utc)",
        "CREATE INDEX IF NOT EXISTS ix_market_reviews_listing_created ON business_service_reviews (listing_id, created_at)",
        "CREATE INDEX IF NOT EXISTS ix_market_reviews_org_created ON business_service_reviews (organisation_id, created_at)",
        "CREATE INDEX IF NOT EXISTS ix_market_review_reports_status ON business_service_review_reports (status, created_at)",
    ):
        db.execute(statement)
    db.commit()
