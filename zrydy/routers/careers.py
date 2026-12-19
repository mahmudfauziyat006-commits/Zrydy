"""Careers discovery, candidate profiles, employer vacancies, and applications."""
from __future__ import annotations

from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for

from zrydy.repositories.businesses import get_business_for_user, get_membership
from zrydy.repositories.careers import (
    create_career_application,
    create_career_job,
    get_business_career_application,
    get_business_career_job,
    get_candidate_profile,
    get_public_career_job,
    list_business_career_applications,
    list_business_career_jobs,
    list_public_career_jobs,
    list_user_career_applications,
    save_candidate_profile,
    set_career_job_status,
    update_career_application,
    withdraw_career_application,
)
from zrydy.services.businesses import role_allows
from zrydy.services.careers import (
    normalize_application_update,
    normalize_candidate_profile,
    normalize_cover_letter,
    normalize_job,
)

careers = Blueprint("careers", __name__)


def register_careers_routes(app, get_db, login_required):
    def business_for_member(slug):
        business = get_business_for_user(get_db(), slug, session["user_id"])
        if business is None:
            abort(404)
        return business

    def require_recruitment_access(business):
        membership = get_membership(get_db(), business["id"], session["user_id"])
        if not membership or not role_allows(membership["role"], "manage_recruitment"):
            abort(403)
        return membership["role"]

    @careers.route("/careers", methods=["GET"])
    def index():
        search = request.args.get("q", "").strip()[:100]
        job_type = request.args.get("type", "").strip().casefold()
        workplace = request.args.get("workplace", "").strip().casefold()
        country_code = request.args.get("country", "").strip().upper()
        if job_type not in {"full_time", "part_time", "contract", "internship", "apprenticeship", "freelance"}:
            job_type = ""
        if workplace not in {"onsite", "hybrid", "remote"}:
            workplace = ""
        if country_code and (len(country_code) != 2 or not country_code.isalpha()):
            country_code = ""
        jobs = list_public_career_jobs(get_db(), search, job_type, workplace, country_code)
        return render_template(
            "careers/index.html", jobs=jobs, search=search,
            job_type=job_type, workplace=workplace, country_code=country_code,
        )

    @careers.route("/careers/jobs/<int:job_id>", methods=["GET"])
    def job_detail(job_id):
        job = get_public_career_job(get_db(), job_id)
        if job is None:
            abort(404)
        return render_template("careers/detail.html", job=job)

    @careers.route("/careers/jobs/<int:job_id>/apply", methods=["POST"])
    @login_required
    def apply(job_id):
        job = get_public_career_job(get_db(), job_id)
        if job is None:
            abort(404)
        if get_membership(get_db(), job["organisation_id"], session["user_id"]):
            abort(403)
        existing = get_db().execute(
            "SELECT id FROM career_applications WHERE job_id = ? AND applicant_user_id = ?",
            (job_id, session["user_id"]),
        ).fetchone()
        if existing:
            flash("You have already applied for this vacancy.", "error")
            return redirect(url_for("careers.my_applications"))
        try:
            cover_letter = normalize_cover_letter(request.form.get("cover_letter"))
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("careers.job_detail", job_id=job_id))
        try:
            create_career_application(get_db(), job, session["user_id"], cover_letter)
        except Exception:
            get_db().rollback()
            flash("Your application could not be submitted. Check whether you have already applied.", "error")
            return redirect(url_for("careers.job_detail", job_id=job_id))
        flash("Your application has been submitted.", "success")
        return redirect(url_for("careers.my_applications"))

    @careers.route("/careers/my-applications", methods=["GET"])
    @login_required
    def my_applications():
        applications = list_user_career_applications(get_db(), session["user_id"])
        return render_template("careers/my_applications.html", applications=applications)

    @careers.route("/careers/applications/<int:application_id>/withdraw", methods=["POST"])
    @login_required
    def withdraw_application(application_id):
        if not withdraw_career_application(get_db(), session["user_id"], application_id):
            flash("This application can no longer be withdrawn.", "error")
        else:
            flash("Your application has been withdrawn.", "success")
        return redirect(url_for("careers.my_applications"))

    @careers.route("/careers/profile", methods=["GET", "POST"])
    @login_required
    def candidate_profile():
        if request.method == "POST":
            try:
                profile = normalize_candidate_profile(request.form)
            except ValueError as exc:
                flash(str(exc), "error")
                return redirect(url_for("careers.candidate_profile"))
            save_candidate_profile(get_db(), session["user_id"], profile)
            flash("Your candidate profile has been saved.", "success")
            return redirect(url_for("careers.candidate_profile"))
        profile = get_candidate_profile(get_db(), session["user_id"])
        return render_template("careers/profile.html", profile=profile)

    @careers.route("/businesses/<slug>/jobs", methods=["GET"])
    @login_required
    def business_jobs(slug):
        business = business_for_member(slug)
        actor_role = require_recruitment_access(business)
        jobs = list_business_career_jobs(get_db(), business["id"])
        return render_template("businesses/jobs.html", business=business, jobs=jobs, can_publish=role_allows(actor_role, "publish"))

    @careers.route("/businesses/<slug>/jobs/new", methods=["POST"])
    @login_required
    def new_business_job(slug):
        business = business_for_member(slug)
        actor_role = require_recruitment_access(business)
        try:
            job = normalize_job(request.form)
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("careers.business_jobs", slug=slug))
        if job["status"] == "published" and not role_allows(actor_role, "publish"):
            abort(403)
        create_career_job(get_db(), business["id"], session["user_id"], job)
        flash("Vacancy created.", "success")
        return redirect(url_for("careers.business_jobs", slug=slug))

    @careers.route("/businesses/<slug>/jobs/<int:job_id>/status", methods=["POST"])
    @login_required
    def update_job_status(slug, job_id):
        business = business_for_member(slug)
        require_recruitment_access(business)
        if get_business_career_job(get_db(), business["id"], job_id) is None:
            abort(404)
        status = request.form.get("status", "").strip().casefold()
        if status not in {"draft", "published", "closed"}:
            abort(400)
        set_career_job_status(get_db(), business["id"], job_id, status)
        flash("Vacancy status updated.", "success")
        return redirect(url_for("careers.business_jobs", slug=slug))

    @careers.route("/businesses/<slug>/applications", methods=["GET"])
    @login_required
    def business_applications(slug):
        business = business_for_member(slug)
        require_recruitment_access(business)
        applications = list_business_career_applications(get_db(), business["id"])
        return render_template("businesses/applications.html", business=business, applications=applications)

    @careers.route("/businesses/<slug>/applications/<int:application_id>/update", methods=["POST"])
    @login_required
    def update_application(slug, application_id):
        business = business_for_member(slug)
        require_recruitment_access(business)
        if get_business_career_application(get_db(), business["id"], application_id) is None:
            abort(404)
        try:
            update = normalize_application_update(request.form)
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("careers.business_applications", slug=slug))
        update_career_application(
            get_db(), business["id"], application_id, update["status"], update["employer_notes"]
        )
        flash("Application status updated.", "success")
        return redirect(url_for("careers.business_applications", slug=slug))

    app.register_blueprint(careers)
