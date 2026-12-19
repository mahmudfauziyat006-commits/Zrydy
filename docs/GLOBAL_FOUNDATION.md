# Zrydy global foundation

## Product direction

Zrydy remains one application and one account system. Connect, Market, Live,
Property, Capital, and Careers are product domains inside the existing Flask
application, not six independently deployed products.

The initial implementation should remain a modular monolith backed by the
existing PostgreSQL database. Domain boundaries should be expressed through
small service, repository, schema, and router modules. Extracting a service
into a separate deployment is a later scaling decision, not a starting point.

## International experience

Global readiness is a product capability, not a claim that every country is
already supported. The platform should progressively add:

- user-selected country, language, currency, and IANA timezone preferences;
- translation catalogs and locale-aware date, number, and currency formatting;
- country-aware address and phone-number handling;
- region-specific privacy, consumer, employment, property, and financial rules;
- clear controls for changing or removing regional preferences.

Never infer a user's legal country, tax residence, currency, or identity from
an IP address. A location permission or browser locale is not legal proof.
Country and currency values must be checked against maintained ISO registries
before they affect payments, tax, contracts, or compliance decisions.

## Shared domain foundations

All product domains should reuse:

1. Accounts, authentication, roles, and account recovery.
2. Profiles for people and organisations, with explicit ownership.
3. Search, discovery, messaging, notifications, and moderation.
4. Media storage with visibility and access controls.
5. Verification evidence and audit history.
6. Consent, privacy settings, data export, and account deletion.
7. Payments through licensed providers only where legally appropriate.

## Delivery order

1. Audit and harden the current social application and its data model.
2. Establish shared organisation/business profiles and discovery.
3. Deliver Market workflows: listings, enquiries, reviews, and business inbox.
4. Deliver Careers workflows: vacancies, candidate profiles, private CVs,
   applications, and employer review tools.
5. Add Property workflows with explicit evidence and verification states.
6. Add compliant payment-provider integrations and monetisation.
7. Add managed live streaming when usage and funding justify its operating cost.
8. Add Capital networking with legal review and regulated partners before any
   investment solicitation or transaction functionality.

## Release discipline

- Work on feature branches and open pull requests against main.
- Keep production data and secrets out of development and tests.
- Add regression tests for each route, permission, and schema change.
- Use reversible database migrations for persistent schema changes.
- Do not merge or deploy a feature until its tests and review are satisfactory.
- Do not promise a concurrency target without realistic load testing.

## First code slice

zrydy/services/regions.py introduces a small, dependency-light normalization
boundary for explicit regional preferences. It intentionally does not persist
preferences, perform geolocation, translate the interface, or authorize
country-specific transactions. Those capabilities need separate schema,
product, legal, and test work.
