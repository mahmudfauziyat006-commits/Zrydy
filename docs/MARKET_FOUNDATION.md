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
