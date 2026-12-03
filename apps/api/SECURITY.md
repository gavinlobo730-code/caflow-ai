# PracticeSync API: tenant isolation and the security model

This file describes how the API keeps one firm's data apart from another's, as the code does it today. To report a
vulnerability, use **Report a vulnerability** on this repository's **Security** tab (GitHub's private reporting, switched
on 3 December 2026), never a public issue.

## Who the database sees

The API holds two kinds of database client (`core/db_provider.py`):

- **The request client** (`request_db()`). With `USE_USER_JWT` on, it is built from the anon key and the caller's own login
  token, so Postgres runs the request as the `authenticated` role and **row-level security is enforced on the API path**.
  In production an unset, blank or unrecognisable `USE_USER_JWT` means ON (`core/security_config.use_user_jwt`); an explicit
  `false` is honoured as the rollback and is logged at ERROR at boot (`core/security_posture.py`).
- **The privileged client** (`service_db()`). It bypasses row-level security. It is used for scheduled jobs that run with no
  person behind them, and for the tables a signed-in session may not touch at all: payroll, the bank tables, the document
  tables and stored files. Every such read and write names the firm, and a write made for a person is still audited as that
  person.

What the running process actually resolved is served as booleans by `GET /api/security/posture` (a Partner's, behind the
authenticator check). That answer, not this file, is the record of what production runs.

## How a firm's data is kept apart

1. **The firm filter in the API is the primary control.** Every request resolves the caller's `firm_id` from the verified
   login token, and every query on a firm table carries `.eq("firm_id", …)`, or is keyed on an id a scoped read already
   vouched for, or is on the frozen list `tests/fixtures/firm_scope_allowlist.txt`. A test fails a new query that does none
   of these.
2. **Row-level security is the second lock**, and with `USE_USER_JWT` on it is a real one: firm-scoped policies on every
   table, an assignment scope on every client table (a Partner sees every client of the firm; anyone else sees the clients
   they are assigned to), and role-aware write policies that ask the same permission pairs the API's routes ask
   (`my_permission(resource, action, minimum_role)`, which reads the person's own ticks on the Team screen first).
3. **Database functions that run as their owner ask who is calling**, because row security does not run inside them:
   `public.assert_caller_acts_for(function, firm, client, pairs)` checks the firm, the client and the permission pair, or
   EXECUTE is revoked from `authenticated`. A test fails a new function that does neither.
4. **Permissions are decided per person.** `core/permissions.py` holds the role defaults (Partner > Manager > Executive >
   Reviewer > Client); a Partner's tick on the Team screen overrides them for one person, and `rbac()` and the database read
   the same answer.

## Sign-in

- A login token must have been issued for this product: audience `authenticated`, the project's issuer, and `exp`, `sub`
  and `iat` present (`core/auth.decode_supabase_jwt`, the one decode both doors use). A session that cannot be verified,
  including one whose revocation check cannot be read, is refused.
- `REQUIRE_MFA` is ON in production by the same rule as `USE_USER_JWT`. A Partner and a Manager must have passed the
  authenticator (aal2) to use the routers that carry `mfa_guard`; it is not asked of every sign-in.

## What this file does not claim

- No penetration test has been done.
- Nothing here has been certified by a third party.
- The guarantees above are what the code and its tests hold; where a guard exists, its test is named in `CLAUDE.md` beside
  the rule.
