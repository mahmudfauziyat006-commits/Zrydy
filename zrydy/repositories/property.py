"""Persistence for property listings and private viewing requests."""
from __future__ import annotations

import sqlite3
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
            description, country_code, region, city, neighborhood, bedrooms, bathrooms,
            parking_spaces, area_value, area_unit, price_amount, price_currency,
            price_period, status, published_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                   CASE WHEN ? = 'published' THEN CURRENT_TIMESTAMP ELSE NULL END)
           RETURNING id""",
        (organisation_id, user_id, listing["title"], slug, listing["transaction_type"],
         listing["property_type"], listing["description"], listing["country_code"],
         listing["region"], listing["city"], listing["neighborhood"], listing["bedrooms"],
         listing["bathrooms"], listing["parking_spaces"], listing["area_value"],
         listing["area_unit"], listing["price_amount"], listing["price_currency"],
         listing["price_period"], listing["status"], listing["status"]),
    ).fetchone()
    db.commit()
    return int(row["id"] if hasattr(row, "keys") else row[0])


def list_public_property_listings(db, search: str = "", transaction_type: str = "",
                                  property_type: str = "", country_code: str = "",
                                  city: str = "", min_price: str = "", max_price: str = "",
                                  price_currency: str = ""):
    clauses = ["p.status = 'published'", "o.visibility = 'public'"]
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
                  p.bedrooms, p.bathrooms, p.parking_spaces, p.area_value, p.area_unit,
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
           WHERE p.id = ? AND p.status = 'published' AND o.visibility = 'public'""",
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


def list_user_property_viewings(db, user_id: int):
    return db.execute(
        """SELECT v.*, p.title AS property_title, p.city, p.country_code,
                  o.name AS business_name
           FROM property_viewing_requests v
           JOIN property_listings p ON p.id = v.property_id
           JOIN business_organisations o ON o.id = v.organisation_id
           WHERE v.requester_user_id = ?
           ORDER BY v.preferred_at_utc DESC, v.id DESC""",
        (user_id,),
    ).fetchall()


def list_business_property_viewings(db, organisation_id: int):
    return db.execute(
        """SELECT v.*, p.title AS property_title, p.city, u.username AS requester_username,
                  u.full_name AS requester_name
           FROM property_viewing_requests v
           JOIN property_listings p ON p.id = v.property_id
           JOIN users u ON u.id = v.requester_user_id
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
    db.commit()
    return cursor.rowcount > 0


def cancel_user_property_viewing(db, user_id: int, viewing_id: int) -> bool:
    cursor = db.execute(
        """UPDATE property_viewing_requests SET status = 'cancelled', updated_at = CURRENT_TIMESTAMP
           WHERE requester_user_id = ? AND id = ? AND status = 'requested'""",
        (user_id, viewing_id),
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
            bedrooms INTEGER, bathrooms INTEGER, parking_spaces INTEGER,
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
    for statement in (
        "CREATE INDEX IF NOT EXISTS ix_property_listings_public ON property_listings (status, published_at)",
        "CREATE INDEX IF NOT EXISTS ix_property_listings_location ON property_listings (country_code, city, transaction_type, property_type)",
        "CREATE INDEX IF NOT EXISTS ix_property_listings_org_status ON property_listings (organisation_id, status, updated_at)",
        "CREATE INDEX IF NOT EXISTS ix_property_viewings_org_status ON property_viewing_requests (organisation_id, status, preferred_at_utc)",
        "CREATE INDEX IF NOT EXISTS ix_property_viewings_requester ON property_viewing_requests (requester_user_id, created_at)",
    ):
        db.execute(statement)
    db.commit()
