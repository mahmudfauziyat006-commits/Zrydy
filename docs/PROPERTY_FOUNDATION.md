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

## Not included yet
Property photo/video galleries, map-based discovery, automated document authenticity checks, independent registry integrations, formal agent identity checks, saved searches, listing alerts, availability calendars, and payment-provider integrations remain future work.

## Release safety
The schema is additive and has an ownership marker for safe downgrade behavior. SQLite and PostgreSQL startup provisioning is idempotent. This work is stacked on the current Careers and business foundation branches and has not been deployed to production.
