"""Authenticated business profile pages."""
from __future__ import annotations

from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for

from zrydy.repositories.businesses import (
    create_business,
    get_business_for_user,
    list_user_businesses,
)
from zrydy.services.businesses import normalize_business_profile


businesses = Blueprint("businesses", __name__, url_prefix="/businesses")


def register_business_routes(app, get_db, login_required):
    businesses.get_db = get_db

    @businesses.route("/", methods=["GET"])
    @login_required
    def index():
        items = list_user_businesses(get_db(), session["user_id"])
        return render_template("businesses/index.html", businesses=items)

    @businesses.route("/new", methods=["GET", "POST"])
    @login_required
    def new():
        if request.method == "POST":
            try:
                profile = normalize_business_profile({
                    "name": request.form.get("name"),
                    "business_type": request.form.get("business_type"),
                    "description": request.form.get("description"),
                    "website": request.form.get("website"),
                    "contact_email": request.form.get("contact_email"),
                    "country_code": request.form.get("country_code"),
                    "visibility": request.form.get("visibility", "public"),
                })
                organisation_id = create_business(get_db(), session["user_id"], profile)
            except ValueError as exc:
                flash(str(exc), "error")
                return render_template("businesses/new.html", form=request.form), 400
            except Exception:
                app.logger.exception("Business profile creation failed")
                flash("We could not create this business profile. Please try again.", "error")
                return render_template("businesses/new.html", form=request.form), 500

            created = get_db().execute(
                "SELECT slug FROM business_organisations WHERE id = ?",
                (organisation_id,),
            ).fetchone()
            flash("Your business profile has been created.", "success")
            return redirect(url_for("businesses.detail", slug=created["slug"]))

        return render_template("businesses/new.html", form={})

    @businesses.route("/<slug>", methods=["GET"])
    @login_required
    def detail(slug):
        business = get_business_for_user(get_db(), slug, session["user_id"])
        if business is None:
            abort(404)
        return render_template("businesses/detail.html", business=business)

    app.register_blueprint(businesses)
