# Data protection — the DPDP Act and Rules

Confidence grades and the sourcing caveat: see `00-how-to-read-this.md`.
**No primary source was read directly.**

---

## 0. Why this is the section with a real deadline

Everything else in this directory is optional work gated on a registration
somebody might never pursue. **This is not.** DPDP applies to PracticeSync
whether or not GST filing, ERI registration or the Account Aggregator is ever
built, and it has dates.

## 1. Status — VERIFIED, settled, and phased

**VERIFIED 2026-09-04**, including a search specifically for an extension,
deferral or industry reprieve. **None found**, and several sources say plainly
that no grace period is expected.

The **Digital Personal Data Protection Rules, 2025** were notified **13 November
2025** (G.S.R. 846(E) is the number most consistently cited for the Rules
themselves) and start an **eighteen-month phased rollout**. `[P/S]`

The phasing is set by **Rule 1 (Commencement)** and is unusually precise — it
names which rules switch on when:

| Phase | Date | Rules in force |
|---|---|---|
| 1 | **13 Nov 2025** | **Rules 1, 2 and 17–21** — definitions, and the Data Protection Board's own constitution and procedure |
| 2 | **13 Nov 2026** | **Rule 4** — Consent Manager registration opens |
| 3 | **13 May 2027** | **Rules 3, 5–16, 22 and 23** — notice, consent, security safeguards, breach reporting, retention and erasure, children's data, data-principal rights, SDF duties, cross-border |

> ⚠️ **Correction to an earlier draft of this file.** It said the Board "is
> constituted and can take complaints", implying exposure today. That
> overstates it. What commenced in November 2025 is the Board's own
> constitution and procedure (Rules 17–21) — **not the Data Fiduciary duties**,
> which are Rules 3 and 5–16 and do not exist until 13 May 2027. One source
> puts the Board's inquiry and penalty machinery at **13 Nov 2026**. `[S]`
>
> So there is, as yet, **nothing for a Data Fiduciary to be penalised for**.
> The deadline is real and fixed; the exposure is not retrospective.

**From today (September 2026): roughly 20 months to the substantive obligations,
and about 2 months to the Consent Manager date.**

## 2. Scope — narrower than it first looks, but not where it matters

A **Data Principal is an individual**, and DPDP governs **digital personal
data**. A private limited company's GST returns, trial balance and bank
statements are **not personal data**. `[S]`

But the exemption is narrower than it sounds for this product. In scope:

- **sole proprietors and individual assessees** — the whole ITR module;
- **partners, directors and authorised signatories** — PAN, DIN, contact details;
- and above all **payroll**: employee PAN, Aadhaar-linked UAN, ESIC number,
  salary, bank account, Form 12BB family and dependant data.

> **Payroll is the highest-exposure surface in the product, by a distance.**

Extraterritorial: applies to processing outside India relating to offering goods
or services to data principals in India. `[S]`

## 3. Two hats, and the contract that follows

- The **CA firm is a Data Fiduciary** for its clients' personal data — it decides
  what is collected, why, how long, and with whom it is shared. `[S]`
- **PracticeSync is a Data Processor** for that data.
- **PracticeSync is also a Data Fiduciary in its own right** — for the firm's
  staff accounts, billing contacts, telemetry and support correspondence.

> **A Data Processing Agreement with every CA firm is coming whether or not
> anyone writes one.** Rule 6 obliges the fiduciary to flow equivalent security
> obligations down by contract, so firms will start asking well before May 2027,
> and it will become a sales gate.

## 4. Lawful basis — do not architect on §7(a)

Consent under **§6** must be free, specific, informed, unconditional and
unambiguous, by clear affirmative action, with **withdrawal as easy as giving**.

**§7(a) "certain legitimate uses"** permits processing without consent for the
purpose for which the principal **voluntarily provided** the data. A client
handing their CA a PAN and bank statements to get a return filed looks like a
textbook case.

⚠️ **But it is genuinely contested.** One line of argument requires the principal
to have **initiated the sharing unprompted** — which a CA's document-request
checklist arguably defeats. `[S — actively disputed]`

> **Build the consent path. It is a superset.** And note §7(a) would **not** cover
> secondary uses at all — training AI on client documents, analytics,
> benchmarking. Those need consent regardless, which is directly relevant given
> the product sends documents to Groq and Gemini.

## 5. The obligations, and the two worth starting now

_The Rules 2025 (G.S.R. 846(E) of 13-11-2025) were stored and read on 17-12-2026 (POST-A-732,
`sources/dpdp/dpdp-rules-2025-gsr-846e-2025-11-13.txt`); every rule below is quoted from them. Rule 1(4): rules
3, 5 to 16, 22 and 23 come into force eighteen months after publication, on **13-05-2027**; rule 4 one year
after; rules 1, 2 and 17 to 21 on publication. This section used to summarise them from secondary sources and
named obligations the text does not contain (see Rule 6)._ `[P]`

**Rule 3 — Notice.** The notice must "be presented and be understandable independently of any other
information" the fiduciary makes available; give "in clear and plain language" at the minimum "an itemised
description of such personal data" and the specified purposes; and give the link and means to withdraw consent
("with the ease of doing so being comparable to that with which such consent was given"), to exercise rights,
and to complain to the Board.

**Rule 6 — Security safeguards.** Rule 6(1) requires "reasonable security safeguards to prevent personal data
breach, which shall include, at the minimum":

- (a) "encryption, obfuscation, masking or the use of virtual tokens";
- (b) "appropriate measures to control access to the computer resources";
- (c) "visibility on the accessing of such personal data, through appropriate logs, monitoring and review";
- (d) continued processing if data is compromised, "such as by way of data-backups";
- (e) retaining "such logs and personal data for a period of one year, unless compliance with any law ...
  requires otherwise";
- (f) "appropriate provision in the contract" with a Data Processor; and
- (g) "appropriate technical and organisational measures".

> **Corrected 17-12-2026.** This record said Rule 6 "names MFA, need-to-know access, vulnerability assessment
> and a one-year access log as specific obligations" and called that verified. The Rule names none of MFA,
> need-to-know access, vulnerability assessments or incident-response procedures. Multi-factor authentication
> is one way to meet (b); it is not a named duty. The one-year figure is real, in (e) and in Rule 8(3).

**Rule 7 — Breach notification.** To each affected Data Principal "without delay", with the nature and timing
of the breach, its likely consequences, the mitigation, the safety measures she may take and a contact (7(1)).
To the Board: "without delay" a description, then "within seventy-two hours of becoming aware" (or longer if the
Board allows in writing) the updated details, the facts and reasons, the mitigation, findings on who caused it,
remedial measures and a report on the intimations to the people affected (7(2)).

