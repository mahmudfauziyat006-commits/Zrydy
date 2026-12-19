"""Authenticated business profile and team management routes."""
from __future__ import annotations

import hashlib
import re
import secrets
from datetime import datetime, timedelta

from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for

from zrydy.repositories.businesses import (
    accept_business_invitation,
    create_business,
    create_business_invitation,
    get_business_for_user,
    get_membership,
    list_business_invitations,
    list_business_members,
    list_user_businesses,
    remove_business_member,
    revoke_business_invitation,
    update_business_member_role,
)
from zrydy.services.businesses import normalize_business_profile, role_allows


businesses = Blueprint("businesses", __name__, url_prefix="/businesses")


def register_business_routes(app, get_db, login_required):
    def current_user_email():
        row = get_db().execute(
            "SELECT email FROM users WHERE id = ?", (session["user_id"],)
        ).fetchone()
        return str(row["email"]).strip().casefold() if row else ""

    def require_team_permission(organisation_id, permission):
        membership = get_membership(get_db(), organisation_id, session["user_id"])
        if not membership or not role_allows(membership["role"], permission):
            abort(403)
        return membership["role"]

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
                "SELECT slug FROM business_organisations WHERE id = ?", (organisation_id,)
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
        can_manage = role_allows(business["member_role"], "manage_members")
        return render_template("businesses/detail.html", business=business, can_manage=can_manage)

    @businesses.route("/<slug>/team", methods=["GET"])
    @login_required
    def team(slug):
        business = get_business_for_user(get_db(), slug, session["user_id"])
        if business is None:
            abort(404)
        actor_role = require_team_permission(business["id"], "manage_members")
        invite_link = session.pop("business_invite_link", None)
        return render_template(
            "businesses/team.html",
            business=business,
            actor_role=actor_role,
            members=list_business_members(get_db(), business["id"]),
            invitations=list_business_invitations(get_db(), business["id"]),
            invite_link=invite_link,
        )

    @businesses.route("/<slug>/team/invite", methods=["POST"])
    @login_required
    def invite(slug):
        business = get_business_for_user(get_db(), slug, session["user_id"])
        if business is None:
            abort(404)
        actor_role = require_team_permission(business["id"], "manage_members")
        email = request.form.get("email", "").strip().casefold()
        role = request.form.get("role", "editor").strip().casefold()
        if len(email) > 254 or not re.fullmatch(r"[^@\\s]+@[^@\\s]+\\.[^@\\s]+", email):
            flash("Enter a valid email address.", "error")
            return redirect(url_for("businesses.team", slug=slug))
        if role not in {"admin", "editor", "analyst"}:
            flash("Choose admin, editor, or analyst. Ownership cannot be invited.", "error")
            return redirect(url_for("businesses.team", slug=slug))
        if actor_role == "admin" and role == "admin":
            abort(403)
        target = get_db().execute(
            "SELECT id FROM users WHERE lower(email) = lower(?)", (email,)
        ).fetchone()
        if target and get_membership(get_db(), business["id"], target["id"]):
            flash("That person is already a member of this business.", "error")
            return redirect(url_for("businesses.team", slug=slug))

        raw_token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
        expires_at = (datetime.utcnow() + timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
        create_business_invitation(
            get_db(), business["id"], email, role, session["user_id"], token_hash, expires_at
        )
        invite_url = app.config["PUBLIC_BASE_URL"].rstrip("/") + url_for(
            "businesses.accept_invitation", token=raw_token
        )
        session["business_invite_link"] = invite_url
        flash("Invitation created. Share this private link with the invited person; it expires in 7 days.", "success")
        return redirect(url_for("businesses.team", slug=slug))

    @businesses.route("/invitation/<token>", methods=["GET", "POST"])
    @login_required
    def accept_invitation(token):
        if len(token) > 128:
            abort(404)
        email = current_user_email()
        if request.method == "POST":
            token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
            if accept_business_invitation(get_db(), token_hash, email, session["user_id"]):
                flash("You have joined the business team.", "success")
                return redirect(url_for("businesses.index"))
            flash("This invitation is invalid, expired, already used, or belongs to another email address.", "error")
            return redirect(url_for("businesses.index"))
        return render_template("businesses/accept_invitation.html", invited_email=email)

    @businesses.route("/<slug>/team/invitations/<int:invitation_id>/revoke", methods=["POST"])
    @login_required
    def revoke_invite(slug, invitation_id):
        business = get_business_for_user(get_db(), slug, session["user_id"])
        if business is None:
            abort(404)
        actor_role = require_team_permission(business["id"], "manage_members")
        invitation = get_db().execute(
            "SELECT role FROM business_invitations WHERE id = ? AND organisation_id = ?",
            (invitation_id, business["id"]),
        ).fetchone()
        if invitation is None or (actor_role == "admin" and invitation["role"] == "admin"):
            abort(404)
        revoke_business_invitation(get_db(), business["id"], invitation_id)
        flash("Invitation revoked.", "success")
        return redirect(url_for("businesses.team", slug=slug))

    @businesses.route("/<slug>/team/members/<int:member_id>/role", methods=["POST"])
    @login_required
    def change_member_role(slug, member_id):
        business = get_business_for_user(get_db(), slug, session["user_id"])
        if business is None:
            abort(404)
        actor_role = require_team_permission(business["id"], "manage_members")
        target = get_membership(get_db(), business["id"], member_id)
        if target is None or target["role"] == "owner":
            abort(404)
        new_role = request.form.get("role", "").strip().casefold()
        if new_role not in {"admin", "editor", "analyst"}:
            abort(400)
        if actor_role == "admin" and (target["role"] == "admin" or new_role == "admin"):
            abort(403)
        update_business_member_role(get_db(), business["id"], member_id, new_role)
        flash("Team role updated.", "success")
        return redirect(url_for("businesses.team", slug=slug))

    @businesses.route("/<slug>/team/members/<int:member_id>/remove", methods=["POST"])
    @login_required
    def remove_member(slug, member_id):
        business = get_business_for_user(get_db(), slug, session["user_id"])
        if business is None:
            abort(404)
        actor_role = require_team_permission(business["id"], "manage_members")
        target = get_membership(get_db(), business["id"], member_id)
        if target is None or target["role"] == "owner":
            abort(404)
        if actor_role == "admin" and target["role"] == "admin":
            abort(403)
        remove_business_member(get_db(), business["id"], member_id)
        flash("Team member removed.", "success")
        return redirect(url_for("businesses.team", slug=slug))

    app.register_blueprint(businesses)
