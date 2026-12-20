"""Zrydy Property listings, business management, and private viewing requests."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from decimal import Decimal, InvalidOperation

from flask import Blueprint, abort, current_app, flash, make_response, redirect, render_template, request, send_file, session, url_for

from zrydy.repositories.businesses import get_business_for_user, get_membership
from zrydy.repositories.property import (
    cancel_user_property_viewing,
    count_property_evidence,
    create_property_viewing_blackout,
    delete_property_viewing_blackout,
    get_property_viewing_availability,
    list_property_viewing_blackouts,
    save_property_viewing_availability,
    count_property_images,
    count_user_property_searches,
    create_property_evidence,
    create_property_image,
    create_property_search_alert_event,
    create_user_property_search,
    delete_property_image,
    delete_user_property_search,
    create_property_listing,
    create_property_notification,
    create_property_viewing_request,
    create_property_slot_viewing_request,
    create_property_viewing_reschedule_proposal,
    accept_property_viewing_reschedule_proposal,
    decline_property_viewing_reschedule_proposal,
    get_property_viewing_calendar_event,
    list_busy_property_viewing_times,
    get_business_property_listing,
    get_business_property_viewing,
    get_property_evidence,
    get_property_image,
    get_public_property_listing,
    list_business_property_listings,
    list_business_property_viewings,
    list_property_evidence_for_listing,
    list_property_verification_events,
    list_property_verification_queue,
    list_recent_property_verification_events,
    list_property_images_for_business,
    list_public_property_images,
    list_alert_enabled_property_searches,
    list_user_property_searches,
    set_property_image_cover,
    set_user_property_search_alert,
    update_property_coordinates,
    list_public_property_listings,
    list_user_property_viewings,
    set_property_listing_status,
    set_property_viewing_status,
    record_property_verification_decision,
)
from zrydy.services.businesses import role_allows
from zrydy.services.property_evidence import (
    normalize_evidence_type,
    private_property_evidence_path,
    store_private_property_evidence,
)
from zrydy.services.property_images import (
    public_property_image_path,
    store_public_property_image,
)
from zrydy_storage import MediaStorageError, media_storage
from zrydy.services.property_availability import (
    normalize_availability_form, normalize_blackout_period, generate_viewing_slots, normalize_availability_rules,
)
from zrydy.services.property import (
    normalize_property_coordinates,
    normalize_property_listing,
    normalize_saved_property_search,
    property_search_matches,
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

    def require_platform_admin():
        user = get_db().execute(
            "SELECT is_admin FROM users WHERE id = ?", (session["user_id"],)
        ).fetchone()
        if user is None or not user["is_admin"]:
            abort(403)
        return True

    def notify_saved_search_matches(property_id):
        listing = get_public_property_listing(get_db(), property_id)
        if listing is None:
            return
        for saved_search in list_alert_enabled_property_searches(get_db()):
            if not property_search_matches(saved_search, listing):
                continue
            if not create_property_search_alert_event(get_db(), saved_search["id"], property_id):
                continue
            create_property_notification(
                get_db(), saved_search["user_id"], listing["created_by"],
                "A new Zrydy Property listing matches your saved search: " + saved_search["name"] + ".",
                url_for("property.detail", property_id=property_id),
            )

    def available_property_slots(listing, start_date=None, end_date=None):
        rules = get_property_viewing_availability(get_db(), listing["organisation_id"])
        if not rules:
            return []
        rules = normalize_availability_rules(rules)
        zone = ZoneInfo(rules["timezone"])
        now = datetime.now(timezone.utc)
        today = now.astimezone(zone).date()
        first_day = start_date or today
        last_day = end_date or min(
            today + timedelta(days=13),
            today + timedelta(days=int(rules["booking_horizon_days"])),
        )
        if first_day < today or last_day < first_day:
            return []
        if (last_day - first_day).days > int(rules["booking_horizon_days"]):
            return []
        start_local = datetime(first_day.year, first_day.month, first_day.day, tzinfo=zone)
        end_local = datetime(last_day.year, last_day.month, last_day.day, tzinfo=zone) + timedelta(days=1)
        busy_rows = list_busy_property_viewing_times(
            get_db(), listing["organisation_id"],
            start_local.astimezone(timezone.utc).isoformat(timespec="seconds"),
            end_local.astimezone(timezone.utc).isoformat(timespec="seconds"),
            int(rules["slot_minutes"]),
        )
        busy = [
            (datetime.fromisoformat(row["preferred_at_utc"]), int(row["slot_minutes"]))
            for row in busy_rows
        ]
        blocked = set()
        for blackout in list_property_viewing_blackouts(get_db(), listing["organisation_id"]):
            from datetime import date
            start = date.fromisoformat(blackout["start_date"])
            end = date.fromisoformat(blackout["end_date"])
            day = start
            while day <= end:
                if first_day <= day <= last_day:
                    blocked.add(day)
                day += timedelta(days=1)
        return generate_viewing_slots(
            rules, first_day, last_day, busy_utc=busy, now=now,
            unavailable_dates=blocked,
        )

    def send_private_evidence(document):
        if media_storage.enabled:
            try:
                signed_url = media_storage.signed_private_url(
                    document["storage_key"], expires_in=300, download=True
                )
            except MediaStorageError:
                current_app.logger.exception("Could not create signed Property evidence download.")
                abort(503)
            response = redirect(signed_url, code=302)
            response.headers["Cache-Control"] = "private, no-store"
            response.headers["X-Content-Type-Options"] = "nosniff"
            return response
        if current_app.config.get("PRODUCTION_MODE"):
            abort(503)
        try:
            path = private_property_evidence_path(document["storage_key"])
        except ValueError:
            abort(404)
        if not path.is_file():
            abort(404)
        response = send_file(
            path, as_attachment=True,
            download_name=document["original_filename"],
            mimetype="application/octet-stream", max_age=0,
        )
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = "sandbox"
        return response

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
        map_points = [
            {
                "id": item["id"], "title": item["title"],
                "latitude": float(item["latitude"]),
                "longitude": float(item["longitude"]),
                "url": url_for("property.detail", property_id=item["id"]),
            }
            for item in properties
            if item["latitude"] is not None and item["longitude"] is not None
        ]
        return render_template(
            "property/index.html", properties=properties, map_points=map_points, search=search,
            transaction_type=transaction_type, property_type=property_type,
            country_code=country_code, city=city, min_price=minimum, max_price=maximum,
            price_currency=price_currency,
        )

    @property_bp.route("/property/<int:property_id>", methods=["GET"])
    def detail(property_id):
        listing = get_public_property_listing(get_db(), property_id)
        if listing is None:
            abort(404)
        images = []
        for item in list_public_property_images(get_db(), property_id):
            image = dict(item)
            image["url"] = (
                media_storage.public_url(image["storage_key"])
                if media_storage.enabled
                else url_for("property.public_property_image", image_id=image["id"])
            )
            images.append(image)
        rules = get_property_viewing_availability(get_db(), listing["organisation_id"])
        available_slots = available_property_slots(listing) if rules else []
        return render_template(
            "property/detail.html", listing=listing, images=images,
            availability_configured=bool(rules), available_slots=available_slots,
            availability_timezone=rules["timezone"] if rules else "",
        )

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
        rules = get_property_viewing_availability(get_db(), listing["organisation_id"])
        try:
            viewing = normalize_viewing_request(
                request.form,
                minimum_notice_minutes=int(rules["minimum_notice_minutes"]) if rules else 60,
                booking_horizon_days=int(rules["booking_horizon_days"]) if rules else 90,
            )
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("property.detail", property_id=property_id))
        if rules:
            selected_utc = datetime.fromisoformat(viewing["preferred_at_utc"])
            selected_local_date = selected_utc.astimezone(ZoneInfo(rules["timezone"])).date()
            valid_slots = available_property_slots(listing, selected_local_date, selected_local_date)
            if not any(slot["starts_at_utc"] == viewing["preferred_at_utc"] for slot in valid_slots):
                flash("That viewing slot is no longer available. Please choose another time.", "error")
                return redirect(url_for("property.detail", property_id=property_id))
            viewing["slot_minutes"] = int(rules["slot_minutes"])
            viewing_id = create_property_slot_viewing_request(
                get_db(), listing, session["user_id"], viewing,
            )
            if viewing_id is None:
                flash("Someone else has just booked that slot. Please choose another available time.", "error")
                return redirect(url_for("property.detail", property_id=property_id))
        else:
            viewing_id = create_property_viewing_request(
                get_db(), listing, session["user_id"], viewing,
            )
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


    @property_bp.route("/property/saved-searches", methods=["GET"])
    @login_required
    def saved_searches():
        searches = list_user_property_searches(get_db(), session["user_id"])
        return render_template("property/saved_searches.html", searches=searches)

    @property_bp.route("/property/saved-searches", methods=["POST"])
    @login_required
    def save_search():
        if count_user_property_searches(get_db(), session["user_id"]) >= 20:
            flash("You can save up to 20 Property searches.", "error")
            return redirect(url_for("property.saved_searches"))
        try:
            saved = normalize_saved_property_search(request.form)
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("property.index"))
        create_user_property_search(get_db(), session["user_id"], saved)
        flash("Property search saved.", "success")
        return redirect(url_for("property.saved_searches"))

    @property_bp.route("/property/saved-searches/<int:search_id>/alerts", methods=["POST"])
    @login_required
    def toggle_saved_search_alerts(search_id):
        enabled = request.form.get("enabled", "0").strip() == "1"
        if not set_user_property_search_alert(get_db(), session["user_id"], search_id, enabled):
            abort(404)
        flash("Saved-search alerts updated.", "success")
        return redirect(url_for("property.saved_searches"))

    @property_bp.route("/property/saved-searches/<int:search_id>/delete", methods=["POST"])
    @login_required
    def remove_saved_search(search_id):
        if not delete_user_property_search(get_db(), session["user_id"], search_id):
            abort(404)
        flash("Saved Property search deleted.", "success")
        return redirect(url_for("property.saved_searches"))

    @property_bp.route("/property/my-viewings", methods=["GET"])
    @login_required
    def my_viewings():
        viewings = list_user_property_viewings(get_db(), session["user_id"])
        return render_template("property/my_viewings.html", viewings=viewings)

    @property_bp.route("/property/viewings/reschedules/<int:proposal_id>/accept", methods=["POST"])
    @login_required
    def accept_viewing_reschedule(proposal_id):
        db = get_db()
        proposal = db.execute(
            """SELECT p.*, v.organisation_id, v.requester_user_id
               FROM property_viewing_reschedule_proposals p
               JOIN property_viewing_requests v ON v.id = p.viewing_request_id
               WHERE p.id = ? AND v.requester_user_id = ?""",
            (proposal_id, session["user_id"]),
        ).fetchone()
        if proposal is None or proposal["status"] != "pending":
            abort(404)
        if not accept_property_viewing_reschedule_proposal(db, session["user_id"], proposal_id):
            flash("That proposed time is no longer available. Your original appointment has not changed.", "error")
            return redirect(url_for("property.my_viewings"))
        owner = db.execute(
            "SELECT user_id FROM business_memberships WHERE organisation_id = ? AND role = 'owner' LIMIT 1",
            (proposal["organisation_id"],),
        ).fetchone()
        organisation = db.execute(
            "SELECT slug FROM business_organisations WHERE id = ?",
            (proposal["organisation_id"],),
        ).fetchone()
        if owner and organisation:
            create_property_notification(
                db, owner["user_id"], session["user_id"],
                "The customer accepted your proposed property viewing time.",
                url_for("property.business_viewings", slug=organisation["slug"]),
            )
        flash("New viewing time accepted and confirmed.", "success")
        return redirect(url_for("property.my_viewings"))

    @property_bp.route("/property/viewings/reschedules/<int:proposal_id>/decline", methods=["POST"])
    @login_required
    def decline_viewing_reschedule(proposal_id):
        db = get_db()
        proposal = db.execute(
            """SELECT p.*, v.organisation_id, v.requester_user_id
               FROM property_viewing_reschedule_proposals p
               JOIN property_viewing_requests v ON v.id = p.viewing_request_id
               WHERE p.id = ? AND v.requester_user_id = ?""",
            (proposal_id, session["user_id"]),
        ).fetchone()
        if proposal is None or proposal["status"] != "pending":
            abort(404)
        if not decline_property_viewing_reschedule_proposal(db, session["user_id"], proposal_id):
            flash("This reschedule proposal can no longer be declined.", "error")
            return redirect(url_for("property.my_viewings"))
        owner = db.execute(
            "SELECT user_id FROM business_memberships WHERE organisation_id = ? AND role = 'owner' LIMIT 1",
            (proposal["organisation_id"],),
        ).fetchone()
        organisation = db.execute(
            "SELECT slug FROM business_organisations WHERE id = ?",
            (proposal["organisation_id"],),
        ).fetchone()
        if owner and organisation:
            create_property_notification(
                db, owner["user_id"], session["user_id"],
                "The customer declined your proposed property viewing time. The original appointment remains unchanged.",
                url_for("property.business_viewings", slug=organisation["slug"]),
            )
        flash("Reschedule proposal declined. Your original appointment remains booked.", "success")
        return redirect(url_for("property.my_viewings"))

    @property_bp.route("/property/viewings/<int:viewing_id>/calendar.ics", methods=["GET"])
    @login_required
    def download_property_viewing_calendar(viewing_id):
        event = get_property_viewing_calendar_event(get_db(), viewing_id)
        if event is None or event["status"] not in {"requested", "confirmed"}:
            abort(404)
        is_requester = int(event["requester_user_id"]) == int(session["user_id"])
        membership = get_membership(get_db(), event["organisation_id"], session["user_id"])
        if not is_requester and (
            not membership or not role_allows(membership["role"], "manage_inquiries")
        ):
            abort(404)

        def escape_ics(value):
            return (str(value or "").replace("\\", "\\\\")
                    .replace("\n", "\\n").replace("\r", "")
                    .replace(",", "\\,").replace(";", "\\;"))

        start = datetime.fromisoformat(event["preferred_at_utc"])
        if start.tzinfo is None:
            abort(500)
        start_utc = start.astimezone(timezone.utc)
        end_utc = start_utc + timedelta(minutes=int(event["slot_minutes"]))
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        lines = [
            "BEGIN:VCALENDAR", "VERSION:2.0",
            "PRODID:-//Zrydy//Property Viewing//EN",
            "CALSCALE:GREGORIAN", "METHOD:PUBLISH", "BEGIN:VEVENT",
            "UID:zrydy-property-viewing-" + str(viewing_id) + "@zrydy",
            "DTSTAMP:" + stamp,
            "DTSTART:" + start_utc.strftime("%Y%m%dT%H%M%SZ"),
            "DTEND:" + end_utc.strftime("%Y%m%dT%H%M%SZ"),
            "SUMMARY:" + escape_ics("Property viewing: " + event["property_title"]),
            "LOCATION:" + escape_ics(event["city"] or ""),
            "DESCRIPTION:" + escape_ics("Viewing arranged with " + event["business_name"]),
            "STATUS:" + ("CONFIRMED" if event["status"] == "confirmed" else "TENTATIVE"),
            "END:VEVENT", "END:VCALENDAR",
        ]
        response = make_response("\r\n".join(lines) + "\r\n")
        response.headers["Content-Type"] = "text/calendar; charset=utf-8"
        response.headers["Content-Disposition"] = (
            "attachment; filename=zrydy-property-viewing-" + str(viewing_id) + ".ics"
        )
        response.headers["Cache-Control"] = "private, no-store"
        return response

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
            flash("Only a requested or confirmed viewing can be cancelled by the requester.", "error")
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
                "A customer cancelled a property viewing appointment.",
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
        property_id = create_property_listing(get_db(), business["id"], session["user_id"], listing)
        if listing["status"] == "published":
            notify_saved_search_matches(property_id)
        flash("Property listing created. Its public status is currently unverified.", "success")
        return redirect(url_for("property.business_properties", slug=slug))



    @property_bp.route("/businesses/<slug>/properties/<int:property_id>/gallery", methods=["GET"])
    @login_required
    def business_property_gallery(slug, property_id):
        business = business_for_member(slug)
        require_property_management(business, "edit_profile")
        listing = get_business_property_listing(get_db(), business["id"], property_id)
        if listing is None:
            abort(404)
        images = list_property_images_for_business(get_db(), business["id"], property_id)
        return render_template(
            "businesses/property_gallery.html", business=business,
            listing=listing, images=images,
        )

    @property_bp.route("/businesses/<slug>/properties/<int:property_id>/gallery", methods=["POST"])
    @login_required
    def upload_property_image(slug, property_id):
        business = business_for_member(slug)
        require_property_management(business, "edit_profile")
        listing = get_business_property_listing(get_db(), business["id"], property_id)
        if listing is None:
            abort(404)
        if listing["status"] != "published" or business["visibility"] != "public":
            flash("Publish the property and make its business profile public before adding public gallery photos.", "error")
            return redirect(url_for("property.business_property_gallery", slug=slug, property_id=property_id))
        if count_property_images(get_db(), property_id) >= 8:
            flash("This listing already has the maximum of eight photos.", "error")
            return redirect(url_for("property.business_property_gallery", slug=slug, property_id=property_id))
        upload = request.files.get("property_image")
        if upload is None or not upload.filename:
            flash("Choose a JPG, PNG or WebP photo.", "error")
            return redirect(url_for("property.business_property_gallery", slug=slug, property_id=property_id))
        alt_text = request.form.get("alt_text", "").strip()
        if len(alt_text) > 250:
            flash("Photo description must be 250 characters or fewer.", "error")
            return redirect(url_for("property.business_property_gallery", slug=slug, property_id=property_id))
        image = None
        try:
            image = store_public_property_image(upload)
            image_id = create_property_image(
                get_db(), business["id"], property_id, session["user_id"], image, alt_text,
            )
            if count_property_images(get_db(), property_id) == 1 or request.form.get("make_cover") == "1":
                set_property_image_cover(get_db(), business["id"], property_id, image_id)
        except (ValueError, MediaStorageError) as exc:
            if image is not None:
                try:
                    if media_storage.enabled:
                        media_storage.delete("public", image["storage_key"])
                    else:
                        from zrydy.services.property_images import public_property_image_path
                        public_property_image_path(image["storage_key"]).unlink(missing_ok=True)
                except Exception:
                    current_app.logger.exception("Orphaned Property photo cleanup failed.")
            flash(str(exc), "error")
            return redirect(url_for("property.business_property_gallery", slug=slug, property_id=property_id))
        except Exception:
            get_db().rollback()
            current_app.logger.exception("Property photo metadata could not be saved.")
            try:
                if image is not None and media_storage.enabled:
                    media_storage.delete("public", image["storage_key"])
                elif image is not None:
                    public_property_image_path(image["storage_key"]).unlink(missing_ok=True)
            except Exception:
                current_app.logger.exception("Orphaned Property photo cleanup failed.")
            flash("The property photo could not be saved. Please try again.", "error")
            return redirect(url_for("property.business_property_gallery", slug=slug, property_id=property_id))
        flash("Property photo added to the public gallery.", "success")
        return redirect(url_for("property.business_property_gallery", slug=slug, property_id=property_id))

    @property_bp.route("/businesses/<slug>/properties/<int:property_id>/map-location", methods=["POST"])
    @login_required
    def update_property_map_location(slug, property_id):
        business = business_for_member(slug)
        require_property_management(business, "edit_profile")
        if get_business_property_listing(get_db(), business["id"], property_id) is None:
            abort(404)
        try:
            latitude, longitude = normalize_property_coordinates(request.form)
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("property.business_property_gallery", slug=slug, property_id=property_id))
        update_property_coordinates(get_db(), business["id"], property_id, latitude, longitude)
        flash("Approximate map location updated.", "success")
        return redirect(url_for("property.business_property_gallery", slug=slug, property_id=property_id))

    @property_bp.route("/businesses/<slug>/properties/<int:property_id>/gallery/<int:image_id>/cover", methods=["POST"])
    @login_required
    def make_property_image_cover(slug, property_id, image_id):
        business = business_for_member(slug)
        require_property_management(business, "edit_profile")
        if not set_property_image_cover(get_db(), business["id"], property_id, image_id):
            abort(404)
        flash("Gallery cover photo updated.", "success")
        return redirect(url_for("property.business_property_gallery", slug=slug, property_id=property_id))

    @property_bp.route("/businesses/<slug>/properties/<int:property_id>/gallery/<int:image_id>/delete", methods=["POST"])
    @login_required
    def remove_property_image(slug, property_id, image_id):
        business = business_for_member(slug)
        require_property_management(business, "edit_profile")
        image = get_property_image(get_db(), image_id)
        if image is None or int(image["organisation_id"]) != int(business["id"]) or int(image["property_id"]) != int(property_id):
            abort(404)
        try:
            if media_storage.enabled:
                media_storage.delete("public", image["storage_key"])
            else:
                public_property_image_path(image["storage_key"]).unlink(missing_ok=True)
        except (MediaStorageError, OSError, ValueError):
            current_app.logger.exception("Property photo could not be removed from storage.")
            flash("The photo could not be removed from storage. Please try again.", "error")
            return redirect(url_for("property.business_property_gallery", slug=slug, property_id=property_id))
        delete_property_image(get_db(), business["id"], property_id, image_id)
        remaining = list_property_images_for_business(get_db(), business["id"], property_id)
        if remaining and not any(item["is_cover"] for item in remaining):
            set_property_image_cover(get_db(), business["id"], property_id, remaining[0]["id"])
        flash("Property photo removed.", "success")
        return redirect(url_for("property.business_property_gallery", slug=slug, property_id=property_id))

    @property_bp.route("/businesses/<slug>/properties/<int:property_id>/gallery/images/<int:image_id>", methods=["GET"])
    @login_required
    def business_property_image(slug, property_id, image_id):
        business = business_for_member(slug)
        require_property_management(business, "edit_profile")
        image = get_property_image(get_db(), image_id)
        if image is None or int(image["organisation_id"]) != int(business["id"]) or int(image["property_id"]) != int(property_id):
            abort(404)
        if media_storage.enabled:
            return redirect(media_storage.public_url(image["storage_key"]), code=302)
        try:
            path = public_property_image_path(image["storage_key"])
        except ValueError:
            abort(404)
        if not path.is_file():
            abort(404)
        response = send_file(path, mimetype=image["mime_type"], as_attachment=False, max_age=0)
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @property_bp.route("/property/images/<int:image_id>", methods=["GET"])
    def public_property_image(image_id):
        image = get_property_image(get_db(), image_id)
        if image is None or get_public_property_listing(get_db(), image["property_id"]) is None:
            abort(404)
        if media_storage.enabled:
            return redirect(media_storage.public_url(image["storage_key"]), code=302)
        try:
            path = public_property_image_path(image["storage_key"])
        except ValueError:
            abort(404)
        if not path.is_file():
            abort(404)
        response = send_file(
            path, mimetype=image["mime_type"], as_attachment=False, max_age=3600,
        )
        response.headers["Cache-Control"] = "public, max-age=3600"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @property_bp.route("/businesses/<slug>/properties/<int:property_id>/verification", methods=["GET"])
    @login_required
    def business_property_verification(slug, property_id):
        business = business_for_member(slug)
        require_property_management(business, "edit_profile")
        listing = get_business_property_listing(get_db(), business["id"], property_id)
        if listing is None:
            abort(404)
        evidence = list_property_evidence_for_listing(get_db(), business["id"], property_id)
        events = list_property_verification_events(get_db(), property_id)
        return render_template(
            "businesses/property_verification.html", business=business,
            listing=listing, evidence=evidence, events=events,
        )

    @property_bp.route("/businesses/<slug>/properties/<int:property_id>/evidence", methods=["POST"])
    @login_required
    def upload_property_evidence(slug, property_id):
        business = business_for_member(slug)
        require_property_management(business, "edit_profile")
        listing = get_business_property_listing(get_db(), business["id"], property_id)
        if listing is None:
            abort(404)
        if count_property_evidence(get_db(), property_id) >= 8:
            flash("This listing already has the maximum of eight evidence files.", "error")
            return redirect(url_for("property.business_property_verification", slug=slug, property_id=property_id))
        upload = request.files.get("evidence_file")
        if upload is None or not upload.filename:
            flash("Choose a PDF, PNG or JPEG evidence file.", "error")
            return redirect(url_for("property.business_property_verification", slug=slug, property_id=property_id))
        document = None
        try:
            evidence_type = normalize_evidence_type(request.form.get("evidence_type"))
            document = store_private_property_evidence(upload)
            create_property_evidence(
                get_db(), business["id"], property_id, session["user_id"],
                evidence_type, document,
            )
        except (ValueError, MediaStorageError) as exc:
            if document is not None:
                try:
                    if media_storage.enabled:
                        media_storage.delete("private", document["storage_key"])
                    else:
                        private_property_evidence_path(document["storage_key"]).unlink(missing_ok=True)
                except Exception:
                    current_app.logger.exception("Orphaned Property evidence cleanup failed.")
            flash(str(exc), "error")
            return redirect(url_for("property.business_property_verification", slug=slug, property_id=property_id))
        except Exception:
            get_db().rollback()
            current_app.logger.exception("Property evidence metadata could not be saved.")
            try:
                if document is not None and media_storage.enabled:
                    media_storage.delete("private", document["storage_key"])
                elif document is not None:
                    private_property_evidence_path(document["storage_key"]).unlink(missing_ok=True)
            except Exception:
                current_app.logger.exception("Orphaned Property evidence cleanup failed.")
            flash("The evidence file could not be saved. Please try again.", "error")
            return redirect(url_for("property.business_property_verification", slug=slug, property_id=property_id))
        flash("Evidence uploaded privately. The listing is now awaiting platform review.", "success")
        return redirect(url_for("property.business_property_verification", slug=slug, property_id=property_id))

    @property_bp.route("/businesses/<slug>/properties/<int:property_id>/evidence/<int:evidence_id>/download", methods=["GET"])
    @login_required
    def download_business_property_evidence(slug, property_id, evidence_id):
        business = business_for_member(slug)
        role = require_property_management(business, "edit_profile")
        document = get_property_evidence(get_db(), evidence_id)
        if document is None or int(document["organisation_id"]) != int(business["id"]) or int(document["property_id"]) != int(property_id):
            abort(404)
        if document["evidence_type"] == "identity_document" and role not in {"owner", "admin"}:
            abort(403)
        return send_private_evidence(document)

    @property_bp.route("/admin/property-verification", methods=["GET"])
    @login_required
    def admin_property_verification():
        require_platform_admin()
        queue = []
        for listing in list_property_verification_queue(get_db()):
            item = dict(listing)
            item["evidence"] = list_property_evidence_for_listing(
                get_db(), listing["organisation_id"], listing["id"]
            )
            item["events"] = list_property_verification_events(get_db(), listing["id"])
            queue.append(item)
        history = list_recent_property_verification_events(get_db(), 50)
        return render_template(
            "admin/property_verification.html", queue=queue, history=history,
        )

    @property_bp.route("/admin/property-verification/<int:property_id>/review", methods=["POST"])
    @login_required
    def review_property_verification(property_id):
        require_platform_admin()
        listing = get_db().execute(
            "SELECT id, organisation_id, title FROM property_listings WHERE id = ?",
            (property_id,),
        ).fetchone()
        if listing is None:
            abort(404)
        decision = request.form.get("decision", "").strip().casefold()
        reason = request.form.get("reason", "").strip()
        if decision not in {"verified", "rejected"} or len(reason) < 10 or len(reason) > 1000:
            flash("Choose approve or reject and provide a review note of 10 to 1,000 characters.", "error")
            return redirect(url_for("property.admin_property_verification"))
        if not record_property_verification_decision(
            get_db(), property_id, listing["organisation_id"],
            session["user_id"], decision, reason,
        ):
            flash("This listing is no longer awaiting review. Refresh the queue.", "error")
            return redirect(url_for("property.admin_property_verification"))
        owner = get_db().execute(
            "SELECT user_id FROM business_memberships WHERE organisation_id = ? AND role = 'owner' LIMIT 1",
            (listing["organisation_id"],),
        ).fetchone()
        if owner:
            message = (
                "Zrydy has reviewed the evidence for your property listing: "
                + listing["title"] + ". Status: " + ("evidence reviewed" if decision == "verified" else "review declined") + "."
            )
            create_property_notification(
                get_db(), owner["user_id"], session["user_id"], message,
                url_for("property.business_properties", slug=get_db().execute(
                    "SELECT slug FROM business_organisations WHERE id = ?",
                    (listing["organisation_id"],),
                ).fetchone()["slug"]),
            )
        flash("Property evidence review recorded in the audit history.", "success")
        return redirect(url_for("property.admin_property_verification"))

    @property_bp.route("/admin/property-verification/evidence/<int:evidence_id>/download", methods=["GET"])
    @login_required
    def download_admin_property_evidence(evidence_id):
        require_platform_admin()
        document = get_property_evidence(get_db(), evidence_id)
        if document is None:
            abort(404)
        return send_private_evidence(document)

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
        if status == "published":
            notify_saved_search_matches(property_id)
        flash("Property listing status updated.", "success")
        return redirect(url_for("property.business_properties", slug=slug))


    @property_bp.route("/businesses/<slug>/property-availability", methods=["GET", "POST"])
    @login_required
    def business_property_availability(slug):
        business = business_for_member(slug)
        require_property_management(business, "edit_profile")
        if request.method == "POST":
            action = request.form.get("action", "save_rules").strip()
            try:
                if action == "save_rules":
                    rules = normalize_availability_form(request.form)
                    save_property_viewing_availability(get_db(), business["id"], rules)
                    flash("Weekly viewing hours saved.", "success")
                elif action == "add_blackout":
                    blackout = normalize_blackout_period(request.form)
                    create_property_viewing_blackout(get_db(), business["id"], blackout)
                    flash("Unavailable dates added to your viewing calendar.", "success")
                else:
                    abort(400)
            except ValueError as exc:
                flash(str(exc), "error")
            return redirect(url_for("property.business_property_availability", slug=slug))
        rules = get_property_viewing_availability(get_db(), business["id"])
        blackouts = list_property_viewing_blackouts(get_db(), business["id"])
        return render_template(
            "businesses/property_availability.html", business=business,
            rules=rules, blackouts=blackouts,
        )

    @property_bp.route("/businesses/<slug>/property-availability/blackouts/<int:blackout_id>/delete", methods=["POST"])
    @login_required
    def remove_property_viewing_blackout(slug, blackout_id):
        business = business_for_member(slug)
        require_property_management(business, "edit_profile")
        if not delete_property_viewing_blackout(get_db(), business["id"], blackout_id):
            abort(404)
        flash("Unavailable dates removed.", "success")
        return redirect(url_for("property.business_property_availability", slug=slug))

    @property_bp.route("/businesses/<slug>/property-viewings", methods=["GET"])
    @login_required
    def business_viewings(slug):
        business = business_for_member(slug)
        require_property_management(business, "manage_inquiries")
        db = get_db()
        viewings = list_business_property_viewings(db, business["id"])
        rules = get_property_viewing_availability(db, business["id"])
        availability_timezone = rules["timezone"] if rules else ""
        reschedule_slots = {}
        if rules:
            for viewing in viewings:
                if viewing["status"] not in {"requested", "confirmed"} or viewing["pending_reschedule_id"]:
                    continue
                listing = get_business_property_listing(db, business["id"], viewing["property_id"])
                if listing:
                    reschedule_slots[int(viewing["id"])] = available_property_slots(listing)
        return render_template(
            "businesses/property_viewings.html", business=business, viewings=viewings,
            availability_timezone=availability_timezone, reschedule_slots=reschedule_slots,
        )

    @property_bp.route("/businesses/<slug>/property-viewings/<int:viewing_id>/propose-reschedule", methods=["POST"])
    @login_required
    def propose_viewing_reschedule(slug, viewing_id):
        business = business_for_member(slug)
        require_property_management(business, "manage_inquiries")
        db = get_db()
        viewing = get_business_property_viewing(db, business["id"], viewing_id)
        if viewing is None or viewing["status"] not in {"requested", "confirmed"}:
            abort(404)
        if db.execute(
            """SELECT id FROM property_viewing_reschedule_proposals
               WHERE viewing_request_id = ? AND status = 'pending'""",
            (viewing_id,),
        ).fetchone():
            flash("A reschedule proposal is already awaiting the customer's response.", "error")
            return redirect(url_for("property.business_viewings", slug=slug))
        rules = get_property_viewing_availability(db, business["id"])
        if not rules:
            flash("Set up your viewing calendar before proposing a new time.", "error")
            return redirect(url_for("property.business_viewings", slug=slug))
        try:
            proposed = normalize_viewing_request(
                request.form,
                minimum_notice_minutes=int(rules["minimum_notice_minutes"]),
                booking_horizon_days=int(rules["booking_horizon_days"]),
            )
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("property.business_viewings", slug=slug))
        if proposed["timezone"] != rules["timezone"]:
            flash("Use the business viewing calendar's time zone for a reschedule proposal.", "error")
            return redirect(url_for("property.business_viewings", slug=slug))
        listing = get_business_property_listing(db, business["id"], viewing["property_id"])
        if listing is None:
            abort(404)
        proposed_local = datetime.fromisoformat(request.form.get("preferred_at", ""))
        available = available_property_slots(listing, proposed_local.date(), proposed_local.date())
        if not any(slot["starts_at_utc"] == proposed["preferred_at_utc"] for slot in available):
            flash("That time is no longer available in your published viewing calendar.", "error")
            return redirect(url_for("property.business_viewings", slug=slug))
        proposal_id = create_property_viewing_reschedule_proposal(
            db, business["id"], viewing_id, session["user_id"],
            proposed["preferred_at_utc"], proposed["timezone"],
            int(rules["slot_minutes"]), str(request.form.get("message", "")).strip()[:1500],
        )
        if proposal_id is None:
            flash("That slot was just taken or another proposal is already pending.", "error")
            return redirect(url_for("property.business_viewings", slug=slug))
        create_property_notification(
            db, viewing["requester_user_id"], session["user_id"],
            "The property business proposed a new viewing time. Review it in My Viewings.",
            url_for("property.my_viewings"),
        )
        flash("Reschedule proposal sent. The existing appointment remains booked until the customer responds.", "success")
        return redirect(url_for("property.business_viewings", slug=slug))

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
