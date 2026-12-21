"""Market listing discovery, publishing, and private enquiry workflows."""
from __future__ import annotations

from datetime import datetime, timedelta

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, send_file, session, url_for

from zrydy.repositories.businesses import get_business_for_user, get_membership
from zrydy.repositories.market import (
    create_market_enquiry,
    create_market_listing,
    create_market_notification,
    create_market_service_booking,
    cancel_market_service_booking,
    complete_market_service_booking,
    get_market_service_booking_for_business,
    get_market_service_booking_for_customer,
    list_market_business_notification_recipients,
    list_market_service_bookings_for_business,
    list_market_service_bookings_for_customer,
    update_market_service_booking_status,
    get_completed_market_booking_for_review,
    get_market_review_for_booking,
    create_market_service_review,
    update_market_service_review,
    list_public_market_reviews,
    get_market_review_summary,
    list_business_market_reviews,
    respond_to_market_review,
    create_market_review_report,
    get_market_review_for_report,
    list_market_review_reports,
    moderate_market_review,
    resolve_market_review_report,
    count_market_listing_images,
    create_market_listing_image,
    delete_market_listing_image,
    get_market_listing_image,
    list_market_listing_images,
    list_public_market_listing_images,
    set_market_listing_image_cover,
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
from zrydy.services.market_images import public_market_image_path, store_public_market_image
from zrydy_storage import MediaStorageError, media_storage
from zrydy.services.market_bookings import format_market_booking_time, normalize_service_booking
from zrydy.services.market_reviews import normalize_market_review, normalize_market_review_report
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

    def market_image_url(image):
        if media_storage.enabled:
            return media_storage.public_url(image["storage_key"])
        return url_for("market.public_market_image", image_id=image["id"])

    def remove_market_image_asset(stored):
        if not stored:
            return
        try:
            if media_storage.enabled:
                media_storage.delete("public", stored["storage_key"])
            else:
                public_market_image_path(stored["storage_key"]).unlink(missing_ok=True)
        except (OSError, MediaStorageError, ValueError):
            current_app.logger.exception("Could not clean up an uncommitted Market image asset")

    @market.route("/market", methods=["GET"])
    def index():
        search = request.args.get("q", "").strip()[:100]
        listing_type = request.args.get("type", "").strip().casefold()
        country_code = request.args.get("country", "").strip().upper()
        if country_code and (len(country_code) != 2 or not country_code.isalpha()):
            country_code = ""
        listings = [dict(row) for row in list_public_market_listings(get_db(), search, listing_type, country_code)]
        for listing in listings:
            listing["cover_image_url"] = (
                market_image_url({"id": listing["cover_image_id"], "storage_key": listing["cover_storage_key"]})
                if listing.get("cover_image_id") and listing.get("cover_storage_key") else ""
            )
        return render_template(
            "market/index.html", listings=listings, search=search,
            listing_type=listing_type, country_code=country_code,
        )

    @market.route("/market/listings/<int:listing_id>", methods=["GET"])
    def listing_detail(listing_id):
        db = get_db()
        listing = get_public_market_listing(db, listing_id)
        if listing is None:
            abort(404)
        listing = dict(listing)
        images = [dict(row) for row in list_public_market_listing_images(db, listing_id)]
        for image in images:
            image["url"] = market_image_url(image)
        reviews = [dict(row) for row in list_public_market_reviews(db, listing_id)]
        review_summary = get_market_review_summary(db, listing_id)
        return render_template(
            "market/detail.html", listing=listing, images=images,
            reviews=reviews, review_summary=review_summary,
        )

    @market.route("/market/images/<int:image_id>", methods=["GET"])
    def public_market_image(image_id):
        image = get_market_listing_image(get_db(), image_id)
        if image is None or get_public_market_listing(get_db(), image["listing_id"]) is None:
            abort(404)
        if media_storage.enabled:
            return redirect(media_storage.public_url(image["storage_key"]))
        path = public_market_image_path(image["storage_key"])
        if not path.is_file():
            abort(404)
        return send_file(path, mimetype=image["mime_type"], conditional=True)

    @market.route("/businesses/<slug>/listings/<int:listing_id>/gallery", methods=["GET"])
    @login_required
    def business_listing_gallery(slug, listing_id):
        business = business_for_member(slug)
        require_permission(business, "edit_profile")
        listing = get_business_listing(get_db(), business["id"], listing_id)
        if listing is None:
            abort(404)
        images = [dict(row) for row in list_market_listing_images(get_db(), business["id"], listing_id)]
        for image in images:
            image["url"] = url_for(
                "market.business_market_image", slug=slug, listing_id=listing_id,
                image_id=image["id"],
            )
        return render_template(
            "businesses/market_gallery.html", business=business, listing=listing,
            images=images,
        )

    @market.route("/businesses/<slug>/listings/<int:listing_id>/gallery/<int:image_id>", methods=["GET"])
    @login_required
    def business_market_image(slug, listing_id, image_id):
        business = business_for_member(slug)
        require_permission(business, "edit_profile")
        image = get_market_listing_image(get_db(), image_id)
        if image is None or int(image["organisation_id"]) != int(business["id"]) or int(image["listing_id"]) != int(listing_id):
            abort(404)
        if media_storage.enabled:
            return redirect(media_storage.public_url(image["storage_key"]))
        path = public_market_image_path(image["storage_key"])
        if not path.is_file():
            abort(404)
        return send_file(path, mimetype=image["mime_type"], conditional=True)

    @market.route("/businesses/<slug>/listings/<int:listing_id>/gallery", methods=["POST"])
    @login_required
    def upload_market_listing_image(slug, listing_id):
        business = business_for_member(slug)
        require_permission(business, "edit_profile")
        db = get_db()
        listing = get_business_listing(db, business["id"], listing_id)
        if listing is None:
            abort(404)
        if listing["status"] != "published" or business["visibility"] != "public":
            flash("Publish the listing and make the business profile public before adding gallery photos.", "error")
            return redirect(url_for("market.business_listing_gallery", slug=slug, listing_id=listing_id))
        if count_market_listing_images(db, listing_id) >= 8:
            flash("A Market listing can have up to eight photos.", "error")
            return redirect(url_for("market.business_listing_gallery", slug=slug, listing_id=listing_id))
        upload = request.files.get("listing_image")
        if upload is None or not upload.filename:
            flash("Choose a photo to upload.", "error")
            return redirect(url_for("market.business_listing_gallery", slug=slug, listing_id=listing_id))
        stored = None
        image_id = None
        try:
            stored = store_public_market_image(upload)
            image_id = create_market_listing_image(
                db, business["id"], listing_id, session["user_id"], stored,
                str(request.form.get("alt_text", "")).strip(),
            )
            if image_id is None:
                remove_market_image_asset(stored)
                flash("This listing has reached its eight-photo limit.", "error")
                return redirect(url_for("market.business_listing_gallery", slug=slug, listing_id=listing_id))
            if count_market_listing_images(db, listing_id) == 1 or request.form.get("make_cover") == "1":
                set_market_listing_image_cover(db, business["id"], listing_id, image_id)
        except ValueError as exc:
            if stored and image_id is None:
                remove_market_image_asset(stored)
            flash(str(exc), "error")
            return redirect(url_for("market.business_listing_gallery", slug=slug, listing_id=listing_id))
        except MediaStorageError:
            if stored and image_id is None:
                remove_market_image_asset(stored)
            flash("The photo could not be stored. Please try again.", "error")
            return redirect(url_for("market.business_listing_gallery", slug=slug, listing_id=listing_id))
        except Exception:
            if stored and image_id is None:
                remove_market_image_asset(stored)
            current_app.logger.exception("Could not save Market listing photo")
            flash("The photo could not be stored. Please try again.", "error")
            return redirect(url_for("market.business_listing_gallery", slug=slug, listing_id=listing_id))
        flash("Market listing photo added to the public gallery.", "success")
        return redirect(url_for("market.business_listing_gallery", slug=slug, listing_id=listing_id))

    @market.route("/businesses/<slug>/listings/<int:listing_id>/gallery/<int:image_id>/cover", methods=["POST"])
    @login_required
    def make_market_listing_image_cover(slug, listing_id, image_id):
        business = business_for_member(slug)
        require_permission(business, "edit_profile")
        if not set_market_listing_image_cover(get_db(), business["id"], listing_id, image_id):
            abort(404)
        flash("Cover photo updated.", "success")
        return redirect(url_for("market.business_listing_gallery", slug=slug, listing_id=listing_id))

    @market.route("/businesses/<slug>/listings/<int:listing_id>/gallery/<int:image_id>/delete", methods=["POST"])
    @login_required
    def remove_market_listing_image(slug, listing_id, image_id):
        business = business_for_member(slug)
        require_permission(business, "edit_profile")
        db = get_db()
        image = get_market_listing_image(db, image_id)
        if image is None or int(image["organisation_id"]) != int(business["id"]) or int(image["listing_id"]) != int(listing_id):
            abort(404)
        was_cover = bool(image["is_cover"])
        if not delete_market_listing_image(db, business["id"], listing_id, image_id):
            abort(404)
        try:
            if media_storage.enabled:
                media_storage.delete("public", image["storage_key"])
            else:
                public_market_image_path(image["storage_key"]).unlink(missing_ok=True)
        except (OSError, MediaStorageError, ValueError):
            current_app.logger.exception("Could not remove Market listing image asset %s", image_id)
        remaining = list_market_listing_images(db, business["id"], listing_id)
        if was_cover and remaining:
            set_market_listing_image_cover(db, business["id"], listing_id, remaining[0]["id"])
        flash("Market listing photo removed.", "success")
        return redirect(url_for("market.business_listing_gallery", slug=slug, listing_id=listing_id))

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

    @market.route("/market/listings/<int:listing_id>/bookings", methods=["POST"])
    @login_required
    def create_service_booking(listing_id):
        db = get_db()
        listing = get_public_market_listing(db, listing_id)
        if listing is None:
            abort(404)
        if listing["listing_type"] != "service":
            abort(400)
        if get_membership(db, listing["organisation_id"], session["user_id"]):
            abort(403)
        try:
            booking = normalize_service_booking(request.form)
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("market.listing_detail", listing_id=listing_id))
        cutoff = datetime.utcnow() - timedelta(hours=1)
        recent = db.execute(
            """SELECT COUNT(*) AS total FROM business_service_bookings
               WHERE organisation_id = ? AND customer_id = ? AND created_at >= ?""",
            (listing["organisation_id"], session["user_id"], cutoff),
        ).fetchone()
        if int(recent["total"] if hasattr(recent, "keys") else recent[0]) >= 5:
            flash("You have reached the booking-request limit for this business. Please try again later.", "error")
            return redirect(url_for("market.listing_detail", listing_id=listing_id))
        booking_id = create_market_service_booking(db, listing, session["user_id"], booking)
        target = url_for("market.business_service_bookings", slug=listing["business_slug"])
        for recipient in list_market_business_notification_recipients(db, listing["organisation_id"]):
            create_market_notification(
                db, recipient["user_id"], session["user_id"],
                f"New service booking request for {listing['title']}.", target,
            )
        flash("Your booking request has been sent. It is not confirmed until the business accepts it.", "success")
        return redirect(url_for("market.my_service_bookings"))

    @market.route("/market/my-bookings", methods=["GET"])
    @login_required
    def my_service_bookings():
        bookings = [dict(row) for row in list_market_service_bookings_for_customer(get_db(), session["user_id"])]
        for booking in bookings:
            booking["requested_local_display"] = format_market_booking_time(
                booking["requested_start_utc"], booking["customer_timezone"],
            )
        return render_template("market/my_bookings.html", bookings=bookings)

    @market.route("/market/my-bookings/<int:booking_id>/cancel", methods=["POST"])
    @login_required
    def cancel_my_service_booking(booking_id):
        db = get_db()
        booking = get_market_service_booking_for_customer(db, session["user_id"], booking_id)
        if booking is None:
            abort(404)
        if not cancel_market_service_booking(db, session["user_id"], booking_id):
            flash("Only pending or confirmed bookings can be cancelled.", "error")
        else:
            for recipient in list_market_business_notification_recipients(db, booking["organisation_id"]):
                create_market_notification(
                    db, recipient["user_id"], session["user_id"],
                    "A customer cancelled a Market service booking.", 
                    url_for("market.business_service_bookings", slug=booking["business_slug"]),
                )
            flash("Your booking request has been cancelled.", "success")
        return redirect(url_for("market.my_service_bookings"))

    @market.route("/businesses/<slug>/bookings", methods=["GET"])
    @login_required
    def business_service_bookings(slug):
        business = business_for_member(slug)
        require_permission(business, "manage_inquiries")
        bookings = [dict(row) for row in list_market_service_bookings_for_business(get_db(), business["id"])]
        for booking in bookings:
            booking["requested_local_display"] = format_market_booking_time(
                booking["requested_start_utc"], booking["customer_timezone"],
            )
        return render_template(
            "businesses/market_bookings.html", business=business, bookings=bookings,
        )

    @market.route("/businesses/<slug>/bookings/<int:booking_id>/status", methods=["POST"])
    @login_required
    def update_business_service_booking(slug, booking_id):
        business = business_for_member(slug)
        require_permission(business, "manage_inquiries")
        db = get_db()
        booking = get_market_service_booking_for_business(db, business["id"], booking_id)
        if booking is None:
            abort(404)
        action = str(request.form.get("status") or "").strip().casefold()
        if action in {"confirmed", "declined"}:
            result = update_market_service_booking_status(
                db, business["id"], booking_id, session["user_id"], action,
            )
            if result == "conflict":
                flash("This time overlaps another confirmed appointment. Choose another time with the customer.", "error")
                return redirect(url_for("market.business_service_bookings", slug=slug))
            if result == "unavailable":
                flash("This booking is no longer awaiting a decision.", "error")
                return redirect(url_for("market.business_service_bookings", slug=slug))
        elif action == "completed":
            if not complete_market_service_booking(db, business["id"], booking_id, session["user_id"]):
                flash("Only a confirmed appointment whose scheduled end has passed can be marked completed.", "error")
                return redirect(url_for("market.business_service_bookings", slug=slug))
        else:
            abort(400)
        create_market_notification(
            db, booking["customer_id"], session["user_id"],
            f"Your booking for {booking['listing_title'] if 'listing_title' in booking.keys() else 'a Market service'} is now {action}.",
            url_for("market.my_service_bookings"),
        )
        flash(f"Booking marked {action}.", "success")
        return redirect(url_for("market.business_service_bookings", slug=slug))


    @market.route("/market/my-bookings/<int:booking_id>/review", methods=["POST"])
    @login_required
    def submit_market_service_review(booking_id):
        db = get_db()
        booking = get_completed_market_booking_for_review(db, session["user_id"], booking_id)
        if booking is None:
            abort(404)
        if get_membership(db, booking["organisation_id"], session["user_id"]):
            abort(403)
        try:
            review = normalize_market_review(request.form)
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("market.my_service_bookings"))
        existing = get_market_review_for_booking(db, session["user_id"], booking_id)
        if existing:
            flash("You have already reviewed this completed appointment.", "error")
            return redirect(url_for("market.my_service_bookings"))
        create_market_service_review(db, booking, session["user_id"], review)
        for recipient in list_market_business_notification_recipients(db, booking["organisation_id"]):
            create_market_notification(
                db, recipient["user_id"], session["user_id"],
                f"A customer reviewed {booking['listing_title']}.",
                url_for("market.business_market_reviews", slug=booking["business_slug"]),
            )
        flash("Your verified review has been published.", "success")
        return redirect(url_for("market.my_service_bookings"))

    @market.route("/businesses/<slug>/reviews", methods=["GET"])
    @login_required
    def business_market_reviews(slug):
        business = business_for_member(slug)
        require_permission(business, "manage_inquiries")
        reviews = list_business_market_reviews(get_db(), business["id"])
        return render_template("businesses/market_reviews.html", business=business, reviews=reviews)

    @market.route("/businesses/<slug>/reviews/<int:review_id>/respond", methods=["POST"])
    @login_required
    def respond_market_review(slug, review_id):
        business = business_for_member(slug)
        require_permission(business, "manage_inquiries")
        response = str(request.form.get("response") or "").strip()
        if not response or len(response) > 2000:
            flash("Write a business response of up to 2,000 characters.", "error")
            return redirect(url_for("market.business_market_reviews", slug=slug))
        if not respond_to_market_review(
            get_db(), business["id"], review_id, session["user_id"], response,
        ):
            abort(404)
        flash("Your response has been published.", "success")
        return redirect(url_for("market.business_market_reviews", slug=slug))


    @market.route("/market/reviews/<int:review_id>/report", methods=["POST"])
    @login_required
    def report_market_review(review_id):
        db = get_db()
        review = get_market_review_for_report(db, review_id)
        if review is None or review["status"] != "published":
            abort(404)
        if int(review["customer_id"]) == int(session["user_id"]):
            abort(403)
        try:
            report = normalize_market_review_report(request.form)
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("market.listing_detail", listing_id=review["listing_id"]))
        try:
            create_market_review_report(
                db, review_id, session["user_id"], report["reason"], report["details"],
            )
        except Exception:
            current_app.logger.info("Duplicate or unavailable Market review report: %s", review_id)
            flash("You have already reported this review, or it is no longer available.", "error")
        else:
            flash("Thank you. Your report has been sent to the moderation team.", "success")
        return redirect(url_for("market.listing_detail", listing_id=review["listing_id"]))

    @market.route("/admin/market-reviews", methods=["GET"])
    @login_required
    def admin_market_reviews():
        admin = get_db().execute(
            "SELECT is_admin FROM users WHERE id = ?", (session["user_id"],)
        ).fetchone()
        if not admin or not admin["is_admin"] or session.get("admin_impersonator_id"):
            abort(403)
        status = request.args.get("status", "open").strip().casefold()
        if status not in {"open", "dismissed", "actioned", "all"}:
            status = "open"
        reports = list_market_review_reports(get_db(), status)
        return render_template("admin_market_reviews.html", reports=reports, status=status)

    @market.route("/admin/market-reviews/action", methods=["POST"])
    @login_required
    def admin_market_review_action():
        db = get_db()
        admin = db.execute(
            "SELECT is_admin FROM users WHERE id = ?", (session["user_id"],)
        ).fetchone()
        if not admin or not admin["is_admin"] or session.get("admin_impersonator_id"):
            abort(403)
        try:
            report_id = int(request.form.get("report_id", "0"))
            review_id = int(request.form.get("review_id", "0"))
        except (TypeError, ValueError):
            abort(400)
        action = str(request.form.get("action") or "").strip()
        note = str(request.form.get("note") or "").strip()[:500]
        if action in {"hide", "restore"}:
            if review_id < 1 or not moderate_market_review(
                db, review_id, session["user_id"], action, note,
            ):
                abort(404)
            db.execute(
                """INSERT INTO admin_audit_logs
                   (admin_id, target_user_id, action, details)
                   SELECT ?, customer_id, ?, ? FROM business_service_reviews WHERE id = ?""",
                (session["user_id"], "market_review_" + action,
                 f"Review #{review_id}: {note}", review_id),
            )
            db.commit()
            flash("Review hidden from public view." if action == "hide" else
                  "Review restored to public view.", "success")
        elif action in {"dismiss", "actioned"}:
            if report_id < 1 or not resolve_market_review_report(
                db, report_id, session["user_id"], action,
            ):
                abort(404)
            flash("Review report dismissed." if action == "dismiss" else
                  "Report marked as actioned.", "success")
        else:
            abort(400)
        return redirect(url_for("market.admin_market_reviews"))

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
