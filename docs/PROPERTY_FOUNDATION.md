# Zrydy Property foundation

This feature adds a property discovery and viewing-request workflow to the existing Zrydy business platform.

## Included
- Property listings owned by existing business organisations and team members.
- Sale, long-term rent, and short-let transaction categories.
- House, apartment, land, commercial, office, warehouse, and other property types.
- Explicit price currency and period, plus optional area, bedrooms, bathrooms, and parking.
- Public discovery with filters for transaction, property type, country, city, text, and price range.
- Price range filters require a currency code so unlike currencies are not compared as if they were the same amount.
- Business property management with draft, published, and archived states.
- Private viewing requests with an explicit IANA time zone, UTC storage, customer message, business response, and status.
- Candidate cancellation of pending requests and in-app notifications to the business owner/customer.
- Server-side membership permissions and a five-request-per-business-per-day limit per requester.

## Trust and privacy boundaries
- Listings are marked **unverified** by default. This first delivery does not certify ownership, title, agent authority, planning status, or legal compliance.
- Zrydy does not provide a separate public street-address field. Business-provided descriptions may still contain location details, so businesses are instructed not to publish private addresses.
- The UI tells users to independently verify ownership/title, agent credentials, fees, and contract terms before paying or signing.
- No deposits, rent collection, escrow, property transfers, or contract execution are handled by Zrydy.
- Viewing requests are private to the requester and authorised business members; public pages do not expose viewing request records.

## Evidence review now included
- Business owners, admins and editors can submit up to eight supporting files per property listing.
- PDF, PNG and JPEG files are checked against their extension and file signature, capped at 15 MB each, and stored in the private Supabase bucket. Development may use a private local-storage fallback; production refuses evidence uploads if private Supabase storage is not configured.
- Only authorised members of the owning business and platform administrators can download evidence. Downloads are attachment-only, short-lived signed links on Supabase, and responses are marked private/no-store.
- Platform administrators can approve or reject pending submissions. Rejection returns the listing to draft and hides it from public discovery.
- Submission and review decisions are recorded in a property verification event history with actor, status transition, reason and timestamp.
- Public “Evidence reviewed” wording means Zrydy reviewed submitted documents. It is not a legal certification of ownership, title, identity, planning permission, absence of disputes, or agent authority.

## Photo galleries and approximate map discovery
- Published public listings can show up to eight public gallery photos.
- JPG, PNG and WebP images are signature-checked, decoded, re-encoded and stripped of EXIF metadata before storage. Each upload is capped at 8 MB and 25 million pixels.
- Production gallery photos use the configured public Supabase bucket. Development has a local upload fallback; production refuses uploads when public storage is not configured.
- Business members can manage the gallery, choose a cover photo, remove photos and set alternative text.
- Map coordinates are optional and must be entered by the business. The platform does not geocode private addresses.
- Coordinates are rounded to three decimal places (approximately 100 metres at the equator) before saving. Listings without coordinates remain discoverable in the normal list.
- The map uses Leaflet and OpenStreetMap tiles with attribution. The standard OpenStreetMap tile service is suitable only for modest use and must be replaced with an appropriate tile provider or self-hosted tiles before substantial commercial traffic. Tile availability is not guaranteed by Zrydy.

Public gallery photos are public media. Businesses are warned not to upload private documents, sensitive location details, or images of people without permission. Property evidence documents remain in private storage and are never part of the public gallery.

## Saved searches and listing alerts
- Signed-in users can save up to 20 named Property searches, including text, transaction, property type, country, city and currency-aware price filters.
- Users can turn in-app alerts on or off for each saved search and delete their saved searches.
- When a new listing is published, enabled saved searches are checked and matching users receive an in-app notification.
- Alert events are deduplicated per saved-search/listing pair so re-publishing the same listing does not repeatedly notify the same search.
- Users can only view, update and delete their own saved searches.
- Alerts respect existing notification preferences and quiet-mode settings. They are in-app notifications only; no email or SMS delivery is claimed.

## Not included yet
Automated document authenticity checks, independent registry integrations, formal agent identity checks, availability calendars, and payment-provider integrations remain future work.

## Release safety
The schema is additive and has an ownership marker for safe downgrade behavior. SQLite and PostgreSQL startup provisioning is idempotent. This work is stacked on the current Careers and business foundation branches and has not been deployed to production.


## Viewing reschedule proposals

- Authorised business team members can propose a new time from the published business calendar.
- The customer's existing appointment remains booked while the proposal is pending.
- The proposed slot is held against other normal bookings while the customer decides.
- Customers can accept or decline from My Viewings; acceptance moves the reservation and confirms the new time, while decline preserves the original appointment.
- Proposals are private to the appointment requester and the owning business team.
- Reschedule operations serialize on the business calendar and recheck slot overlap before moving the reservation.
- A stale or no-longer-valid proposal is cancelled and released rather than leaving a slot blocked.
- Migration `20261219_18` adds proposal history and pending-slot uniqueness.