> **The clock starts on awareness, not on finishing the investigation.**
> Penalty for notification failure: up to **₹200 crore** (the Act's Schedule, item 2).

**Rule 8 — Retention and erasure.** A fiduciary of a class in the Third Schedule erases data after the period
there unless the person returns or another law needs it (8(1)), telling her "at least forty-eight hours before"
(8(2)); the Third Schedule's classes are large e-commerce entities, online gaming intermediaries and social
media intermediaries (by registered users in India), which a CA practice platform is not. And every fiduciary
keeps the personal data, "associated traffic data and other logs of the processing for a minimum period of one
year from the date of such processing" for the Seventh Schedule's purposes, then erases them unless another law
requires more (8(3)).

> **DPDP does not override a retention duty imposed by another law** (8(1) and 8(3) both say so), but the
> interaction needs a written position per data category.

**Rule 13 — Significant Data Fiduciary.** A yearly Data Protection Impact Assessment and audit, due diligence on
algorithmic software, and measures the Government may specify; designation is by Central Government
notification under s.10 of the Act. A single-country CA SaaS is an unlikely SDF.

**Rule 14 — Data principal rights.** Publish "prominently" on the website or app the means of making a rights
request and the particulars needed to identify the person (14(1)); she requests through those means (14(2));
publish the period for responding to grievances, "within a reasonable period not exceeding ninety days" (14(3),
which settles the "90 days" this record could not corroborate); and allow nomination (14(4)).

> **BUILT 18-12-2026 (POST-B-261, migration 849).** A firm publishes, in its own words, the means, the identifying
> particulars, the rule 9 contact and its grievance period (one to ninety days) on Settings > Data protection; the client
> and employee portals show it under Your data, and both send a request into the firm's register, with the door it came
> through (the employee portal since 23-12-2026, POST-A-760, the owner's decision of 19-12-2026). A
> grievance received from 13-05-2027 may not be answered later than the ninetieth day after receipt (the Act's s.13(2)), and
> one recorded with no day takes the firm's period. Access, correction, erasure and nomination carry no period in the Act or
> the Rules read, so their day stays the firm's. Whether the firm or the employer is the Data Fiduciary for a client's
> employees' data is not settled by the text, and the settings screen says so. PracticeSync's own notice, for the firms'
> staff accounts, waits on the owner (POST-C-226).

**Rule 15 — Cross-border transfer.** Personal data "may be transferred outside the territory of India subject
to the restriction that the Data Fiduciary shall meet such requirements as the Central Government may, by general
or special order, specify" for making it available to a foreign State or its agencies. Separately, s.16(1) of the
Act lets the Government, "by notification", restrict transfer to a notified country. Both are stored. `[P]`

> **Directly relevant to this deployment.** Postgres is in Mumbai, but `apps/api`
> runs on **Render in Singapore**, and Groq and Gemini calls leave India
> entirely, as do the API's error reports to **Sentry, whose organisation is
> hosted in the United States** (the DSN's host is `ingest.us.sentry.io`, read by
> the owner on 7-12-2026, IST; an error message can carry a PAN, a GSTIN or a
> party name). **Under Rule 15 as notified, that is permitted by default.** Two
> caveats: an SDF designation could reach specified categories under Rule 13, and
> the negative list can be issued at any time. **A policy risk to monitor, not a
> settled problem.**

**Penalties (the Act's Schedule, stored):** up to **₹250 crore** for breach of the
obligation to take reasonable security safeguards to prevent a personal data
breach under s.8(5) (the Schedule does not say "where a breach occurs"); **₹200
crore** each for failing to notify a breach under s.8(6) and for breach of the
children's-data obligations under s.9; ₹150 crore for a Significant Data
Fiduciary's s.10 obligations. **All monetary — no criminal sanction.** `[P]`
(Corrected 17-12-2026, POST-A-732.)

### The two items worth starting now

1. **Rule 6** — encryption or masking, access control (MFA is one way to meet it; the Rule does not name
   it), access logging kept a year, and the processor contract clauses. **See §5a: two of these are in a
   different state than this list assumed.**
2. **Rules 8 and 14** — keep the one-year logs Rule 8(3) requires and publish the rights request and
   grievance period Rule 14 requires. Tagging every row with its consent, purpose and retention expiry is a
   design choice to meet them, not a requirement the Rules state (read 17-12-2026).

> On (2): *"If every record knows which consent and purpose it belongs to,
> expiring or deleting data on consent revocation or retention lapse becomes a
> query, not an archaeology project."* `[S]`
>
> That is **also exactly what an Account Aggregator `DataLife` would demand**, so
> it is not wasted work under either future. Build it once.

---

## 5a. What the code actually does — READ, not assumed (task #124)

Everything above is sourced from outside. This section is different: it is what
the repository and the production database say, checked on **2026-09-05**. Treat
it as fact about *this codebase*, not as a legal claim.

It corrects the section above in three places.

### Encryption at rest: what each provider says, read 6-12-2026 (POST-B-019)

Rule 6's first safeguard is encryption in transit and at rest, or obfuscation, masking or tokenisation. The
product encrypts nothing at rest itself: it relies on where the data is kept. The owner decided on 1-12-2026 to
record the providers' own statements, with no code, and to protect individual identifier columns (PAN, UAN, ESIC
number, bank account) only if counsel or a client firm's agreement asks. These are the statements, read by Claude
on 6 December 2026 (IST) from each provider's own site:

| Where | What is kept there | What the provider says | Read at |
|---|---|---|---|
| Supabase, project in ap-south-1 (Mumbai) | the database (every client record, the ledger, payroll, the audit log), the stored files, the sign-in service | "All customer data is encrypted at rest with AES-256 and in transit via TLS." and "Sensitive information like access tokens and keys are encrypted at the application level before they are stored in the database." | supabase.com/security |
| Render, Singapore | the API, which runs as a Docker web service with no persistent disk and no Render database (`render.yaml` declares neither), so no client record is kept there at rest; what Render does keep is the service's environment variables (the keys) and its logs | For disks: "All disks are encrypted at rest, and so are their automatic daily snapshots." For Render Postgres: "encrypted at rest using AES-256". Neither is used. The pages read say nothing about how the environment variables or the logs are kept at rest, and that is left unknown rather than assumed. | render.com/docs/disks, render.com/docs/postgresql-creating-connecting; render.com/security names no encryption |
| Cloudflare Pages | the two web sites' static files, which hold no client data | not read: nothing personal is kept there | — |

The AI providers are in section 8. In transit, every hop is TLS: the browser to the sites and the API, the API to
Supabase.

**What this is and is not.** It is each provider's own statement on its public site, which is what the decision
asked for. It is not an audit: a provider's SOC 2 or ISO 27001 report would be stronger evidence and is usually
given only under a non-disclosure agreement, which would be the owner's to ask for if a client firm wants it. The
audit log already keeps PAN, UAN, ESIC and account numbers out of its snapshots (migration 336).

### MFA is BUILT, and it ships dark

Not a gap to fill — a switch to throw, plus a scope decision.

`core/auth.mfa_guard` requires an **aal2** token for roles in
`MFA_REQUIRED_ROLES`, and `main.py` already attaches it. But:

- **`REQUIRE_MFA` defaults OFF.** The guard is a no-op pass-through until it is
  set — deliberately, so it could ship before being validated in staging.
- **`MFA_REQUIRED_ROLES` defaults to `Partner` alone.**
- It guards **four** routers: assignments, identity, practice, billing — the
  firm-administration surfaces.
- **Payroll is not among them.** The separate platform-admin path
  (`require_platform_admin_mfa`) genuinely enforces aal2 today, but that is for
  destructive platform operations, not for the data.

So MFA, one way of meeting Rule 6(1)(b)'s "appropriate measures to control access" (the Rule does not name
it), is a configuration and coverage question:
turn it on, decide the roles, and decide whether the surface that holds
**employee PAN, UAN, ESIC number, salary and bank account** should be behind it.
Per §2 that is the highest-exposure surface in the product.

> ⚠️ **Two of those bullets are corrected in §5c, which read production rather
> than the code.** `REQUIRE_MFA` defaults off *in code* but `render.yaml`
> records it as **`true` in production** — "ships dark" describes the default,
> not the deployment. §5c has the three fail-opens found by reading the client
> code, and the role and surface decisions.
>
> ⚠️ **And §5c's own headline is corrected again in §5f.** "Every session since
> enrolment is `aal1`" counted the smoke workflow's password-grant logins, which
> can never be `aal2`. Split by client, **every BROWSER session since enrolment
> is `aal2` with a `totp` claim.** MFA was being asked for. The fail-opens were
> real code defects and fixing them was right; the evidence that motivated the
> work was misread.

### The one-year log floor is already met — and the risk runs the other way

Rule 6 wants access logs kept **at least** a year. There is **no purge of
`audit_log` anywhere** — no job, no script, no scheduled sweep — and `UPDATE`
and `DELETE` are both blocked by database trigger. Retention is unbounded.

So this is not work. What it needs is to be *known*, because the failure mode is
somebody adding a tidy-up later and silently dropping below the floor. Noted in
`services/audit_service.py` where a person writing that purge would look.

> **BUILT 23-12-2026 (POST-A-769, migration 862).** Rule 8(3) also has the logs **erased** once the year is over, unless another
> law keeps them. The daily sweep counts each firm's rows past their year and erases them, by the Indian day, and does nothing before
> **13-05-2027**, when rule 8 comes into force. Deleted: who opened a person's record (`personal_data_access_log`, which still refuses
> every other change), sign-ins and devices, portal visits, and which address a notice was sent to. An AI call keeps its count and
> loses the member's id. **`audit_log` is kept whole**: it is the edit log rule 3(1) of the Companies (Accounts) Rules 2014 has the
> books carry, held with them for eight financial years (Companies Act s.128(5)), in one append-only table with every other change.
> Whether a change that is not to the books may stay that long is not settled by a text read here, and the table cannot be split
> without rewriting rows it promises never to rewrite. The hosting services' own request logs are kept for each service's own period
> and are not reached from the product.

### ⚠️ The erasure question is not open — it is answered, and it is worse

The earlier note called this an open question. It is not open; it just had not
been looked at. **Migration 111 puts an audit trigger on every firm-scoped table
with an `id` column**, minus a fixed exclusion list, and the trigger writes
**`to_jsonb(NEW)` and `to_jsonb(OLD)` — complete row snapshots** — into
`audit_log`, which is append-only by trigger.

Payroll is **not** on the exclusion list (which covers the audit log itself,
event feeds, derived tables, AI output and a few child tables). Neither are
customers, vendors or clients.

**Measured in production on 2026-09-05:** 46,311 audit rows since 19 June 2026,
and **1,469 of them already carry a `pan`, `uan` or `bank_account_number`** in
their snapshot — 1,304 customer, 160 vendor, 3 client, 2 firm. Payroll shows 2
rows only because payroll has barely been used yet; the mechanism covers it and
fires the moment it is.

> Not every one of those 1,469 is personal data — a private limited company's PAN
> is not. It is an upper bound, and the direction of travel is what matters.

**So personal identifiers are accumulating, at roughly 7,000 rows a year at
current low usage, in a table nothing can delete from.** And it cannot be fixed
retroactively: those rows can be neither edited nor deleted, by design. Every
month it runs, the permanent residue grows.

### The position

Two questions were being conflated.

**(a) Erasing a principal's record from the live tables.** Governed by statutory
retention, not by DPDP alone — DPDP does not override a retention duty imposed by
another law. Where the Companies Act, IT Act or GST require the record to be
kept, the answer to an erasure request is a **refusal with a reason**, in the
shape this codebase already uses everywhere else — never a silent no-op. That
needs a written retention position per data category, which is task #126.

**(b) Erasing the copy inside `audit_log`.** Different problem, and the real one.
The resolution is to **minimise what the log holds rather than delete from it**.
The log exists to show *who changed what, and when*. It does not need a
column-wise copy of the whole row to do that. `to_jsonb(NEW)` is the cheapest
thing to write and the most expensive thing to hold for ever.

The honest tension: shrinking the snapshot weakens the audit trail, which
CLAUDE.md treats as load-bearing — the proviso to Rule 3(1) of the Companies
(Accounts) Rules 2014 requires an edit log, and **the log is what is immutable,
not the entry**. So this is a trade-off for an owner, not a unilateral fix.

The options, and a recommendation:

| | Option | Effect |
|---|---|---|
| **A** | **Redact on write** — exclude a named list of identifier columns from the snapshot, for the tables that carry them | Stops the residue growing; the log still shows the change happened and which fields moved. **Recommended.** |
| B | Tokenise or hash the identifiers in the snapshot | Same effect, more machinery, and a hash of a PAN is still a re-identifiable value |
| C | Do nothing, and rely on the log being a record required by law under Rule 3(1) | A real argument, but it needs the legal opinion before it can be relied on — and it does nothing about volume |
| D | Add the payroll tables to migration 111's exclusion list | Worst of both: loses audit coverage exactly where the data is most sensitive |

**A for what is written from here; C as the legal backstop for the 1,469 rows
already there**, since they can neither be edited nor deleted whatever anyone
decides.

### ✅ DECIDED AND BUILT — migration 336

**A, taken.** `public.audit_redact` replaces the VALUE of a person's government
and financial identifiers in every trigger-written snapshot; `audit_capture`
routes both `to_jsonb(NEW)` and `to_jsonb(OLD)` through it.

**The key survives, only the value goes.** Dropping the key would lose the fact
that the field changed at all — the row would look identical to one where it did
not. `bank_account_no` still appears on both sides of the update that changed it,
each carrying `[redacted]`, so the log still answers *who changed what, and
when*. What is given up is the before/after value of one field: the part DPDP
objects to holding for ever, and the part an audit trail needs least.

Redacted — derived from the live schema, not from memory:

`pan` · `deductee_pan` · `deductor_pan` · `landlord_pan` · `lender_pan` ·
`vendor_pan` · `aadhaar_last4` · `uan` · `bank_account_no` · `account_number` ·
`date_of_birth` · `deductee_tin` · `tax_identification_number`

**Four near-misses deliberately left alone**, because over-redaction turns an
audit log into a list of timestamps: `gstin`/`supplier_gstin` (a business
registration, public on the portal, and the key a CA reads to know which
registration a change touched), `ifsc`/`ifsc_code`/`bank_ifsc` (a branch code
identifies a branch, not a person — harmless once the account number beside it is
gone), `bank_account_id` (a uuid FK, not an account number), and
`esic_employer_code` (the employer's registration). **Names, emails and phone
numbers are also kept** — personal data, but they are how a human reads an audit
row at all. That is the line to move first if the position must be stricter, and
the list is a single array constant so moving it is a one-line migration.

**Why this does not weaken the edit log.** Rule 3(1) is about accounting entries
— who altered a voucher, when, and what moved. A PAN, a UAN, an Aadhaar fragment
and a bank account number are none of those; no money moves when one changes, and
nothing in the list appears on `journal_entries`, `journal_lines` or any amount
column.

**One writer, because only one writer does this.** Measured before building: of
893 service-role rows written by `audit_service.log_event`, ZERO carry an
identifier — that path takes small hand-built intent dicts, not row snapshots.
All 1,470 identifier-bearing rows came through the trigger. A Python twin would
have been a second implementation of one rule, built for a case that does not
occur.

**The 1,469 already written are unchanged**, and cannot be otherwise: `audit_log`
blocks UPDATE and DELETE. Option C — the Rule 3(1) argument — remains the
position on those, and still wants the legal opinion behind it.

### What this became

| Task | | Kind |
|---|---|---|
| ~~#126~~ | ~~Write the retention position per data category, then refuse erasure with a reason~~ | **DONE — see §5b.** `domain/dpdp/retention.py`; the payroll delete now names the statute and the date |
| ~~#127~~ | ~~Decide what `audit_log` may hold~~ | **DONE — migration 336.** The residue stopped growing on the day it merged |
| ~~#128~~ | ~~Turn `REQUIRE_MFA` on, and decide whether payroll sits behind it~~ | **DONE — see §5c**, and it WAS a build: MFA was enrolled and never asked for. Roles → `Partner,Manager`; payroll behind the guard |
| ~~#129~~ | ~~Give the customer, vendor and client deletes the same statutory refusal~~ | **DONE — see §5d.** Customer and vendor wired; the client delete turned out not to erase anything |

None of it is urgent in the penalty sense — there is nothing to be penalised for
until 13 May 2027. **#127 was the one that was time-sensitive anyway**, because
it was the only item whose cost rose every month it waited; it is done.

## 5b. The retention position — WRITTEN AND BUILT (task #126)

`apps/api/domain/dpdp/retention.py` is the position. This table is written from
`position()` in that module, so the two cannot drift; the module is the
authority and this is its readable form.

### Why the position had to come first

DPDP **s. 8(7)** obliges erasure on withdrawal or when the purpose is served —
*"unless retention is necessary for compliance with any law for the time being
in force."* Every erasure request therefore runs into a prior question: which
law requires this kept, and until when? Until that was written down, tagging
every row with a retention expiry had nothing to write into the column, and
every answer to a data principal was invented on the spot.

### What the code was doing instead

**Every deletion guard in the codebase is REFERENTIAL.** `delete_employee`
refuses while a payslip exists; `delete_customer` while an invoice does;
`delete_client` while any history does. Each says "something points at this
row" — a different question from the one DPDP asks, and one that fails in a way
that gets worse with time:

> **A REFERENTIAL REFUSAL NEVER LAPSES.** A payslip from FY 2018-19 refused
> erasure in 2019 and would refuse it identically in 2050, long after every
> statute had released the record. From 13 May 2027 that is a standing failure
> to erase — and the refusal named no statute and no date, so nobody could tell
> whether it was right.

A retention duty is the opposite shape: **it ends**, and the date is computable.

### The anchor is the part that is easy to get wrong

Every period is measured from a different event, and reading them all as
"N years from the end of the financial year" is wrong in the direction that
destroys records. For **FY 2020-21**, the same books are held under three duties
that end on three different days:

| Duty | Measured from | Released |
|---|---|---|
| Companies Act s. 128(5) | the eight FYs immediately preceding | **31-03-2029** |
| Income-tax r. 46(9) of the 2026 Rules (r. 6F(5) of the 1962 Rules before tax year 2026-27) | seven tax years from the end of the tax year; six years from the end of the **assessment** year (the same day) | **31-03-2028** |
| CGST s. 36 | 72 months from the **annual-return due date** | **28-02-2028** |

**GST is the trap.** Seventy-two months runs from the GSTR-9 due date
(31 December following the FY) — *81 months* from the FY end, not 72. Anchoring
it to 31 March releases the record **nine months early**. FY 2020-21 is the one
year the Rules date differently: rule 80(1A) made its annual return due on
28 February 2022, so its GST records run to 28-02-2028 (this table said
31-12-2027 until 24-12-2026; an ordinary year such as FY 2021-22 runs to
31 December, 31-12-2028). The rule calls
`compliance_engine.gstr9_due_date` rather than restating 31 December, so an
extension moves it; a test pins that it asks rather than copies.

**Longest duty wins.** A payroll record is at once the employer's books, an
income-tax record and a provident-fund record, so the category is released only
when the last duty lapses.

### The position

| Category | Holds | Duties | Whose duty |
|---|---|---|---|
| **books_of_account** | a proprietor's or partner's name, PAN and bank details on the documents making up the ledger | Companies Act s. 128(5); IT r. 46(9) (r. 6F(5) before 2026-27); CGST s. 36 | client |
| **gst_returns** | GSTIN, and a proprietor's PAN within it | CGST s. 36; Companies Act s. 128(5) | client |
| **payroll** | PAN, UAN, ESIC number, date of birth, bank account, salary, Form 12BB — **the highest-exposure personal data in the product** | IT r. 46(9) (r. 6F(5) before 2026-27); Companies Act s. 128(5); **EPF ⚠**; **ESI ⚠** | client (as employer) |
| **tds_records** | the deductee's PAN and amounts against it | IT r. 46(9) (r. 6F(5) before 2026-27); Companies Act s. 128(5) | client |
| **income_tax_records** | an individual assessee's whole return | IT r. 46(9) (r. 6F(5) before 2026-27) | client |
| **bank_data** | the client's account number and IFSC, and — in every narration — the name, UPI handle or reference of the **counterparty**, who is usually a stranger to the engagement | Companies Act s. 128(5); IT r. 46(9) (r. 6F(5) before 2026-27); CGST s. 36 | client |
| **client_onboarding** | PAN, GSTIN, identity documents, engagement record | PMLA s. 12 — 5 years | **firm** |
| **access_logs** | who opened which person's record, who signed in and from where, which address was mailed | DPDP r. 6(1)(e) and r. 8(3) — one year, then **erased** from 13-05-2027 | **platform** |
| **edit_log** | who changed what, with the row before and after | Companies (Accounts) Rules 2014 r. 3(1), kept with the books — Companies Act s. 128(5), 8 FYs | client |
| **support_correspondence** | whatever a person wrote to the firm | none identified | — |
| **client_profiles** | the profile the product works out of each client every day | none identified; a replaced version goes after 90 days and the current one is kept (the owner, 30-11-2026) | — |
| **product_telemetry** | which screens an account opened | none identified | — |

`bank_data` was **added by #105** — see §5e. It was missing from the original
nine, which is the failure mode the module exists to make visible.

**Almost none of this is PracticeSync's own duty**, which is why `duty_holder`
reaches the refusal sentence. Telling an employee "we won't delete this" when
the truthful answer is "your employer must keep this until 2034" is a different
statement, and only one of them is true.

### ⚠ Two duties are real and their periods are NOT established

**EPF** and **ESI** are both in the state the state PT slabs and the s. 393
payment codes are in: the duty is certain, the period is not written here.

**READ 25-12-2026 (POST-C-139, POST-C-140), and the answer is not one figure.**
Section 123(a) of the Code on Social Security, 2020 has the employer keep these
records in the form prescribed by the **appropriate Government**, and the 2026
provident fund, pension and insurance schemes point at the same clause and set no
period of their own. Section 2(3) makes that the Central Government for its own
sphere and for an establishment **with departments or branches in more than one
State**, and the **State Government** for any other private employer.

- **Central:** rule 53(1)(e) of the Social Security (Central) Rules, 2026, "a
  period of five calendar years from the date of last entry made therein", for
  registers kept since 08-05-2026. That is shorter than the income-tax and company
  duties the same payroll record is already held under.
- **State:** each State's own rules under the Code. None has been read.
- **The ESI Regulations' own books**, for every employer: the register of
  employees, the accident book and the inspection book are each kept five years
  from the last entry (regulations 24(2), 53 and 120(3) of the ESI (General)
  Regulations, 2026; regulations 32(2), 66 and 102-A of those of 1950 for a book
  closed before 21-11-2026). Read 26-12-2026.
- **Provident fund records from before the Central Rules:** the 1952 Scheme, whose
  period has not been read.

The product does not know which Government a client is under, so the Central five
years is **named in the note and never applied**: a period read off the wrong
Government's rules would release a record that must be kept. (An earlier note here
quoted *75 years* from HR commentary; no provision says it.)

### The refusal direction is REVERSED here, deliberately

Elsewhere an unmodelled statutory figure means *do not compute* — an unlisted PT
state deducts nothing. Here it must mean **do not delete**, because the action
being authorised is irreversible:

- an **unknown category** refuses. The registry is closed; a category nobody has
  classified is not an unregulated one.
- an **unestablished period** refuses and names itself as a gap.
- an **unanswerable question** (a period-anchored duty asked without a period)
  refuses and says what to ask again with.
- a category with **no duty at all** is erasable — different from an unread one,
  and only this one releases.

All three kinds of refusal are reported together. An earlier version returned on
the first it found, so a payslip whose month could not be read said "tell me the
period" and never mentioned EPF and ESI — which do not depend on the period at
all. A refusal naming one of three reasons invites the reader to fix that one
and expect the record to be released.

### What is wired, and what is not

**Wired:** `DELETE /payroll/employees/{id}`. Payroll is the doc's own named
highest-exposure surface and an employee is the paradigm data principal, so this
is where an erasure request actually lands. It now answers with the statute, the
duty-holder and the date — for FY 2025-26 payroll, *until 31 March 2034* — plus
the two unestablished duties, instead of "this employee has payroll history".

**Also wired, in #129:** the customer and vendor permanent deletes. Their
dependency queries now return each table's own date column — they differ
(`invoice_date`, `receipt_date`, `bill_date`, …) and reading the wrong one
anchors retention to the wrong year — and the newest dated record drives the
refusal. `services/party_erasure.py` writes the sentence once for both.

**Not wired, because it is not an erasure path:** `DELETE /clients/{id}`.
`client_repo.soft_delete` sets `deleted_at` and destroys nothing, so a retention
refusal there would tell a CA they may not *hide* a client until 2034 — false,
and unhelpful. A test pins that the endpoint stays free of one, and fails if
that soft delete ever starts destroying rows.

**Also not built:** publishing the position under Rule 14. `position()` emits
the structure a notice or a DPA annexe needs, and nothing serves it yet.

### Sourcing

Search results only. **No primary source could be fetched** — `indiankanoon.org`
and `taxinformation.cbic.gov.in` are both blocked by the network egress proxy
from the build environment, so the grades in `00-how-to-read-this.md` apply and
each rule carries its own `confidence`. Nothing is graded `[P]`. Verified
2026-09-05.

## 5c. MFA — the flag was never the blocker (task #128)

### What the task assumed, and what production says

#128 was written as "configuration and scope, not a build": validate
`REQUIRE_MFA` in staging, turn it on, decide the roles and surfaces. Two of
those three premises did not survive contact with the data.

**`render.yaml` already says `REQUIRE_MFA` is `true` in production** — it is
`sync: false`, so the value lives in the Render dashboard and no test can see
it, but the manifest's own comment records it as on and gives its evidence.
§5a's "it ships dark" describes the CODE DEFAULT, not the deployment.

**And it has never bitten anyone.** Measured 2026-09-05: the four routers the
guard is attached to — assignments, identity, practice, billing — have seen **no
activity at all** since MFA was enrolled on 2026-08-15. Not one event in
`audit_log`. Whatever the dashboard holds, the control had never once met a real
request.

### ⚠️ The finding was WRONG, and §5f has the corrected measurement

The original text of this section is kept below because the code changes it
motivated are still right, and because the way it went wrong is the instructive
part. **But its headline claim does not survive re-measurement.**

The `aal1` sessions it counted are **not the app in daily use**. They are
`apps/api/scripts/smoke_api.py` — a scheduled GitHub Actions workflow that signs
a Partner in with a password grant over `python-httpx`, roughly four times a day.
A password grant has no browser and no challenge, so it can **never** be `aal2`.

Measured 2026-09-06, split by client — the split the original never made:

| sessions since enrolment (2026-08-15) | count | aal |
|---|---|---|
| `python-httpx/0.28.1` (the smoke workflow) | **91** | all `aal1`, `password` |
| **browser** | **1** | **`aal2`, `password,totp`** |

**Every browser session since enrolment is `aal2`.** There is one, created on
enrolment day, and it was still being refreshed on 2026-09-05 — a Supabase
session persists and is refreshed rather than recreated, so one sign-in in August
is exactly what a single user working continuously looks like.

The "162 browser writes to `audit_log` … from `aal1` sessions" line was never
measurable: `audit_log` carries no session id and no AAL (its `metadata` keys are
`reversal_date, source, stage, table`), so it cannot be joined to
`auth.sessions`. That attribution was an inference, and it was the wrong one.

See **§5f** for the full re-measurement, what it means for the fix, and the
corrected verification recipe.

<details>
<summary>The original finding, kept as the record of what was believed</summary>

| measured on production, 2026-09-05 | |
|---|---|
| users | 2, both Partner |
| with a **verified** TOTP factor | **2** (enrolled 2026-08-15) |
| sessions created since enrolment | **89** |
| …of those, `aal2` | **1** — on enrolment day itself |
| …of those, carrying a `totp` AMR claim | **1** |
| browser writes to `audit_log` on 3 September | **162**, from `aal1` sessions |

Every session since enrolment authenticated with `password` alone. The app is in
daily use on those sessions. **So the challenge is not happening**, and turning
enforcement up — or adding a daily-use surface to the guard — would have 403'd
both of the product's users.

</details>

### Why, by reading: three fail-opens in a row

```
try {
  const { data } = await auth.mfa.getAuthenticatorAssuranceLevel();
  return !!data && data.currentLevel === "aal1" && data.nextLevel === "aal2";
} catch { return false; }          //  (1) an error means "nothing owed"
```

1. `catch { return false }` turns *I could not tell* into *nothing is owed*, and
   a null `data` does the same.
2. The caller repeated it: `.catch(() => setMfaPending(false))`.
3. `AuthGuard` rendered the app while the answer was still `null`.

It also asks the wrong oracle. `nextLevel` is derived from the **user object the
client happens to hold**, so a session restored from storage whose cached user
carries no `factors` array reports `aal1` — nothing owed — for an account with a
verified factor in the database. That matches the shape of the evidence exactly:
the challenge worked on enrolment day, when the user object was fresh, and has
not been asked for since.

`lib/auth/mfaAssurance.ts` now asks **both** oracles and believes whichever
reports a factor, treats a null payload as no answer, retries, and then fails
**closed**. `lib/auth/guardDecision.ts` makes "unresolved is not permission" a
tested predicate rather than an inline line nobody could test.

> **What this does not prove.** That it makes production sessions `aal2`. The
> evidence establishes the OUTCOME; the fix removes a fail-open that would
> produce exactly that outcome. Confirming cause needs one real login against
> the deployed app, which no test here can do.

### The two decisions

**Roles: `Partner,Manager`** (was `Partner`). The guard filters by role, so the
role list and the guarded routers have to be chosen together — payroll RBAC is
**Manager+**, so putting payroll behind the guard while the list held only
Partner would leave every Manager who runs payroll unchallenged. Enforced-looking
and not enforced. Executive and Reviewer are deliberately out: neither can reach
payroll nor any of the four administration routers, so adding them would be a
login step protecting nothing. **If a surface they can reach ever goes behind the
guard, this list must be revisited in the same change** — a test asserts the pair.

**Surfaces: payroll joins the four.** It is the highest-exposure personal data in
the product and the first guarded router that holds DATA rather than firm
administration.

**REVISITED 6-12-2026 (POST-B-013): every staff role, every staff router with a
client's data.** The owner decided on 29-11-2026 that all staff who can see client
data use the authenticator code, on every screen that shows it, entered once per
sign-in. So `main.py` mounts every client-data router with `_STAFF` (the client
guard and `mfa_guard` together) and the firm-level staff routers with `_MFA_GUARD`,
and `MFA_REQUIRED_ROLES` defaults to `Partner,Manager,Executive,Reviewer`, which is
the "revisit in the same change" the paragraph above asked for. Of 1,256 staff
routes, 1,092 had answered a password-only session; five do now, each named with
its reason in `tests/test_every_staff_route_asks_for_the_authenticator.py`, which
reads the routes off the app and fails a new one: the policy question the enrol
screen asks, the lost-authenticator request and its cancel (POST-A-006), the new
firm's chart seeding and the adding of a code to the firm's HSN list, both of which
the new-firm wizard does before it sends the owner to enrol. A person the policy
covers who has no authenticator yet is sent to the set-up page by the browser's
sign-in gate. The public site still says Executives and Reviewers are not asked;
by the owner's decision of 4-12-2026 the website changes all at once later, as
POST-A-618, and the test that holds the site to the code names that item.

### The one step left, and why it is the owner's

`MFA_REQUIRED_ROLES` is not declared in `render.yaml` — it is exempt, so
production reads the **code default**, which this change moves to
`Partner,Manager`. That much ships with the merge. (POST-B-013 moved the default
again, to all four staff roles; it reaches production the same way, unless a value
was set by hand in the dashboard, which would win.)

`REQUIRE_MFA` itself is `sync: false` and cannot be read or set from here.
Nothing in this change turns it on or off. After deploying, confirm the fix did
what the evidence says it should:

```sql
SELECT s.created_at::date, s.aal,
       string_agg(DISTINCT c.authentication_method, ',') AS methods
  FROM auth.sessions s
  LEFT JOIN auth.mfa_amr_claims c ON c.session_id = s.id
 WHERE s.created_at >= now() - interval '2 days'
 GROUP BY 1, 2 ORDER BY 1 DESC;
```

> ⚠️ **This query is defective and §5f replaces it.** It groups by date and
> `aal` without separating the client, so the smoke workflow's four daily
> `aal1` / `password` rows drown out the browser sessions it is actually asking
> about — and would be read, wrongly, as "the fix failed". Use the version in
> §5f, which splits on `user_agent`.

**`aal2` with a `totp` claim means it worked.** Another day of `aal1` /
`password` means it did not, and payroll is now behind a guard whose flag may be
on — so check this before the next payroll run, not after.

## 5d. The party deletes, and the question #126 left open (task #129)

### Two reasons under one sentence

`delete_customer` and `delete_vendor` refused with a single line — *"this
customer has linked accounting records and cannot be permanently deleted"* —
which names no law, gives no date, and never lapses. But the guard was doing
**two different jobs** under that one sentence, and they come apart:

| reason | does it end? |
|---|---|
| **Retention** — the law requires the record kept | **yes**, on a computable date |
| **Referential** — other rows point at this one | **no**, while the documents exist |

That matters because the customer FKs are `ON DELETE CASCADE`, and two of the
vendor tables carry a `vendor_id` with **no FK at all** — so a hard delete
either destroys linked records silently or strands them pointing at a party that
no longer exists.

`services/party_erasure.py` writes the sentence once for both routers, and says
which reason applies.

### The dates come from each table's own column

The dependency queries selected `id` alone. They now select the table's own date
column, and the **newest** dated record drives the refusal — retention runs from
the financial year of the record, so the most recent one is held longest:

| table | column | | table | column |
|---|---|---|---|---|
| `client_sales_invoices` | `invoice_date` | | `purchase_bills` | `bill_date` |
| `receipts` | `receipt_date` | | `purchase_payments` | `payment_date` |
| `credit_notes` | `credit_note_date` | | `debit_notes` | `debit_note_date` |
| `recurring_invoice_templates` | **none** | | `purchase_credit_notes` | `credit_note_date` |

**The recurring template is undated deliberately.** It is a SCHEDULE, not an
accounting record: `start_date` says when billing begins, not when a transaction
happened, so dating a statutory duty from it would anchor retention to a diary
entry. It still blocks the delete — a live template pointing at a deleted
customer is a bug — but on referential grounds, which is the honest reason. An
opening balance is undated for the same reason, and the refusal says so rather
than invoking a statute it cannot date.

### A lapsed duty does NOT permit the delete — the answer to #126's open question

Retention lapsing means **the law no longer requires you to keep this**. It does
not mean nothing else needs it: the invoices are still referenced by posted
journal entries, by GST returns already filed, and by the ageing schedules.
Cascading them away because a statute stopped compelling their retention would
destroy posted books to satisfy a request the law does not make.

So the refusal stands either way, and what changes is **what it says**:

- before the date — *"Companies Act 2013 (s. 128(5)) requires the client to keep
  books of account … until 31 March 2034. Until then this customer cannot be
  permanently deleted."*
- after it — *"Statutory retention over this customer's records has lapsed — no
  law now requires them kept. It still cannot be permanently deleted: … deleting
  the customer would cascade them away."*

A CA can now see whether the obstacle is the law or the books.

**The written position (POST-B-296, the owner's decision of 1-12-2026).** A request to
erase a person's data is refused, with the reason in words, while the data sits in
records that are kept: before the date the reason is the statute and its date, after
it the books that still name the person. The three deletes that erase (customer and
vendor, employee, bank account) say it in both states. The employee delete used to
add "the record stays, which is what the duty above requires" to a reason that, after
the date, says nothing refuses erasure, and it now says the books instead. Removing a
person's identifiers from posted records in place ("scrubbing") is not offered:
whether it would meet s. 8(7) is a reading of the Act for counsel, and it is on the
owner's list (S3). Until then nothing is scrubbed and nothing is purged.

### The client delete is not an erasure path

#129 asked for all three. `DELETE /clients/{id}` calls
`client_repo.soft_delete`, which sets `deleted_at` / `is_deleted` and **destroys
nothing**. Putting a retention refusal there would tell a CA they may not *hide*
a client until 2034 — false, and unhelpful. Erasure refusals belong on paths that
erase. A test pins that the endpoint stays free of one, and fails if that soft
delete ever starts destroying rows.

## 5e. Bank data — the half of #105 that route 3 does not make moot (task #105)

### The task said its own AA half was conditional, and it was right

#105 is written as an AA gate, and its second line scopes itself:

> Runs alongside #104. Needed under routes 1 and 2; **moot under route 3.**

#104 chose **route 3 — do not consume via AA** (`05`, §0a). So the AA-specific
work this task asked for — DataLife as a separate clock, an immediate-revocation
path, an annual re-consent journey — is moot by the task's own terms, and
building it would be designing for a route not taken.

**DataLife is recorded here rather than built, because it is the one part that
would have forced an architectural decision** and it should not have to be
re-derived if #130 ever reopens the purpose question. `[S]`

A ReBIT consent artefact carries **four different clocks**, and they are
routinely conflated:

| field | bounds |
|---|---|
| `consentStart` / `consentExpiry` | how long the consent itself is valid |
| `FIDataRange` | **which period of data** may be fetched |
| `frequency` | how often it may be fetched |
| **`DataLife`** | **how long the FIU may keep what it fetched** — a unit and a value, e.g. `1 YEAR` |

`DataLife` is the separate clock, and it is separate from consent expiry in both
directions: fetched data may outlive the consent up to `DataLife`, and it must
go at `DataLife` even while the consent is still live.

**It would have collided head-on with §5b.** The Companies Act requires the
vouchers relevant to any entry kept for **eight financial years**; a fair-use
`DataLife` is measured in months or a year. Both are binding, so the resolution
cannot be to pick one. It would have had to be a **split**: the raw fetched
statement is the FIU's copy and dies at `DataLife`, while the receipts and
payments **posted from it** are the client's own books and stay for eight years.
That is a real architectural constraint — it says the imported statement and the
entries derived from it cannot share a lifecycle — and it is exactly the sort of
thing that is cheap to write down now and expensive to discover during a build.

**Under statement upload it does not arise at all.** An uploaded statement is the
client's own document, handed to their own CA. There is no third party imposing a
retention ceiling on it, so there is one clock, and it is the statutory one.

### The half that is live today, and the gap it found

The headline obligation — **DPDP duties for holding a client's bank data** — is
not conditional on AA at all. The product has held bank data since **migration
006**, through statement upload, and `bank_accounts`, `bank_statements` and
`bank_transactions` all carry production rows.

So the check that mattered was whether §5b's position covered it:

```
cd apps/api && python3 -c "
from domain.dpdp.retention import CATEGORIES
tables = {t for c in CATEGORIES.values() for t in c.tables}
print('bank tables in the position:', sorted(t for t in tables if 'bank' in t) or 'NONE')"
```

> `bank tables in the position: NONE`

**None of the nine categories covered bank data.** Not one.

Nothing was being wrongly destroyed — an unclassified category refuses, which is
the safe direction and is why the module is built that way. But nothing could be
*answered* either: the only reply available was *"no retention position is
written for `bank_data`"*, which a CA cannot act on and which cannot go into a
Rule 14 publication or a DPA annexe.

### Why bank data is the category where the counterparty problem is worst

Every other category holds data about someone in the engagement — the client, an
employee, a customer, a vendor. A bank narration holds **whoever was on the other
side of the payment**: a name, a UPI handle, a cheque reference. That person is
usually not the firm's client, was never asked anything, and is a data principal
under DPDP all the same. `bank_transactions` also carries `payee_name` — the
normalised counterparty (migration 257) — and `attachments`, which is where a
cheque image lives (migration 259).

A mid-size client generates thousands of these a year. It is the largest
population of third-party data principals in the product, and it was the one
category with no written position.

### The three statutes do not reach a statement by the same words

| statute | how it reaches a bank statement |
|---|---|
| **Companies Act s. 128(5)** | **expressly.** The subsection requires the books *"together with the **vouchers relevant to any entry** in such books of account"* kept for eight financial years, and s. 2(12) defines "books and papers" to include vouchers, writings and documents in electronic form. A statement is the voucher for every receipt and payment posted off it. |
| **CGST s. 36** | as the "other records" a registered person keeps under s. 35(1), with the "relevant documents" of Rule 56. |
| **IT r. 46(9) (2026 Rules); r. 6F(5) (1962 Rules) before tax year 2026-27** | **weakest of the three.** r. 6F binds only the professions its sub-rule (1) lists, and r. 6F(2) enumerates the cash book, journal, ledger and original bills and receipts and **does not name a bank statement.** From tax year 2026-27 r. 46(9) keeps the books and documents of r. 46(1), which every person keeping books under s. 62(1)(b) of the 2025 Act maintains (read 15-12-2026, POST-A-730). |

The income-tax rule is listed anyway because the statement supports entries
that *are* enumerated, and because **it changes no outcome**: the Companies Act
period is the longest of the three, so it is the one the decision returns. For a
client outside 6F(1)'s professions no income-tax rule set a period before tax
year 2026-27, and the date held is at most a quarter beyond the GST one, the safe
direction for erasure.

### What was built

**The category.** `bank_data` in `domain/dpdp/retention.py`, over
`bank_accounts`, `bank_statements`, `bank_transactions`,
`bank_transaction_splits`, `bank_reconciliations` and
`bank_reconciliation_matches`, carrying the three duties above. For a statement
covering FY 2024-25 the answer is **31 March 2033**.

**Deliberately NOT in it:** `bank_matching_rules` and
`bank_statement_column_mappings`. They are the firm's own configuration, not a
record of anything that happened, and `DELETE /banking/rules/{id}` removes one
outright and rightly carries no statutory refusal. They are left **unclassified
rather than declared duty-free** — unclassified refuses, which is the safe
direction, and asserting "no duty" for a table nobody audited is a positive claim
this position should not make for free.

**The wiring.** `DELETE /banking/accounts/{id}` refused with a joined list of
referential reasons — *"bank statements have been imported for it; it has been
reconciled"* — which names no law, gives no date and never lapses. It now uses
`services/bank_erasure.py`, which makes the same two-reason split #129 made for
the party deletes:

- **before the date** — *"Companies Act 2013 (s. 128(5)) requires the client to
  keep bank statements and the lines imported from them for the eight financial
  years immediately preceding a financial year — until 31 March 2033. … Until
  then this bank account cannot be deleted; separately, bank statements have been
  imported for it."*
- **after it** — *"Statutory retention over this account's bank statements has
  lapsed — no law now requires them kept. It still cannot be deleted because …"*
- **with no statement at all** — the blockers are records of other categories (a
  reconciliation, a payroll run, a posted journal line), so there is nothing here
  to date a bank-data duty from, and the refusal stays referential rather than
  invoking a statute it cannot date.

**The date comes from `bank_statements.statement_to`**, and the **newest**
statement decides — retention runs from the financial year the record belongs to,
so the most recent one is held longest. The probe already ran; it now selects
`statement_to` alongside the key, so the four-query budget in `_delete_blockers`
is unchanged.

**And the tooltip gets the same sentence.** `AccountsPanel.tsx` composed its own
refusal from `blocked_by` **in the browser**, so the statute would have reached a
409 the CA may never trigger and never reached the greyed Delete button they
actually hover. `/accounts/deletable` now returns `reason` — the identical
string — and a test asserts the two are the same.

### Also found, not fixed

`delete_rule`'s docstring says a rule *"has never written anything to the
ledger"*. Since **migration 322** a rule a Manager marks **trusted** passes its
lines with no click, posting as `created_by = trusted_by` — the one place the
product acts unprompted. The rule still does not write the entry (the pass path
does, and the entry records who), so the delete is unaffected and the retention
answer is unchanged. But the sentence is stale and would mislead the next reader.

### What is still not wired

The same thing §5b left open: **nothing publishes the position.** `position()`
now emits ten categories instead of nine, and no endpoint serves it. Rule 14
obliges the means of exercising rights to be published, and a DPA annexe needs
this table. That is the next piece of DPDP work with a real deadline behind it.

### Sourcing

`DataLife` and the four consent-artefact clocks: Sahamati's published consent
artefact examples and Setu's integration documentation, corroborated `[S]`. The
retention statutes carry the grades already recorded in §5b — **search results
only, nothing `[P]`**, because `indiankanoon.org` and
`taxinformation.cbic.gov.in` remain blocked by the egress proxy from this
environment. Verified 2026-09-06.

## 5f. Running §5c's check — the finding it was checking was wrong

### What was asked, and what came back

§5c ends with a query to run after deploying #128, and a criterion: *"`aal2` with
a `totp` claim means it worked. Another day of `aal1` / `password` means it did
not."* Run on 2026-09-06, three sessions existed since the deploy
(2026-09-05 17:52 UTC), and all three were `aal1` / `password`.

By §5c's own criterion that reads as failure. **It is not**, and the reason is
that the criterion is wrong.

### All three are a script, and so were the 88 before them

Every one of those sessions carries `user_agent: python-httpx/0.28.1`. Their
creation times match the **API smoke** workflow's runs to the second:

| session created (UTC) | smoke run started (UTC) | run |
|---|---|---|
| 2026-09-05 20:17:43 | 2026-09-05 20:17:33 | #94 |
| 2026-09-06 04:33:46 | 2026-09-06 04:33:37 | #95 |
| 2026-09-06 10:52:20 | 2026-09-06 10:52:10 | #96 |

`apps/api/scripts/smoke_api.py::sign_in` posts to `/auth/v1/token` with
`grant_type=password` as a real Partner, about four times a day.
**A password grant has no browser and no challenge, so it can never be `aal2`.**
Those sessions are not evidence about MFA at all.

Split by client, over everything since enrolment on 2026-08-15:

| client | sessions | aal |
|---|---|---|
| `python-httpx/0.28.1` | **91** | all `aal1`, `password` |
| **browser** | **1** | **`aal2`, `password,totp`** |

**Every browser session since enrolment is `aal2`.** There is exactly one — the
sign-in on enrolment day — and it was still being refreshed on 2026-09-05
15:02 UTC. A Supabase session is created at sign-in and refreshed thereafter, so
one row in three weeks is what a single user working continuously looks like, not
evidence of absence.

Both TOTP factors are still `verified` and untouched since 2026-08-15, so a
challenge is genuinely owed on any new sign-in.

### So §5c's headline is wrong, and the "162 writes" line was never measurable

*"MFA is enrolled and is not being asked for"* counted script logins. The one
time a human went through the browser, **the challenge happened and the session
elevated.**

The supporting line — *"162 browser writes to `audit_log` on 3 September, from
`aal1` sessions"* — could not have been measured: `audit_log` has no session id
and no AAL. Its `metadata` keys are `reversal_date, source, stage, table`, so
there is no join to `auth.sessions`. On 3 September there were 193 actor-attributed
rows from **one** actor — consistent with the live `aal2` session doing the work.

**None of this makes #128 wrong to have shipped.** The three fail-opens it found
by reading `mfaAssurance.ts` were real: `catch { return false }`, a null payload
treated as "no factors", and `AuthGuard` rendering on an unresolved answer. Any
of them would have let a session through unchallenged. Fixing them was right. It
is the *evidence* that was misread, and this document stated it as measurement.

### A question §5c left open is now answered: `REQUIRE_MFA` IS ON

§5c records that the flag is `sync: false` and "cannot be read or set from here".
It can be read — indirectly, four times a day. The smoke workflow's log:

```
PASS  identity/permissions   1.04s  ok (MFA-guarded: policy enforced;
                                        authorised response not covered)
```

`run_check` only prints that line on a **403 whose detail is the MFA-required
message**. So the backend guard is live in production and is refusing an `aal1`
Partner on a guarded router, continuously. That is the enforcement half proven.

### The check is still inconclusive, and what would settle it

Nobody has signed in through a browser since the deploy, because the August
session is still alive. So the *frontend* fix — `mfaAssurance.ts` and
`guardDecision.ts` — has not been exercised in production yet. It will be at the
next browser sign-in.

**Use this instead of §5c's query.** It splits on the client, which is the whole
point:

```sql
SELECT CASE WHEN s.user_agent ILIKE '%httpx%' OR s.user_agent ILIKE '%python%'
              THEN 'script' ELSE 'browser' END        AS client,
       s.aal,
       (SELECT string_agg(DISTINCT c.authentication_method, ',')
          FROM auth.mfa_amr_claims c WHERE c.session_id = s.id) AS methods,
       count(*) AS sessions, max(s.created_at) AS last_session
  FROM auth.sessions s
 WHERE s.created_at >= now() - interval '7 days'
 GROUP BY 1, 2, 3 ORDER BY 1, 5 DESC;
```

**Only the `browser` rows answer the question.** A `browser` row at `aal2` with a
`totp` method means the challenge is working. A `browser` row at `aal1` means it
is not. `script` rows are `aal1` by construction and mean nothing either way — if
none appears, nobody has signed in since, and the check is simply not yet
answerable.

### Unrelated, found while checking: the smoke workflow is red

Runs #95 and #96 failed, and not on MFA:

```
FAIL  health   56.55s  OVER BUDGET of 5s
```

That is the Render free-tier instance cold-starting — the known behaviour
`.github/workflows/wake-before-scheduler.yml` exists to absorb around the
scheduler window, hitting a smoke run outside it. Recorded here because a red
smoke workflow next to an MFA change invites the wrong conclusion, and because a
budget that fails on a cold start rather than on latency is measuring two things
at once. Not changed here.

## 6. Consent Managers — and why the product must not become one

A **Consent Manager** is a DPDP-registered entity through which a principal
gives, manages and withdraws consent. **Verified 2026-09-04** `[S]`.

**First Schedule Part A** — registration conditions: incorporated in India,
**net worth ≥ ₹2 crore** (inflation-adjusted annually), conflict-of-interest
policy, secure infrastructure, audit-ready logging.

**First Schedule Part B** carries the conflict rule, and it is confirmed:

> A Consent Manager **may not simultaneously act as Data Fiduciary or Data
> Processor for the same data principal whose consent it manages.**

Part B also requires **non-discrimination** — consent flows facilitated neutrally
across all fiduciaries, no preferential treatment — and **transparent published
pricing**, with no revenue from data sharing or consent manipulation. The role is
designed as a *data-blind neutral intermediary*.

> **So PracticeSync must not become a Consent Manager. That rule would forbid the
> product.**

## 7. Where AA and DPDP meet

**Does AA consent satisfy DPDP consent? Substantively largely yes; formally
unresolved.** `[S]`

The AA framework already implements notice, purpose limitation, collection and
usage limitation, and explicit revocable machine-readable consent — the DPDP
principles, built years earlier. Sahamati's position is that the regimes read
harmoniously **if AAs register as Consent Managers for the financial sector**.

But Rule 4 requires *any* entity performing consent-manager functions to register
with the Board, while AAs are licensed and supervised by RBI. Whether an AA must
*additionally* register, and which regulator's enforcement prevails, is unsettled
— commentary calls it a **"regulatory paradox"**. `[U — registration only opens
13 Nov 2026, so probably nothing has happened yet.]`

> **The practical position: AA consent covers *acquiring* the data from the FIP.
> It does not discharge what you then do with it.** Notice, purpose limitation,
> security, retention, erasure and data-principal rights all still land on you.
> **Two consent layers, not one.**

### Why a CA-facing product is structurally different

Every AA use case in the published material is **first-party** — a lender pulling
its own applicant's data. A CA product is **third-party by construction**.

1. **The consent is the client's and is given at the AA** — not in your UI, not
   delegated. CLAUDE.md already says this and it is right.
2. **The client can revoke without telling the CA.** The product must degrade
   gracefully mid-engagement, and needs a re-consent journey plus the annual
   renewal the ≤1-year fair-use validity forces.
3. **Two Data Fiduciaries in the chain, and the FIU is neither.** The client is
   the principal, the CA firm the fiduciary, PracticeSync the processor — but
   under the AA framework the **FIU** is accountable for purpose limitation, and
   the FIU cannot be either of them (see `05`). **Whoever the regulated FIU is,
   they are accountable for a purpose being served by two other parties.** That
   is the hardest thing to paper in a partnership structure, and it is a reason
   to be sceptical of the shell-FIU route on commercial grounds as well as
   regulatory ones.
4. **Professional confidentiality and DPDP are additive.** ICAI's duty and DPDP
   sit on top of each other; neither displaces the other, and confidentiality now
   has to be **documented and demonstrable** rather than merely professional.

## 8. The AI providers' terms, as read on 16 November 2026

Read from each provider's own pages through the owner's screenshots on 16-11-2026 (this container's egress to
those sites is refused, so the screenshots are the primary text here). Nothing below is a legal reading of
what the DPDP Act requires of us about it; that stays with counsel (POST-B-259, POST-B-266).

- **Google Gemini** reads photographed and scanned bills and statements. The key the API uses belongs to the
  Google AI Studio project "CAFlow". Until 16-11-2026 it was on the **free tier**, whose terms say Google uses
  the content submitted "to provide, improve, and develop Google products and services and machine learning
  technologies" and that "human reviewers may read, annotate, and process your API input and output". The
  owner moved the project to the **paid tier** the same day. The paid terms say Google "doesn't use your
  prompts (including associated system instructions, cached content, and files such as images, videos, or
  documents) or responses to improve our products", logs them "for a limited period of time, solely for
  detecting and preventing violations of the Prohibited Use Policy" and required legal disclosures, and that
  the data "may be stored transiently or cached in any country in which Google or its agents maintain
  facilities". Billing is **prepaid, Rs 500, auto-reload off**: when the credit is spent the service stops,
  which is the cap the owner asked for.
- **Groq** answers chat and reads PDFs with a text layer. The account is on Groq's **Free** plan (its paid
  Developer tier read "temporarily unavailable" that day). Its Data Controls page said Groq "may store inputs
  and outputs for up to 30 days, strictly for purposes of maintaining system reliability and compliance";
  the owner switched **Inference APIs Zero Data Retention ON** ("opt out of storing input and output data").
  The organisation-wide switch was left off; it also disables batch and fine-tuning, which the product does
  not use.
- **Both are outside India**, which the in-app notice already says before content is sent
  (`docs/design-record/ai.md`). A PAN or a GSTIN shape is still replaced before a chat request leaves;
  documents sent for reading go as they are.
- **Proven live the same night**: Settings > AI status answered for Groq in 316 ms and for Gemini in 1,723 ms
  at 02:09 IST, and the two usage rows were read in the production database.
