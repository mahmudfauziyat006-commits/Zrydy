"""Market listing discovery, publishing, and private enquiry workflows."""
from __future__ import annotations

from datetime import datetime, timedelta

from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for

from zrydy.repositories.businesses import get_business_for_user, get_membership
from zrydy.repositories.market import (
    create_market_enquiry,
    create_market_listing,
    get_business_enquiry,
    get_business_listing,
    get_public_market_listing,
    list_business_enquiries,
    list_business_listings,
    list_public_market_listings,
    list_user_market_enquiries,
    respond_to_market_enquiry,
    set_market_listing_status,
    update_market_listing,
)
from zrydy.services.businesses import role_allows
from zrydy.services.market import (
    normalize_enquiry_message,
    normalize_enquiry_response,
    normalize_listing,
)

market = Blueprint("market", __name__)


def register_market_routes(app, get_db, login_required):
    def business_for_member(slug):
        business = get_business_for_user(get_db(), slug, session["user_id"])
        if business is None:
            abort(404)
        return business

    def require_permission(business, permission):
        membership = get_membership(get_db(), business["id"], session["user_id"])
        if not membership or not role_allows(membership["role"], permission):
            abort(403)
        return membership["role"]

    @market.route("/market", methods=["GET"])
    def index():
        search = request.args.get("q", "").strip()[:100]
        listing_type = request.args.get("type", "").strip().casefold()
        country_code = request.args.get("country", "").strip().upper()
        if country_code and (len(country_code) != 2 or not country_code.isalpha()):
            country_code = ""
        listings = list_public_market_listings(get_db(), search, listing_type, country_code)
        return render_template(
            "market/index.html", listings=listings, search=search,
            listing_type=listing_type, country_code=country_code,
        )

    @market.route("/market/listings/<int:listing_id>", methods=["GET"])
    def listing_detail(listing_id):
        listing = get_public_market_listing(get_db(), listing_id)
        if listing is None:
            abort(404)
        return render_template("market/detail.html", listing=listing)

    @market.route("/market/listings/<int:listing_id>/enquiries", methods=["POST"])
    @login_required
    def create_enquiry(listing_id):
        listing = get_public_market_listing(get_db(), listing_id)
        if listing is None:
            abort(404)
        if get_membership(get_db(), listing["organisation_id"], session["user_id"]):
            abort(403)
        try:
            message = normalize_enquiry_message(request.form.get("message"))
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("market.listing_detail", listing_id=listing_id))
        cutoff = datetime.utcnow() - timedelta(hours=1)
        recent = get_db().execute(
            """SELECT COUNT(*) AS total FROM business_inquiries
               WHERE organisation_id = ? AND sender_user_id = ? AND created_at >= ?""",
            (listing["organisation_id"], session["user_id"], cutoff),
        ).fetchone()
        if int(recent["total"] if hasattr(recent, "keys") else recent[0]) >= 5:
            flash("You have reached the enquiry limit for this business. Please try again later.", "error")
            return redirect(url_for("market.listing_detail", listing_id=listing_id))
        create_market_enquiry(get_db(), listing, session["user_id"], message)
        flash("Your enquiry has been sent privately to the business.", "success")
        return redirect(url_for("market.my_enquiries"))

    @market.route("/market/my-enquiries", methods=["GET"])
    @login_required
    def my_enquiries():
        enquiries = list_user_market_enquiries(get_db(), session["user_id"])
        return render_template("market/my_enquiries.html", enquiries=enquiries)

    @market.route("/businesses/<slug>/listings", methods=["GET"])
    @login_required
    def business_listings(slug):
        business = business_for_member(slug)
        actor_role = require_permission(business, "view_profile")
        listings = list_business_listings(get_db(), business["id"])
        return render_template(
            "businesses/listings.html", business=business, listings=listings,
            can_publish=role_allows(actor_role, "publish"),
            can_edit=role_allows(actor_role, "edit_profile"),
        )

    @market.route("/businesses/<slug>/listings/new", methods=["POST"])
    @login_required
    def new_business_listing(slug):
        business = business_for_member(slug)
        actor_role = require_permission(business, "edit_profile")
        try:
            listing = normalize_listing(request.form)
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("market.business_listings", slug=slug))
        if listing["status"] == "published" and not role_allows(actor_role, "publish"):
            abort(403)
        create_market_listing(get_db(), business["id"], session["user_id"], listing)
        flash("Your Market listing has been created.", "success")
        return redirect(url_for("market.business_listings", slug=slug))

    @market.route("/businesses/<slug>/listings/<int:listing_id>/edit", methods=["POST"])
    @login_required
    def edit_business_listing(slug, listing_id):
        business = business_for_member(slug)
        actor_role = require_permission(business, "edit_profile")
        existing = get_business_listing(get_db(), business["id"], listing_id)
        if existing is None:
            abort(404)
        try:
            listing = normalize_listing(request.form)
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("market.business_listings", slug=slug))
        # Editors may change content but cannot publish, archive or unpublish.
        if not role_allows(actor_role, "publish"):
            listing["status"] = existing["status"]
        elif listing["status"] == "published" and not role_allows(actor_role, "publish"):
            abort(403)
        if not update_market_listing(get_db(), business["id"], listing_id, listing):
            flash("This listing could not be updated.", "error")
        else:
            flash("Market listing updated.", "success")
        return redirect(url_for("market.business_listings", slug=slug))

    @market.route("/businesses/<slug>/listings/<int:listing_id>/status", methods=["POST"])
    @login_required
    def update_listing_status(slug, listing_id):
        business = business_for_member(slug)
        require_permission(business, "publish")
        if get_business_listing(get_db(), business["id"], listing_id) is None:
            abort(404)
        status = request.form.get("status", "").strip().casefold()
        if status not in {"draft", "published", "archived"}:
            abort(400)
        set_market_listing_status(get_db(), business["id"], listing_id, status)
        flash("Listing status updated.", "success")
        return redirect(url_for("market.business_listings", slug=slug))

    @market.route("/businesses/<slug>/enquiries", methods=["GET"])
    @login_required
    def business_enquiries(slug):
        business = business_for_member(slug)
        require_permission(business, "manage_inquiries")
        enquiries = list_business_enquiries(get_db(), business["id"])
        return render_template("businesses/enquiries.html", business=business, enquiries=enquiries)

    @market.route("/businesses/<slug>/enquiries/<int:enquiry_id>/respond", methods=["POST"])
    @login_required
    def respond_enquiry(slug, enquiry_id):
        business = business_for_member(slug)
        require_permission(business, "manage_inquiries")
        enquiry = get_business_enquiry(get_db(), business["id"], enquiry_id)
        if enquiry is None:
            abort(404)
        try:
            response = normalize_enquiry_response(request.form)
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("market.business_enquiries", slug=slug))
        if not respond_to_market_enquiry(
            get_db(), business["id"], enquiry_id, session["user_id"],
            response["response"], response["quote_amount"], response["quote_currency"],
        ):
            flash("This enquiry is closed and can no longer receive a response.", "error")
        else:
            flash("Your response has been sent to the customer.", "success")
        return redirect(url_for("market.business_enquiries", slug=slug))

    app.register_blueprint(market)
