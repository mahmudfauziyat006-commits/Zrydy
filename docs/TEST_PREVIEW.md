# Zrydy Test Preview

This branch stages the existing Zrydy application and the Business, Market, Careers and Property feature modules for the separate Render test service.

## Deployment boundary

- Render service: `Zrydy-test` (`https://zrydy-test.onrender.com`).
- Deployment branch: `feature/free-supabase-media-storage`.
- Database: the separate `zrydy_test_db` PostgreSQL instance.
- Production service, production database, and production secrets are not targets of this preview.

## Included preview areas

- Business profiles and team membership.
- Market listings and customer enquiries.
- Careers profiles, vacancies, applications, private CV documents and interviews.
- Property listings, private verification evidence, photo galleries, map discovery, saved searches and alerts.
- Business-managed viewing calendars, blackout dates, customer slot selection, duplicate-booking protection, private calendar exports and customer-approved rescheduling.
- Market listing editing for business owners/editors, with analyst and unrelated-user permission checks.
- Market service appointment requests, business confirmation/decline, customer cancellation, timezone-safe display and overlapping confirmed appointment protection.
- Existing Zrydy social features and Supabase media-storage integration retained from the test branch.

## Startup and schema

The existing Flask application initialises its original database schema, then runs the idempotent Business, Market, Careers and Property schema helpers. The helpers run on each explicit `init_db()` call as well as application startup, so test fixtures that recreate the database receive the same modular tables.

## Preview checklist

1. Sign in with a test account.
2. Open `/businesses` and create a public business profile.
3. Open `/market` and publish a test listing; submit an enquiry from a second test account.
4. Open `/careers` and test a vacancy and application using test-only personal data.
5. Open `/property`, publish a test property, add public gallery photos and configure viewing hours.
6. Book a viewing from a second test account; try a duplicate slot, test a business reschedule proposal, and export or cancel the appointment.
7. Publish a Market service listing; request an appointment from a second test account, confirm or decline it in the business booking inbox, and verify customer cancellation and appointment status.
8. Publish a Market listing, upload cover/gallery photos, change the cover and remove a photo.
9. Verify evidence review with a test administrator account. Never upload real identity documents to the preview.

Do not commit credentials, signed URLs, private CVs, identity evidence or production customer data to this repository.
