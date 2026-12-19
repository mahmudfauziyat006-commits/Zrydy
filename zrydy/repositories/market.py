"""Persistence helpers for Market listings and customer enquiries."""


def create_market_listing(db, business_id, created_by, listing):
    cursor = db.execute(
        """INSERT INTO market_listings
           (business_id, created_by, title, description, listing_type, category,
            price_type, price_amount, currency_code, status)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'published')
           RETURNING id""",
        (
            business_id, created_by, listing["title"], listing["description"],
            listing["listing_type"], listing["category"], listing["price_type"],
            listing["price_amount"], listing["currency_code"],
        ),
    )
    row = cursor.fetchone()
    db.commit()
    return row["id"] if hasattr(row, "keys") else row[0]


def get_market_listing(db, listing_id, published_only=True):
    status_clause = "AND l.status = 'published'" if published_only else ""
    return db.execute(
        f"""SELECT l.*, b.name AS business_name, b.slug AS business_slug,
                   b.owner_id AS business_owner_id
            FROM market_listings l
            JOIN business_profiles b ON b.id = l.business_id
            WHERE l.id = ? {status_clause}""",
        (listing_id,),
    ).fetchone()


def list_market_listings(db, *, query="", listing_type="", category="", limit=60):
    clauses = ["l.status = 'published'"]
    params = []
    if query:
        clauses.append("(LOWER(l.title) LIKE ? OR LOWER(l.description) LIKE ? OR LOWER(b.name) LIKE ?)")
        term = f"%{query.strip().casefold()}%"
        params.extend((term, term, term))
    if listing_type in {"product", "service"}:
        clauses.append("l.listing_type = ?")
        params.append(listing_type)
    if category:
        clauses.append("LOWER(l.category) = ?")
        params.append(category.strip().casefold())
    params.append(max(1, min(int(limit), 100)))
    return db.execute(
        f"""SELECT l.*, b.name AS business_name, b.slug AS business_slug
            FROM market_listings l JOIN business_profiles b ON b.id = l.business_id
            WHERE {" AND ".join(clauses)}
            ORDER BY l.created_at DESC, l.id DESC LIMIT ?""",
        tuple(params),
    ).fetchall()


def list_business_market_listings(db, business_id):
    return db.execute(
        """SELECT * FROM market_listings
           WHERE business_id = ?
           ORDER BY created_at DESC, id DESC""",
        (business_id,),
    ).fetchall()


def create_market_enquiry(db, listing_id, business_id, sender_id, message):
    cursor = db.execute(
        """INSERT INTO market_enquiries
           (listing_id, business_id, sender_id, message)
           VALUES (?, ?, ?, ?) RETURNING id""",
        (listing_id, business_id, sender_id, message),
    )
    row = cursor.fetchone()
    db.commit()
    return row["id"] if hasattr(row, "keys") else row[0]


def list_business_market_enquiries(db, business_id):
    return db.execute(
        """SELECT e.*, l.title AS listing_title, u.username AS sender_username,
                  u.full_name AS sender_name
           FROM market_enquiries e
           JOIN market_listings l ON l.id = e.listing_id
           JOIN users u ON u.id = e.sender_id
           WHERE e.business_id = ?
           ORDER BY e.created_at DESC, e.id DESC LIMIT 100""",
        (business_id,),
    ).fetchall()
