"""Careers discovery, candidate profiles, employer vacancies, and applications."""
from __future__ import annotations

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, send_file, session, url_for

from zrydy.repositories.businesses import get_business_for_user, get_membership
from zrydy.repositories.careers import (
    create_career_application,
    create_career_document,
    create_career_interview,
    create_career_notification,
    create_career_job,
    get_business_career_application,
    get_business_career_job,
    get_candidate_profile,
    get_career_document,
    get_application_document_for_candidate,
    get_application_document_for_employer,
    get_career_interview,
    get_public_career_job,
    list_business_career_applications,
    list_business_career_jobs,
    list_business_career_interviews,
    list_public_career_jobs,
    list_user_career_applications,
    list_user_career_interviews,
    list_career_documents,
    save_candidate_profile,
    set_career_job_status,
    update_career_application,
    withdraw_career_application,
    set_career_interview_status,
)
from zrydy.services.businesses import role_allows
from zrydy.services.career_documents import private_cv_local_path, store_private_cv
from zrydy_storage import MediaStorageError, media_storage
from zrydy.services.careers import (
    normalize_application_update,
    normalize_candidate_profile,
    normalize_cover_letter,
    normalize_job,
    normalize_interview,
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
        documents = list_career_documents(get_db(), session["user_id"]) if session.get("user_id") else []
        return render_template("careers/detail.html", job=job, documents=documents)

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
            raw_document_id = request.form.get("cv_document_id", "").strip()
            document_id = int(raw_document_id) if raw_document_id else None
            if raw_document_id and (document_id <= 0 or get_db().execute(
                "SELECT id FROM career_documents WHERE id = ? AND user_id = ?",
                (document_id, session["user_id"]),
            ).fetchone() is None):
                raise ValueError("Choose one of your own uploaded CV documents.")
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("careers.job_detail", job_id=job_id))
        try:
            create_career_application(get_db(), job, session["user_id"], cover_letter, document_id)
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
        interviews = list_user_career_interviews(get_db(), session["user_id"])
        return render_template("careers/my_applications.html", applications=applications, interviews=interviews)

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
        documents = list_career_documents(get_db(), session["user_id"])
        return render_template("careers/profile.html", profile=profile, documents=documents)

    @careers.route("/careers/documents/upload", methods=["POST"])
    @login_required
    def upload_candidate_document():
        upload = request.files.get("cv_file")
        if upload is None or not upload.filename:
            flash("Choose a PDF or DOCX CV to upload.", "error")
            return redirect(url_for("careers.candidate_profile"))
        try:
            document = store_private_cv(upload)
            create_career_document(get_db(), session["user_id"], document)
        except (ValueError, MediaStorageError) as exc:
            flash(str(exc), "error")
            return redirect(url_for("careers.candidate_profile"))
        except Exception:
            get_db().rollback()
            current_app.logger.exception("Career CV metadata could not be saved.")
            flash("The CV could not be saved. Please try again.", "error")
            return redirect(url_for("careers.candidate_profile"))
        flash("Your CV was uploaded privately.", "success")
        return redirect(url_for("careers.candidate_profile"))

    def send_private_cv(document):
        key = document["storage_key"]
        if media_storage.enabled:
            try:
                response_url = media_storage.signed_private_url(key, expires_in=300)
            except MediaStorageError:
                current_app.logger.exception("Could not create signed CV download URL.")
                abort(503)
            return redirect(response_url, code=302)
        if current_app.config.get("PRODUCTION_MODE"):
            abort(503)
        try:
            path = private_cv_local_path(key)
        except ValueError:
            abort(404)
        if not path.is_file():
            abort(404)
        response = send_file(
            path, as_attachment=True,
            download_name=document["original_filename"],
            mimetype="application/octet-stream",
            max_age=0,
        )
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @careers.route("/careers/documents/<int:document_id>/download", methods=["GET"])
    @login_required
    def download_candidate_document(document_id):
        document = get_career_document(get_db(), document_id)
        if document is None or int(document["user_id"]) != int(session["user_id"]):
            abort(404)
        return send_private_cv(document)

    @careers.route("/careers/applications/<int:application_id>/cv", methods=["GET"])
    @login_required
    def download_application_cv(application_id):
        document = get_application_document_for_candidate(get_db(), application_id, session["user_id"])
        if document is None:
            abort(404)
        return send_private_cv(document)

    @careers.route("/businesses/<slug>/applications/<int:application_id>/cv", methods=["GET"])
    @login_required
    def download_employer_cv(slug, application_id):
        business = business_for_member(slug)
        require_recruitment_access(business)
        document = get_application_document_for_employer(get_db(), business["id"], application_id)
        if document is None:
            abort(404)
        return send_private_cv(document)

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
        interviews = list_business_career_interviews(get_db(), business["id"])
        return render_template(
            "businesses/applications.html", business=business,
            applications=applications, interviews=interviews,
        )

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
        previous_status = get_business_career_application(get_db(), business["id"], application_id)["status"]
        update_career_application(
            get_db(), business["id"], application_id, update["status"], update["employer_notes"]
        )
        if previous_status != update["status"]:
            create_career_notification(
                get_db(), get_business_career_application(get_db(), business["id"], application_id)["applicant_user_id"],
                session["user_id"], "career",
                "Your Zrydy Careers application status has been updated to " + update["status"] + ".",
                url_for("careers.my_applications"),
            )
        flash("Application status updated.", "success")
        return redirect(url_for("careers.business_applications", slug=slug))

    @careers.route("/businesses/<slug>/applications/<int:application_id>/interviews/new", methods=["POST"])
    @login_required
    def schedule_interview(slug, application_id):
        business = business_for_member(slug)
        require_recruitment_access(business)
        application = get_business_career_application(get_db(), business["id"], application_id)
        if application is None or application["status"] in {"rejected", "withdrawn"}:
            abort(404)
        try:
            interview = normalize_interview(request.form)
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("careers.business_applications", slug=slug))
        interview_id = create_career_interview(get_db(), application_id, session["user_id"], interview)
        create_career_notification(
            get_db(), application["applicant_user_id"], session["user_id"], "career",
            "An employer has scheduled an interview for your Zrydy Careers application.",
            url_for("careers.my_applications"),
        )
        flash("Interview scheduled and candidate notified in Zrydy.", "success")
        return redirect(url_for("careers.business_applications", slug=slug))

    @careers.route("/businesses/<slug>/applications/<int:application_id>/interviews/<int:interview_id>/cancel", methods=["POST"])
    @login_required
    def employer_cancel_interview(slug, application_id, interview_id):
        business = business_for_member(slug)
        require_recruitment_access(business)
        application = get_business_career_application(get_db(), business["id"], application_id)
        interview = get_career_interview(get_db(), application_id, interview_id)
        if application is None or interview is None:
            abort(404)
        if not set_career_interview_status(get_db(), application_id, interview_id, "cancelled"):
            flash("This interview is no longer scheduled.", "error")
            return redirect(url_for("careers.business_applications", slug=slug))
        create_career_notification(
            get_db(), application["applicant_user_id"], session["user_id"], "career",
            "An employer has cancelled an interview for your Zrydy Careers application.",
            url_for("careers.my_applications"),
        )
        flash("Interview cancelled.", "success")
        return redirect(url_for("careers.business_applications", slug=slug))

    @careers.route("/careers/interviews/<int:interview_id>/cancel", methods=["POST"])
    @login_required
    def candidate_cancel_interview(interview_id):
        row = get_db().execute(
            """SELECT i.*, a.organisation_id, a.applicant_user_id, a.job_id
               FROM career_interviews i JOIN career_applications a ON a.id = i.application_id
               WHERE i.id = ? AND a.applicant_user_id = ?""",
            (interview_id, session["user_id"]),
        ).fetchone()
        if row is None:
            abort(404)
        if not set_career_interview_status(get_db(), row["application_id"], interview_id, "cancelled"):
            flash("This interview is no longer scheduled.", "error")
            return redirect(url_for("careers.my_applications"))
        # Notify the employer's owner; the candidate's cancellation remains private.
        owner = get_db().execute(
            """SELECT user_id FROM business_memberships
               WHERE organisation_id = ? AND role = 'owner' LIMIT 1""",
            (row["organisation_id"],),
        ).fetchone()
        organisation = get_db().execute(
            "SELECT slug FROM business_organisations WHERE id = ?",
            (row["organisation_id"],),
        ).fetchone()
        if owner and organisation:
            create_career_notification(
                get_db(), owner["user_id"], session["user_id"], "career",
                "A candidate cancelled an interview for one of your Zrydy vacancies.",
                url_for("careers.business_applications", slug=organisation["slug"]),
            )
        flash("Interview cancelled.", "success")
        return redirect(url_for("careers.my_applications"))

    app.register_blueprint(careers)
