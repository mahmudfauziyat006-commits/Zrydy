# Zrydy Market: listings and enquiries

This delivery adds the first connected Market workflow to the existing Flask/PostgreSQL application.

## Included
- Business owners, admins, and editors can create product or service listings.
- Listings can be saved as drafts, published, or archived.
- The public Market directory only shows published listings belonging to public business profiles.
- Customers can send private enquiries to a listing's business.
- A business inbox is available to owners, admins, and editors; analysts cannot read customer messages.
- Customers can review their own enquiries and read business replies.
- Business teams can send a text response and an optional priced quote.
- Enquiries are limited to five per customer per business per hour.

## Data and privacy
Listings are linked to a business organisation and the user who created them. Enquiries are linked to the listing, business, and sender. Business inbox routes enforce membership and role permissions server-side; hiding a link in the interface is not treated as access control.

Customer email addresses are not exposed in the public listing pages. The inbox currently shows the sender's Zrydy username and display name. The database retains the sender reference for account-level workflow continuity.

## Current scope boundaries
This is the first text-first Market release slice. Product photos/video, inventory, listing editing, reviews, bookings, automated email, payments, order fulfilment, and paid promotion are not included yet. No money is collected or held by Zrydy in this slice. Pricing is informational and quote requests are handled as private messages.

Country and currency values are explicit listing inputs; this feature does not infer a seller's legal country, tax status, or currency. Compliance and payment-provider integration must be reviewed before enabling transactions in additional regions.

## Release safety
The migration is additive and has a downgrade ownership marker. App startup schema provisioning is idempotent for SQLite and PostgreSQL. The feature is under review in a draft pull request and has not been deployed to production.


## Listing management

- Authorised owners, admins and editors can edit an existing product or service listing without changing its identity, so existing enquiries remain attached.
- Title changes regenerate an organisation-scoped slug safely.
- Publication timestamps are preserved when editing; the first publish time is recorded when a draft is published.
- Editors retain their configured publish capability. Analysts can view listings and analytics but cannot edit or publish.
- Businesses use draft, published and archived states rather than hard-deleting listings with customer enquiry history.


## Public listing photo galleries

- Published listings on public business profiles can display up to eight product or service photos.
- JPG, PNG and WebP files are checked by extension, MIME type and file signature, decoded and re-encoded with Pillow, with EXIF metadata removed.
- Each image is limited to 8 MB and 25 million pixels; animated or invalid files are rejected.
- Businesses can set a cover image, add accessible alt text and remove photos.
- Gallery images use the existing public Supabase Storage bucket in production; local files are used only in development.
- Public gallery images are not private documents. Upload only images the business has permission to publish.
- Migration `20261219_19` adds the Market gallery image table and indexes.


## Service appointment requests

- Customers can request an appointment from a published service listing. Product listings do not accept service bookings.
- The customer supplies a local date/time and an explicit IANA time zone. The app converts it to UTC for storage and displays it back in the supplied time zone.
- Requests must be at least two hours ahead and within the next 90 days. Supported durations are 30, 60, 90 and 120 minutes.
- Nonexistent and ambiguous local times during daylight-saving clock changes are rejected rather than silently shifted.
- Requests are pending until a business owner/admin/editor with enquiry-management permission confirms or declines them. Customers can cancel pending or confirmed appointments; businesses can mark confirmed work completed.
- Confirmation is serialized on the listing row and checks for overlapping confirmed appointments on that listing before accepting a request.
- Customers and business owners/admins receive in-app notifications, respecting existing notification preferences and quiet mode.
- Booking requests are not payments, orders, or guarantees of availability. No card details or payment data are collected.
- Requests are rate-limited to five per customer per business per hour.
- Migration `20261219_20` adds the service booking table and indexes.


## Verified service reviews
Customer ratings are linked to completed Market service bookings. A customer can submit one 1–5-star review for a completed booking they own; the unique booking constraint prevents duplicates. Public listing pages display the verified review count, average rating, review text and any business response. Business team members with enquiry-management permission can publish or update a response. This initial slice does not yet provide customer review reporting or admin moderation, so it should remain a controlled preview until those safeguards are added.


## Market review reporting and moderation
Authenticated users can report a public review for spam, harassment, private information, suspected fake content, or another concern. A user can report a given review once; the author cannot report their own review. Reports and reporter identities are visible only to platform administrators. Administrators can hide or restore a review, or dismiss open reports. Hiding excludes the review from public listing pages and rating aggregates without deleting the original content. Every moderation action is recorded in the existing administrator audit log. This is an initial report-and-review queue, not an automated verdict system; administrators must assess context before taking action.
