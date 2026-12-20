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
                  l.created_at, o.name AS business_name, o.slug AS business_slug
           FROM business_listings l
           JOIN business_organisations o ON o.id = l.organisation_id
           WHERE """ + " AND ".join(clauses) + """
           ORDER BY l.published_at DESC, l.id DESC LIMIT 60""",
        tuple(params),
    ).fetchall()


def get_public_market_listing(db, listing_id: int):
    return db.execute(
        """SELECT l.*, o.name AS business_name, o.slug AS business_slug,
                  o.country_code AS business_country
           FROM business_listings l
           JOIN business_organisations o ON o.id = l.organisation_id
           WHERE l.id = ? AND l.status = 'published' AND o.visibility = 'public'
           LIMIT 1""",
        (listing_id,),
    ).fetchone()


def list_business_listings(db, organisation_id: int):
    return db.execute(
        """SELECT * FROM business_listings
           WHERE organisation_id = ?
           ORDER BY CASE status WHEN 'published' THEN 0 WHEN 'draft' THEN 1 ELSE 2 END,
                    updated_at DESC, id DESC""",
        (organisation_id,),
    ).fetchall()


def get_business_listing(db, organisation_id: int, listing_id: int):
    return db.execute(
        "SELECT * FROM business_listings WHERE organisation_id = ? AND id = ?",
        (organisation_id, listing_id),
    ).fetchone()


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
    for statement in (
        "CREATE INDEX IF NOT EXISTS ix_business_listings_org_status ON business_listings (organisation_id, status, updated_at)",
        "CREATE INDEX IF NOT EXISTS ix_business_listings_public ON business_listings (status, published_at)",
        "CREATE INDEX IF NOT EXISTS ix_business_inquiries_org_status ON business_inquiries (organisation_id, status, created_at)",
        "CREATE INDEX IF NOT EXISTS ix_business_inquiries_sender ON business_inquiries (sender_user_id, created_at)",
    ):
        db.execute(statement)
    db.commit()
