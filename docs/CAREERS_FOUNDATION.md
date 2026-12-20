# Zrydy Careers: recruitment foundation

This delivery adds a recruitment workflow to the existing Zrydy business and account system.

## Included
- Candidate profiles with a professional headline, summary, skills, location, country code, and portfolio link.
- Public vacancy discovery with search and filters for employment type, workplace, and country.
- Employer vacancy creation and draft, published, and closed states.
- Full-time, part-time, contract, internship, apprenticeship, and freelance job types.
- On-site, hybrid, and remote workplace options.
- Explicit optional salary ranges and currency.
- Candidate applications with a cover letter and a one-application-per-job constraint.
- Candidate application history and withdrawal while an application is still submitted or shortlisted.
- Private employer applicant dashboard with candidate profile details and status changes.
- Private employer notes that are not returned to the candidate's application history.
- Server-side role enforcement: owners, admins, and editors can manage recruitment; analysts and non-members cannot access applicant records.
- Private CV library with PDF/DOCX validation, a 10 MB cap, and private Supabase Storage objects in production.
- CV attachment to applications, with candidate-only and authorised-employer download routes; Supabase downloads use short-lived signed URLs.
- Interview scheduling with explicit IANA time zones, UTC storage, supported durations and formats, cancellation, and in-app notifications that respect notification preferences.
- Candidate and employer interview schedules; candidates can cancel invitations and employers receive an in-app notification.

## Privacy and safety
Candidate profile information is stored privately against the candidate's account. It is only joined into the employer's applicant dashboard after an application exists, and only after the requesting business member passes the recruitment permission check. Employer notes are excluded from candidate-facing queries.

The Careers directory displays published vacancies from public business profiles only. The interface warns applicants not to pay application or interview fees. Zrydy does not collect application fees or process employment payments.

## Current scope boundaries
Candidate search/matching, automated email notifications, application analytics, employer verification, job scam reporting, and advanced recruiter workflows remain future work. CV files are private; production uploads require configured Supabase private storage. Interview notifications are in-app only in this delivery.

Country and salary currency are supplied explicitly; the platform does not infer legal jurisdiction, tax treatment, or work authorisation.

## Release safety
The migration is additive and uses an ownership marker for safe downgrade behavior. App startup provisioning is idempotent for SQLite and PostgreSQL. This feature is stacked on the Market and business-profile work and has not been deployed to production.
