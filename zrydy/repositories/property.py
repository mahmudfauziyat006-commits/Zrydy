"""Persistence for property listings and private viewing requests."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from decimal import Decimal

sqlite3.register_adapter(Decimal, str)

from zrydy.services.businesses import slugify_business_name


def create_property_listing(db, organisation_id: int, user_id: int, listing: dict[str, object]) -> int:
    base = str(listing["slug"]) or slugify_business_name(str(listing["title"])) or "property"
    slug = base[:160]
    suffix = 2
    while db.execute(
        "SELECT 1 FROM property_listings WHERE organisation_id = ? AND slug = ?",
        (organisation_id, slug),
    ).fetchone():
        tail = f"-{suffix}"
        slug = f"{base[:160 - len(tail)].rstrip('-')}{tail}"
        suffix += 1
    row = db.execute(
        """INSERT INTO property_listings
           (organisation_id, created_by, title, slug, transaction_type, property_type,
            description, country_code, region, city, neighborhood, latitude, longitude,
            bedrooms, bathrooms, parking_spaces, area_value, area_unit, price_amount, price_currency,
            price_period, status, published_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                   CASE WHEN ? = 'published' THEN CURRENT_TIMESTAMP ELSE NULL END)
           RETURNING id""",
        (organisation_id, user_id, listing["title"], slug, listing["transaction_type"],
         listing["property_type"], listing["description"], listing["country_code"],
         listing["region"], listing["city"], listing["neighborhood"], listing["latitude"],
         listing["longitude"], listing["bedrooms"], listing["bathrooms"], listing["parking_spaces"], listing["area_value"],
         listing["area_unit"], listing["price_amount"], listing["price_currency"],
         listing["price_period"], listing["status"], listing["status"]),
    ).fetchone()
    db.commit()
    return int(row["id"] if hasattr(row, "keys") else row[0])


def list_public_property_listings(db, search: str = "", transaction_type: str = "",
                                  property_type: str = "", country_code: str = "",
                                  city: str = "", min_price: str = "", max_price: str = "",
                                  price_currency: str = ""):
    clauses = ["p.status = 'published'", "p.verification_status <> 'rejected'", "o.visibility = 'public'"]
    params: list[object] = []
    if search:
        term = f"%{search.casefold()}%"
        clauses.append("(lower(p.title) LIKE ? OR lower(p.description) LIKE ? OR lower(p.city) LIKE ? OR lower(p.neighborhood) LIKE ? OR lower(o.name) LIKE ?)")
        params.extend([term, term, term, term, term])
    if transaction_type in {"sale", "rent", "shortlet"}:
        clauses.append("p.transaction_type = ?")
        params.append(transaction_type)
    if property_type:
        clauses.append("p.property_type = ?")
        params.append(property_type)
    if country_code:
        clauses.append("p.country_code = ?")
        params.append(country_code)
    if city:
        clauses.append("lower(p.city) = lower(?)")
        params.append(city)
    if price_currency:
        clauses.append("p.price_currency = ?")
        params.append(price_currency)
    if min_price:
        clauses.append("p.price_amount >= ?")
        params.append(min_price)
    if max_price:
        clauses.append("p.price_amount <= ?")
        params.append(max_price)
    return db.execute(
        """SELECT p.id, p.title, p.slug, p.transaction_type, p.property_type,
                  p.description, p.country_code, p.region, p.city, p.neighborhood,
                  p.latitude, p.longitude, p.bedrooms, p.bathrooms, p.parking_spaces, p.area_value, p.area_unit,
                  p.price_amount, p.price_currency, p.price_period, p.verification_status,
                  o.name AS business_name, o.slug AS business_slug
           FROM property_listings p
           JOIN business_organisations o ON o.id = p.organisation_id
           WHERE """ + " AND ".join(clauses) + """
           ORDER BY p.published_at DESC, p.id DESC LIMIT 60""",
        tuple(params),
    ).fetchall()


def get_public_property_listing(db, property_id: int):
    return db.execute(
        """SELECT p.*, o.name AS business_name, o.slug AS business_slug
           FROM property_listings p
           JOIN business_organisations o ON o.id = p.organisation_id
           WHERE p.id = ? AND p.status = 'published' AND p.verification_status <> 'rejected' AND o.visibility = 'public'""",
        (property_id,),
    ).fetchone()


def list_business_property_listings(db, organisation_id: int):
    return db.execute(
        """SELECT * FROM property_listings WHERE organisation_id = ?
           ORDER BY CASE status WHEN 'published' THEN 0 WHEN 'draft' THEN 1 ELSE 2 END,
                    updated_at DESC, id DESC""",
        (organisation_id,),
    ).fetchall()


def get_business_property_listing(db, organisation_id: int, property_id: int):
    return db.execute(
        "SELECT * FROM property_listings WHERE organisation_id = ? AND id = ?",
        (organisation_id, property_id),
    ).fetchone()


def set_property_listing_status(db, organisation_id: int, property_id: int, status: str) -> bool:
    cursor = db.execute(
        """UPDATE property_listings SET status = ?,
           published_at = CASE WHEN ? = 'published' THEN COALESCE(published_at, CURRENT_TIMESTAMP) ELSE published_at END,
           updated_at = CURRENT_TIMESTAMP WHERE organisation_id = ? AND id = ?""",
        (status, status, organisation_id, property_id),
    )
    db.commit()
    return cursor.rowcount > 0


def create_property_viewing_request(db, listing, requester_user_id: int,
                                    viewing: dict[str, object]) -> int:
    row = db.execute(
        """INSERT INTO property_viewing_requests
           (property_id, organisation_id, requester_user_id, preferred_at_utc, timezone, message)
           VALUES (?, ?, ?, ?, ?, ?) RETURNING id""",
        (listing["id"], listing["organisation_id"], requester_user_id,
         viewing["preferred_at_utc"], viewing["timezone"], viewing["message"]),
    ).fetchone()
    db.commit()
    return int(row["id"] if hasattr(row, "keys") else row[0])


def create_property_slot_viewing_request(db, listing, requester_user_id: int,
                                            viewing: dict[str, object]) -> int | None:
    """Create a request and claim its slot atomically; None means another customer won."""
    try:
        # Serialize bookings and reschedule proposals across the business calendar.
        db.execute("UPDATE business_organisations SET id = id WHERE id = ?", (listing["organisation_id"],))
        if _property_viewing_slot_conflicts(
            db, int(listing["organisation_id"]), str(viewing["preferred_at_utc"]),
            int(viewing["slot_minutes"]),
        ):
            db.rollback()
            return None
        row = db.execute(
            """INSERT INTO property_viewing_requests
               (property_id, organisation_id, requester_user_id, preferred_at_utc, timezone, message)
               VALUES (?, ?, ?, ?, ?, ?) RETURNING id""",
            (listing["id"], listing["organisation_id"], requester_user_id,
             viewing["preferred_at_utc"], viewing["timezone"], viewing["message"]),
        ).fetchone()
        viewing_id = int(row["id"] if hasattr(row, "keys") else row[0])
        claim = db.execute(
            """INSERT INTO property_viewing_slot_reservations
               (property_id, starts_at_utc, viewing_request_id, slot_minutes)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(property_id, starts_at_utc) DO NOTHING
               RETURNING id""",
            (listing["id"], viewing["preferred_at_utc"], viewing_id, int(viewing["slot_minutes"])),
        ).fetchone()
        if claim is None:
            db.rollback()
            return None
        db.commit()
        return viewing_id
    except Exception:
        db.rollback()
        raise


def get_property_viewing_calendar_event(db, viewing_id: int):
    return db.execute(
        """SELECT v.*, p.title AS property_title, p.city, p.country_code,
                  o.name AS business_name, COALESCE(r.slot_minutes, 30) AS slot_minutes
           FROM property_viewing_requests v
           JOIN property_listings p ON p.id = v.property_id
           JOIN business_organisations o ON o.id = v.organisation_id
           LEFT JOIN property_viewing_slot_reservations r ON r.viewing_request_id = v.id
           WHERE v.id = ?""",
        (viewing_id,),
    ).fetchone()


def list_user_property_viewings(db, user_id: int):
    return db.execute(
        """SELECT v.*, p.title AS property_title, p.city, p.country_code,
                  o.name AS business_name
           , rp.id AS pending_reschedule_id,
                  rp.proposed_at_utc, rp.timezone AS proposed_timezone,
                  rp.message AS reschedule_message
           FROM property_viewing_requests v
           JOIN property_listings p ON p.id = v.property_id
           JOIN business_organisations o ON o.id = v.organisation_id
           LEFT JOIN property_viewing_reschedule_proposals rp
             ON rp.viewing_request_id = v.id AND rp.status = 'pending'
           WHERE v.requester_user_id = ?
           ORDER BY v.preferred_at_utc DESC, v.id DESC""",
        (user_id,),
    ).fetchall()


def list_business_property_viewings(db, organisation_id: int):
    return db.execute(
        """SELECT v.*, p.title AS property_title, p.city, u.username AS requester_username,
                  u.full_name AS requester_name
           , rp.id AS pending_reschedule_id,
                  rp.proposed_at_utc, rp.timezone AS proposed_timezone
           FROM property_viewing_requests v
           JOIN property_listings p ON p.id = v.property_id
           JOIN users u ON u.id = v.requester_user_id
           LEFT JOIN property_viewing_reschedule_proposals rp
             ON rp.viewing_request_id = v.id AND rp.status = 'pending'
           WHERE v.organisation_id = ?
           ORDER BY CASE v.status WHEN 'requested' THEN 0 WHEN 'confirmed' THEN 1 ELSE 2 END,
                    v.preferred_at_utc, v.id""",
        (organisation_id,),
    ).fetchall()


def get_business_property_viewing(db, organisation_id: int, viewing_id: int):
    return db.execute(
        "SELECT * FROM property_viewing_requests WHERE organisation_id = ? AND id = ?",
        (organisation_id, viewing_id),
    ).fetchone()


def set_property_viewing_status(db, organisation_id: int, viewing_id: int,
                                status: str, response: str) -> bool:
    cursor = db.execute(
        """UPDATE property_viewing_requests SET status = ?, business_response = ?,
           updated_at = CURRENT_TIMESTAMP
           WHERE organisation_id = ? AND id = ? AND status IN ('requested','confirmed')""",
        (status, response, organisation_id, viewing_id),
    )
    if cursor.rowcount > 0 and status in {"declined", "completed"}:
        db.execute(
            "DELETE FROM property_viewing_slot_reservations WHERE viewing_request_id = ?",
            (viewing_id,),
        )
        db.execute(
            """UPDATE property_viewing_reschedule_proposals
               SET status = 'cancelled', responded_at = CURRENT_TIMESTAMP
               WHERE viewing_request_id = ? AND status = 'pending'""",
            (viewing_id,),
        )
    db.commit()
    return cursor.rowcount > 0


def cancel_user_property_viewing(db, user_id: int, viewing_id: int) -> bool:
    cursor = db.execute(
        """UPDATE property_viewing_requests SET status = 'cancelled', updated_at = CURRENT_TIMESTAMP
           WHERE requester_user_id = ? AND id = ? AND status IN ('requested','confirmed')""",
        (user_id, viewing_id),
    )
    if cursor.rowcount > 0:
        db.execute(
            "DELETE FROM property_viewing_slot_reservations WHERE viewing_request_id = ?",
            (viewing_id,),
        )
        db.execute(
            """UPDATE property_viewing_reschedule_proposals
               SET status = 'cancelled', responded_at = CURRENT_TIMESTAMP
               WHERE viewing_request_id = ? AND status = 'pending'""",
            (viewing_id,),
        )
    db.commit()
    return cursor.rowcount > 0


def create_property_notification(db, user_id: int, actor_id: int,
                                 body: str, target_url: str = "") -> None:
    if user_id == actor_id:
        return
    preferences = db.execute(
        "SELECT notification_preferences, quiet_mode FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()
    if preferences:
        if preferences["quiet_mode"] or preferences["notification_preferences"] in {"none", "essential"}:
            return
    db.execute(
        "INSERT INTO notifications (user_id, actor_id, kind, body, target_url) VALUES (?, ?, 'property', ?, ?)",
        (user_id, actor_id, body, target_url),
    )
    db.commit()



def count_property_evidence(db, property_id: int) -> int:
    row = db.execute(
        "SELECT COUNT(*) AS total FROM property_verification_evidence WHERE property_id = ?",
        (property_id,),
    ).fetchone()
    return int(row["total"])


def create_property_evidence(db, organisation_id: int, property_id: int,
                             submitted_by: int, evidence_type: str,
                             document: dict[str, object]) -> int:
    listing = db.execute(
        """SELECT verification_status FROM property_listings
           WHERE id = ? AND organisation_id = ?""",
        (property_id, organisation_id),
    ).fetchone()
    if listing is None:
        raise ValueError("Property listing was not found.")
    row = db.execute(
        """INSERT INTO property_verification_evidence
           (property_id, organisation_id, submitted_by, evidence_type,
            storage_key, original_filename, mime_type, size_bytes)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?) RETURNING id""",
        (property_id, organisation_id, submitted_by, evidence_type,
         document["storage_key"], document["original_filename"],
         document["mime_type"], document["size_bytes"]),
    ).fetchone()
    previous = str(listing["verification_status"])
    if previous != "pending":
        db.execute(
            """UPDATE property_listings SET verification_status = 'pending',
               updated_at = CURRENT_TIMESTAMP WHERE id = ? AND organisation_id = ?""",
            (property_id, organisation_id),
        )
    db.execute(
        """INSERT INTO property_verification_events
           (property_id, organisation_id, actor_id, action, previous_status, new_status, reason)
           VALUES (?, ?, ?, 'evidence_submitted', ?, 'pending', ?)""",
        (property_id, organisation_id, submitted_by, previous,
         "Business submitted " + evidence_type.replace("_", " ") + " evidence."),
    )
    db.commit()
    return int(row["id"] if hasattr(row, "keys") else row[0])


def list_property_evidence_for_listing(db, organisation_id: int, property_id: int):
    return db.execute(
        """SELECT id, evidence_type, original_filename, mime_type, size_bytes,
                  created_at FROM property_verification_evidence
           WHERE organisation_id = ? AND property_id = ?
           ORDER BY created_at DESC, id DESC""",
        (organisation_id, property_id),
    ).fetchall()


def get_property_evidence(db, evidence_id: int):
    return db.execute(
        "SELECT * FROM property_verification_evidence WHERE id = ?",
        (evidence_id,),
    ).fetchone()


def list_property_verification_queue(db):
    return db.execute(
        """SELECT p.id, p.title, p.city, p.country_code, p.verification_status,
                  p.organisation_id, o.name AS business_name, o.slug AS business_slug,
                  COUNT(e.id) AS evidence_count, MAX(e.created_at) AS submitted_at
           FROM property_listings p
           JOIN business_organisations o ON o.id = p.organisation_id
           LEFT JOIN property_verification_evidence e ON e.property_id = p.id
           WHERE p.verification_status = 'pending'
           GROUP BY p.id, p.title, p.city, p.country_code, p.verification_status,
                    p.organisation_id, o.name, o.slug
           ORDER BY submitted_at ASC, p.id ASC"""
    ).fetchall()


def list_property_verification_events(db, property_id: int):
    return db.execute(
        """SELECT e.*, u.username AS actor_username
           FROM property_verification_events e
           LEFT JOIN users u ON u.id = e.actor_id
           WHERE e.property_id = ?
           ORDER BY e.created_at DESC, e.id DESC LIMIT 30""",
        (property_id,),
    ).fetchall()


def record_property_verification_decision(db, property_id: int, organisation_id: int,
                                          reviewer_id: int, decision: str,
                                          reason: str) -> bool:
    if decision not in {"verified", "rejected"}:
        raise ValueError("Invalid property verification decision.")
    cursor = db.execute(
        """UPDATE property_listings SET verification_status = ?,
           status = CASE WHEN ? = 'rejected' THEN 'draft' ELSE status END,
           updated_at = CURRENT_TIMESTAMP
           WHERE id = ? AND organisation_id = ? AND verification_status = 'pending'
             AND EXISTS (SELECT 1 FROM property_verification_evidence
                         WHERE property_id = ? AND organisation_id = ?)""",
        (decision, decision, property_id, organisation_id, property_id, organisation_id),
    )
    if cursor.rowcount != 1:
        db.rollback()
        return False
    db.execute(
        """INSERT INTO property_verification_events
           (property_id, organisation_id, actor_id, action, previous_status, new_status, reason)
           VALUES (?, ?, ?, 'review_decision', 'pending', ?, ?)""",
        (property_id, organisation_id, reviewer_id, decision, reason),
    )
    db.commit()
    return True


def list_recent_property_verification_events(db, limit: int = 50):
    return db.execute(
        """SELECT e.*, p.title AS property_title, o.name AS business_name,
                  u.username AS actor_username
           FROM property_verification_events e
           JOIN property_listings p ON p.id = e.property_id
           JOIN business_organisations o ON o.id = e.organisation_id
           LEFT JOIN users u ON u.id = e.actor_id
           ORDER BY e.created_at DESC, e.id DESC LIMIT ?""",
        (max(1, min(int(limit), 100)),),
    ).fetchall()


def update_property_coordinates(db, organisation_id: int, property_id: int,
                                latitude, longitude) -> bool:
    cursor = db.execute(
        """UPDATE property_listings SET latitude = ?, longitude = ?,
           updated_at = CURRENT_TIMESTAMP
           WHERE organisation_id = ? AND id = ?""",
        (latitude, longitude, organisation_id, property_id),
    )
    db.commit()
    return cursor.rowcount > 0


def count_property_images(db, property_id: int) -> int:
    row = db.execute(
        "SELECT COUNT(*) AS total FROM property_images WHERE property_id = ?",
        (property_id,),
    ).fetchone()
    return int(row["total"])


def create_property_image(db, organisation_id: int, property_id: int,
                           uploaded_by: int, image: dict[str, object],
                           alt_text: str = "") -> int:
    row = db.execute(
        """INSERT INTO property_images
           (property_id, organisation_id, uploaded_by, storage_key,
            original_filename, mime_type, size_bytes, alt_text)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?) RETURNING id""",
        (property_id, organisation_id, uploaded_by, image["storage_key"],
         image["original_filename"], image["mime_type"], image["size_bytes"], alt_text),
    ).fetchone()
    db.commit()
    return int(row["id"] if hasattr(row, "keys") else row[0])


def list_property_images_for_business(db, organisation_id: int, property_id: int):
    return db.execute(
        """SELECT id, property_id, original_filename, mime_type, size_bytes,
                  alt_text, is_cover, sort_order, created_at
           FROM property_images WHERE organisation_id = ? AND property_id = ?
           ORDER BY is_cover DESC, sort_order, id""",
        (organisation_id, property_id),
    ).fetchall()


def list_public_property_images(db, property_id: int):
    return db.execute(
        """SELECT i.id, i.property_id, i.storage_key, i.original_filename,
                  i.mime_type, i.alt_text, i.is_cover, i.sort_order
           FROM property_images i
           JOIN property_listings p ON p.id = i.property_id
           JOIN business_organisations o ON o.id = p.organisation_id
           WHERE i.property_id = ? AND p.status = 'published'
             AND p.verification_status <> 'rejected' AND o.visibility = 'public'
           ORDER BY i.is_cover DESC, i.sort_order, i.id""",
        (property_id,),
    ).fetchall()


def get_property_image(db, image_id: int):
    return db.execute(
        "SELECT * FROM property_images WHERE id = ?", (image_id,)
    ).fetchone()


def set_property_image_cover(db, organisation_id: int, property_id: int,
                             image_id: int) -> bool:
    image = db.execute(
        """SELECT id FROM property_images
           WHERE id = ? AND organisation_id = ? AND property_id = ?""",
        (image_id, organisation_id, property_id),
    ).fetchone()
    if image is None:
        return False
    db.execute(
        "UPDATE property_images SET is_cover = 0 WHERE organisation_id = ? AND property_id = ?",
        (organisation_id, property_id),
    )
    db.execute(
        "UPDATE property_images SET is_cover = 1 WHERE id = ? AND organisation_id = ?",
        (image_id, organisation_id),
    )
    db.commit()
    return True


def delete_property_image(db, organisation_id: int, property_id: int,
                          image_id: int) -> bool:
    cursor = db.execute(
        """DELETE FROM property_images
           WHERE id = ? AND organisation_id = ? AND property_id = ?""",
        (image_id, organisation_id, property_id),
    )
    db.commit()
    return cursor.rowcount > 0


def count_user_property_searches(db, user_id: int) -> int:
    row = db.execute(
        "SELECT COUNT(*) AS total FROM property_saved_searches WHERE user_id = ?",
        (user_id,),
    ).fetchone()
    return int(row["total"])


def create_user_property_search(db, user_id: int, search: dict[str, object]) -> int:
    row = db.execute(
        """INSERT INTO property_saved_searches
           (user_id, name, search_text, transaction_type, property_type,
            country_code, city, min_price, max_price, price_currency, alert_enabled)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING id""",
        (user_id, search["name"], search["search"], search["transaction_type"],
         search["property_type"], search["country_code"], search["city"],
         search["min_price"], search["max_price"], search["price_currency"],
         1 if search["alert_enabled"] else 0),
    ).fetchone()
    db.commit()
    return int(row["id"] if hasattr(row, "keys") else row[0])


def list_user_property_searches(db, user_id: int):
    return db.execute(
        """SELECT * FROM property_saved_searches
           WHERE user_id = ? ORDER BY created_at DESC, id DESC""",
        (user_id,),
    ).fetchall()


def list_alert_enabled_property_searches(db):
    return db.execute(
        """SELECT * FROM property_saved_searches
           WHERE alert_enabled = 1 ORDER BY id ASC"""
    ).fetchall()


def set_user_property_search_alert(db, user_id: int, search_id: int,
                                   enabled: bool) -> bool:
    cursor = db.execute(
        """UPDATE property_saved_searches SET alert_enabled = ?,
           updated_at = CURRENT_TIMESTAMP WHERE id = ? AND user_id = ?""",
        (1 if enabled else 0, search_id, user_id),
    )
    db.commit()
    return cursor.rowcount > 0


def delete_user_property_search(db, user_id: int, search_id: int) -> bool:
    cursor = db.execute(
        "DELETE FROM property_saved_searches WHERE id = ? AND user_id = ?",
        (search_id, user_id),
    )
    db.commit()
    return cursor.rowcount > 0


def create_property_search_alert_event(db, saved_search_id: int,
                                       property_id: int) -> bool:
    row = db.execute(
        """INSERT INTO property_search_alert_events (saved_search_id, property_id)
           VALUES (?, ?) ON CONFLICT(saved_search_id, property_id) DO NOTHING
           RETURNING id""",
        (saved_search_id, property_id),
    ).fetchone()
    db.commit()
    return row is not None



def get_property_viewing_availability(db, organisation_id: int):
    row = db.execute(
        "SELECT rules_json FROM property_viewing_availability WHERE organisation_id = ?",
        (organisation_id,),
    ).fetchone()
    if row is None:
        return None
    import json
    return json.loads(row["rules_json"])


def save_property_viewing_availability(db, organisation_id: int, rules: dict) -> None:
    import json
    payload = json.dumps(rules, sort_keys=True, separators=(",", ":"))
    db.execute(
        """INSERT INTO property_viewing_availability (organisation_id, rules_json)
           VALUES (?, ?) ON CONFLICT(organisation_id) DO UPDATE
           SET rules_json = excluded.rules_json, updated_at = CURRENT_TIMESTAMP""",
        (organisation_id, payload),
    )
    db.commit()


def list_property_viewing_blackouts(db, organisation_id: int):
    return db.execute(
        """SELECT id, start_date, end_date, reason FROM property_viewing_blackouts
           WHERE organisation_id = ? ORDER BY start_date, id""",
        (organisation_id,),
    ).fetchall()


def create_property_viewing_blackout(db, organisation_id: int, blackout: dict) -> int:
    row = db.execute(
        """INSERT INTO property_viewing_blackouts
           (organisation_id, start_date, end_date, reason)
           VALUES (?, ?, ?, ?) RETURNING id""",
        (organisation_id, blackout["start_date"], blackout["end_date"], blackout["reason"]),
    ).fetchone()
    db.commit()
    return int(row["id"] if hasattr(row, "keys") else row[0])


def delete_property_viewing_blackout(db, organisation_id: int, blackout_id: int) -> bool:
    cursor = db.execute(
        "DELETE FROM property_viewing_blackouts WHERE id = ? AND organisation_id = ?",
        (blackout_id, organisation_id),
    )
    db.commit()
    return cursor.rowcount > 0


def list_busy_property_viewing_times(db, organisation_id: int, start_utc: str,
                                        end_utc: str, default_slot_minutes: int = 30):
    return db.execute(
        """SELECT v.preferred_at_utc, COALESCE(r.slot_minutes, ?) AS slot_minutes
           FROM property_viewing_requests v
           LEFT JOIN property_viewing_slot_reservations r ON r.viewing_request_id = v.id
           WHERE v.organisation_id = ? AND v.status IN ('requested','confirmed')
             AND v.preferred_at_utc >= ? AND v.preferred_at_utc < ?
           UNION ALL
           SELECT p.proposed_at_utc AS preferred_at_utc, p.slot_minutes
           FROM property_viewing_reschedule_proposals p
           JOIN property_viewing_requests v ON v.id = p.viewing_request_id
           WHERE v.organisation_id = ? AND p.status = 'pending'
             AND p.proposed_at_utc >= ? AND p.proposed_at_utc < ?
           ORDER BY preferred_at_utc""",
        (default_slot_minutes, organisation_id, start_utc, end_utc,
         organisation_id, start_utc, end_utc),
    ).fetchall()


def _property_viewing_slot_conflicts(db, organisation_id: int, starts_at_utc: str,
                                    slot_minutes: int, exclude_viewing_id: int | None = None,
                                    exclude_proposal_id: int | None = None) -> bool:
    proposed_start = datetime.fromisoformat(starts_at_utc)
    if proposed_start.tzinfo is None:
        raise ValueError("Viewing appointment times must include a timezone.")
    proposed_start = proposed_start.astimezone(timezone.utc)
    proposed_end = proposed_start + timedelta(minutes=int(slot_minutes))
    rows = db.execute(
        """SELECT v.id AS viewing_id, v.preferred_at_utc AS starts_at_utc,
                  COALESCE(r.slot_minutes, 30) AS slot_minutes, NULL AS proposal_id
           FROM property_viewing_requests v
           LEFT JOIN property_viewing_slot_reservations r ON r.viewing_request_id = v.id
           WHERE v.organisation_id = ? AND v.status IN ('requested','confirmed')
           UNION ALL
           SELECT v.id AS viewing_id, p.proposed_at_utc AS starts_at_utc,
                  p.slot_minutes, p.id AS proposal_id
           FROM property_viewing_reschedule_proposals p
           JOIN property_viewing_requests v ON v.id = p.viewing_request_id
           WHERE v.organisation_id = ? AND p.status = 'pending'""",
        (organisation_id, organisation_id),
    ).fetchall()
    for row in rows:
        if row["proposal_id"] is None and exclude_viewing_id is not None:
            if int(row["viewing_id"]) == int(exclude_viewing_id):
                continue
        if row["proposal_id"] is not None and exclude_proposal_id is not None:
            if int(row["proposal_id"]) == int(exclude_proposal_id):
                continue
        busy_start = datetime.fromisoformat(row["starts_at_utc"])
        if busy_start.tzinfo is None:
            raise ValueError("Existing viewing appointments must include a timezone.")
        busy_start = busy_start.astimezone(timezone.utc)
        busy_end = busy_start + timedelta(minutes=int(row["slot_minutes"]))
        if proposed_start < busy_end and busy_start < proposed_end:
            return True
    return False


def create_property_viewing_reschedule_proposal(
    db, organisation_id: int, viewing_id: int, proposer_user_id: int,
    proposed_at_utc: str, timezone_name: str, slot_minutes: int, message: str = "",
) -> int | None:
    try:
        viewing = db.execute(
            """SELECT id, property_id, status FROM property_viewing_requests
               WHERE id = ? AND organisation_id = ?""",
            (viewing_id, organisation_id),
        ).fetchone()
        if viewing is None or viewing["status"] not in {"requested", "confirmed"}:
            db.rollback()
            return None
        property_id = int(viewing["property_id"])
        db.execute("UPDATE business_organisations SET id = id WHERE id = ?", (organisation_id,))
        viewing = db.execute(
            """SELECT status FROM property_viewing_requests
               WHERE id = ? AND organisation_id = ?""",
            (viewing_id, organisation_id),
        ).fetchone()
        if viewing is None or viewing["status"] not in {"requested", "confirmed"}:
            db.rollback()
            return None
        if _property_viewing_slot_conflicts(
            db, organisation_id, proposed_at_utc, slot_minutes,
        ):
            db.rollback()
            return None
        row = db.execute(
            """INSERT INTO property_viewing_reschedule_proposals
               (viewing_request_id, property_id, proposed_at_utc, timezone,
                slot_minutes, proposed_by_user_id, message, status)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'pending')
               ON CONFLICT DO NOTHING RETURNING id""",
            (viewing_id, property_id, proposed_at_utc, timezone_name,
             int(slot_minutes), proposer_user_id, message[:1500]),
        ).fetchone()
        if row is None:
            db.rollback()
            return None
        proposal_id = int(row["id"] if hasattr(row, "keys") else row[0])
        db.commit()
        return proposal_id
    except Exception:
        db.rollback()
        raise


def accept_property_viewing_reschedule_proposal(db, requester_user_id: int,
                                                proposal_id: int) -> bool:
    try:
        proposal = db.execute(
            """SELECT p.*, v.requester_user_id, v.organisation_id, v.status AS viewing_status
               FROM property_viewing_reschedule_proposals p
               JOIN property_viewing_requests v ON v.id = p.viewing_request_id
               WHERE p.id = ? AND v.requester_user_id = ?""",
            (proposal_id, requester_user_id),
        ).fetchone()
        if proposal is None or proposal["status"] != "pending" or proposal["viewing_status"] not in {"requested", "confirmed"}:
            db.rollback()
            return False
        property_id = int(proposal["property_id"])
        viewing_id = int(proposal["viewing_request_id"])
        organisation_id = int(proposal["organisation_id"])
        db.execute("UPDATE business_organisations SET id = id WHERE id = ?", (organisation_id,))
        proposal = db.execute(
            """SELECT p.*, v.requester_user_id, v.organisation_id, v.status AS viewing_status
               FROM property_viewing_reschedule_proposals p
               JOIN property_viewing_requests v ON v.id = p.viewing_request_id
               WHERE p.id = ? AND v.requester_user_id = ?""",
            (proposal_id, requester_user_id),
        ).fetchone()
        if proposal is None or proposal["status"] != "pending" or proposal["viewing_status"] not in {"requested", "confirmed"}:
            db.rollback()
            return False
        if _property_viewing_slot_conflicts(
            db, organisation_id, proposal["proposed_at_utc"], int(proposal["slot_minutes"]),
            exclude_viewing_id=viewing_id, exclude_proposal_id=proposal_id,
        ):
            db.execute(
                """UPDATE property_viewing_reschedule_proposals
                   SET status = 'cancelled', responded_at = CURRENT_TIMESTAMP
                   WHERE id = ? AND status = 'pending'""",
                (proposal_id,),
            )
            db.commit()
            return False
        db.execute(
            "DELETE FROM property_viewing_slot_reservations WHERE viewing_request_id = ?",
            (viewing_id,),
        )
        claim = db.execute(
            """INSERT INTO property_viewing_slot_reservations
               (property_id, starts_at_utc, viewing_request_id, slot_minutes)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(property_id, starts_at_utc) DO NOTHING RETURNING id""",
            (property_id, proposal["proposed_at_utc"], viewing_id, int(proposal["slot_minutes"])),
        ).fetchone()
        if claim is None:
            db.execute(
                """UPDATE property_viewing_reschedule_proposals
                   SET status = 'cancelled', responded_at = CURRENT_TIMESTAMP
                   WHERE id = ? AND status = 'pending'""",
                (proposal_id,),
            )
            db.commit()
            return False
        db.execute(
            """UPDATE property_viewing_requests
               SET preferred_at_utc = ?, timezone = ?, status = 'confirmed',
                   updated_at = CURRENT_TIMESTAMP
               WHERE id = ? AND requester_user_id = ?""",
            (proposal["proposed_at_utc"], proposal["timezone"], viewing_id, requester_user_id),
        )
        db.execute(
            """UPDATE property_viewing_reschedule_proposals
               SET status = 'accepted', responded_at = CURRENT_TIMESTAMP
               WHERE id = ? AND status = 'pending'""",
            (proposal_id,),
        )
        db.commit()
        return True
    except Exception:
        db.rollback()
        raise


def decline_property_viewing_reschedule_proposal(db, requester_user_id: int,
                                                 proposal_id: int) -> bool:
    cursor = db.execute(
        """UPDATE property_viewing_reschedule_proposals
           SET status = 'declined', responded_at = CURRENT_TIMESTAMP
           WHERE id = ? AND status = 'pending'
             AND viewing_request_id IN (
                 SELECT id FROM property_viewing_requests WHERE requester_user_id = ?
             )""",
        (proposal_id, requester_user_id),
    )
    db.commit()
    return cursor.rowcount > 0


def ensure_property_schema(db, postgres: bool = False) -> None:
    identity = "SERIAL PRIMARY KEY" if postgres else "INTEGER PRIMARY KEY AUTOINCREMENT"
    db.execute(
        f"""CREATE TABLE IF NOT EXISTS property_listings (
            id {identity},
            organisation_id INTEGER NOT NULL REFERENCES business_organisations(id) ON DELETE CASCADE,
            created_by INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            title VARCHAR(160) NOT NULL, slug VARCHAR(160) NOT NULL,
            transaction_type VARCHAR(12) NOT NULL CHECK (transaction_type IN ('sale','rent','shortlet')),
            property_type VARCHAR(16) NOT NULL CHECK (property_type IN ('house','apartment','land','commercial','office','warehouse','other')),
            description TEXT NOT NULL, country_code VARCHAR(2), region VARCHAR(120),
            city VARCHAR(100) NOT NULL, neighborhood VARCHAR(120),
            latitude NUMERIC(9,3) CHECK (latitude IS NULL OR latitude BETWEEN -90 AND 90),
            longitude NUMERIC(9,3) CHECK (longitude IS NULL OR longitude BETWEEN -180 AND 180),
            area_value NUMERIC(14,2) CHECK (area_value IS NULL OR area_value > 0),
            area_unit VARCHAR(12) CHECK (area_unit IS NULL OR area_unit IN ('sqm','sqft','acres','hectares')),
            price_amount NUMERIC(14,2) NOT NULL CHECK (price_amount >= 0),
            price_currency VARCHAR(3) NOT NULL CHECK (length(price_currency) = 3),
            price_period VARCHAR(12) NOT NULL CHECK (price_period IN ('one_time','monthly','weekly','nightly')),
            bedrooms INTEGER CHECK (bedrooms IS NULL OR bedrooms BETWEEN 0 AND 100),
            bathrooms INTEGER CHECK (bathrooms IS NULL OR bathrooms BETWEEN 0 AND 100),
            parking_spaces INTEGER CHECK (parking_spaces IS NULL OR parking_spaces BETWEEN 0 AND 500),
            status VARCHAR(12) NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','published','archived')),
            verification_status VARCHAR(12) NOT NULL DEFAULT 'unverified'
              CHECK (verification_status IN ('unverified','pending','verified','rejected')),
            published_at TIMESTAMP, created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (organisation_id, slug)
        )"""
    )
    if postgres:
        db.execute("ALTER TABLE property_listings ADD COLUMN IF NOT EXISTS latitude NUMERIC(9,3)")
        db.execute("ALTER TABLE property_listings ADD COLUMN IF NOT EXISTS longitude NUMERIC(9,3)")
    else:
        existing_columns = {
            row["name"] for row in db.execute("PRAGMA table_info(property_listings)").fetchall()
        }
        if "latitude" not in existing_columns:
            db.execute("ALTER TABLE property_listings ADD COLUMN latitude NUMERIC(9,3)")
        if "longitude" not in existing_columns:
            db.execute("ALTER TABLE property_listings ADD COLUMN longitude NUMERIC(9,3)")
    db.execute(
        f"""CREATE TABLE IF NOT EXISTS property_viewing_requests (
            id {identity},
            property_id INTEGER NOT NULL REFERENCES property_listings(id) ON DELETE CASCADE,
            organisation_id INTEGER NOT NULL REFERENCES business_organisations(id) ON DELETE CASCADE,
            requester_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            preferred_at_utc VARCHAR(40) NOT NULL, timezone VARCHAR(80) NOT NULL,
            message TEXT NOT NULL DEFAULT '',
            status VARCHAR(12) NOT NULL DEFAULT 'requested'
              CHECK (status IN ('requested','confirmed','declined','cancelled','completed')),
            business_response TEXT NOT NULL DEFAULT '',
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        )"""
    )
    db.execute(
        f"""CREATE TABLE IF NOT EXISTS property_verification_evidence (
            id {identity},
            property_id INTEGER NOT NULL REFERENCES property_listings(id) ON DELETE CASCADE,
            organisation_id INTEGER NOT NULL REFERENCES business_organisations(id) ON DELETE CASCADE,
            submitted_by INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            evidence_type VARCHAR(32) NOT NULL CHECK (evidence_type IN
              ('ownership_document','agent_authority','identity_document','business_registration','other')),
            storage_key VARCHAR(500) NOT NULL UNIQUE,
            original_filename VARCHAR(180) NOT NULL,
            mime_type VARCHAR(100) NOT NULL,
            size_bytes INTEGER NOT NULL CHECK (size_bytes > 0 AND size_bytes <= 15728640),
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        )"""
    )
    db.execute(
        f"""CREATE TABLE IF NOT EXISTS property_verification_events (
            id {identity},
            property_id INTEGER NOT NULL REFERENCES property_listings(id) ON DELETE CASCADE,
            organisation_id INTEGER NOT NULL REFERENCES business_organisations(id) ON DELETE CASCADE,
            actor_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
            action VARCHAR(32) NOT NULL CHECK (action IN ('evidence_submitted','review_decision')),
            previous_status VARCHAR(12) NOT NULL,
            new_status VARCHAR(12) NOT NULL,
            reason VARCHAR(1000) NOT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        )"""
    )
    db.execute("CREATE INDEX IF NOT EXISTS ix_property_evidence_listing ON property_verification_evidence (property_id, created_at)")
    db.execute("CREATE INDEX IF NOT EXISTS ix_property_verification_events_listing ON property_verification_events (property_id, created_at)")
    db.execute("CREATE INDEX IF NOT EXISTS ix_property_verification_events_org ON property_verification_events (organisation_id, created_at)")
    db.execute(
        f"""CREATE TABLE IF NOT EXISTS property_saved_searches (
            id {identity},
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            name VARCHAR(80) NOT NULL,
            search_text VARCHAR(100) NOT NULL DEFAULT '',
            transaction_type VARCHAR(12) NOT NULL DEFAULT '',
            property_type VARCHAR(16) NOT NULL DEFAULT '',
            country_code VARCHAR(2) NOT NULL DEFAULT '',
            city VARCHAR(100) NOT NULL DEFAULT '',
            min_price NUMERIC(14,2),
            max_price NUMERIC(14,2),
            price_currency VARCHAR(3) NOT NULL DEFAULT '',
            alert_enabled INTEGER NOT NULL DEFAULT 1 CHECK (alert_enabled IN (0,1)),
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        )"""
    )
    db.execute(
        f"""CREATE TABLE IF NOT EXISTS property_search_alert_events (
            id {identity},
            saved_search_id INTEGER NOT NULL REFERENCES property_saved_searches(id) ON DELETE CASCADE,
            property_id INTEGER NOT NULL REFERENCES property_listings(id) ON DELETE CASCADE,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (saved_search_id, property_id)
        )"""
    )
    db.execute("CREATE INDEX IF NOT EXISTS ix_property_saved_searches_user ON property_saved_searches (user_id, created_at)")
    db.execute("CREATE INDEX IF NOT EXISTS ix_property_saved_searches_alerts ON property_saved_searches (alert_enabled, id)")
    db.execute("CREATE INDEX IF NOT EXISTS ix_property_search_alert_events_property ON property_search_alert_events (property_id, created_at)")
    db.execute(
        """CREATE TABLE IF NOT EXISTS property_viewing_availability (
            organisation_id INTEGER PRIMARY KEY REFERENCES business_organisations(id) ON DELETE CASCADE,
            rules_json TEXT NOT NULL,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        )"""
    )
    db.execute(
        f"""CREATE TABLE IF NOT EXISTS property_viewing_blackouts (
            id {identity},
            organisation_id INTEGER NOT NULL REFERENCES business_organisations(id) ON DELETE CASCADE,
            start_date VARCHAR(10) NOT NULL,
            end_date VARCHAR(10) NOT NULL,
            reason VARCHAR(160) NOT NULL DEFAULT '',
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CHECK (end_date >= start_date)
        )"""
    )
    db.execute("CREATE INDEX IF NOT EXISTS ix_property_viewing_blackouts_org_dates ON property_viewing_blackouts (organisation_id, start_date, end_date)")
    db.execute(
        f"""CREATE TABLE IF NOT EXISTS property_images (
            id {identity},
            property_id INTEGER NOT NULL REFERENCES property_listings(id) ON DELETE CASCADE,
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
    db.execute("CREATE INDEX IF NOT EXISTS ix_property_images_gallery ON property_images (property_id, is_cover, sort_order, id)")
    for statement in (
        "CREATE INDEX IF NOT EXISTS ix_property_listings_public ON property_listings (status, published_at)",
        "CREATE INDEX IF NOT EXISTS ix_property_listings_location ON property_listings (country_code, city, transaction_type, property_type)",
        "CREATE INDEX IF NOT EXISTS ix_property_listings_org_status ON property_listings (organisation_id, status, updated_at)",
        "CREATE INDEX IF NOT EXISTS ix_property_viewings_org_status ON property_viewing_requests (organisation_id, status, preferred_at_utc)",
        "CREATE INDEX IF NOT EXISTS ix_property_viewings_requester ON property_viewing_requests (requester_user_id, created_at)",
    ):
        db.execute(statement)
    db.execute(
        f"""CREATE TABLE IF NOT EXISTS property_viewing_slot_reservations (
            id {identity},
            property_id INTEGER NOT NULL REFERENCES property_listings(id) ON DELETE CASCADE,
            starts_at_utc VARCHAR(40) NOT NULL,
            viewing_request_id INTEGER NOT NULL UNIQUE REFERENCES property_viewing_requests(id) ON DELETE CASCADE,
            slot_minutes INTEGER NOT NULL DEFAULT 30 CHECK (slot_minutes IN (15,30,45,60,90,120)),
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (property_id, starts_at_utc)
        )"""
    )
    db.execute("CREATE INDEX IF NOT EXISTS ix_property_viewing_slot_reservations_time ON property_viewing_slot_reservations (starts_at_utc)")
    db.execute(
        f"""CREATE TABLE IF NOT EXISTS property_viewing_reschedule_proposals (
            id {identity},
            viewing_request_id INTEGER NOT NULL REFERENCES property_viewing_requests(id) ON DELETE CASCADE,
            property_id INTEGER NOT NULL REFERENCES property_listings(id) ON DELETE CASCADE,
            proposed_at_utc VARCHAR(40) NOT NULL,
            timezone VARCHAR(80) NOT NULL,
            slot_minutes INTEGER NOT NULL CHECK (slot_minutes IN (15,30,45,60,90,120)),
            proposed_by_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            message TEXT NOT NULL DEFAULT '',
            status VARCHAR(12) NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending','accepted','declined','cancelled')),
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            responded_at TIMESTAMP
        )"""
    )
    db.execute("CREATE INDEX IF NOT EXISTS ix_property_reschedule_viewing_status ON property_viewing_reschedule_proposals (viewing_request_id, status)")
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_property_reschedule_pending_viewing ON property_viewing_reschedule_proposals (viewing_request_id) WHERE status = 'pending'")
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_property_reschedule_pending_slot ON property_viewing_reschedule_proposals (property_id, proposed_at_utc) WHERE status = 'pending'")
    db.commit()
