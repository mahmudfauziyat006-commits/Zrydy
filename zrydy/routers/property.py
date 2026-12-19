"""Zrydy Property listings, business management, and private viewing requests."""
from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for

from zrydy.repositories.businesses import get_business_for_user, get_membership
from zrydy.repositories.property import (
    cancel_user_property_viewing,
    create_property_listing,
    create_property_notification,
    create_property_viewing_request,
    get_business_property_listing,
    get_business_property_viewing,
    get_public_property_listing,
    list_business_property_listings,
    list_business_property_viewings,
    list_public_property_listings,
    list_user_property_viewings,
    set_property_listing_status,
    set_property_viewing_status,
)
from zrydy.services.businesses import role_allows
from zrydy.services.property import (
    normalize_property_listing,
    normalize_viewing_request,
    normalize_viewing_response,
)

property_bp = Blueprint("property", __name__)


def register_property_routes(app, get_db, login_required):
    def business_for_member(slug):
        business = get_business_for_user(get_db(), slug, session["user_id"])
        if business is None:
            abort(404)
        return business

    def require_property_management(business, permission="edit_profile"):
        membership = get_membership(get_db(), business["id"], session["user_id"])
        if not membership or not role_allows(membership["role"], permission):
            abort(403)
        return membership["role"]

    @property_bp.route("/property", methods=["GET"])
    def index():
        search = request.args.get("q", "").strip()[:100]
        transaction_type = request.args.get("transaction", "").strip().casefold()
        property_type = request.args.get("type", "").strip().casefold()
        country_code = request.args.get("country", "").strip().upper()
        city = request.args.get("city", "").strip()[:100]
        if transaction_type not in {"sale", "rent", "shortlet"}:
            transaction_type = ""
        if property_type not in {"house", "apartment", "land", "commercial", "office", "warehouse", "other"}:
            property_type = ""
        if country_code and not (len(country_code) == 2 and country_code.isalpha()):
            country_code = ""
        price_currency = request.args.get("currency", "").strip().upper()
        if price_currency and not (len(price_currency) == 3 and price_currency.isalpha()):
            price_currency = ""
        minimum = maximum = ""
        try:
            raw_min = request.args.get("min_price", "").strip()
            raw_max = request.args.get("max_price", "").strip()
            min_value = Decimal(raw_min) if raw_min else None
            max_value = Decimal(raw_max) if raw_max else None
            if any(value is not None and (not value.is_finite() or value < 0 or value > Decimal("999999999999.99")) for value in (min_value, max_value)):
                raise InvalidOperation
            if min_value is not None and max_value is not None and min_value > max_value:
                raise InvalidOperation
            if (min_value is not None or max_value is not None) and not price_currency:
                raise InvalidOperation
            minimum = str(min_value) if min_value is not None else ""
            maximum = str(max_value) if max_value is not None else ""
        except (InvalidOperation, ValueError):
            minimum = maximum = ""
        properties = list_public_property_listings(
            get_db(), search, transaction_type, property_type,
            country_code, city, minimum, maximum, price_currency,
        )
        return render_template(
            "property/index.html", properties=properties, search=search,
            transaction_type=transaction_type, property_type=property_type,
            country_code=country_code, city=city, min_price=minimum, max_price=maximum,
            price_currency=price_currency,
        )

    @property_bp.route("/property/<int:property_id>", methods=["GET"])
    def detail(property_id):
        listing = get_public_property_listing(get_db(), property_id)
        if listing is None:
            abort(404)
        return render_template("property/detail.html", listing=listing)

    @property_bp.route("/property/<int:property_id>/viewings", methods=["POST"])
    @login_required
    def request_viewing(property_id):
        listing = get_public_property_listing(get_db(), property_id)
        if listing is None:
            abort(404)
        if get_membership(get_db(), listing["organisation_id"], session["user_id"]):
            abort(403)
        cutoff = datetime.utcnow() - timedelta(days=1)
        recent = get_db().execute(
            """SELECT COUNT(*) AS total FROM property_viewing_requests
               WHERE organisation_id = ? AND requester_user_id = ? AND created_at >= ?""",
            (listing["organisation_id"], session["user_id"], cutoff),
        ).fetchone()
        if int(recent["total"]) >= 5:
            flash("You have reached the viewing-request limit for this business. Please try again tomorrow.", "error")
            return redirect(url_for("property.detail", property_id=property_id))
        try:
            viewing = normalize_viewing_request(request.form)
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("property.detail", property_id=property_id))
        viewing_id = create_property_viewing_request(get_db(), listing, session["user_id"], viewing)
        owner = get_db().execute(
            "SELECT user_id FROM business_memberships WHERE organisation_id = ? AND role = 'owner' LIMIT 1",
            (listing["organisation_id"],),
        ).fetchone()
        if owner:
            create_property_notification(
                get_db(), owner["user_id"], session["user_id"],
                "A customer has requested a viewing for " + listing["title"] + ".",
                url_for("property.business_viewings", slug=listing["business_slug"]),
            )
        flash("Your viewing request has been sent privately to the property business.", "success")
        return redirect(url_for("property.my_viewings"))

    @property_bp.route("/property/my-viewings", methods=["GET"])
    @login_required
    def my_viewings():
        viewings = list_user_property_viewings(get_db(), session["user_id"])
        return render_template("property/my_viewings.html", viewings=viewings)

    @property_bp.route("/property/viewings/<int:viewing_id>/cancel", methods=["POST"])
    @login_required
    def cancel_viewing(viewing_id):
        viewing = get_db().execute(
            "SELECT * FROM property_viewing_requests WHERE id = ? AND requester_user_id = ?",
            (viewing_id, session["user_id"]),
        ).fetchone()
        if viewing is None:
            abort(404)
        if not cancel_user_property_viewing(get_db(), session["user_id"], viewing_id):
            flash("Only a requested viewing can be cancelled by the requester.", "error")
            return redirect(url_for("property.my_viewings"))
        owner = get_db().execute(
            "SELECT user_id FROM business_memberships WHERE organisation_id = ? AND role = 'owner' LIMIT 1",
            (viewing["organisation_id"],),
        ).fetchone()
        organisation = get_db().execute(
            "SELECT slug FROM business_organisations WHERE id = ?", (viewing["organisation_id"],)
        ).fetchone()
        if owner and organisation:
            create_property_notification(
                get_db(), owner["user_id"], session["user_id"],
                "A customer cancelled a property viewing request.",
                url_for("property.business_viewings", slug=organisation["slug"]),
            )
        flash("Your viewing request has been cancelled.", "success")
        return redirect(url_for("property.my_viewings"))

    @property_bp.route("/businesses/<slug>/properties", methods=["GET"])
    @login_required
    def business_properties(slug):
        business = business_for_member(slug)
        role = require_property_management(business, "view_profile")
        properties = list_business_property_listings(get_db(), business["id"])
        return render_template(
            "businesses/properties.html", business=business, properties=properties,
            can_publish=role_allows(role, "publish"),
        )

    @property_bp.route("/businesses/<slug>/properties/new", methods=["POST"])
    @login_required
    def new_property(slug):
        business = business_for_member(slug)
        role = require_property_management(business, "edit_profile")
        try:
            listing = normalize_property_listing(request.form)
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("property.business_properties", slug=slug))
        if listing["status"] == "published" and not role_allows(role, "publish"):
            abort(403)
        create_property_listing(get_db(), business["id"], session["user_id"], listing)
        flash("Property listing created. Its public status is currently unverified.", "success")
        return redirect(url_for("property.business_properties", slug=slug))

    @property_bp.route("/businesses/<slug>/properties/<int:property_id>/status", methods=["POST"])
    @login_required
    def update_property_status(slug, property_id):
        business = business_for_member(slug)
        require_property_management(business, "publish")
        if get_business_property_listing(get_db(), business["id"], property_id) is None:
            abort(404)
        status = request.form.get("status", "").strip().casefold()
        if status not in {"draft", "published", "archived"}:
            abort(400)
        set_property_listing_status(get_db(), business["id"], property_id, status)
        flash("Property listing status updated.", "success")
        return redirect(url_for("property.business_properties", slug=slug))

    @property_bp.route("/businesses/<slug>/property-viewings", methods=["GET"])
    @login_required
    def business_viewings(slug):
        business = business_for_member(slug)
        require_property_management(business, "manage_inquiries")
        viewings = list_business_property_viewings(get_db(), business["id"])
        return render_template("businesses/property_viewings.html", business=business, viewings=viewings)

    @property_bp.route("/businesses/<slug>/property-viewings/<int:viewing_id>/respond", methods=["POST"])
    @login_required
    def respond_viewing(slug, viewing_id):
        business = business_for_member(slug)
        require_property_management(business, "manage_inquiries")
        viewing = get_business_property_viewing(get_db(), business["id"], viewing_id)
        if viewing is None:
            abort(404)
        try:
            response = normalize_viewing_response(request.form)
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("property.business_viewings", slug=slug))
        if not set_property_viewing_status(
            get_db(), business["id"], viewing_id,
            response["status"], response["business_response"],
        ):
            flash("This viewing request can no longer be updated.", "error")
            return redirect(url_for("property.business_viewings", slug=slug))
        create_property_notification(
            get_db(), viewing["requester_user_id"], session["user_id"],
            "Your property viewing request is now " + response["status"] + ".",
            url_for("property.my_viewings"),
        )
        flash("Viewing response saved and customer notified.", "success")
        return redirect(url_for("property.business_viewings", slug=slug))

    app.register_blueprint(property_bp)
