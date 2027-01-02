# Design record: GST: returns, e-invoice and e-way, ITC and the 2B reconciliation, late fees, HSN and UQC, registrations

Moved verbatim from `CLAUDE.md` on 10 October 2026 (the owner asked for the always-loaded file to be slimmed).
Nothing here was rewritten. Wherever the text says "this file" or "CLAUDE.md" it means the design record as a whole
(this directory plus `CLAUDE.md`). Each entry below is one block of the old file, in its original order, under the
section it came from. `CLAUDE.md` lists every entry's headline in its "Design record index".

## From CLAUDE.md section: Indian tax domain rules — never violate these

- **A CLIENT IS ONE LEGAL PERSON AND MAY HOLD SEVERAL GSTINs, and until
  migration 390 the return tables forbade it** (GST-20). CGST §25(1) requires
  registration in EVERY State or Union territory a taxable supply is made from,
  and §25(2)'s proviso allows a separate registration per place of business
  within one state — so a depot, a second office, a warehouse-state e-commerce
  registration are all the same legal person with several GSTINs and several
  sets of returns. `clients.gstin` held exactly one, and **both
  `gstr1_returns` and `gstr3b_returns` were `UNIQUE (client_id, period)`**, so a
  second registration could not have had its own June GSTR-1 whatever the code
  did; the CA's only route was a second fake "client" per GSTIN, which then
  splits the ACCOUNTING of one entity across two ledgers and breaks every
  client-scoped report. 390 narrows both keys to `(client_id, period, gstin)`.
  `domain/gst/registrations.py` is the authority.
  **`clients.gstin` IS NOT REPLACED and that is the part to read before
  "tidying" it.** It stays the PRIMARY and remains the only place the primary is
  stored; `client_gst_registrations` holds the ADDITIONAL ones ONLY, and
  `all_registrations` presents the union. The obvious alternative — move every
  registration into the table and leave `clients.gstin` as a cache — was
  rejected because a cache needs ONE write path and that column already has
  several (onboarding, the client edit screen, migration 073's seed), so it
  would drift the first time somebody edited a client and surface as a return
  filed under the wrong registration. **There is deliberately NO backfill**, for
  the same reason.
  **A GSTIN THE CLIENT DOES NOT HOLD IS REFUSED, NEVER DEFAULTED TO THE
  PRIMARY** — in the domain module and again as a 422 in
  `services/client_gst_registration_service.resolve` — because filing one
  registration's return under another's number is the exact failure this
  feature exists to prevent, and it is invisible until the portal rejects it or,
  worse, accepts it. The PRIMARY COMES FIRST in the list for the mirror-image
  reason: a screen opens on `[0]`, and that has to be the registration every
  existing document already carries.
  **The narrowed key made `_existing_return` load-bearing**: a save path still
  matching on (client, period) alone now finds the OTHER registration's return
  and revises it, silently replacing one state's figures with another's, so the
  GSTIN is a required parameter there with no default.
  ⚠️ **THE TWO `gstin` COLUMNS ARE NOT THE SAME SHAPE, and the difference
  decides whether narrowing constrains anything.** `gstr1_returns.gstin` is NOT
  NULL from migration 036; `gstr3b_returns.gstin` is NULLABLE, because 036's
  CREATE TABLE omitted it and **migration 234 added it as a bare `TEXT`** with
  nothing to back-fill from. Postgres treats NULLs as DISTINCT in a unique
  index, so `(client_id, period, gstin)` enforces NOTHING on a row saved
  without one — narrowing the key would have REMOVED what `UNIQUE (client_id,
  period)` gave those rows rather than refining it. 390 closes it twice: it
  **back-fills both tables' NULL gstin from `clients.gstin` BEFORE dropping the
  old constraint** (that constraint guarantees at most one row per (client,
  period), so the update cannot collide — and before 390 a client held exactly
  one registration, so `clients.gstin` IS what such a row was prepared under: a
  repair of 234's omission, not a guess), and keys both indexes on
  **`coalesce(gstin, '')`**, which is a no-op on `gstr1_returns` today and is
  written anyway because these two columns have already drifted apart once.
  **No `SET NOT NULL`**: merging applies this to production with no review step
  in front of it, and one unbackfillable row would abort the deploy and block
  every later migration behind it. **Migration 841 (17-12-2026, POST-B-314)
  then SET NOT NULL** once a read-only look at production found none of its 13
  GSTR-3B returns without a GSTIN; it back-fills once more and refuses in words
  before the ALTER, so the two columns are the same shape now.
  **`files_gstr1_and_3b` exists so no caller tests the type by name** — a
  composition dealer files CMP-08 and GSTR-4 under §10, an ISD files GSTR-6, a
  §51 deductor GSTR-7 and a §52 operator GSTR-8, and `OTHER_RETURN_FORMS` holds
  the sentence so the refusal names the form that registration actually owes
  rather than saying only that this one is unavailable. An SEZ unit, an SEZ
  developer and a casual taxable person DO file the ordinary pair. **A
  non-resident taxable person does not** (corrected 24-12-2026, POST-A-732: it
  was listed with them): CGST s.37(1) and s.39(1) leave one out, and rule 63
  gives it FORM GSTR-5. `NO_ANNUAL_RETURN` holds the five types s.44 and rule
  80(1) leave out of GSTR-9 (an ISD, a s.51 deductor, a s.52 operator, a casual
  and a non-resident taxable person), and the compliance calendar asks both
  sets: a type that files another return is given no GSTR-1, GSTR-3B or
  GSTR-9, a casual taxable person no GSTR-9, and the generation says so in its
  gaps. **`state_code` is DERIVED from the GSTIN's first two characters**, never
  taken from the caller (the column CHECKs `state_code = left(gstin, 2)`), and
  the prefix is taken rather than `gstin.state_code` for `place_of_supply`'s
  reason — the question is which state, not whether the check digit is right.
  **Closing is not deleting**: §29 cancellation sets `effective_to`, because the
  returns for every period the registration was live are still owed and the rows
  already filed under it are keyed on its GSTIN; `withdraw` is for a
  registration recorded in ERROR and is refused once any return exists under it.

- **FOUR RETURNS A REGULAR REGISTRATION NEVER FILES NOW HAVE A BUILDER, AND
  THREE OF THEM CHECK WHAT A CA RECORDS RATHER THAN COMPUTING IT** (GST-25,
  migrations 420-423). `files_gstr1_and_3b` has refused a composition dealer
  and an e-commerce operator the GSTR-1/3B screens since GST-20; the returns
  they owe instead are `domain/gst/composition.py` (CMP-08),
  `domain/gst/gstr8.py`, `domain/gst/gstr4_annual.py` and
  `domain/gst/gstr9c.py`. All four are prepare-only, `VERIFIED = False` with
  every rate and window `[S]` and pinned exactly (CMP-08's and GSTR-8's rates are read, both halves, since 1-1-2027: the
  last entry of this file; POST-A-732, POST-A-997), and transcribed from the
  GSTN offline utilities' own VBA under
  `docs/compliance/sources/gst-offline-utilities/`, which fixes the form and
  not the rate or the law. **CMP-08 is the one the books answer**
  (`gst_return_service.cmp08_statement`, `GET /api/gst-workspace/cmp08/compute`):
  row 1 is the quarter's WHOLE turnover, exempt included, from the
  `outward_turnover` GSTR-3B already reads, at the §10 rate and split CGST/SGST
  because §10(2)(c) bars an inter-State outward supply; row 2 is the posted
  reverse-charge bills; row 3 their sum; row 4 (interest) is the caller's
  figure and zero here. Which rate applies (1%, 5% or 6%; the restaurant limb
  is the least certain) is a fact about the dealer, so `composition_category`
  (migration 420, on `clients` and `client_gst_registrations`) is nullable with
  NO default and a missing one is REFUSED, while `clients.gst_registration_type`
  defaults to `regular` because every earlier client was filed as one. It is
  resolved QUARTERLY (Rule 62) whatever the QRMP field says.
  **GSTR-8** (`ecommerce_operator_supplies` and the Table 3.1 twin, 421),
  **GSTR-4 Annual Tables 4A-4D** (422) and **GSTR-9C** (three tables, 423) hold
  facts no ledger of the client carries, so a CA RECORDS them and the module
  VALIDATES, the utility's own posture: findings are reported beside the figures
  and the statement is not refused. CGST must equal SGST; tax is collected
  exactly when the net is positive; GSTR-8's rate band forks on July 2024
  (exactly 1% before, 0.5% to 1% from); a GSTR-4 row's place of supply is the
  filer's own State. GSTR-4's Table 5 is the one derived figure (four quarterly
  CMP-08s summed; a quarter that fails is named, never read as nil). GSTR-9C
  derives only a table's own total and plain subtractions, reads the declared
  side from the GSTR-9 already built, works out Tables 5P and 7E by the signs
  the stored FORM GSTR-9C prints (since 26-12-2026, POST-A-853; a figure the CA
  typed for either stands and a difference is said, and a row left blank is
  named), and never derives Table 14's expense heads or a multi-GSTIN apportionment. **Since 24-12-2026
  (POST-A-732) the declared side and the directions are the form's own**: 5Q
  is GSTR-9's 5N, which is 4N + 5M - 4G; 7F is 4N less 4G; 5R is Q - P and 7G
  is F - E; Tables 10 and 11 of GSTR-9, which both instructions also name,
  joined them on 26-12-2026; its two bindings to GSTR-9 (12E to Table 7J,
  9Q to Table 9's tax payable; they were 6O and 9d until 30-11-2026) are the form's own instructions, in the stored copy, and `THRESHOLD_TABLE` is display data that never
  places a client in a band. **Not built**: GSTR-7 (GSTR-8
  Tables 4/4.1 are built, in the next entry, and GSTR-6 since 29-12-2026, in the last), GSTR-4 Table 7 and the outward
  summary, the GSTR-9C Part B certification, and a due date for any of the four
  (`compliance_obligation_service._gst_obligations` takes no registration type,
  so a composition client still sees GSTR-1/3B/9 and none of these);
  `late_filing.late_fee` refuses all four forms. What is left is in
  `docs/open-items/`.

- **A GSTR-8 AMENDMENT IS RECORDED AGAINST THE EARLIER MONTH IT AMENDS AND
  CHECKED AS THE UTILITY CHECKS IT, AND IS NEVER NETTED AGAINST THAT MONTH'S
  ROW** (POST-A-056, migration 617). What was missing: 421 recorded Table 3
  and 3.1 for one month and named Tables 4 and 4.1, which revise a row an
  EARLIER month's statement declared, as not built, so a correction could only
  go in as a fresh row of the current month and declare a second supply.
  What the change does: two tables, `ecommerce_operator_supply_amendments`
  (Table 4, the utility's `tcsa`) and
  `ecommerce_operator_unregistered_supply_amendments` (4.1, `urda`), shaped
  from `ExportMod.bas.txt` (`ofp`, `ostin`, `opos`, `oeid`, then the revised
  figures in Table 3's own shape, `eid`, `grsval`, `supret`, and the filer's
  `flag`, kept as `add` / `delete`) and checked by what `ValidateMod.bas.txt`'s
  `validateAmend` and `validateUNRDA` say: the original month must be EARLIER
  than the statement's (a table CHECK and a 422, by return-period order and not
  by the raw string, which calls `062025` later than `012026`); Table 3's tax
  rules (CGST equals SGST, tax exactly when the net is positive, the exact-1% /
  band fork) are read against the ORIGINAL month, because the utility keys them
  on the amended row's own year and month; the place of supply, original and
  revised, is asked from FY 2025-26 on and is an error before it; amounts are
  not negative; and the unique index is the utility's duplicate key (original
  month + original supplier, with the original place of supply from FY 2025-26,
  read as a value when it is NULL). They are READ and recorded through the
  API's privileged client alone: no signed-in role holds any privilege on either
  table, not even `SELECT` (the twelve older return-workpaper tables keep it),
  so the screen's list, the GSTR-8 build and the upsert's own lookup read them
  with `privileged_for(db)`, naming the firm and the client, after the route has
  asserted the caller's access to the client. A first version read them on the
  caller's session, which every double accepted and production, with
  `USE_USER_JWT` on, would have refused with 42501, taking the Table 3 and 3.1
  rows of the same screen and statement down with it; found in review, and
  `tests/test_the_return_workpaper_tables_are_written_with_the_privileged_client_only.py`
  now holds every read of the two tables, in every module, to the privileged
  client and its refusing double refuses a read of them as the database does.
  Neither joins the list of tables a signed-in session reaches
  outside the matrix, and each carries the two row guards every new client
  table carries. `compute_gstr8` returns counts, a finding list naming the
  original supplier, and a server sentence, and NEVER a total: the figures an
  amended month filed live on the portal, so the change an amendment makes to
  the tax payable is the portal's to work out and the statement says so beside
  the rows. NOT modelled, each named in the module header: how far back an
  amendment may go (the utility restricts the original year to a list read from
  a worksheet range its VBA text does not carry, so no limit is asserted); what
  "Add" and "Delete" do at the portal; the utility's supplier-is-not-the-collector
  and same-State checks and its Enrolment ID shape (`ES_ID_REGEX`), none of
  which Table 3 or 3.1 applies either; and a JSON file for the portal, which no
  GSTR-8 table has. Verified by
  `tests/test_a_gstr_8_amendment_is_recorded_against_the_month_it_amends.py` (a
  source pin to the committed utility, the rule over return-period order, each
  check against the original month, the doors, the statement) and
  `tests/test_617_..._pg.py` (the CHECKs, the unique index with its NULL, the
  absence of any signed-in privilege, the policies and the rollback).

- **A PLACE OF SUPPLY HAS FOUR SOURCES AND ONE RESOLVER**, and the invoice
  declares the field TWICE. `domain/gst/place_of_supply.recipient_place_of_supply`
  is the chain — what the caller stated (CGST Rule 46(n) makes it the
  document's own particular), then the customer's recorded state, then the
  first two characters of the customer's GSTIN (CGST §25), then the SUPPLIER's
  own state (IGST §12(2)(b)(ii), the unregistered walk-in, and it must be last)
  — and `("", "unknown")` where even that is absent, because `clients.gstin` is
  nullable. **The GSTIN branch takes the PREFIX, not `gstin.state_code`**: the
  question is which state, not whether the registration number is well-formed,
  and falling through on a bad check digit would silently turn an inter-state
  supply intra-state. `SalesInvoiceIn` carries BOTH `supply_state_code` and
  `place_of_supply`; until SALES-31 the real create path read only the first
  while the mock branch read both, so a caller filling in the second had it
  honoured under test and discarded in production. Both are validated against
  the state list now (as `ReceiptIn.place_of_supply` has been since GST-15),
  the edit path too, and a request whose two disagree is refused rather than
  silently resolved one way.
  **WHICH GST A DOCUMENT BEARS IS NEVER PICKED ON A STATE NOBODY RECORDED**
  (POST-A-998, 1-1-2027, the owner's rule "never assume anything"). Until then a
  missing State fell to "intra-State", and the two credit notes, the two debit
  notes, the quotation, the orders and the challan each had a box, "Inter-State",
  that started unticked and was saved as the answer, so a note to a customer in
  another State took CGST and SGST on nobody's word; a sales credit note against
  no invoice ignored even the tick. `services/tax_heads_service` is the one rule
  for every document but the invoice itself, and `GET /api/tax-heads` is the same
  function for the screens (`lib/gst/useTaxHeads`, `components/gst/TaxHeadsChoice`):
  the document a note corrects (CGST s.34), then what the person said, then the two
  States, with IGST s.7(2) and (4) before them for a supplier recorded as a
  non-resident who has no GSTIN here. Where none answers, a document that carries
  tax is REFUSED in the words of whose State to record, and one with no tax is saved.
  A screen sends only what a person said, never the answer it was shown. An edit
  that would change the heads without sending the lines is refused, because the tax
  on every line follows them; an issued note is asked nothing.
  **The fourth source of the chain above reaches only a customer with NO address on
  record**: IGST s.10(1)(ca) (goods) and s.12(2)(b)(ii) (services) say so in terms,
  and a customer with an address and no State was given it. That one is asked for
  now (`SOURCE_ADDRESS_WITHOUT_A_STATE`), on the sales invoice too.
  **A delivery challan is asked even where it carries no tax** (`movement`): goods
  sent for job work across a State border need an e-way bill whatever they are worth
  (CGST Rule 138(1), third proviso) and the challan must print the place (Rule
  55(1)(viii)). A consignee's GSTIN and a party in different States is no answer
  either; the person says which.
  A recurring bill's own "Inter-state" box was read by nothing and is gone; a
  recurring invoice's is now worded as what it does, IGST even inside one State.
  **Three more are asked because no register can answer them** (2-1-2027,
  `components/gst/WhichGst`): who a bank line was paid to, who bought a fixed asset,
  and where goods lost or written off were bought when they are on no bill recorded
  here. Each request takes yes, no or nothing said, and a tax with nothing said is
  refused; a line of a stock count keeps "not said" (migration 1020) and is not
  posted until it is, where its old "no" was the column's default. A bulk pass in
  Bank entries asks per line that carries tax.

- **WHAT KIND OF SUPPLY AN INVOICE IS HAS ONE AUTHORITY, AND THE E-INVOICE
  RECORD MAY NOT CONTRADICT IT** (SALES-19). `domain/gst/treatment.
  treatment_for_invoice` derives the treatment — regular, export or SEZ, with
  or without payment, deemed export — from the invoice's own `supply_type` and
  `invoice_type`, the pair GSTR-1 is actually built from, reading the EXPORT
  ROUTE off the tax actually charged (IGST §16(3): (b) on payment of IGST,
  refunded under §54, against (a) under an LUT or bond with nothing charged —
  Table 6A's `exp_typ` turns on exactly that, and asking for the wrong one asks
  for the wrong refund under the wrong rule). `einvoice_records.gst_treatment`
  is a SECOND record of the same fact, captured when a CA prepares an IRN, and
  `POST /api/einvoice/records` stored whatever was sent while the picker seeded
  itself `"regular"` and was never told what the invoice said — so a record
  could contradict its own invoice and the compliance panel rendered both
  labels at once. `treatment_for_record` is the rule and the door **422s a
  disagreement rather than resolving it**: taking the caller's value keeps the
  wrong export route on the document a human keys the IRP from, and taking the
  derived value silently discards what somebody just chose on a screen that
  offered them the choice — `SalesInvoiceIn`'s shape where the two state fields
  disagree. **A record naming no invoice this product holds is NOT refused**:
  `sales_invoice_id` is optional (a record may be prepared for an invoice
  raised elsewhere), so there is nothing to reconcile and refusing would make
  the link mandatory by accident. The picker is READ-ONLY where the server
  decided one, because a screen must never invite a CA to type something the
  server will refuse — the `attachmentsReadOnly` discipline.
  **THE GSTR-3B ROW FOLLOWS THE GSTR-1 TABLE** (POST-A-732, 24-12-2026). GSTR-1's table is chosen by
  `classifier.classify_transaction` from the supply type, the invoice type and the place of supply; the row of
  GSTR-3B Table 3.1 was chosen from the supply type alone, so a deemed export also marked zero-rated went to 3.1(b)
  (and, inside the State, lost its central and State tax from the return) and an SEZ supply or an export left at
  "Taxable" went to 3.1(a). GSTN's GSTR-3B FAQs give 3.1(a) Table 6C and 3.1(b) Tables 6A and 6B, and
  `gst_return_service._supply_type_on_the_gstr3b` now maps every document and note by that list, in the classifier's
  own order. A deemed export is NOT zero-rated (IGST s.16(1) names an export and an SEZ supply only), so
  `ZERO_RATED_CATEGORIES` no longer holds it. One document is not moved: typed "Taxable" and carrying central tax,
  State tax or cess, it stays in 3.1(a), because the zero-rated row declares a value and integrated tax only.
  `tests/test_the_gstr3b_row_of_a_document_follows_its_gstr1_table.py` compares every combination with the classifier.

- **WHICH SUPPLIES MUST CARRY AN IRN IS `domain/gst/irn_scope.py`, AND THE RULE
  HAS TWO INDEPENDENT LIMBS** (SALES-18). `apps/web/lib/invoices/compliance.
  irnEligibility` was the ONLY implementation of CGST Rule 48(4)'s scope test
  in the repository — the same defect SALES-17 was, a statutory rule with no
  Python twin and no parity vector, which is exactly how the e-way threshold
  came to be measured on the pre-GST taxable value and stay that way. The
  rule moved here, and the browser kept a pinned copy until POST-A-998 (2-1-2027):
  that copy knew no turnover, so it told every client an IRN was required. Now the
  browser holds none and says the answer is unread where none came; the recorded
  cases are `apps/api/tests/fixtures/irn-vectors.json`.
  **"NOT KNOWN" IS ITS OWN ANSWER** (POST-A-998). An unrecorded turnover, a
  document with no date, a customer's GSTIN that is not well formed and, for a
  self-invoice, a supplier whose residence is not recorded (RCMDOM or RCMIMP) each
  used to take the strict reading, "required", with a note. Each is now "not_known"
  and says what to record, and nothing is asked where the answer cannot change it
  (a mistyped GSTIN of a client below the threshold). It warns and never blocks
  preparing a record; only the self-invoice's type refuses, because the record
  carries it.
  **THE PERSON LIMB AND THE SUPPLY LIMB ARE FACTS ABOUT DIFFERENT THINGS** —
  aggregate turnover above the notified threshold, and a supply to a
  REGISTERED person or an export or an SEZ — so they are computed separately
  and ANDed once. The supply limb BLOCKS (an IRN record for a B2C invoice is
  meaningless and the IRP rejects it) and is asked FIRST and short-circuits;
  the person limb only WARNS, because refusing on a figure nobody has recorded
  would stop the CA doing the one thing the screen is for.
  **THE PERSON LIMB IS A RATCHET AND THAT IS THE EASY THING TO GET WRONG.**
  Notification 78/2020 — the HSN digit rule in `hsn_digits.py` — reads on the
  turnover "in the PRECEDING Financial Year", so a client who shrinks falls
  back a band. Rule 48(4) reads on "ANY PRECEDING FINANCIAL YEAR FROM 2017-18
  ONWARDS", so e-invoicing LATCHES: a client who crossed ₹20 crore in FY
  2022-23 and has turned over ₹4 crore since is still inside it.
  `client_gst_turnover_service.highest_turnover_within_rule_48_4` takes the
  MAXIMUM across `qualifying_financial_years`, and reusing the preceding-year
  hop would let them out. **That limb is the half the browser cannot answer at
  all** — CGST §2(6) turnover is PAN-level and all-India (migration 401) and
  no screen holds it — which is why the answer is SERVED as `irn_assessment`
  on `GET /api/sales-invoices/{id}` rather than left mirrored; the panel used
  to decline the whole limb with a fixed sentence on every invoice.
  **THE THRESHOLD FORKED SIX TIMES and the INVOICE'S OWN DATE decides**
  (₹500cr → ₹100cr → ₹50cr → ₹20cr → ₹10cr → ₹5cr), the fork shape again — a
  2021 invoice keeps ₹50 crore for ever. **An ABSENT date is NOT a
  pre-commencement date**: both would answer "no threshold" if they shared a
  branch, so an undated invoice would read as owing no IRN; it takes the
  STRICTEST threshold and says so. **Registration has THREE states** and a
  malformed GSTIN is read as B2B and NAMED (`rcm_documents`' shape) — reading
  it as unregistered takes the invoice out of the rule, and **Rule 48(5) makes
  an invoice this sub-rule reaches, issued without an IRN, not an invoice at
  all**, so the recipient's credit goes with it. That asymmetry is why every
  unknown here resolves strict and flagged, and why there is deliberately no
  `undetermined` verdict (`eway.assess` has one because Rule 138(14) can flip
  its answer either way; nothing here can). The treatment is TAKEN from
  `domain/gst/treatment`, never re-derived, and the GSTIN test is SHAPE ONLY —
  a checksum would put the two implementations in disagreement on a
  transposition, which says nothing about who the customer is. The first
  proviso's EXEMPTED CLASSES are named on every "required" answer and on no
  other (an exemption can only REMOVE a requirement), with the SEZ trap stated:
  an SEZ **unit** is exempt as the SUPPLIER while a supply **to** an SEZ is in
  scope. ⚠️ Every threshold and date is `[S]`-graded, `VERIFIED` is False and
  each is pinned exactly by
  `tests/test_which_supplies_must_carry_an_irn.py`. Prepare-only: it decides
  eligibility and reaches no portal.

- **AND WHAT THE PORTAL WOULD ACCEPT IS A SECOND AUTHORITY, STRICTER THAN THE
  ACT** (GST-32). Rule 48(4) says WHICH supplies need an IRN; the IRP is
  software with its own published acceptance rules, and a document that
  satisfies the Act and fails them comes back as an error code with nothing a
  CA can act on. `domain/gst/irp_validations.py` is that second authority.
  **THE ONE THAT PROVES IT IS THE DOCUMENT NUMBER AND IT IS LIVE.** Rule 46(b)
  allows hyphen, slash, letters and numerals in any combination; the IRP's
  `Document_Num` expression is `^([a-zA-Z1-9]{1}[a-zA-Z0-9/-]{0,15})$` and its
  FIRST character class is not its second — a letter or a digit **1-9**, never
  `0`, `-` or `/`. So `0001` is a lawful invoice number the portal refuses, and
  `sales_numbering_service.suggest` hands exactly that to a firm with an empty
  prefix and the FY switched off. **IT REPORTS AND NEVER REFUSES**:
  `invoice_series` is untouched and still refuses against the Act at every
  door, because a client below the threshold may number their invoices `0001`
  for ever. **Asked only where the SUPPLY limb is in scope** — `irn_scope`'s
  own short-circuit — since a B2C invoice never reaches an IRP; the turnover
  limb is deliberately not a gate, because a client about to cross it wants
  the series fixed before they do. Served as `irn_assessment.irp_findings` and
  rendered by `CompliancePanel`, with **no browser mirror**: whether a portal
  accepts a value is a fact about the portal.
  **GST-32 REFUSED THE PAYLOAD UNTIL THE PORTAL'S OWN TOOLS WERE READ** — a
  wrong field NAME fails visibly at the portal while a misremembered field
  MEANING generates a real document with wrong figures. Since POST-B-115 the
  file is built in `domain/gst/irp_upload_file`; this module still checks VALUES
  in named fields, one invoice at a time. Four things are NAMED as not held
  (`irp_validations.NOT_HELD`, pinned at four), each with its own reason: the
  HSN master behind error 2176, `IsServc` against the HSN class (refused on
  the MASTER and not on the flag: migration 411 gave the line an `is_service`
  and `goods_unit_finding` now asks the goods-only quantity and UQC rule), the
  payload's own field expressions, and the arithmetic the IRP recomputes.
  **`VERIFIED` is True here and it is a claim about PROVENANCE** — every
  expression is transcribed character for character from
  `docs/compliance/sources/e-invoice/`, fetched by hand on 18-09-2026, and a
  test asserts each against that file. Two rules that look like one another are
  pinned APART: Sr. 10.3's transport document number admits a leading `0` and
  caps no length, and harmonising it is the tempting mistake.

- **A LINE SAYS GOODS OR SERVICES, THE CODE USUALLY ANSWERS, AND THE COLUMN IS
  THE OVERRIDE** (migration 411). `models/invoices.InvoiceLineIn.is_service`
  was declared, validated and DROPPED: `client_sales_invoice_lines` had no such
  column, so a caller set it and the INSERT never mentioned it. It matters
  because the e-invoice portal makes **quantity and UQC mandatory for GOODS and
  optional for services**, and CGST Rule 46(i) asks for them on goods — so
  without it a service line with no unit and a goods line missing one were the
  same row and `irp_validations` could not ask at all.
  **`domain/gst/goods_or_services.py` IS THE RULE AND IT HAD NO PYTHON TWIN.**
  A Service Accounting Code is Chapter **99** of the tariff and the HSN of goods
  runs Chapters 1-98, so a well-formed code answers by itself —
  `apps/web/lib/invoices/compliance.isServiceCode` has done exactly that since
  the e-way split was built, as the ONLY implementation in the repository, the
  same defect SALES-17 and SALES-18 were. `tests/fixtures/goods_or_services.json`
  pins the two, from the Python side.
  **THE RECORDED VALUE WINS, THEN THE CODE, THEN `None`** — the
  `place_of_supply` chain shape. The reverse order would make the column
  unwritable in practice, since every line carrying an HSN would ignore it; and
  reading the COLUMN alone (which the router did for one commit, and a negative
  control caught) reports "nobody said" against a line whose own code reads
  `998313`. The browser folds the third state into `false` and that is right
  for ITS caller — the e-way split counts unclassified lines on the HSN being
  absent — so the fixture records the difference rather than bending either
  side.
  **NULLABLE, NO DEFAULT, NO BACKFILL, and the model default moved from `False`
  to `None`.** Migration 392's sibling columns ARE `NOT NULL DEFAULT false` and
  that is not an inconsistency: those tables were new, so every row in them was
  written by a door that sets the value, while every row already in
  `client_sales_invoice_lines` predates the column — `false` there would assert
  that every line ever raised was goods. `PurchaseBillLineIn` keeps its `False`
  default for the same reason in reverse. **Nothing computes money from it**: a
  test asserts `domain/sales/line_tax` and `gstr1_builder` never mention it,
  because goods-or-services changes the PLACE OF SUPPLY rules (IGST §§10-13),
  which is a question about the transaction and not a label on a line.

- **A NIL ON A GSTR-3B SAYS WHICH KIND OF NIL IT IS.** Some rows of this
  product's GSTR-3B are nil because nothing here can DERIVE them, and on a
  filed return that is indistinguishable from a client who had none: until 29-12-2026 **4(A)(4)** (an Input Service
  Distributor's credit, POST-B-102, the last entry of this file), and until 27-12-2026 **3.1.1(i) and 3.1.1(ii)** (§9(5) e-commerce), which
  each invoice now says for itself (POST-B-094, further down this file).
  **Table 5 and 4(D)(2) left that list on 23-12-2026** (POST-A-059, POST-A-064)
  and are named only when something is missing from them (the entry after this one
  says how). Each carried its reason in a source
  COMMENT beside the literal zero, which is the right place for the next
  programmer and no place at all for the CA about to file. `_undeclarable_rows`
  in `services/gst_return_service.py` is the one list and it CALLS
  `_table_4a_gaps` rather than restating it, so the 4(A) rows keep one
  definition. **`table_4a_gaps` itself was served since GST-24 and rendered by
  nothing**, so even the ISD sentence reached nobody. No figure changes — what
  an underivable row needs is a document this product does not model, not a
  number from memory — and a test asserts no reason states a rate or an amount.
  **BOTH GSTR-3B SCREENS RENDER IT, FROM ONE COMPONENT** (GST-22).
  `components/gst/Gstr3bFindings.tsx` carries this panel, Table 5.1 and the
  bank-line note; the per-client tab spelled all three out inline and
  `computeGSTR3B` dropped the four keys on the way through, so the FIRM-LEVEL
  screen showed none of them and the two disagreed about how much of the return
  they show. Three older guards had that page's PATH written into them and
  failed on a move that did not break their rule — `scripts/panelSource.ts`
  resolves a panel by a phrase only it contains and asserts there is exactly
  one, which is the same rule stated once instead of three times.

- **TABLE 5 IS WHAT A 0% PURCHASE LINE SAYS OF ITSELF, AND 4(D)(2) IS WHAT THE
  GSTR-2B SAYS** (POST-A-059, POST-A-064, migration 859). `untaxed_kind` on a
  bill's line takes one of four answers and only where the line charges no GST;
  `domain/gst/inward_untaxed.py` puts each in the form's two rows and
  `services/inward_untaxed_service.py` reads the period's lines. NULL is "not
  said": it is named with its bill and value and is in no row, never guessed
  from the HSN, because the same rice is exempt from one supplier and a
  composition supply from another. A RECEIVED bill takes the answer, because the
  return is what asks for it and it moves no amount; the edit is audited and the
  filed-return lock still refuses it. A purchase return takes back its own
  bill's kind where the bill has only one. A cell that goes below nil is left nil
  and named: no text read says whether the portal takes a negative there.
  4(D)(2) reads EVERY 2B row, not the rows the credit was matched from, or it
  would always be nil; an amended document is left out and named, because the
  file gives it whole and the row takes the difference.

- **GSTR-3B TABLE 4(A) HAS FIVE ROWS, AN IMPORT OF SERVICES OWNS ONE OF THEM,
  AND TWO ARE STRUCTURALLY NIL** (GST-24). `itc_avl_rows` emits all five in the
  GSTN utility's order and used to put the WHOLE reverse-charge credit on
  4(A)(3) ISRC — the DOMESTIC §9(3)/(4) line. An import of services is
  reverse-charged too (Notification 10/2017-IT(R) entry 1), so on the books it
  is indistinguishable from a GTA or advocate bill, and it went out on the
  wrong line. IGST §2(11) defines it — supplier outside India, recipient in
  India — and the only fact separating them is
  `vendors.residential_status`, read through
  `domain/tds/residency.is_non_resident` rather than compared as a string,
  because **NULL is a real third state and must not move a figure**: an
  unclassified vendor stays exactly where every vendor already is.
  **The split touches the ROW and nothing else** — the 3.1(d) liability, the
  4(A) total, 4(C) and the challan are pinned unchanged by a parametrised
  test, because `imps_*` is a SUBSET of `rcm_*` accumulated inside the same
  branch and never added to it. **The two capped rows are capped IN ORDER**:
  IMPS takes the ceiling first and ISRC takes what is left, since capping each
  independently against the same ceiling lets them together exceed it and file
  a 4(A) that does not reconcile with its own 4(C). **4(A)(4) ISD stayed nil and NAMED why**
  (`table_4a_gaps`) until an ISD invoice was modelled (POST-B-102); it is named now
  only where credit is on its way and not in this month. A nil meaning "we cannot
  see it" is not a nil meaning "there was none". **4(A)(1) IMPG left that list
  on 2026-09-14** — migration 389 gave the Bill of Entry a document, see the
  PUR-18 bullet above — and it is still not a reverse-charge row: the tax is
  collected at customs, not self-assessed, so it never touches 3.1(d).
  **A reverse-charge bill from a supplier whose residence nobody recorded is NAMED on the return** (POST-A-998, 2-1-2027), because whether its credit
  belongs on 4(A)(2) or 4(A)(3) turns on it (IGST section 2(11)); the totals do not, so the return is built and the supplier is asked about.
  **Each row is GROSS of tax blocked under s.17(5), the import row included
  since 24-12-2026 (POST-A-732).** Circular 170/02/2022-GST, paragraph 4.3(A):
  "Total ITC (eligible as well as ineligible) is being auto-populated from
  statement in FORM GSTR-2B in different fields of Table 4A", and (B) takes the
  s.17(5) part out in Table 4(B)(1). The two reverse-charge rows always were
  (their heads are the whole tax); the blocked part of a bill of entry's tax
  used to fall into row 4(A)(5), so 4(A)(1) was short of the portal's figure
  by exactly that tax while the totals of 4(A), 4(B) and 4(C) were right.

- **A BANK LINE THE CA MARKED AS CARRYING GST IS A DOCUMENT, AND THE
  DOCUMENT IS THE TRANSACTION** (BANK-24). The posting drawer has always let a
  CA say "there is 18% GST inside this ₹590", and `bank_posting_service` then
  posts a real Dr GST Input leg (CGST §16 — a bank charge is an input service
  received in the course or furtherance of business). GSTR-3B is built from
  DOCUMENTS, and a bank line is not a purchase bill, so the credit the CA
  declared never reached Table 4(A) — while `_gl_gst_movements` DOES read the
  GST Input account, so the same rupees came back as an unexplained
  books-vs-ledger ITC difference every month, on a return about to be filed.
  Money IN was the same defect and worse: `build_inclusive_lines(is_credit=
  True)` credits GST Output, so an outward supply's liability sat in the ledger
  and no return declared it. Migration 382 records the rate that was POSTED on
  `bank_transactions` — `draft_gst_rate_bps` (322) cannot serve, because the
  caller may override it and a line posted with no draft carries NULL — and
  **that is what keeps the reconciliation's two sides independently derived**:
  reading the tax back out of `journal_lines` would make this slice compare the
  ledger with itself, the same reason Table 4(B) is built from documents.
  `domain/gst/bank_charge_gst.py` is the rule; the inward side goes to
  **4(A)(5) "All other ITC"** (not 4(A)(3) — the bank charges the tax and pays
  it over, and the reverse-charge row would also create a 3.1(d) liability that
  does not exist) and the outward side to **3.1(a)** through the one
  `_outward_transactions` Rule 43's turnover also reads. Three refusals are
  deliberate: **a recorded ZERO declares nothing** (it posts identically to an
  unmarked line, so nothing says whether a receipt is nil-rated, exempt,
  outside the levy — or not a supply at all), **never Table 3.2** (no recipient
  state, no recipient class; the `SalesTransaction` defaults keep it out by
  construction — do not helpfully fill them in), and **no §17(5) split**. What
  cannot be computed is NAMED on every answer that carries one: §16(2)(aa)
  wants a supplier document a bank line does not hold, and an outward supply
  with no tax invoice will not be in the GSTR-1 the portal compares this return
  against (Rule 46). **No GSTIN is invented** — the finding's own suggested fix
  would have put one on a bank table so the 2B match passed, which is claiming
  a document exists.

- **THE ANNUAL RETURN CONSOLIDATES THE YEAR'S OWN RETURNS, AND NOTHING ADDED
  THEM UP** (GST-10). CGST §44 with Rule 80(1): GSTR-9 consolidates the
  financial year's GSTR-1 and GSTR-3B, and it cannot be filed until every one
  of them is furnished (GSTN's GSTR-9 FAQs); the portal auto-populates from them. The GSTR-9 tab loaded a
  saved draft and **nothing created one** — every figure was already in the
  product and nothing totalled them. `domain/gst/gstr9_builder.py` is the
  authority for Tables 4 to 14, 17 and 19 (its document rows and Tables 10 and 11
  are `gstr9_outward.py`, the entry after this one); `services/gstr9_service.py`
  fetches; `GET /api/gst-workspace/gstr9/compute` serves; the screen decides
  nothing, saves nothing and files nothing.
  **IT READS `payload_json`, NOT `gstr3b_returns`' OWN PER-HEAD PAISE COLUMNS.**
  Migration 036 declared them and **`save_gstr3b` has never written one** — it
  stores `tax_liability_paise`, `itc_claimed_paise`, `net_tax_paise`,
  `rcm_cash_paise`, `cash_payable_paise` and the two JSON blobs, and every other
  column keeps its `DEFAULT 0`. Reading them would give a confident nil for
  every month of every client, which is the worst possible answer on an annual
  return. Twenty-four header rows and their payloads for a year — proportional
  to the ANSWER.
  **A STORED RUPEE FIGURE COMES BACK THROUGH `Decimal(str(v))`, NEVER
  `int(v * 100)`.** GSTR-1's payload is 2-decimal rupees and GSTR-3B's is whole
  rupees, and in binary floating point `0.29 * 100` is 28.999999999999996 — a
  paisa lost, on some values only, twelve months over, on a return that has to
  foot. That is not a precision loss overall: the annual return consolidates
  what was DECLARED, and what was declared was those rupees.
  **TABLE 4(A)'s FIVE ROWS ARE TABLE 6's ROWS.** GST-24 split imports of
  services out of the domestic reverse-charge line and PUR-18 gave imports of
  goods a document, so IMPG→6E, IMPS→6F, ISRC→6C+6D and OTH→6B are already told
  apart in the return being consolidated; there is nothing to apportion. And
  the `b2b` section carries Tables **4B, 4D, 4E and 5B** at once, told apart
  only by `inv_typ` — a test reads `gstr1_builder._INV_TYP` so a value added
  there without a home here fails rather than falling into 4B and declaring a
  deemed export as an ordinary B2B supply.
  **TABLE 7 IS THE ONE GSTR-3B CANNOT ANSWER.** Its Table 4(B) has two boxes,
  permanent and reclaimable, and Rules 38, 42, 43 and §17(5) share one;
  `itc_reversal_register` records the statutory GROUND (migration 362), which
  is exactly what Table 7 asks for. A ground with no row is NAMED and kept OUT
  of the total rather than folded into "other reversals". **The year is
  selected by `period`, the register's own MMYYYY of the GSTR-3B the row was
  declared in** — there is no reversal DATE column, and §44 with Rule 80(1)
  consolidates the returns FURNISHED for the year, so the period is the right
  key as well as the only one. `.in_` over the twelve named periods and never
  a range: MMYYYY is TEXT, so `'042025' > '032026'` and a `gte`/`lte` would
  drop the first nine months of every year and keep three belonging to the
  next. The first draft filtered on an invented `reversal_date` and the mock
  suite agreed, because the FIXTURE invented it too — which is why that test
  module now asserts every fixture key against the production snapshot.
  **A NIL ON AN ANNUAL RETURN DECLARES THAT NOTHING WAS OWED, so a row nobody
  can derive carries a NOTE and renders as a dash.** Six are refused and named:
  Table **6B's three-way split** (inputs / capital goods / input services — no
  column records it and it is a judgement about USE; the TOTAL is derived, only
  the apportionment is not), **6C against 6D** (recorded on
  `vendors.gst_registration_status` but not carried by the monthly 3B being
  consolidated), **TRAN-I and
  TRAN-II**, and **8C** (a fact about the NEXT year's returns).
  **8A IS THE YEAR'S TWELVE STORED TOTALS** (POST-A-063, migration 859): adding
  up a year of `gstr2a_records` is a read proportional to transaction volume for
  a four-number answer, so a reconciliation keeps its file's Table 3 on the
  header, the credit and its credit notes APART. The form says "table 3 thereof"
  and does not say whether the notes come off, so the row takes them off and its
  note gives both. A year before FY 2023-24 was filled from GSTR-2A and is never
  filled from 2B; a month with no total is named and leaves the row empty,
  because eleven months under the name of a year is a wrong figure; a month
  outside the registration's own life is not missing. **A month FILED
  but whose payload this product never held** is named too: its tax is in the
  3B row and its Table 4 breakdown is not.
  **Tables 15, 16 and 18 are built since 28-12-2026** (POST-B-098, the entry at the end of this file; none was when this was written) —
  §47(2)'s ANNUAL-return fee is not held in `domain/gst/late_filing.py` — a
  different figure from the monthly ladder that module now carries — so Table
  19 must not invent one. Its guard used to assert `LATE_FEE_RATES == {}`,
  which was a spelling and broke the day the monthly figures were written in;
  it asks for a `gstr9` fee and requires a refusal. ⚠️ The FORM's own numbering and row labels
  are `[S]`, written from knowledge because every `.gov.in` is refused at this
  environment's proxy; the FIGURES are not affected, each being a total of
  figures this product computed and the CA filed.
  **THAT LAST SENTENCE WAS WRONG IN FOUR PLACES, FOUND WHEN THE FORM'S TEXTS WERE READ** (POST-A-732, 24-12-2026; no migration;
  the texts are Notifications 12/2024 and 13/2025-Central Tax, GSTN's GSTR-9 offline utility, manual and FAQs, and its advisory
  of 9 December 2024). **5N** is the form's "(4N + 5M - 4G above)" and was 5M + 4H, which left the reverse-charge inward
  supplies of 4G in the turnover and ignored the notes of 4I and 4J. **6B leaves a reclaim out in EVERY year**, because the
  earlier form's 6H is "other than B above" and its 8B is 6B + 6H: a year before 2024-25 kept the reclaim in 6B and showed it
  in 6H, so 8B counted it twice. **6J** is "I - A2" and was A2 less I. **8G** is entered by the taxpayer and is not filled by
  the portal. The pre-condition ("cannot file ... without filing Form GSTR-1 and Form GSTR-3B for all applicable periods") is
  GSTN's FAQ and not Rule 80(1). What still rests on no stored text is named in
  `docs/compliance/no-assumption-sweep/sentences-gst.md`: the base form's wording for 7J, 8D and 8G.
  **TABLE 9 IS EACH MONTH'S PAYMENT TABLE ADDED UP, WHERE EVERY MONTH KEPT ONE** (POST-A-630, 22-12-2026; no migration). The monthly set-off worked out
  which credit paid which head and kept only totals. `GSTR3BResult.credit_applied` keeps it, the working carries `payment_by_head` (payable, through each
  credit, cash), the save already stores the working, and `gstr9_builder._payment_by_head` adds the kept months into the form's own columns after the four
  totals GSTR-9C reads. **One month kept without it and the year shows no split**: the months are named, and re-saving each brings it in, because a year's
  split with a month missing foots to nothing. A month with no return kept at all is not one of them; it has its own gap. The filing walk-through shows
  the portal's downloads, its twelve tiles in the manual's order with the saved draft's own totals (words where the draft holds none), and the offline utility's steps as
  its macros take them; tests hold all three to the stored manual and macros.
- **A SUPPLY SITS ON GSTR-9'S OWN ROW, AN AMENDMENT COUNTS BY WHAT IT CHANGED, AND THE NEXT YEAR'S RETURNS FILL TABLES 10 AND 11**
  (POST-A-853 and POST-A-897, 26-12-2026; no migration). `domain/gst/gstr9_outward.py` is the one place, pure, with the form's words in its header (74/2018,
  79/2020, 12/2024, 13/2025 and 05/2026-Central Tax, all stored). **What was wrong, found by reading the rows one by one:** an amendment made during the
  year (GSTR-1 Tables 9A, 9C and 10) was on no row and was not mentioned, so 4N and 5N were short or long by it in silence; a supply on which the CUSTOMER
  pays the tax was in 4B and belongs in 5C; a note on a supply to a consumer was in 4I or 4J and 4A is "net of credit notes or debit notes"; a note on an
  export or SEZ supply without payment, or on reverse charge, was in 4I and belongs in 5H; and an earlier year's document declared late was in this
  year's Table 4, against instruction 2A. No client of this product had filed one.
  **AN AMENDMENT IS ITS DIFFERENCE**, head by head, from the entry as it last stood: what rose on 4K (5J, 10), what fell on 4L (5K, 11). It re-declares the whole
  entry and the original is already on its own row, so the full figure would count the supply twice. One whose original is not held is NAMED and not
  counted. How the portal itself fills those rows is in no stored text; the difference is what makes 5N "the sum of all the supplies (with
  additional supplies and amendments)".
  **WHOSE YEAR**: an invoice's is its own date's; a note's is its INVOICE's, which a GSTR-1 no longer says. `gstr9_service._note_links` asks the database
  only for the notes whose invoice is of an earlier year, and for those that name none, so it never reads a year of notes. **Table 5 has a value column
  and no tax**, as GSTN's utility writes it.
  **TABLES 10 AND 11** read the next year's April to October GSTR-1s filed up to 30 November (September before FY 2021-22). A month not filed yet is
  said on the row; one recorded here after that day is asked when it was filed. Tables 12, 13 and what was paid of Table 14 are the CA's figures.
  **4G1 and 5C1** (FY 2023-24 on) come from the year's Tables 15 and 14(b) since 27-12-2026 (POST-B-094).
  **A QUARTERLY FILER'S YEAR IS FOUR RETURNS.** Its quarter is kept under the first month, and the other two were called outstanding, so its annual
  return could never be complete or saved; nor could a year in which the registration began or ended. `MonthlyReturn.not_due` says which months owe none.
  `tests/test_gstr9_puts_each_supply_on_the_forms_own_row.py`.
  **AND GSTR-1 TABLE 7 IS NET OF NOTES** (POST-A-898, the same day). The form heads it "Net of debit notes and credit notes" and its instruction says a
  negative value can be mentioned. An intra-State consumer's note was left out of the file and the CA told to reduce the figure by hand; an inter-State
  one on an invoice within the limit went to 9B as a note on a large one. A note follows its INVOICE: 9B only where that invoice is inter-State and above
  the limit of its own date (`gst_return_service._adjusts_a_table_5_invoice`), Table 7 otherwise; one that names no invoice stays in 9B and is said. A
  month filed before this whose stored file is higher shows as changed in Table 7, which is what was declared.
  `tests/test_a_consumers_note_is_netted_in_gstr1_table_7.py`.
- **A RETURN PERIOD IS NOT ALWAYS A MONTH, AND THE QUARTER'S KEY WAS ALREADY
  CHOSEN** (GST-11). Rule 61A with the proviso to §39(1) — Notifications 82,
  84 and 85/2020-Central Tax — lets a registered person whose preceding-year
  aggregate turnover was up to ₹5 crore furnish GSTR-1 and GSTR-3B QUARTERLY
  while paying monthly (QRMP), which is a large share of a small practice's
  book. The DUE DATES were fully QRMP-aware and the return could not be built
  at all: `gst_return_service._period_bounds` raised on anything but MMYYYY
  and returned one calendar month, so the CA was quoted the 13th and the
  22nd/24th and then had to add three monthly GSTR-3Bs by hand.
  `domain/gst/return_period.py` is the authority; the quarter is READ OFF
  `core.ist_clock.fy_quarters` rather than restated, because "which months are
  in this quarter" already exists twice.
  **THE KEY IS THE QUARTER'S FIRST MONTH AND THAT IS NOT A NEW DECISION**:
  `routers/compliance.py::mark_compliance_filed` already writes the `filings`
  row for a quarterly obligation as `f"{start[5:7]}{start[0:4]}"` off the
  calendar's own period_start, and `_unsubmitted_workspace_return` looks the
  prepared return up under it — keying on the quarter END would have left both
  reading a key nothing writes. It stays six digits, so migration 390's
  `(client_id, period, gstin)` still constrains and nothing stored collides.
  **ANY month of the quarter resolves to it** and the answer always reports the
  canonical key, so the browser saves `result.period` and never the month it
  asked for.
  **EVERY PERIOD-KEYED READ IS ASKED FOR EVERY MONTH THE WINDOW COVERS**, which
  is the half that is easy to get wrong: a GSTR-2B is generated MONTHLY for a
  quarterly filer too, so Rule 36(4) reads three of them (`.in_` over the named
  months, never a range — MMYYYY sorts wrong), the reversal register reads
  three periods, and Table 11 takes the window's bounds. `have_2b` is now "all
  three on file", and the months with none are NAMED rather than left to read
  as a supplier's fault. **The §50(1) clock takes the registration's own due
  date** — the 22nd or 24th after the QUARTER — because the monthly date would
  demand interest from a taxpayer who is not late; an unknown state keeps
  `gstr3b_due_date`'s earlier-of-the-two rule and SAYS it did.
  **The FREQUENCY is a fact about the REGISTRATION**, carried on
  `domain/gst/registrations.Registration` since GST-20 and thrown away by the
  engine until now; a caller may state it, because `filing_frequency` is the
  position TODAY and a return may be rebuilt for a year the client was on the
  other regime. Two things are REPORTED on the return: the form's own `fp` /
  `ret_period` for a quarter carries the quarter's LAST month while the return
  is stored under the first (settled 24-12-2026, POST-A-732: GSTN's Returns
  Offline Tool manual says "select the quarter ending month" and the portal's
  GSTR-3B manual "the last month of the quarter"; it carried the first month and
  said it was unchecked until then), and **Rule 59(2)'s Invoice
  Furnishing Facility is built apart from the return** (`domain/gst/iff.py`,
  `GET /api/gst-workspace/iff/compute`, `IffPanel`) and is NAMED as available
  on every quarterly GSTR-1 (`return_period.IFF_AVAILABLE`), because without it
  the RECIPIENT's credit waits for the quarter. The same sentence states rule
  59(3) since 24-12-2026: what was furnished through the facility is not
  furnished again in the quarterly return, and the prepared return carries all
  three months because nothing records what was furnished. Rule 43's own working stays
  MONTHLY and says why: whether 43(1)(c)'s one-sixtieth tax period is the
  quarter was not settled here.
  **THE WINDOWS WERE READ** on 2-1-2027 (POST-A-998): section 2(92), Notification 84/2020-Central Tax and Rule 61A are stored and a test holds their words, so
  `return_period.VERIFIED` is true. `gstr4_annual` had such a flag and nothing read it; it is gone.

- **THE INVOICE FURNISHING FACILITY IS ONE CALENDAR MONTH AT A TIME, FOR
  REGISTERED RECIPIENTS ONLY, AND STORES NOTHING** (Rule 59(2) with Rule 61A).
  `gst_return_service.iff_from_books` resolves the period MONTHLY however the
  registration files, because widening a QRMP client's March to the quarter is
  the one thing the facility exists to avoid; it serves months 1 and 2 only
  (the third is in the quarterly return, and furnishing it too would declare it
  twice) and answers the third month with a sentence rather than a 500. The
  rule's own words, "to a registered person", decide every section: B2B
  including SEZ and deemed export (`B2B_SECTION_CATEGORIES` already groups
  them) and CDNR; B2CS, B2CL, CDNUR, exports, nil, HSN and the document series
  are NAMED in `SECTIONS_NOT_IN_IFF` with a reason each, so an absence is never
  a defect to a CA comparing it against the sales register. It reads the same
  `_classified_sales_documents` the quarterly return does, so a document
  furnished early and the same document declared in the quarter cannot be
  classified differently. The Rs 50 lakh monthly cap is REPORTED and never
  truncated to; amendments are NAMED (`AMENDMENTS_NOT_BUILT`) and not
  produced; nothing is stored, because `gstr1_returns` is keyed on (client,
  period, gstin) and a month of a quarter is not a return period. It is
  optional, so it raises no deadline in the calendar
  (`compliance_engine.iff_due_date` is the 13th and only reports it).
  `VERIFIED` was False with the window, the cap and the two-month scope `[S]` until 17-12-2026, when Rule 59(2) was read in the
  stored consolidated rules (POST-A-732): the fifty lakh rupees a month, the 1st to the 13th, the first two months of a quarter
  and registered recipients, with no later stored notification amending sub-rule (2). `VERIFIED` is True and a test holds each
  figure to the rule's words; the BASIS of the "cumulative value" is not in the rule and stays a reading. Prepare-only, with
  GST-32's refusal of the payload's own envelope unchanged.

- **GSTR-3B Table 3.1(a) carries GSTR-1 TABLE 11, and the ledger cannot.**
  §13(2) puts the time of supply for SERVICES at the earlier of invoice or
  payment, so tax on an advance received for services falls due on receipt,
  before any invoice exists; Notification 66/2017-Central Tax removed the
  charge for GOODS (§12(2) proviso), which is why the whole of Table 11 is
  gated on the client's own `gst_advance_tax_applicable` and why it is off by
  default. `gst_advance_service.table_11_sections` builds the GSTR-1 rows AND
  totals the same buckets in paise for 3.1(a) — one `split_inclusive_charge`
  per bucket, because two independent computations of one figure is how the
  two returns came to disagree: 3B had no advances input at all, so a client
  with the flag on filed a GSTR-1 declaring a liability and a GSTR-3B that
  discharged none of it (GST-15). **11A less 11B, and both halves are
  required** — the invoice that consumes an earlier period's advance is in
  this period's sales and carries its whole value again, so 11A alone would
  replace an under-declaration with a double charge. The net is deliberately
  NOT clamped. **It is not in Table 3.2**: a receipt records no recipient
  class, so a 3.2 bucket would assert a fact the books do not hold. And it is
  **declared but not posted** — a receipt journal is Bank Dr / Trade
  Receivable Cr with no output-tax leg — so `gst_return_service` holds it out
  of the books-to-ledger comparison and NAMES the amount
  (`advance_tax_excluded_paise`) rather than reporting every advance-bearing
  client as permanently unreconciled.

- **GSTR-3B Table 6 — the set-off has FOUR steps, and the total is not the
  challan.** §49(5)(a) spends IGST credit on IGST and then, with Rule 88A, on
  CGST and SGST; §49(5)(b) then lets CGST credit pay CGST **and then IGST**, and
  §49(5)(c) lets SGST credit pay SGST and then IGST. CGST is worked before SGST
  because the proviso to §49(5)(c) allows SGST credit against IGST only where
  CGST credit is not available for it. §49(5)(e)/(f) bar CGST↔SGST entirely.
  Implementing only the IGST limb left local credit stranded and demanded cash
  the client did not owe. **Reverse-charge tax is never part of that**: §49(4)
  allows the credit ledger to pay only "output tax", and §2(82) defines output
  tax as EXCLUDING "tax payable by him on reverse charge basis" — so §9(3)/(4)
  tax is always cash, always on top, and `cash_payable_paise` rather than
  `net_*` is the challan figure. **A zero-rated supply carries tax when it is
  made on payment of tax** (§16(3)(b), refunded under §54); nil only under an
  LUT or bond (§16(3)(a)). `domain/gst/gstr3b_computer.py` is the authority for
  all three, and the callers carry them — a figure the computer gets right and
  no screen shows is not a fixed bug.

- **THE SET-OFF RUNS AGAINST THE LEDGER'S BALANCE, NOT JUST THIS RETURN'S 4(C)**
  (gst-06, migration 474). `compute_gstr3b` spent Table 4(C) of ONE return and
  nothing else, and the electronic credit ledger is a RUNNING balance: credit
  an earlier return left unspent is still in it, and §49(4) lets the whole of
  it pay output tax. Apex's April 2026 closed holding Rs 36,54,961.65 of IGST
  credit and the next month, with Rs 1,00,000 of output tax, showed Rs
  1,00,000 payable in CASH — which under Rule 88B(1) is also the base late
  interest is charged on. `domain/gst/credit_ledger.py` is the authority,
  `services/gst_credit_ledger_service.py` the reads and the one write,
  `routers/gst_credit_ledger.py` the door, and
  `components/gst/Gstr3bCreditLedger.tsx` renders the server's block.
  **THE OPENING HAS THREE SOURCES AND ONE ORDER**: a balance a CA KEYED from the
  portal for this exact window (`gst_credit_ledger_openings`) wins; else the
  closing of the return whose `credit_closing_as_of` is the day BEFORE this
  window starts; else it is NOT KNOWN. The chain is an EXACT date match and
  never "the latest earlier period", so a registration that moves between
  monthly and quarterly filing cannot skip or repeat a month and a missing
  month is not silently chained across. **A recorded figure beats the chain
  because the portal is what a return is paid from and the chain is only an
  estimate of it** (a refund, an ITC-02 transfer or a return filed elsewhere
  all move the real ledger and none reaches a return saved here); where they
  differ the difference is REPORTED per head, never absorbed.
  **NOT KNOWN GIVES NO SET-OFF, NO CASH FIGURE AND NO KEPT RETURN** (POST-A-998,
  1-1-2027; until then the arithmetic took nil and said so). The owner's rule is
  that nothing is assumed, and a cash figure worked out on a nil nobody stated is
  an assumption however it is labelled: the CA read "pay Rs 1,00,000" above a
  sentence saying it might be less. Now `OpeningCredit.balance` is None when the
  opening is not known, `_set_off` returns before it touches a figure, and
  everything after the credit is None: `net_*`, `closing_*`, the challan total and
  Rule 88B's interest (`interest_gap` says why; the late FEE does not turn on it
  and is still worked out). What does not depend on the opening is shown as
  before: 3.1, Table 4, the reverse-charge cash, every check. The return is not
  saved (`not_kept` on the build, a 422 on a save, a 409 on a recompute), because
  its closing would open the next one. **AN EMPTY LEDGER IS AN ANSWER**, given with
  one button; a box left blank is not one and is refused by name. Every reader asks
  `credit_ledger.why_there_is_no_set_off(built)`: the practice's GST report, the
  assistant's own lookup and the "do the books still match" check included, which
  compares what it can and says what it did not. A row kept earlier with a source
  of `not_recorded` closes on a figure nobody stated and is never chained from.
  `unreadable` (the read failed) stays apart from `not_recorded` (nobody has
  said): one sends a CA to compute again, and its form is not opened over a
  balance that may be there; `opening_for` never raises. **A chained opening from
  a return that is saved but not marked filed is provisional and says so**,
  because the portal's ledger moves only when a return is FILED. Live on the day
  it was built: 14 GSTR-3Bs of one client, every one opening with the one before
  it, so none changed.
  **THE POOL, NOT TABLE 4**: each head's pool is 4(C) plus the opening, and the
  §49(5) order runs over it unchanged (IGST credit first under Rule 88A,
  whichever return it came from). 4(C), the payload's `itc_net` and every
  declared table are NOT touched — adding last month's credit to this month's
  form would declare credit twice. Cess credit pays cess only, and
  reverse-charge tax is still cash whatever the opening. `itc_available_paise`
  is now opening plus 4(C) and `itc_carried_forward_paise` equals the sum of the
  per-head `closing_*`, asserted for every opening in a matrix; with an empty one
  every figure is what it was before. Rule 88B interest is charged on the cash
  figure and that is the one that fell, so a late return the opening covered in
  full owes none.
  **THE GSTR-3B IS SAVED BY FOUR DOORS AND THE CHAIN NEEDS ALL OF THEM**: the
  API's save and its recompute (both store the ten `credit_*` columns; recompute
  rewrites them, or a recomputed draft would chain the balance it had BEFORE),
  the firm-level screen's `saveGSTR3BReturn` (straight over PostgREST, so
  `rbac()` and the API never run and the columns are named in its literal
  payload) and the client page (which sends the served `credit_ledger` block and
  would otherwise have it dropped by Pydantic without a word). A save that
  states no statement leaves what the row records, and is never written as a nil
  ledger; a statement that is not whole, or dated other than the window's end, is
  a 422 — a wrong date would orphan or mis-chain every return after it. NULL in
  all ten columns (every return saved before 474) means nobody recorded it and is
  never chained, with NO backfill: a closing depends on an opening nobody stated.
  **Keying is refused for a window whose GSTR-3B is already filed** (the filed
  return recorded the opening it was computed with; a correction belongs in the
  NEXT window's opening); deleting a keyed balance hands the window back to the
  chain and does NOT mean the ledger was nil (key a nil balance for that). The
  table's writes are service-role only and `authenticated` reads under the
  RESTRICTIVE assignment policy. **Deliberately NOT done**: nothing reads the
  portal (the ledger is a portal figure and this product cannot see it — every
  number is keyed by a person or carried from a return computed here); the
  cash ledger and its balance are not modelled; the opening is not split by
  registration documents (the not-split caveat still applies to which documents
  a return holds); and no existing return is back-filled, so a client's first
  return after this lands opens with a keyed balance, or asks for one.

- **A RULE 37 REVERSAL CARRIES §50(1) INTEREST, AND THE CLOCK IS NO LONGER IN
  THE RULE** (GST-28). Rule 37(1) with the second proviso to §16(2) requires
  credit on a bill 180 days unpaid to be paid back "along with interest payable
  thereon under section 50", and `rule37_report` stated the tax and stopped.
  The RATE is settled: §50(3) reaches credit "wrongly availed AND UTILISED",
  which Rule 37 credit is not — it was validly availed and the consideration
  went unpaid — so §50(1)'s 18% applies, (§50(3)'s
  own notified rate is 18% too, POST-A-762, so today the two charges differ in their base and not in their rate). ⚠️ **The PERIOD is not settled**:
  Notification 19/2022-Central Tax substituted the whole of Rule 37 from
  01-10-2022 and its sub-rule (3), which ran the clock "from the date of
  availing credit on such supplies", did not survive the substitution. So
  `interest_on_rule_37_reversal` takes the window rather than choosing it, and
  the report shows BOTH readings — from availment and from the 180th day — with
  the caveat naming what was omitted. Picking one silently would over- or
  under-state a sum the client pays over. The panel sums over the bills THIS
  return carries, never every overdue bill: Rule 37(1) puts each reversal in
  one specific return, and an earlier one's interest belongs to a return
  already filed.

  **A REVERSAL IS PREPARED FROM ITS WORKING, AND THE CA CHOOSES WHERE THE CREDIT GOES** (POST-B-101, the owner's decision of 30-11-2026,
  reversing the earlier "no one-click post"). "Prepare the reversal" on the Rule 37, 37A, 42 and 43 workings opens one entry with the figure,
  the ground, the return's month and the input ledgers filled in; the CA picks the debit, checks it and posts it.
  `services/itc_reversal_entry_service` joins three things that existed: the working's figure, the manual journal's own door (so the year
  closures, the filed-return lock and a firm's approval rule are asked as for any entry) and `itc_register_service.record_reversal`. Every
  refusal comes before the posting, because an entry with no register row is a movement no return declares; if the register write itself
  fails after it, the answer names the entry and says not to post it again. **The debit is never chosen for them**: no text read here says
  which ledger carries a credit out of the return, so the client's last choice under the same ground is offered and nothing else. Interest is
  not in the entry: it is paid in cash. A Rule 37 entry gives back no more than the bill's credit less what is already back, a Rule 37A one no
  more than the months recorded as not filed, and a second entry for the same thing asks the CA to say it is in addition. The register could
  not take a reversal carrying compensation cess, because it did not count the cess ledger; it does now.

- **RULE 37A IS THE SUPPLIER'S DEFAULT AND RULE 37 IS THE RECIPIENT'S; THEY
  SHARE A BOX AND NOTHING ELSE** (GST-28, second half). `itc_reversal_register`
  has accepted a `rule_37a` ground since migration 362 and GSTR-3B Table
  4(B)(2) has a slot for it, and nothing produced a figure. Rule 37A
  (Notification 26/2022-Central Tax): where a supplier DECLARED the invoice in
  GSTR-1 but has not furnished the GSTR-3B for that period by the **30th of
  September** following the end of the FY the credit was availed in, the
  recipient reverses it by the **30th of November** following — and an
  unreversed credit is payable with §50 interest. `domain/gst/rule_37a.py` is
  the rule and `services/rule_37a_service.py` fetches.
  **BOTH DATES HANG OFF THE END OF THE AVAILMENT YEAR**, which is the part that
  is easy to get wrong twice over: the FY's own September and November would be
  a year early, and "sixty days after the supplier's date" two months late.
  **NO FILE SAYS WHETHER THE SUPPLIER FILED, SO A CA RECORDS WHAT THE PORTAL SHOWED** (POST-B-100, the owner's decision of 1-12-2026;
  migration 873, `supplier_return_checks`): one answer for a supplier and a month, for the whole FIRM, because the return is the
  supplier's and not the client's, with the day looked and who looked. It is asked of a client the caller may see and only for a supplier
  in that client's own 2B. A month nobody checked stays unknown and is NAMED rather than guessed — GSTR-2B is generated FROM
  filed GSTR-1s, so a document appearing in it proves the GSTR-1 and says
  nothing about the 3B, and `gstr2a_records.supplier_filed_on` is the trap
  (it is the GSTR-1's date, so reading it would report every supplier as
  compliant). Guessing "filed" leaves a reversal undone with interest running;
  guessing "not filed" reverses credit the client is entitled to.
  Only the months recorded as not filed are "to reverse"; the credit of an
  unchecked month is still at risk. A month recorded as filed does not say
  WHEN it was filed, and the report says so, because the rule turns on 30
  September. In the browser the answer is `readonly` and three-valued, so a
  screen can show it and cannot fill it in. **`itc_available` IS THE TEXT "Y"
  OR "N"**: the service tested it against False, which no stored row is, so
  credit the portal had refused was counted here until 873's change.
  **THE POPULATION IS THE MATCHED DOCUMENTS**, read from `gstr2a_records`
  rather than from `purchase_bills`: the rule reaches a supply whose invoice
  the supplier DID declare in GSTR-1, which is exactly what a 2B match proves,
  and a bill missing from 2B is §16(2)(aa) and belongs in the reconciliation.
  An empty answer is a NAMED gap, not a clean bill of health. **The §50
  interest is deliberately NOT computed** — the rule does not say which date it
  runs from, and `late_filing.interest_on_rule_37_reversal` already shows two
  readings for the same silence in Rule 37; a single figure here would be a
  third answer to an open question. The report posts nothing: the reversal is
  prepared from it as above, with ground `rule_37a`, which is RECLAIMABLE
  (4(B)(2), released into 4(D)(1)) because the rule lets the credit be
  re-availed once the supplier files. ⚠️ Every date is `[S]`-graded and pinned.

- **WHAT BEING LATE COSTS IS `domain/gst/late_filing.py`, and half of it is a
  REFUSAL.** §50(1) interest is COMPUTED — 18% (Notification 13/2017-Central
  Tax), and Rule 88B(1) is the load-bearing part: where the supplies are
  declared in a return furnished after the due date, interest runs only on
  "that portion of the tax which is paid by debiting the electronic CASH
  ledger", so a head the credit ledger discharged in full bears NONE however
  late the return is, and charging on the gross output tax demands several
  times what is due. `cash_payable_*` is that base and is the same figure Table
  6 pays the challan with. Rule 88B(2) is the other case — tax NOT declared in
  the return, found in a §73/§74 proceeding — and there it IS the whole tax
  from the date it fell due, so a caller that used the cash figure would
  understate it. **§50(3) REFUSES TWICE OVER.** Its base is credit wrongly
  availed **AND UTILISED** (Rule 88B(3)), never the availed figure — credit
  availed and never utilised bears nothing, so the substitution would charge a
  taxpayer who owes nothing. That refusal STANDS and is not about a rate.
  **ITS RATE IS 18% FROM 1 JULY 2017, AND THE ACT ITSELF SET IT** (POST-A-762, 22-12-2026; the fourth statement of
  this rate). Notification 13/2017-CT, made under sub-sections (1) **and (3)** of section 50, fixed 24 against serial
  number 2. FA 2022 **s.111** substituted §50(3) and delegates the rate with a ceiling ("not exceeding twenty-four per
  cent. as may be notified"), and **s.116(1) with the Sixth Schedule** then amended the NOTIFICATION: "for the figures
  "24", the figures "18" shall be substituted", effective 1st July, 2017. The Act's s.1(2) leaves only "sections 100 to
  114" to a notified date, so s.116 was law on assent (30-03-2022) and never needed Notification 9/2022-CT; CBIC's own
  text of 13/2017 "as amended up to 30.03.2022" prints [18]. ⚠️ **THE READING OF 18-09-2026 WAS A CAREFUL ONE AND WAS
  WRONG**: it read s.111, 9/2022-CT and 13/2017-CT, found that 9/2022-CT does not commence s.116, and struck s.116 out as
  a false link. True and beside the point, because a section outside 100 to 114 waits for no notification. And CBIC's
  amendment history lists amending NOTIFICATIONS, so an amendment made by the Act is not on it: **a history that shows
  nothing is not proof that nothing changed**. The 24 was never used (nothing outside the tests calls
  `interest_on_wrongly_availed_credit`). The ceiling stays 2400 and the rate 1800, both pinned, and
  `test_the_18_is_what_the_stored_act_and_notification_print` reads the stored Act. The constant stays `Optional` so a
  later notification can move it or a later reader withdraw it to a refusal. ⚠️ The 2020/2021 concessional provisos of
  13/2017 are stored and speak of a person who fails to PAY tax, which is §50(1) only; applying them there is POST-A-763.
  **THE WAIVERS, CAPS AND STEPPED INTEREST OF 2017 TO 2021 ARE APPLIED, FROM CBIC'S OWN TEXTS** (POST-A-763, 22-12-2026).
  `domain/gst/late_relief.py` holds each proviso of 4/2018-CT, 76/2018-CT and 13/2017-CT with the notification that inserted it, and
  `late_filing` asks it: a waiver or a cap applies only when the FILING DATE falls inside the proviso's own window, so the same month filed a day
  later bears the ordinary fee; the §50(1) interest of 2020 and 2021 is split into the days each rate covers and the answer carries the
  `steps`, never one blended rate. A proviso that turns on turnover or on the client's State is applied from what the product holds, and where it holds
  neither there is no figure unless every class the client can be in bears the same one (POST-A-998, 2-1-2027). The one-off GSTR-1 dates (12/2021, 17/2021, 25/2022-CT) are rows of
  `due_date_extensions`; 25/2022 covers 13 districts and the product holds no district, so it is said and never applied.
  **CASH LYING IN THE CASH LEDGER FROM THE DUE DATE BEARS NO INTEREST, FROM 10-07-2024** (POST-A-599, 22-12-2026). The proviso to Rule 88B(1)
  (Notification 12/2024-CT, rule 15) and GSTN's GSTR-3B manual say the same: the base is the net tax less the smallest cash balance that stayed
  in the ledger from the due date to the day it was debited. The product has no cash ledger, so Compute from Books asks for the figure per head
  once a filing date is typed; **left blank it is NOT GIVEN and the answer says the interest is charged on the whole of the cash, which is not the
  same as a nil typed in**. An earlier filing gets no reduction. ⚠️ GSTN's news 647, 653 and 657 (read on 30-11-2026) could not be read again on
  22-12-2026 (the site asks for a human check, which is not to be worked around), so the split of the liability by document date is named and not built.
  **THE §47 LATE FEE IS NOW COMPUTED FOR EVERY PERIOD THE CHARGE HAS EXISTED,
  AND §47(2) IS A DIFFERENT SUB-SECTION WITH A DIFFERENT SHAPE.** Four
  notifications were read on 18-09-2026; what each settled is recorded in
  `docs/compliance/sources/gst-notifications/README.md` (the notification texts
  themselves are not committed). **THE PER-DAY RATE HAS NEVER
  MOVED** — 4/2018 (GSTR-1) and 76/2018 (GSTR-3B) both waive above ₹25 a day
  central tax and ₹10 for a nil return, exactly what 19/2021 and 20/2021 kept;
  what 2021 ADDED was the turnover-banded ceiling (**₹2,000** to ₹1.5 crore,
  **₹5,000** to ₹5 crore, **₹10,000** above) and the **₹500** nil cap. So the
  fork is entirely in the CAP, and FY 2017-18 to 2020-21 take §47(1)'s own
  ₹5,000 under each Act because neither 2018 notification sets one.
  **A FEE OR AN INTEREST THAT TURNS ON A FACT NOBODY RECORDED IS NOT GIVEN**
  (POST-A-998, 2-1-2027). Until then the largest band was shown with
  `turnover_band_assumed` beside it. `late_filing._waits` works the figure for
  every class the client can be in: where they agree it is the figure (a 2019
  return has one ladder, a nil return one cap, and a few days late reaches no
  cap), and where they do not the answer is a refusal that says "between X and Y"
  and which fact to record. The same for §50(1) in the months of 2020 and 2021
  whose rate depends on turnover or the State: no interest is given, Table 5.1
  files none, and the return says the nil there is not known and not nil.
  ⚠️ **APRIL AND MAY 2021 ARE INSIDE FY 2021-22 AND OUTSIDE 19/2021 AND
  20/2021**, which run from the tax period JUNE 2021. The table is keyed on a
  financial year, so those two months are the one place the key is coarser than
  the notification. `late_fee` takes an optional `tax_period_start` and resolves
  them exactly; a caller who omits it for a year whose months differ is asked
  for the period (POST-A-998); the banded cap was given until then.
  **§47(2)'s ANNUAL fee is `_annual_late_fee` and could not have been a fourth
  row of that table**, because its ceiling is a **PERCENTAGE** and not a figure.
  Notification 7/2023-CT, FY 2022-23 onwards: **₹50 a day** to ₹5 crore of
  aggregate turnover and **₹100 a day** to ₹20 crore, each capped at **0.04%**
  of turnover in the State; above ₹20 crore the notification gives no reduction
  and §47(2)'s own ₹200 a day capped at 0.5% applies — written as the ladder's
  third BAND rather than as a fallback, so a rate resolved by walking a table
  cannot silently find nothing. **THE CAP NEEDS A DIFFERENT TURNOVER FROM THE
  BAND**: the band is CGST §2(6) aggregate turnover, PAN-level and all-India,
  which `client_gst_turnover` (migration 401) holds; the cap is "turnover in the
  STATE or Union territory", which differs per registration and is
  `gstr9c_reconciliations.turnover_in_state_paise` since migration 859
  (POST-A-061), typed by the CA in Table 17. Where it is blank and the days have
  passed what any State turnover up to the aggregate would cap, there is no figure
  and the answer asks for it (POST-A-998); the uncapped accrual was shown until then. The **amnesty proviso** (FY
  2017-18 to 2021-22 furnished 1 Apr – 30 Jun 2023, capped ₹20,000) is asked
  FIRST because it REPLACES the bands and needs no turnover at all; that window
  has closed, so the branch can only describe a return already on the record.
  **GSTR-9 Table 19 has both its boxes since 23-12-2026** (POST-B-110; no
  migration): what is PAYABLE is this function's answer for the day the return
  was furnished, or for today while it is not (`gstr9c_service.annual_fee`, the
  one working GSTR-9C's Table 17 uses too), and what was PAID is the CA's
  figure, kept with the year's other annual figures and never filled from the
  payable one: a return declaring the fee paid when it has not been is a false
  declaration rather than a rounding. An unknown
  return type — GSTR-4, GSTR-7, GSTR-8, CMP-08 — is still REFUSED.
  Two conventions
  are stated rather than assumed: **DAYS, not months** (due 20 July, paid 21
  July is one day — NOT the §201(1A) "month or part of a month" arithmetic,
  which would be thirty times wrong here), and **rounded UP**, because interest
  is a sum the taxpayer OWES and understating it leaves a residual demand —
  the same direction ESI takes and the opposite of the GST discount, which
  floors because there understating cannot under-declare tax. ⚠️ Two `[S]`
  points, both failing generous: the divisor is 365 even in a leap year, and
  the 2020 concessional-rate notifications are NOT held, so a period they
  covered is charged at 18% and SAYS SO in its caveats.
  **`filed_on` is OPTIONAL everywhere it appears** — a return being prepared
  has no filing date, and defaulting to today would put a figure on Table 5.1
  that changes every day the return is not filed.
  **A TURNOVER THAT COULD NOT BE READ IS NOT ONE NOBODY RECORDED** (POST-A-998, 2-1-2027). A failed read came back as None, which every sentence below it says is
  "not recorded". Both returns say the read failed (`gst_return_service.TURNOVER_NOT_READ`) and to open the return again before recording anything.

- **COMPENSATION CESS HAS TWO LIMBS, ITS OWN LEDGERS, AND IS NEVER PART OF
  `total_gst_paise`.** GST (Compensation to States) Act 2017 §8(2) levies "on
  the basis of VALUE, QUANTITY or on such basis", and real Schedule entries use
  each: aerated waters and motor vehicles ad valorem, coal at so much per
  tonne, cigarettes a percentage PLUS a figure per thousand. So a line carries
  `cess_rate_bps` AND `cess_specific_paise_per_unit` (migration 374, the second
  named to match `firm_hsn_rate_history`'s column from migration 181) and the
  charge is their SUM — a single percentage column silently under-charges coal
  and tobacco. `domain/gst/compensation_cess.py` is the authority and
  `apps/web/lib/money/cessLine.ts` the keystroke mirror, pinned by
  `shared/gst-parity-vectors.json`. **The AMOUNT is derived, never typed**, for
  the reason cgst/sgst/igst are derived from `gst_rate_percent`. **Both
  roundings match the GST heads** — floor the ad valorem limb, truncate the
  per-unit one — because §11(2) applies the CGST Act mutatis mutandis and a
  cess rounding the other way would disagree with the GST on its own line.
  **§11(2)'s proviso is what keeps it separate all the way down**: credit of
  this cess "shall be utilised only towards payment of cess", so it has its own
  asset (`Compensation Cess Input Credit`) and its own liability
  (`Compensation Cess Payable`) rather than the GST Input/Output ledgers,
  `gstr3b_computer` keeps the head out of the §49(5) set-off ladder, and it is
  in `total_paise` (the customer owes it) and NOT in `total_gst_paise` (what
  Table 6 sets off). **The two ledger NAMES avoid the substrings "GST Input"
  and "GST Output" deliberately** — those are `_find_account`'s ILIKE
  fallbacks, matched `.limit(1)` with no ordering, so a cess account matching
  one could be returned for a CGST lookup on any chart without per-head
  accounts, which is every chart this product seeds. The per-unit figure is per
  the LINE'S OWN UQC; nothing converts tonnes to kilograms. **No rate table is
  held**: which cess reaches which HSN is Schedule data that moves by Council
  notification, the same human step as the state PT slabs. Three things are
  named rather than modelled — a "whichever is HIGHER" Schedule entry (record
  the limb that applies), the four §34 NOTE tables (they had no cess column
  until migration 615, the next entry), and no upper bound on the rate,
  because Schedule column (4) carries entries above 100%.
  **CGST, SGST and IGST credit have their own ledgers too, in a chart made since
  23-12-2026** (POST-B-176). Every purchase-side posting put the three on one "GST
  Input Tax Credit", so the books could not show the balances the set-off uses
  (s.49(5)). `phase2_journal_service.gst_input_ledger` is the one finder, over
  `domain/gst/tax_control_accounts.InputLedgers`: the head's own ledger, else the one
  that takes every head, and NEVER another head's. The second half is what an older
  chart rests on, and it is where the old lookup was wrong: migration 011's chart has
  three ledgers that all carry the one key `gst_input`, so asking the key alone
  returned whichever came first. `STANDARD_COA` seeds 1303 to 1305 beside 1301, which
  stays for a posting that records no head (stock written off). No existing chart is
  changed and nothing is re-posted; the GST tie-out, the reversal register and the
  schedules count every input ledger. The output side is not split for a new chart: the
  decision named input.
- **A §34 NOTE CARRIES THE COMPENSATION CESS OF THE DOCUMENT IT ADJUSTS, BY THE
  SAME TWO LIMBS AND THE SAME DERIVATION, TO THE SAME TWO LEDGERS** (POST-A-058,
  migration 615). What was wrong: 374 gave the invoice and the bill the cess and
  left the four note tables (sales credit note, sales debit note, purchase debit
  note, purchase credit note) without it, so a note against a cess-bearing
  document reduced (or added to) the value and the three GST heads and left the
  cess on the receivable or payable, on the cess ledgers and in both returns.
  The GSTR-1 build named the sales-side case in `cess_gaps`; the purchase side
  was named nowhere. What the fix does: 615 gives each note header `cess_paise`
  and each note line `cess_rate_bps`, `cess_specific_paise_per_unit` and
  `cess_paise` (374's names and meaning, NOT NULL DEFAULT 0, non-negative), and
  re-defines `numbered_document_atomic__unguarded` from 576's text with the three
  line columns added to its FIXED insert list, because a note's first save goes
  through it and would otherwise have dropped them without an error (a draft's
  later saves go through `replace_draft_document_lines`, which inserts the
  columns it is given). The two limbs moved from the invoice's subclass to the
  shared `InvoiceLineIn` the notes use; each note router derives a line's cess
  through `compensation_cess.line_columns` (one derivation, so a note cannot
  charge a limb differently from the document it clears) and adds the header's
  into `total_paise` and never into `total_gst_paise`; each note journal posts
  it to Compensation Cess Payable (sales side) or Compensation Cess Input Credit
  (purchase side) on the side its GST goes, never to a GST ledger (s.11(2)
  proviso); the issue check asks a note's cess against its lines as it asks the
  invoice's; the GSTR-1 and GSTR-3B builders already read `cess_paise` off every
  note header and line and now find one; and `cess_gaps` names only a note that
  carries NO cess against a cess-bearing invoice (a note recorded before 615, or
  one given no cess), because that note may be right (a price correction on a
  per-unit cess) or short, and only the CA can say which. The four note editors
  take the two limbs behind the same "Compensation cess" switch the invoice has,
  open with it on when a note carries cess, and REHYDRATE both limbs, since a
  draft's save re-sends every line and the server derives the cess from what is
  sent. NOT done: a purchase note carries no s.17(5) blocked-credit split (the
  bill does), so a note against a bill whose credit was blocked moves the cess
  credit ledger exactly as it already moves GST Input for the three heads; and
  the six note lines production held before 615 stay with no cess. Verified by
  `tests/test_a_s34_note_carries_compensation_cess.py` (each note end to end:
  stored limbs, header and total, issue, the cess leg on its own ledger and
  side, an edit that takes the cess off, the issue check, the gap) and
  `tests/test_615_..._pg.py` (each kind stores the limbs through the wrapper,
  576's function loses them, the columns' defaults and checks, the function's
  attributes, the rollback).

- **A discount on the invoice reduces the value of supply; a discount after it
  does not, and the two are different sections.** §15(3)(a) excludes a discount
  "given before or at the time of the supply if such discount has been **duly
  recorded in the invoice**" — so the tax is charged on the NET and the relief
  is conditional on the document showing it, which is why the discount is a
  column of its own rather than a smaller rate, and why the PDF prints gross,
  deduction and net. §15(3)(b) reaches a POST-supply discount only where it was
  established in an agreement at or before the time of supply, is specifically
  linked to the invoices, AND the recipient has **reversed the attributable
  ITC** — that is the §34 credit note, not a field on one, and
  `models.invoices.InvoiceLineIn` (which the note routes use) deliberately has
  no discount field while `SalesInvoiceLineIn` does. `domain/gst/discount.py`
  is the rule; a **document-level** discount is allocated pro-rata across the
  lines BEFORE tax, because GST is charged per line at the line's own rate and
  a bill-level deduction could not otherwise be taxed on an invoice with mixed
  rates. Line discount first, then the document one on what is left. Every
  rounding floors — a larger discount is less tax, so flooring is the direction
  that cannot under-declare — and the pro-rata split uses largest-remainder so
  the parts sum to the whole exactly. `apps/web/lib/money/gstLine.ts` mirrors
  all of it and `shared/gst-parity-vectors.json` pins the two.

- **A TAX INVOICE'S NUMBER IS A STATUTORY FIELD WITH FOUR LIMBS, and the product
  used to enforce two.** CGST Rule 46(b) requires "a CONSECUTIVE SERIAL NUMBER not
  exceeding SIXTEEN CHARACTERS ... containing alphabets or numerals or special
  characters hyphen or dash and slash ... UNIQUE FOR A FINANCIAL YEAR".
  `domain/gst/invoice_series.py` is the authority for all four.
  **Length and the character set REFUSE** — at create, at edit, at bulk import and
  at issue; no legitimate series needs seventeen characters or a `#`, and both the
  GSTR-1 schema and the IRP reject them anyway. **A break in the SEQUENCE only
  WARNS**, because a gap has legitimate causes — a client arriving mid-year with a
  series already running, a cancelled invoice, or a second series, which the rule
  expressly allows ("one or multiple series"). **Uniqueness is enforced stricter
  than the rule** — per client full stop, not per FY (migrations 151/209).
  **Numbering is no longer "fully manual"**: that decision was recorded in three
  places and is reversed as of 2026-09-12 (SALES-12). `invoice_settings`
  (migration 126) has always held the firm's prefix, FY flag, padding and starting
  number; nothing read them. `services/sales_numbering_service.py` now does, and
  `GET /api/sales-invoices/next-number` suggests the next number for the form to
  pre-fill. The box stays editable and what is written is still whatever the
  request carries — Tally's "Automatic (Manual Override)", which is the mode a
  practice actually runs. **The rule has exactly two implementations**, the Python
  authority and `apps/web/lib/invoices/gst.ts`'s keystroke mirror, pinned by
  `tests/fixtures/invoice_number.json` which both suites read; `models/invoices.py`
  delegates rather than carrying a third. **A series with the FY switched OFF does
  not restart each April** — the client-wide unique index would reject the
  collision — so the sequence keeps climbing, and that falls out of matching on the
  series head rather than being special-cased.

- **HOW MANY DIGITS OF HSN A RETURN MUST CARRY IS `domain/gst/hsn_digits`, AND
  THE TABLE THAT USED TO LIVE IN THE BUILDER WAS A HYBRID OF TWO
  NOTIFICATIONS** (GST-17, migration 401). `_required_hsn_digits` returned 6
  above ₹5 crore, 4 above ₹1.5 crore and 0 below — the ₹1.5 crore rung is the
  PRE-2021 table's and the digit counts beside it are the POST-2021 table's,
  so it existed in no notification at all. **Notification 78/2020-Central Tax**
  (15-10-2020, in force 01-04-2021) is 6 digits above ₹5 crore on every supply
  and **4 digits on B2B at or below it**, optional only on B2C — so a client
  with ₹1 crore of turnover was told HSN was optional when four digits are
  required on every B2B supply however small the turnover. Both tables are
  held and the PERIOD decides, because a belated GSTR-1 for a 2019 period is
  filed under the rule in force then: the fork shape again.
  **NOTHING TRUNCATES, AND NOTHING EVER DID.** The requirement's one consumer
  was `code = (line.hsn_sac_code or "")[:max(required, len(code))]`, a slice
  whose length is the LARGER of the requirement and the code's own length — so
  it can never shorten anything. A 2-digit HSN at ₹10 crore came back as `99`,
  was filed as `99`, and appeared in no gap list. The code is filed exactly as
  recorded now (the notification sets a FLOOR, so a longer code is already
  compliant and truncating for real would file a number the client never
  issued) and the shortfall is REPORTED in `payload_gaps`, beside Table 12's
  unit gaps and for GST-29's reasons. **The digit check runs BEFORE the walk's
  `continue`**, which is the one place it must differ from the UQC gap: a line
  with no HSN is exactly what the requirement is about and is the line Table 12
  drops, so checking after the skip would report every shortfall except the
  complete absence.
  **AND THE COUNT WAS A CHARACTER COUNT.** `problem_with` answered `len(clean)`
  to a question about DIGITS with no numeric test anywhere in the module, so
  `'SAC998'` satisfied a six-digit requirement and `'ABCD'` a four-digit one —
  the gap list was silent about exactly the codes the portal refuses.
  `hsn_digits.is_a_code` is the rule, from two primary sources now committed
  under `docs/compliance/sources/e-invoice/`: the IRP states the field's own
  expression as `HSN_Code ^[0-9]*$` and refuses anything else as error
  **2176**. **The regex, never `str.isdigit`** — Python calls `'²'` and the
  fullwidth digits digits and `^[0-9]*$` does not. **ASKED FIRST AND ASKED
  WHATEVER THE REQUIREMENT IS**: first because a code that is not a number
  cannot be counted (and once past it, `len` IS the digit count, which is why
  nothing counts them a second way), and unconditionally because a nil
  requirement makes the code OPTIONAL and does not make a wrong one
  acceptable — Table 12 files what is recorded, so a junk code on a B2C line
  still comes back as 2176. An ABSENT code under a nil requirement is what the
  notification permits and is the one thing that stays silent.
  The IRP's own limb is DIFFERENT and lives in `domain/gst/irp_validations`:
  at least FOUR digits on every item of every document it registers, whatever
  the notification's own requirement is. Two rules about one field, and neither
  is the other.
  **`GAP_HSN_NOT_A_CODE` is its own kind**, not a long `GAP_HSN_DIGITS`,
  because a screen filtering on the kind would title an eight-character
  non-code "below requirement". Nothing refuses at the API DOOR, the `uqc`
  carve-out: a line may carry a code typed before there was anything to check
  it, and a 422 there makes the row un-editable for any unrelated change.
  **THE SPLIT IS PER SUPPLY, NOT PER RETURN** — resolved inside the loop from
  the invoice's own category against `classifier.B2B_SECTION_CATEGORIES`
  (derived, not listed, because B2C is the side where the requirement falls
  away and a miss would UNDER-report).
  **AGGREGATE TURNOVER IS THE PRECEDING YEAR'S, IS RECORDED, AND `None` IS A
  THIRD STATE.** CGST §2(6) is computed on the PAN, ALL-INDIA, and includes
  exempt supplies, exports and inter-State supplies between distinct persons —
  a second registration's supplies count toward it — so it cannot be derived
  from one client's books, and it is NOT `tax_audits.turnover_paise` (§44AB
  turnover, different figure, different year). Migration 401's
  `client_gst_turnover` holds it per financial year (a single column on
  `clients` would be overwritten each April and re-tier every belated return),
  keyed on the year the figure MEASURES with the preceding-year hop in
  `governing_financial_year`. `lib/data/gst.ts` used to send
  `aggregate_turnover_paise: 0`, which is a REAL turnover meaning "below every
  threshold" — so every client was silently told HSN was optional and no gap
  was ever reported. It sends nothing now and the service resolves it; `None`
  reports only a code that is short at ANY turnover ("at least 4 are required"),
  and asks for the turnover ONCE, saying how many lines it decides
  (`turns_on_the_turnover`, POST-A-998; the largest client's requirement was shown
  as this one's until then) — a client whose codes are all six digits owes nothing
  whatever their turnover was, and is asked nothing. ⚠️ Both tables are `[S]`-graded (egress is
  refused here) and every threshold and digit count is pinned exactly by
  `tests/test_how_many_hsn_digits_a_return_must_carry.py`.

- **TABLE 13 DECLARES SERIAL RANGES, AND THE BUILDER EMITTED A COUNT WITH NO
  RANGE AT ALL** (GST-18). `_build_doc_summary` put `{"num": count, "cancel":
  0, "net_issue": count}` on every nature, and three of those four were wrong:
  **`num` is the ROW'S INDEX** within the nature (Table 13 allows several
  ranges per nature and numbers them 1, 2, 3), the COUNT is `totnum` and
  `grep totnum apps/api` was EMPTY, **`from` and `to` were absent entirely** —
  they are the point of the table, which is how CGST Rule 46(b)'s "consecutive
  serial number ... unique for a financial year" is checked against the
  invoices actually filed — and **`cancel` was a literal 0** for every client
  and every period, so a cancelled invoice, exactly what this table exists to
  declare, never appeared. `domain/gst/document_series.py` is the authority.
  **ONE ROW PER CONTIGUOUS RUN, WHICH IS WHAT MAKES THE FIGURES AGREE.** Rule
  46(b) expressly allows "one or multiple series", so a client running
  INV/2026-27/nnn beside EXP/2026-27/nnn in one month has two ranges and a
  single row spanning lowest to highest would contain documents from neither
  and a `totnum` that does not match its own span. Documents are grouped by
  SERIES HEAD (`invoice_series.split_number`, the same split the numbering
  suggestion and the sequence-break warning use) and then by contiguous run, so
  **`totnum == to - from + 1` is an INVARIANT rather than a hope** and a gap
  becomes two rows — honest about a number nobody issued, and the several-rows
  shape is what Table 13 is for. The number travels **AS WRITTEN**: a series
  padded to four digits writes `0007`, and rejoining head + `str(seq)` would
  declare a number appearing on no document. A number `split_number` cannot
  read is its own range of one, `from == to`, rather than being given a
  position in somebody's series.
  **CANCELLED DOCUMENTS ARE AN INPUT, NOT A DERIVATION**, which is why `cancel`
  was hard-coded in the first place: `gst_return_service._posted_sales` feeds
  the builder posted invoices and issued notes, and a cancelled one is by
  construction neither. `_cancelled_sales` reads them (`status = 'cancelled'`,
  through `_opening.without_carried_over` like every other return reader), and
  a caller supplying NONE gets `cancel = 0` with the return NAMING that nobody
  looked — `GAP_CANCELLED_NOT_READ`. A nil meaning "we did not look" is not a
  nil meaning "there were none", the `table_4a_gaps` discipline.
  **`REPORTED_NOT_WITHHELD` / `withheld_gaps` is the builder's own
  distinction**, and it exists because three test modules were each about to
  keep a private list of "gap kinds that are not my question". A gap naming a
  document held OUT of the payload is a different thing from one REPORTING a
  particular the payload still carries (the HSN digits, the UQC, this
  cancelled count), and the module that owns the vocabulary is the only place
  that can stay right when a kind is added.
  **TABLE 13 DECLARES THE CHALLANS, SELF-INVOICES AND PAYMENT VOUCHERS THE PRODUCT ISSUED** (POST-A-415, slice 2, 22-12-2026; no migration; this
  replaces the count of slice 1 below). `domain/gst/table_13_coverage` maps an issued document to the form's own row: a self-invoice (§31(3)(f)) to row 2, a
  payment voucher (§31(3)(g)) to row 7, and a delivery challan by the reason it was issued for to row 9 (job work), 10 (on approval), 11 (liquid
  gas) or 12 (other than by way of supply), each as serial ranges through the same `document_series`. **A challan under Rule 55(4) or 55(5) goes in no
  row**: its supply is declared by the invoice that follows, the form has no row for it, and the CA is asked. A cancelled challan is counted only where the
  day it was issued is recorded; one that is not is named. Revised invoices are not issued by the product, so they
  are named as not looked for; receipt and refund vouchers have been since migration 872 (below). Where a client has several registrations the documents name none, and the return says so. A read that failed
  leaves the rows out and says it could not look, never a nil. The comparison of a filed return with the books never compares Table 13, so it skips the reads.
  **An advance carries two documents of its own, and Table 13 declares both** (POST-A-770, 23-12-2026, migration 872).
  `domain/gst/advance_vouchers` is the rule: a receipt voucher is due on any advance, for goods too (Notification 66/2017 took away the tax on
  one and not the document of §31(3)(d)), and a refund voucher (§31(3)(e)) answers it, once, for no more than no invoice has taken. **An advance
  is the money less what settled an invoice that existed on the day it came**: a later invoice is set against the advance and does not unmake it.
  The tax is the receipt's own rate, place and split, the figures Table 11A declares, through the same `split_inclusive_charge`; a client that
  bears tax on advances whose receipt records none is refused, and Rule 50's proviso (eighteen per cent., inter-State) is quoted and not
  applied, because "not determinable" is the CA's statement and not a blank. The particulars are stored as issued and the PDF prints them.
  Rows 6 and 8 of Table 13 are theirs; a voucher whose receipt was reversed is counted cancelled, read off the receipt and written nowhere.
  A refund voucher changes no return: how GSTR-1 takes back tax on a refunded advance is in no stored text, and the voucher says so.
  **The annual return's rows 6C and 6D are the months added up** (POST-B-103, the same change): each GSTR-3B's working keeps its domestic
  reverse-charge credit by the supplier's registration (`GSTR3BResult.rcm_by_supplier`, `rcm_documents.registration_of`), 6C rounds as the
  return rounds and 6D is the rest, so the two always make the filed figure. A month that does not say is named and never guessed.
  **AND WHAT TABLE 13 DID NOT LOOK AT IS SAID ON THE RETURN, AS ITS OWN FIELD AND NOT AS A GAP** (POST-A-415, slice 1,
  13-11-2026; no migration). The form lists twelve natures of document (`gstr1_builder._DOC_NATURES`) and the builder reads
  three (`_NATURE_OF`: invoices for outward supply, debit notes, credit notes), so a client that issued a receipt voucher, a
  delivery challan or a self-invoice for a supply from an unregistered person filed a return whose Table 13 left it out
  and said nothing; the cancelled count had a sentence and these nine had none. `domain/gst/table_13_coverage.py` is the
  rule and `gstr1_from_books` returns `table_13_coverage`: the natures the build reads, the nine it does not look for (in
  the form's own words and order, READ OFF the two constants, so a nature given a home leaves the sentence with nothing
  else to edit), one sentence ("This build reads 3 natures of document for Table 13: ...", which says what the BUILD reads
  and not that the return holds a row for each, since a month with no debit note has no Debit Note row), and for the
  delivery challans a COUNT of those issued in the window (issued or received back) by the reason each was issued for, in
  the reason's own words. **A cancelled challan keeps its number and the status cannot tell issued-then-cancelled from
  cancelled-as-a-draft, so cancelled ones are not counted, and both challan sentences say "Drafts and cancelled challans
  are not counted"** (a settled "none issued" that hid that would be untrue). The key is `challans` and not the table's
  name, and the read is `services/table_13_coverage_service.py`, a module of its own: `test_no_return_builder_reads_any_of_the_six_tables`
  keeps the return builders off the documents that do not declare a supply and a rule over the API tree reads the string
  "delivery_challans" anywhere as a use of the table; this module counts the challans for a sentence, feeds no payload, and
  the guard's list is to be revisited deliberately, not stepped round, when the challans are declared. **It says what the build did not look
  at and never what the client must declare**: which natures a given client owes is a reading of the form's instructions
  nobody here has confirmed, so every sentence says "the form lists" and "is for the CA to settle against the form", a test
  fences "must", "required", "liable" and their kin, and **the challan count names no Table 13 row**, because a Rule 55(4)
  or 55(5) challan is issued for a supply and whether the form files it under "other than by way of supply" is exactly the
  unconfirmed reading (owner list S30). **IT IS NOT A GAP, AND THAT IS THE DECISION**: `payload_gaps` is read by three
  things that mean something specific by it, the screen's "validated" status (any gap saves the return as a draft, so a
  sentence true of EVERY return would have made every return a draft for ever), the GSTR-3B tie-out (which lists each
  withheld gap as a document held out of the GSTR-1 that explains a difference in taxable value, and a challan has none)
  and the red "n not declared" count. A test holds that six challans in the books leave the gap kinds exactly as none do.
  **An unknown is never a count**: a failed read is `read` False, `count` None and a sentence saying the challans could not
  be read (reported through `capture_soft_failure`, the return still builds), and a genuine zero is "the books record no
  delivery challan issued in this period". The window is the QRMP quarter for a quarterly registration, both ends
  inclusive, and the read is the client's own and the firm's own (another client's and another firm's challans are seeded
  in the test). The rebuild that compares a filed return with the books (`drift_since_filing`) passes
  `with_table_13_coverage=False` and gets `None`, so an amendment build does not pay one more request per earlier period.
  **The screens** show the server's sentences as served (`Gstr1Findings`, both GSTR-1 screens): a standing note in the slate
  tone ("what this build looked at"), and the challan sentence in the attention tone when the books hold challans or the
  register could not be read; the panel holds no nature name (a source guard) and renders on the coverage alone. The same
  change fixes a small falseness beside it: the firm-level screen's red "n not declared" counted EVERY gap, including the
  rows whose own sentence says they ARE filed (a quarterly filer's two caveats read "2 not declared"); it counts what the
  server says is held out now, by the one definition the panel uses (`heldOutGaps`). **Two honest limits**: the coverage is
  shown at BUILD time only (the saved return stores named keys and not this one, so a reopened saved return shows no note),
  and the screen's `readyToFile` still counts EVERY gap, reported rows included, so a quarterly filer's return is saved as a
  draft while the red count shows none; the two now disagree and which is right is left as it was, for the CA's call. **Not built, and why**: the four
  challan natures (and the receipt, payment and refund vouchers and the self-invoices of inward supplies) as serial
  ranges through `document_series`, which wait on the readings in owner list S30; the raw `POST /gst/gstr1/build`, whose
  invoices are the caller's and not the books', carries no coverage.

  **An advance received net of income tax is the money and the tax** (POST-A-775, 23-12-2026; `advance_vouchers.received_paise`). Section 2(31) makes the consideration any payment "in money or otherwise", and the customer pays the tax withheld for that supply. The one function is read by Table 11A, Table 3.1(a), Table 11B and the voucher, and the voucher and the return's working say the tax is in the figure.


- **A UNIT QUANTITY CODE IS A CODE, NOT A WORD, and the one module that knew
  which codes exist had ZERO IMPORTERS.** `models/uqc.py` held CBIC's fixed
  44-code list and named, in its own docstring, every place it was meant to be
  used; three validators cited `VALID_UQC_CODES` in their COMMENTS and none
  imported it. So `gstr1_builder` put `line.unit` straight into Table 12's
  `uqc` and three things reached a return unremarked: **`'PIECES'`** where the
  code is `PCS`, **`None`** — a JSON null where the schema wants a string — and
  **10 BOX + 5 PCS summed to 15 and filed as BOX**, a quantity that is not a
  quantity of either. The same `public.tds_section_limits` shape: a module
  whose name reads like the authority and which nothing reads.
  `domain/gst/uqc.py` is the authority now, with the RULE over the list —
  `problem_with` is shaped like `gstin.problem_with` deliberately, one shape
  for "what is wrong with this identifier". It moved out of `models/` because
  that is the API boundary and a domain module importing from it is the wrong
  direction, the same reasoning that moved Schedule II Part C out of
  `routers/fixed_assets.py`; `models/uqc.py` re-exports.
  **NOTHING REFUSES, AND THAT IS GST-29's SPLIT APPLIED TO A DIFFERENT
  IDENTIFIER.** The carve-out the old validators recorded is still right — a
  product or a line may carry a pre-dropdown free-text unit (`HRS` for service
  hours), and refusing at the API boundary would make that row un-editable for
  any unrelated change. What was wrong was the conclusion drawn from it, *"the
  dropdown only offers valid UQC codes, so new data is compliant by
  construction"*, which is a claim about EVERY write door — and this codebase
  has found that claim false twice already. So the document is never refused
  and the RETURN reports, as `payload_gaps`, which the GSTR-1 screen already
  renders. The three answers are **NOT interchangeable** and a test says so:
  an absent unit cites Rule 46(i), a wrong one names the code it probably
  meant (`closest_code` is a suggestion and never a substitution, matched on
  the LABEL rather than by edit distance, which would pair `TON` with `TUB`),
  and (until 17-12-2026) a mixture named both units and said the quantity was
  their sum. **SINCE 17-12-2026 A UNIT IS ITS OWN ROW (POST-A-728 (2)).** The
  form gives each Table 12 row one UQC and does not limit an HSN to one row,
  and GSTN's Returns Offline Tool treats a row as a duplicate only when HSN,
  UQC and rate all match, so the builder keys a row on (tab, HSN, UQC, rate):
  10 BOX and 5 PCS under one HSN are two rows with their own quantities, and
  the mixed-unit gap and `uqc.one_unit_for` are retired.
  **AND NO FEEDER MAY INVENT A UNIT.** `GAP_UQC_NOT_RECORDED` was written,
  tested and UNREACHABLE from production: `gst_return_service` passed
  `r.get("unit") or "OTH"` and `routers/gst` `or "NOS"`, both valid codes, so
  an unrecorded unit arrived at the builder indistinguishable from a recorded
  one — and "NOS" is the worse invention, asserting the goods were counted in
  NUMBERS. Table 12's `uqc` is a string in the schema so something must be
  filed, and `OTH` (OTHERS) still is; what MOVED is where, to the one place
  the row is built, beside the gap naming the absence. The FILED value is
  unchanged.
  **A GAP HAS TWO KINDS AND THE SERVER SAYS WHICH.** `REPORTED_NOT_WITHHELD`
  has been the builder's vocabulary since GST-18 and nothing carried it across
  the wire, so `Gstr1Findings` headed the whole list "Not declared in this
  return" — which the reported kinds' own reasons contradict ("Table 12 files
  the code exactly as recorded"). `stamp_withheld` answers per gap and the
  panel renders two groups; the browser keeps NO list of kinds, the Schedule
  III caption lesson, and an ABSENT `withheld` reads as withheld so a frontend
  ahead of its backend renders exactly as before. `gst_return_service`'s two
  quarterly caveats used to carry the literal kind `"REPORTED_NOT_WITHHELD"` —
  the NAME of the set, which is not a member of it, so `withheld_gaps`
  classified them as documents held out; they carry `GAP_RETURN_CAVEAT` now.
  **ALL SIX DOORS ASK THE AUTHORITY** — `ServiceCatalogueIn`/`UpdateIn`,
  `InvoiceLineIn`, `PurchaseBillLineIn`, `FirmHsnLibraryIn`/`UpdateIn` — and
  the last pair had **no validator at all**, which mattered most because
  `routers/hsn.py` serves that `uqc` as a HINT that pre-fills an invoice line,
  so a value typed there propagates. The guard derives the door list from the
  AST and checks PER CLASS, because a module-level walk passes when only one of
  a create/PATCH pair is guarded. **`apps/web/lib/constants/uqc.ts` is the
  keystroke mirror** — seven editors render their dropdown from it — pinned
  from the PYTHON side, the Schedule III caption lesson: a guard in `apps/web`
  asserting the browser against a copy of itself passes whenever both drift
  together. There is deliberately **no endpoint**: a 44-entry constant that
  moves by CBIC notification would be a Singapore-to-Mumbai round trip, and the
  parity test already prevents the drift an endpoint would.

- **An e-way bill's validity is arithmetic on the distance, and the distance is a
  field nobody used to ask for.** Rule 138(10) as amended by Notification
  94/2020-CT: one day per **200 km or part thereof**, or per **20 km** for Over
  Dimensional Cargo "or multimodal shipment in which at least one leg involves
  transport by ship" (inserted by 31/2019-CT) — and "one day" expires "at midnight of the day
  immediately following the date of generation" (Explanation 1), not after a rolling 24 hours.
  **What is served is the day of generation plus the days granted, valid through that day**,
  and CBIC's own FAQ settles it (stored 27-12-2026, POST-A-931): a bill made at 00:04 or at
  23:58 on 14 March has its first day end at the midnight between 15 and 16 March.
  `EwayValidity.valid_upto` is a `date` for that reason; it was a time of day one day early
  that every caller cut to its date. **The portal's clock starts at the first entry in Part B**,
  which the record does not hold, so the answer says it is counted from the date of the bill
  (never longer than the truth). `domain/gst/eway_validity.py`
  computes it; the Prepare screen now asks for distance, vehicle type and transport
  mode; `GET /api/eway-bill/records/{id}/validity` pre-fills the expiry, which used
  to default to TODAY. **The portal stays authoritative** — every answer carries
  `source`, a recorded date that disagrees is reported and never refused, and a
  missing distance returns a named gap rather than a guess. **The slabs were read
  off CBIC's consolidated CGST Rules (stored) on 17-12-2026**, ship limb included;
  this record graded them `[S]` and named only Over Dimensional Cargo until then
  (POST-A-732), while the code already carried both limbs.
  Two deliberate refusals: the **20 km slab keys only on `vehicle_type =
  'over_dimensional'`** (the value the CHECK actually allows), and a
  `transport_mode = 'ship'` row takes the ordinary slab with a caveat, because the
  row cannot distinguish a multimodal ship LEG from a movement wholly by ship and
  the generous reading is the one that shows an expired bill as live.

## From CLAUDE.md section: Reporting performance — the rule, not a preference

**A LIVE E-WAY BILL SAYS WHEN IT LAPSES, AND THAT IS NOT A COMPLIANCE ROW**
(SALES-28's other half). `eway_validity` has computed Rule 138(10)'s answer
since SALES-28's first half and `/records/{id}/validity` served it — to somebody
who had already opened that one record. A bill that lapses while the lorry is
moving exposes the consignment to detention and seizure under CGST §129, and the
extension path (the proviso to Rule 138(10)) existed the whole time with nothing
to prompt it. `domain/gst/eway_expiry.py` is the rule and
`GET /api/eway-bill/expiring` serves it FIRM-WIDE through `effective_client_ids`
— None means firm-wide and an EMPTY set means nothing, never "no filter".
**NOTHING IS FILED FOR AN E-WAY BILL**, so it is its own panel above the
deadlines table rather than a `ComplianceEntry` in it: that shape carries a
`filing_status` and a Mark Filed action, and folding this in would mean
inventing a `compliance_type` and offering a button that means nothing. The same
reasoning that keeps the filing demo off the deadline list.
**THE RECORDED DATE WINS AND THE ANSWER SAYS WHICH IT USED** — NIC may know what
this cannot, a leg by ship or an extension already granted — and a computed date
is used only where the record carries none.
**MIDNIGHT, NOT A ROLLING DAY**: the Explanation to Rule 138(10) expires a day at
midnight, so a bill valid upto the 20th is good all of the 20th and
`expires_today` is its OWN bucket — the one a naive `<` reads as fine, and the
last chance to extend. A bill whose expiry cannot be told at all is LISTED as
undeterminable rather than dropped, the `table_4a_gaps` discipline. **The EWB JSON
payload stayed REFUSED with GST-32**, for the same document: a wrong field NAME
fails visibly at the portal, a misremembered field MEANING generates a real
document with wrong figures. The portal's own tools have since been read (POST-B-116).

**And goods on a delivery challan are asked Rule 138 on what the challan declares, and a record names the challan** (POST-A-439, migration 860, 23-12-2026). `domain/gst/eway.assess_challan` serves the verdict with the challan. Rule 138(1)(ii) reaches a movement "for reasons other than supply", and Explanation 2 values the consignment on the challan. **A challan that is not a supply charges no tax, which the invoice's own rule reads as exempt goods**, so it is valued here instead and the exemption is a named gap: the challan does not say it. Goods a principal sends to a job worker in another State need one whatever they are worth (the third proviso). No value on the challan is undetermined, never small. Rule 138(14)'s State-notified areas and the 20 km weighbridge movement are said, not applied. A challan that IS a supply is asked the invoice's question (`assess`), whose sentences the browser copy is pinned to and which were not changed. A record is offered on a DRAFT too, because the rule wants the bill before the goods move, and several may name one challan. Why the goods move is held in the portal's own words only for its bulk file (POST-B-116). The forms are the invoice's own, moved to `components/invoices/ComplianceForms`.

## From CLAUDE.md section: GSTR-2B reconciliation — the books are read in `apps/api`, and the answer is kept

- **§16(2)(aa) IS ASKED OF EACH DOCUMENT, AND RULE 36(4) WAS APPLIED TO A
  PER-HEAD SUM** (GST-19). `_apply_rule_36_4_cap` compared book IGST against 2B
  IGST and trimmed one to the other, so a month with one ₹18,000 bill the
  supplier never filed and another where 2B carried ₹18,000 MORE than the books
  **netted to zero, the cap never fired, and the return claimed credit on an
  invoice nobody furnished**. `domain/gst/rule_36_4.py` is the rule.
  **BOTH TESTS APPLY AND THE LOWER SURVIVES** — they are two conditions, not
  one rule with two implementations — so the pass can only ever withhold MORE,
  never release credit the aggregate cap held back. **It matches nothing**: the
  2B reconciliation (migration 340) has written `purchase_bill_id`,
  `match_status`, `itc_available` and `itc_unavailable_reason_code` on every
  row it matched since it was built and the return read none of them, and a
  second matcher would disagree with the reconciliation the CA is looking at.
  Rule 36(4)'s provisional buffer (20%, then 10%, then 5%) was withdrawn by
  Notification 40/2021-Central Tax w.e.f. 01-01-2022, when §16(2)(aa) came in —
  so there is no grace and the question stopped being "how much more than 2B"
  and became "which documents are in it".
  **SIX VERDICTS, AND NONE COLLAPSES INTO ANOTHER, because what the CA does
  next differs per verdict.** `not_in_2b` means chase the SUPPLIER;
  `blocked_by_2b` means the portal has ALREADY refused it (2B's `rsn` "P" is
  the place of supply, "C" a return furnished after §16(4)'s cut-off) so the
  action is to read the DOCUMENT — reading the second as the first sends a CA
  to phone somebody who has done nothing wrong, which is why the blocked rows
  had to stop being dropped in the query and are filtered a step later by
  `_2a_counting_towards_the_cap` instead. `self_assessed` is reverse charge,
  allowed in full and NAMED — §16(2)(aa) conditions the credit on a SUPPLIER's
  furnished invoice, and this tax is self-assessed and paid in cash, so 2B
  structurally cannot carry it and withholding it takes back credit already
  paid over; it is asked FIRST, before the key, because a §9(4) supply from an
  unregistered supplier has no 2B row by construction. `more_than_2b` caps PER
  HEAD and never on the total (a bill booked as IGST that the supplier filed as
  CGST+SGST is not a matching total, it is two wrong heads) and never caps a
  negative note UP: the rule withholds, it never grants.
  **`not_assessed` IS THE VERDICT THAT KEEPS THE OTHERS HONEST.**
  `purchase_bill_id` is written ONCE, at upload, against the bills that existed
  THEN — `read_book_bills` reads exactly that period's — so a bill entered on
  the 20th, after the month's 2B was reconciled on the 14th, carries no keyed
  row and is indistinguishable by the map alone from one the supplier never
  filed. The DIRECTION of the error decides it: withholding wrongly costs the
  client real money on a return they are about to file and is invisible, while
  allowing wrongly leaves the aggregate cap doing what it did before with a
  sentence saying to re-reconcile. The test is the bill's **`created_at`** against
  its period's own `reconciled_at` — `created_at` deliberately, because a
  payment allocation, a TDS correction and a status change all move
  `updated_at` without touching anything §16(2)(aa) matches on and would report
  most of a busy register as unexamined. `_header_row` **stamps
  `reconciled_at` itself** rather than leaving it to migration 341's `DEFAULT
  now()`, which fires against a real Postgres and against nothing else: without
  that, mock mode treats every bill as unexamined and the pass is inert there
  while it fires in production, which is a statutory figure differing between
  the two.
  **A DOCUMENT WITH NO CREDIT LEFT IS NOT A RULE 36(4) QUESTION**: §17(5)
  blocked tax is subtracted before a document reaches the module, so a bill
  whose whole tax is blocked has nothing to withhold and must not appear in the
  withheld list with ₹0 against it — the one screen whose value is that every
  row needs an action. An **import of goods** and a **bank charge carrying GST**
  keep the aggregate treatment and are NAMED: neither has a supplier invoice to
  key a 2B row on (2B communicates an import in its own `impg` section), and the
  import figure is added back before the two answers are compared or the
  per-document total would be lower every time simply by being short of it.
  **Only the WITHHELD documents travel** on the payload — a month's whole
  purchase register for an answer that is a handful of rows would be a read
  proportional to transaction volume — and the GSTR-3B screen renders them with
  the served sentence rather than composing its own.

- **RULE 43 IS BUILT AND RULE 42 IS NOT, and the missing input was never the
  arithmetic** (FA-19). A client making both taxable and exempt supplies
  reverses one-sixtieth of the credit on each COMMON capital good every month
  for five years, apportioned by exempt turnover — Tc, Tm, Tr, Te, per head
  because Rule 43(2) says so. `domain/gst/rule_43.py` is the authority,
  `services/gst_rule_43_service.py` fetches its two inputs, and
  `GET /api/gst-workspace/itc/rule-43` serves the working beside the return.
  **The one fact nobody held was which of Rule 43(1)'s three uses an asset is
  put to** — the tax split has been on `fixed_assets` since migration 343 —
  so migration 372 adds `rule_43_use`, nullable, no default, CHECKed to
  `common | exclusively_exempt | exclusively_taxable`. **A NULL is REFUSED and
  NAMED, never assumed**, because guessing is unsafe in both directions:
  assuming common reverses credit §16(1) gives, assuming exclusively taxable
  leaves Te undeclared with Rule 43(1)(h) interest running on it. Same shape as
  `vendors.msme_status`. **E and F come from
  `gst_return_service.outward_turnover`**, which builds the outward side
  through the same `_outward_transactions` `gstr3b_from_books` uses — extracted
  rather than copied, so a working and its return cannot disagree about what
  was supplied. E is nil-rated + exempt + non-GST (§2(47) reading in §2(78)) and
  **deliberately NOT zero-rated** (IGST §16(1) allows that credit and 43(1)(b)
  names such supplies as other than exempted); F is all four (§2(112)).
  ⚠️ **An OUTWARD supply the RECIPIENT pays tax on is missing from F**, because
  `compute_gstr3b` accumulates a taxable supply only `if not
  s.is_reverse_charge` — right for Table 3.1(a) and wrong for §2(112), which
  excludes only INWARD reverse-charge supplies. A GTA's or an advocate's own
  outward supplies are their turnover. A smaller F makes Te LARGER, which is
  the safe direction, and the answer SAYS so for the period rather than being
  silently generous. **Te
  rounds UP** — it is added to output tax and 43(1)(h) charges interest, so
  understating it is a shortfall that grows; the division happens ONCE on the
  aggregate, not per asset. **It POSTS NOTHING**: the CA raises the reversal
  journal and registers it with ground `rule_43`, which
  `itc_register_service` has accepted since migration 362 and nothing could
  produce a figure for. What was named here as not modelled is built: Rule 42 on 12-12-2026
  (POST-B-093), and the change of use and the Explanations' exclusions on 28-12-2026 (POST-B-111, the entry at the end of this file).

- **THE MAIN GSTR-1 BUILD CARRIES THE AMENDMENTS THE PERIOD OWES, AND THE DEDUPE IS WHAT MAKES DEFAULT-ON SAFE** (gst-33). CGST s.37: a filed GSTR-1 is never revised, so a correction to an earlier period is declared in a LATER return's Tables 9A (b2ba/b2cla/expa), 9C (cdnra/cdnura) and 10 (b2csa). They came from a second route into a second file, so the file the GSTR-1 screen produced by default was the one WITHOUT them. The audit's fix, "include them by default", is unsound alone: `outstanding_amendments` diffs earlier filed returns against the books and nothing records a correction declared in a later return, so default-on re-proposes the same correction every month (a scratch test proved it before any code). `gst_amendment_service.declared_entries` (the inverse of `group_amendments`) and `split_already_declared` read what SUBMITTED later returns already declared and remove it, reported as `already_declared`. `POST /api/gst/gstr1/from-books` takes `include_amendments` (default true) and shares `_with_outstanding_amendments` with the with-amendments route; the payload carries an `amendments` block. **A failure computing them is an HTTP 500 naming the switch, never a silent plain build**, because a file quietly lacking the corrections is the defect. Both screens render `components/gst/Gstr1Amendments.tsx` (one component, like `Gstr1Findings`); an absent block renders nothing and an absent count is never shown as 0. A document cancelled after filing has no single right correction and is listed as a decision, not put in the file. Nothing is sent to a portal. **THE EARLIER PERIODS ARE REBUILT FOUR AT A TIME (POST-A-265, 1-11-2026, the wall clock only).** The build asks `gstr1_exceptions` once per earlier filed period and each answer rebuilds that period's GSTR-1 from the books, about 0.9 s apiece measured on 19-10-2026, so a February build waited on ten of them one after another and a late-year one on up to nineteen, against a browser that gives up at 45 s and never retries. `gst_amendment_service._exception_reports` now runs them through ONE pool for the whole process of at most `_MAX_PARALLEL_REBUILDS` (4) workers (so ten partners pressing Build at once hold four reads, not forty), each in a copy of the caller's context, the pattern `domain/reporting/sources.py` and `hub_service` use with a shared client, and returns the reports IN THE ORDER OF THE PERIODS so the lists are built oldest first as before; **a period that raises stops the rest as it did when they ran one after another** (tasks are taken in submission order, so the ones not yet started are cancelled, the ones in flight are waited for, and the exception raised is the lowest-numbered period's). Nothing about WHAT is compared changed (`drift_since_filing` is still the one comparison the tie-out shares). **Measured:** with a stub of 0.9 s per period, ten periods took 9.0 s one at a time and 2.7 s four at a time; that is a simulation of the wait and not a measurement against the live database. **Not done, and the item stays open:** the reads are the same (each period is rebuilt once per build, N rebuilds and N-squared over a year); the real fix reads the books once and compares every filed payload in one pass, pinned to the per-period answers by a parity test, and the live deployment should be measured before and after. **Independent review (1-11-2026):** it could not break the claim that the answer is the sequential one, and found two real gaps now fixed (the ceiling was per request and a failure ran every remaining period); it also named a latent one not fixed, that sharing one client across threads is safe only because `core/supabase_client._force_http1` took effect (`tests/test_supabase_client_is_not_http2.py` holds that today). **Verified:** 9 tests (the outstanding amendments of a seeded client with three drifted months are identical one at a time and four at a time and the case proposes at least three periods; every period asked once; order; ceiling; the ceiling across three simultaneous requests; inline for one; first failure in order; a failure cancels the periods not yet started; the caller's context), nine mutants (sequential, unordered, no context copy, unbounded, the first finished failure raised, a period dropped, no cancellation, a pool per request, the highest-numbered failure raised) each failing one.
- **A GSTR-2B FILE SAYS WHICH MONTH IT IS FOR AND WHOSE IT IS, AND THE UPLOAD BELIEVES THE FILE** (gst-09). The 2B tab asked for a typed MMYYYY and a pasted JSON although `data.rtnprd` and `data.gstin` were both parsed and used for nothing. Worse, a typed month that disagreed with the file was WARNED about and the documents were then written under the TYPED month, replacing that month's correct reconciliation with another month's documents matched against the wrong month's bills (the Rule 36(4) working and the s.16(2)(aa) credit then came from the wrong file); and the GSTIN was compared with nothing. `domain/gst/gstr2b_intake.assess` is the rule: the file decides the month and a typed one is only a check, a disagreement refuses the file and picks NEITHER (`SalesInvoiceIn`'s shape), the file's GSTIN must be one the client holds (`registrations.resolve`'s refusal, never the primary), a file with no GSTIN or no month is refused, and with no registrations supplied (mock mode) the answer says 'not checked' and never 'matched'. `POST /gstr2b/upload` 422s before any read or write and **keeps no copy of a refused file** (it is another taxpayer's supplier list); `POST /gstr2b/inspect` (gst:compute, writes nothing) asks the same question through the same `_2b_intake` so the screen can say it beside the file name, and a test asserts the two agree. The writing service asks the period half again, because a check on one door is one caller from being none. The screen is a file chooser with drag and drop: no period box, no textarea, the upload enabled only for a file the server cleared, the request carrying no period. The page's own `apiFetch` read `res.json()` for every status, so every 422 on it showed 'Upload failed'; it goes through `errorMessage` and joins that guard's list. **Deliberately not done**: the portal's Excel download (its layout could not be read here); splitting bills by registration (open work: attributing each document to a registration), so a client with several registrations keeps ONE reconciliation per month and a second registration's 2B matches against all the client's bills and REPLACES the first's, named on every answer as `registration_caveat` rather than refused, since refusing would make such a client impossible to reconcile. The 2B tab was driven once in Chromium against the real API on 8-9 October 2026 (same, newer and older download, PRE-A-001); the rest is held by source guards.

- **A 2B FILE IS ROUTED BY THE GSTIN INSIDE IT, A PROBABLE MATCH IS ONLY EVER A SUGGESTION, A DRAFT BILL IS ADDRESSED BY KEY AND RATED FROM THE FILE, AND THE s.16(4) RADAR NEVER RESTATES THE DATE** (gst-10, gst-12, gst-13, gst-15). Four things sat on the GSTR-2B reconciliation and each was a place a CA had to do by hand what the file or the books already said.
  **Routing (gst-10).** A 2B was reconciled one client at a time with the CA choosing the client BEFORE the file, although `data.gstin` says whose it is. `POST /api/gst-workspace/gstr2b/bulk` takes files and nothing else - no client, no month - and answers one row per file (`reconciled`, `unmatched_gstin`, `ambiguous_gstin`, `refused`, `unreadable`, `failed`). `domain/gst/gstr2b_routing.route` matches the GSTIN against `clients.gstin` and `client_gst_registrations` of the CALLER'S FIRM, narrowed to `effective_client_ids` (None every client, a set exactly those, an EMPTY set nothing and never 'no filter'). **Nothing defaults**: a GSTIN no client holds is reported and not stored even where the firm has one client; a GSTIN two clients hold is ambiguous and goes to neither; a client outside the caller's book reads in the SAME words as a GSTIN nobody holds, because a different sentence would be an oracle for another person's client (`assert_client_access` answers 404 for the same reason); and `can_access_client` is asked again per routed client. It is the single upload repeated, not a second reconciler - `gstr2b_intake.assess`, `reconcile_2b`, and `keep_upload` / `log_discrepancies`, extracted from the single route so the kept file has one writer. Two files for one client and month in one request reconcile the first and REFUSE the second naming it; across requests every result carries `replaced_earlier`, so a stale download among sixty cannot overwrite a newer one without a word. The answer is a summary per file, never the matches. A request takes five files and the screen sends one at a time (`lib/api` aborts at 45 seconds and never retries; there is no background job to lose on a restart). **Not done**: no job queue, no cross-request refusal of a replace, no Excel, no per-registration split of the client's bills (the `registration_caveat` still applies), and no read-back of what a drop did after the screen is closed.
  **Probable matches (gst-12).** A bill under a GSTIN with one character wrong came back as two unrelated rows and nothing said they were one invoice. `domain/gst/itc_probable.suggest` reads the two leftover lists and offers pairs of three kinds - same folded number under a different or absent GSTIN, same GSTIN with a number a typing slip away, same supplier/day/exact amounts with an unrelated number - each needing a second and usually a third fact (INV-41 and INV-42 are one digit apart and are not the same invoice), graded `strong` or `possible` with the sentences that earned it, never a percentage. **It is computed AFTER the rows are written and persisted nowhere**: `reconcile` is untouched and still has no tolerance (a test asserts the matcher neither imports the module nor mentions its band), the stored row keeps `purchase_bill_id` empty, and `rule_36_4` goes on withholding the credit until the CA corrects the bill and re-runs. The finding's 'off by Rs 1' case is deliberately not a kind: same GSTIN and number is already ONE `amount_mismatch` row. **Not done**: no one-to-one assignment (picking a winner is the guess this exists to avoid), no re-run from stored rows, and no suggestion on a reopened tab.
  **Draft bill from a 2B document (gst-13).** `POST /api/purchase-bills/from-2b` takes the document's ADDRESS (client, period, section, type, supplier GSTIN, number) and no figure; the figures come off the stored `gstr2a_records` row and the rates off the kept uploaded file, whose document must reproduce the stored totals to the paisa or the draft is refused with 'upload the file again'. The parser now keeps each rate line (`RateLine`) and 2B's `rev` flag because tax divided by taxable would give 11.5% for a 5% line and an 18% line. The lines go through the ONE bill engine, so the result is `draft`: no journal, no credit, and `read_book_bills` counts only received bills, so the row stays `missing_in_books` until the CA receives the bill and the next reconciliation matches it BY KEY. **There is deliberately no stored link** - writing `purchase_bill_id` at draft time would make a bill nobody has received read as matched to `status_for_bills` and `rule_36_4`. `bill_no` is the supplier's own number exactly as filed. Refused, each with its own sentence: reverse charge (whether s.9(3)/(4) applies is the CA's answer), amendment, credit note, debit note, import, a line with no stated rate, no vendor with that GSTIN, two live vendors with it, a document already matched. `agrees_with_2b` names every head where the engine's arithmetic differs from the supplier's (a paisa of rounding, or a vendor recorded in another State) and adjusts neither. **Not done**: no vendor is created, no HSN/unit/product or s.17(5) decision is invented, and the receive path is untouched.
  **The s.16(4) radar (gst-15).** `correction_window` had answered 'when does this year close' since GST-09 and nothing laid it against the credit. `GET /api/gst-workspace/itc/time-bar` lists, nearest lapse first, the bills the per-document s.16(2)(aa) pass WITHHOLDS (`not_in_2b`, or the excess of `more_than_2b`, net of s.17(5)) and the 2B documents the books have no bill for, each with the date from `correction_window.window_for` - **the date is never restated** (a test asserts the module calls neither `november_30_cutoff` nor `date(y, 11, 30)`, because `november_30_cutoff` alone tells a CA a window is open when an early GSTR-9 has shut it) - and **the year is the INVOICE'S**, so a 31 March bill and a 1 April bill lapse a year apart. What is not a deadline is said, not hidden: a bill the portal itself marked ITC-unavailable is counted with no date, a bill recorded after its month's reconciliation is named as needing a re-run, and a month with no 2B reconciled is listed as a MONTH with its own date and is not judged - an empty list is never a clean bill of health. A closed window is still reported. Verdicts come from the same `rule_36_4.assess` and the return's own helpers, asked per reconciled month. **Not done**: the read was still proportional to the window's bills and a late-filed April invoice read as two rows (both closed by POST-A-062, its own entry below); the 14th-of-the-next-month 2B generation day is `[S]`.

- **THE GSTR-3B IS TIED OUT AGAINST THE GSTR-1 THAT WAS FILED, AND A NIL THERE SAYS WHICH KIND** (GST-07). From the July 2025 tax period the portal fills Table 3.1 from the period's GSTR-1 and locks it (GSTN advisory 606), so an invoice raised after the GSTR-1 was filed makes the books-built 3B differ from the one the portal will show. `domain/gst/gstr1_3b_tie_out.py` compares the two in exact paise and attributes a difference to a cause (documents changed since filing, via the same `gst_exception_service` read the Amendments tab uses; bank receipts and asset disposals no GSTR-1 can carry; builder classification). **It reports and adjusts neither return.** 3.1(a) and 3.1(b) are compared TOGETHER because a note carries no parent-treatment marker and the portal's deemed-export routing could not be confirmed. **NOT FILED is its own state and carries no figures**: a period with nothing filed (or only a draft) has nothing to be equal to, which is not the same as agreeing. The filed return's rupee figures come back through `gstr9_builder.paise_of`, never `int(v * 100)`. Named as not compared: outward reverse-charge, amendment tables in the filed payload, GSTR-1A/IFF. The July 2025 lock is a `[S]` named constant, `VERIFIED` False. It rides on `gstr3b_from_books` as `gstr1_tie_out` and both GSTR-3B screens render it through `Gstr3bFindings`.

- **FORM GST ITC-04 IS DERIVED FROM THE JOB-WORK CHALLANS, GOODS COME BACK IN LOTS, AND THE PERIOD IS NOT CHOSEN** (GST-30, migration 462). `itc_04_period` used to return a refusal and stop, and a challan held ONE date, `received_back_on`, for the whole of its goods coming back, so 'one challan sent, part returned' could not be recorded. `delivery_challan_returns` holds one row per lot against the challan LINE (quantity returned, date, the job worker's own challan and nature of work as nullable no-default columns, quantity lost or wasted) and **stores no balance** (what is outstanding is the line's quantity less its returns, derived on every read, migration 278's reasoning). `domain/gst/itc_04.py` is the authority for Table 4, Table 5A (one row per return against the ORIGINAL challan, which may belong to an earlier period) and per-line balances. **THE s.143 CLOCK IS THE CHALLAN'S OWN**: a part return reduces what is left to be deemed supplied and never moves the day the goods left, which is the day s.143(3) deems them supplied; the figure at stake is the balance's share, rounded UP. **THE CADENCE IS NOT CHOSEN**: Rule 45(3) turns on the principal's own preceding-year turnover and a limit this environment could not confirm, so `windows_for` lists every reading's windows (quarterly, half-yearly, annual) with their own due dates and none is `chosen`; a turnover on record is context only; all `[S]`, `VERIFIED` False. **Lost or wasted quantity is recorded and NEVER subtracted from the balance** (the larger balance cannot hide a deemed supply), so a challan with waste never stamps itself received back. Tables 5B/5C, the tax on a deemed supply, the moulds-and-dies type and the form's numbering are NAMED on every answer. `POST /api/sales-cycle/challans/{id}/returns` refuses (never clamps) more than was sent, an impossible date, a draft/cancelled/non-job-work/already-received-back challan, and a line this client does not hold (one fixed 404; the path's challan must be the line's own); the last lot stamps `received_back_on` in the same database call that records it (`record_challan_lot_atomic`, migration 585; `record_goods_back`, the second request that used to do it, is gone). Migration 462's rollback REFUSES while a challan is part returned. **392's rollback test now rolls 462 back first**, because 462's table holds foreign keys into both of 392's. Nothing is filed and nothing is posted. **The whole-challan amendment door is held to the same rules (POST-A-383, 6-11-2026):** the status "received back" stops the same clock, so it is never set without a day (in the amendment or already on the row), a back day or that status on a cancelled challan is refused in the lot door's own sentence (`delivery_challan.not_issued_sentence`, one function for both doors), and a whole-challan day is not earlier than a lot already recorded against the same challan; a DRAFT is refused a back day since POST-A-398 (7-11-2026): **A CHALLAN IS MADE A DRAFT AND ISSUED BY ONE DOOR**, `sales_cycle_service.issue_challan` (`POST /api/sales-cycle/challans/{id}/issue`), which asks that it is a draft of the named client with goods on it, dated no later than India's today, that Rule 55(1) has every particular it requires (the consigner is the client) and, for job work, what is sent, and that it does not deliver more than its order has undelivered; it writes `issued` and the moment it was issued (`issued_at`, written once) by a compare-and-set and nothing else, and first asks that the challan's totals say what its lines come to (`header_does_not_add_up_sentence`; POST-A-419). Issuing records that the goods left on the CHALLAN'S OWN DATE, so a period (`deemed_supply_clock(status=…)`) is counted from that date and not from the press, and a draft says what issuing it would mean instead of running one; it is when a job-work challan becomes a row of this form (`SENT_STATUSES`), when its goods start counting as delivered against an order (`STATUSES_THAT_DELIVER_AGAINST_AN_ORDER`, which stops counting them when the whole challan is marked received back) and the only state goods come back on. The amendment door never sets `issued` (`status_change_problem`, decided by `AMENDMENT_MAY_MAKE`), an issued challan keeps what issuing asked of it (`issued_challan_problem`), and a test holds that exactly one function writes the status issued.

  **A CHALLAN RECORDED AS RECEIVED BACK WITH NO DAY IS NAMED ON THE STATEMENT** (POST-A-422, 12-11-2026; no migration). `balances` skips a challan whose
  status says it is back and Table 5A needs a day, so a job-work challan whose status is `received_back` and which records neither a day nor lots (a
  row from a status-only amendment, which POST-A-383 now refuses) had its goods on none of the statement's lists, while the Delivery Challans tab
  named it. `itc_04.received_back_without_a_day` finds them among the challans the statement already loaded (sent in the year, still out, or the
  original of a lot): job work, status `received_back`, no `received_back_on`, and a quantity on some line that no lot accounts for. **Lots count by
  `quantity_returned` alone**, as `balances` and the whole-challan branch of Table 5A do (waste is never subtracted), so a challan whose only lot is
  waste is named and that lot is still a Table 5A row; for that reason the sentence says that "the goods on it that no lot accounts for" are on
  neither list and not that the challan is. **The lots are read whole for these challans** (`itc_04_service.statement` reads every lot of each one,
  whatever year it is dated in, and only when there is one): the year's own read would name a challan fully itemised in another year, or one loaded
  because a single lot falls in this year. A quantity is NAMED and never guessed or added to a table. `statement()` puts one sentence in `gaps`
  before the closing "nothing is filed" line (`statement_gaps(extra)`): the count, up to five numbers and "and N more", and where the day is
  recorded, so the screen that lists `gaps` shows it with no new field. **The remedy is the Delivery Challans tab's box that gives a wholly-back
  challan its day and nothing else**: `record_return` refuses a challan whose status says it is back, so the sentence does not offer to record lots.
  That tab offered the box only for goods with a period running, so a tools-and-moulds challan (`GOODS_KIND_EXCLUDED`, no period under s.143(1)
  second proviso) was named with the fact that the day could not be given from a screen; **since POST-A-431 (13-11-2026) the box is offered to every challan recorded as received back with no day**
  (`owesItsBackDay`, defined in `lib/sales/challanOffers.ts` and used by `SalesCycleTab`: an issued challan with a period running, and ANY challan recorded as back with no day, whatever its period), the amendment door already took the day for any
  challan, and the sentence carries no carve-out. A challan sent in another year is that year's gap.
  **A JOB WORKER WITH NO GSTIN IS GIVEN A STATE FROM THE CHALLAN'S PANEL, IN THE COLUMN THE INTER-STATE BOX WRITES** (POST-A-423, 13-11-2026; no migration). `_job_worker` reads the consignee's GSTIN
  or, failing that, the challan's `place_of_supply` as the job worker's State, and a movement within the client's own State has no place of supply box (CGST Rule 55(1)(viii) asks for it only for an
  inter-State movement), the issue door asks for neither, and no screen changed such a challan's place of supply afterwards (the draft's correction form does, for an inter-State draft), so it was on Table 4
  with `job_worker_not_identified` on every statement and nothing on screen closed it. **One column, one fact**: the place of supply is the State the goods go to, and for goods sent to a job worker that IS the job worker's State, so no second column was
  added and the decision the item asked for (one column, two meanings, or a column of its own) is that they are one meaning. The challan's panel shows `JobWorkerStateBox` for a job-work challan that is not
  cancelled and holds no GSTIN (a draft, an issued and a received-back challan alike), EMPTY or holding the State already recorded, so a wrong pick can be changed and not only a missing one filled in; it writes
  `place_of_supply` through the amendment door (an inline body carrying nothing else), judges no code, says "that is the State already recorded" and sends nothing for the same State, lists the current States
  and Union Territories (`INDIAN_STATES`) and NOT the place-of-supply list (which adds "Other Country" and "Other Territory"; whether a job worker may be recorded as either is POST-A-432, on the owner's list as S31, and the server
  still accepts what the place-of-supply list does), shows in words a recorded value that list cannot offer instead of an empty picker, words what it says by the challan's status (a draft "will be" on the statement; an issued or
  received-back challan "is named until one is recorded"), cannot be cleared, keeps its button (and so the keyboard focus) across a save, and says it records the State only (whether the
  movement is inter-State is the challan's own tick, which it does not change; the Rule 55 table below shows a place of supply only for an inter-State movement). The gap sentence now says where the remedy is, and the audit event records the old and new `place_of_supply` beside the other
  fields that decide a statement. **The two display conditions (`owesItsBackDay`, `jobWorkerHasNoGstin`) live in a pure module, `apps/web/lib/sales/challanOffers.ts`, and are pinned to the statement's own tests
  (`itc_04.is_received_back_without_a_day`, `itc_04._job_worker`) by `shared/challan-offer-vectors.json`, which the web suite and the Python suite both evaluate**, so a drift between what the statement names and
  what a screen offers fails, and a gap is never left with no box. Held by `tests/test_the_itc_04_gaps_about_a_job_worker_state_and_a_back_day_are_closed_through_the_amendment_door.py`,
  `scripts/the-itc-04-gaps-about-a-back-day-and-a-job-workers-state-are-closed-from-the-challans-tab.test.ts` and the Chromium group `job-work-gaps` (four scenarios, including a State recorded, shown again and changed; with the old box condition and no State box
  3 of the 4 fail, the fourth being the absence case). **Not done**: the issue door still asks for neither a GSTIN nor a State (Rule 55 does not, and the statement names the gap), and a recorded State is not
  checked against the client's own State and the inter-State tick: a State other than the client's with the movement not ticked inter-State still gets CGST and SGST rates on Table 4 (the CA's declaration
  stands, and the box says it changes the State only).
  **A CHALLAN THAT HAS BEEN ISSUED OR CANCELLED IS NOT REWRITTEN, AND ITS PLACE OF SUPPLY STAYS OPEN ONLY WHERE IT IS THE JOB WORKER'S STATE** (POST-A-416, 13-11-2026; no migration). The amendment door (`PATCH /api/sales-cycle/challans/{id}`) took `document_no`, `document_date`, `consignee_*`, `place_of_supply` and `is_inter_state` whatever the challan's status, so a challan whose goods had left, which is numbered one after another and dated by the day they went, could be renumbered, re-dated to another past day or given another consignee afterwards; re-dating moved the day its s.143 period counts from and the FORM GST ITC-04 window it falls in, and changing the inter-State flag did not price the lines again (they are priced when the challan is made) while ITC-04 splits the rate by the flag as it stands when the statement is built. `delivery_challan.issued_challan_is_not_rewritten_problem` (pure) now refuses, with a 409 naming the fields and saying what to do for the status the challan is in (cancel it and make a new one while it is issued; it stays as issued once its goods are back; make a new one once it is cancelled), a CHANGE to the number, the date, the consignee's name, GSTIN or address, or the inter-State flag of a challan whose status is `issued`, `received_back` or `cancelled` (`KEEPS_ITS_PARTICULARS`), judged on the status as stored and before anything is written (`_refuse_a_rewrite_of_an_issued_challan`), and the closing write of a patch that touches one of those fields is held to the status that was judged, like a status change or a lines correction, so a draft that another request issued in between is not renumbered. **A cancelled challan is covered because nothing records whether its goods ever left (`issued_at`, migration 585, holds the moment only for a challan issued after it, NULL means not recorded, and a draft that was cancelled never had one) and a cancel followed by a rewrite would otherwise hide what was cancelled**; a cancel and a rewrite in one request are refused as well. Three things are deliberately not a change: a field given the value it already holds (a day is compared by its first ten characters and a GSTIN in capitals, so a client that sends the whole form back is not refused), a particular the challan did not hold (a consignee's GSTIN found later), and what the API leaves open on purpose: the transport details, the notes, the extension under s.143(1), the kind of goods, the invoice a challan is tied to and the day the goods came back. **The screens write only two of those after issue** (the back day, and the job worker's State below); the extension and the kind of goods are left open and DO move the s.143 clock, as a CA's later statutory facts, and the kind of goods cannot be blanked on a job-work challan. **A job-work challan's place of supply stays open while its goods are out**, because it is the job worker's State, which ITC-04 reads and which the challan's panel records after the goods have gone (POST-A-423); on every other challan, and on a cancelled job-work one, it is closed like the rest. **What was read first**: three places in the web update a challan (the received-back box, the job worker's State box, and the draft editor, which is shown for a draft only) and none sends a number, a date or a consignee for an issued challan, so no screen loses a capability; the capability that goes is the API's, and POST-A-383's comparison of an amended sent-day with the days already recorded as back (with `_earliest_recorded_return`) went with it because nothing can reach it now (a whole-challan back day is still compared with the day they went out and with the latest lot). The rules `issued_challan_problem` kept about the date and the consignee of an issued challan were unreachable the same way and were removed; the ones about a job-work challan's kind of goods and an inter-State movement's place of supply remain. **Not done**: a DRAFT's inter-State flag can still change after its lines were priced.
- **AN IRN RECORD IS PREPARED ON THE INVOICE, AND THE FIRM-LEVEL E-INVOICE SCREEN ONLY SHOWS WHAT WAS RECORDED** (POST-A-065, 18-10-2026). `app/einvoice/page.tsx` was a second place to write an IRN record, and a worse one: the CA pasted a client's id into a box, then typed an invoice NUMBER and a date, and the record stored had no `sales_invoice_id` and no GST treatment. The invoice's own compliance panel (`components/invoices/CompliancePanel`) is the first place, and it reads the invoice's treatment (the server refuses a record that contradicts it, `domain/gst/treatment`), carries the LUT reference and says whether the invoice owes an IRN at all. A record with no invoice is invisible to every invoice and to `GET /api/einvoice/missing-irn`, which drops an invoice only when a LIVE record is linked to it, so the CA recorded an IRN and the invoice stayed on the list of those without one. The screen now picks the client by name (`ClientLookup`, the other firm-level tax screens' picker) and loads on the pick, lists the records through `api.einvoice.records`, and for each says where the next step is (`lib/einvoice/recordRow`): a prepared record links to its invoice to record the IRN, a recorded one to the invoice, and a record naming no invoice says so in words and offers nothing to open. It has no create form, no IRN form and no date box (the frozen native-date count falls by one). The server still accepts a record with no invoice, on purpose (an invoice raised outside the product; production holds exactly one such record, already generated), so the screen side is held by `scripts/an-irn-record-is-prepared-as-the-invoice-reads.test.ts`: any screen that creates a record names `sales_invoice_id`, and the firm-level screen posts nothing and goes through `lib/api`. Deliberately NOT done: nothing stops two live records for one invoice and the drawer reads a client's every record to find one (POST-A-263).

- **AN INVOICE HAS ONE LIVE IRN RECORD, ITS RECORDS ARE FOUND BY THE INVOICE, AND THE TWO RECORD LISTS ARE WINDOWS** (POST-A-263, migration 518, 18-10-2026). The invoice drawer found an invoice's e-invoice and e-way bill records by reading ALL the client's, newest first, with no limit, and looking for its invoice among them, so the read grew with the client's history and was cut silently at the row cap, and an older invoice's record was then "not found" and the panel offered to prepare a new one. And nothing stopped that: `einvoice_records` had no uniqueness on the invoice it names and `create_einvoice_record` neither looked for a live record nor refused one. `GET /api/einvoice/records` and `GET /api/eway-bill/records` take `sales_invoice_id` and answer the list-window shape (`{records, returned, has_more, limit, max_limit}`, `core.list_window`), newest first with an id tie-break; `lib/einvoice/invoiceRecords.recordsUrl` is the one place the browser builds the URL (a test fails any other file that spells the client-wide read), the drawer reads both answers through `readWindow` and SAYS when one did not come back whole instead of drawing an empty panel, and the e-invoice screen shows `ListWindowNotice`. The create route asks `live_einvoice_for_invoice` first and answers 409 naming the record that is there (draft, or recorded with its IRN), and a unique violation from two requests at the same moment gets the same refusal. Migration 518 holds the rule in the database: a partial UNIQUE index on `sales_invoice_id` where the invoice is named and the record is not CANCELLED, so any number of cancelled records and one live one (corrected 27-12-2026, POST-A-932: a record cancelled BEFORE it carried an IRN is prepared again, one cancelled after is not, below), and a record naming no invoice is unconstrained. **E-way bills are deliberately not unique**: an invoice may legitimately carry several (a second consignment, a new vehicle). Production held one e-invoice record, naming no invoice, and no e-way bill when this was written, so the index could not fail on existing data. The response SHAPE of both list routes changed from an array to an object; `readWindow` still reads a bare array (the web app deploys minutes ahead of or behind the API), and a caller that wants the old shape must read `.records`. Deliberately NOT done: no uniqueness for an e-way bill, and `create_eway_bill` is untouched. **A CREDIT OR DEBIT NOTE HAS A RECORD OF ITS OWN (POST-A-067, migration 860, 23-12-2026).** `einvoice_records.sales_credit_note_id` and `sales_debit_note_id` name it, a record names at most one document of the four, and one live record per note is a unique index as it is for an invoice. The missing-IRN list carries issued notes to a registered customer or for an export under the same clock (GSTN advisory 543 says "all document types"); a note with no GST against an invoice that charged some is listed AND questioned, because whether it is a section 34 note is the CA's to answer. The record is prepared, recorded and cancelled on the note's own side sheet by `components/gst/IrnRecordSection`, which the self-invoice shares. **MANY IRNs FROM ONE FILE (POST-B-117, the owner's decision of 05-12-2026).** `domain/gst/irn_import` matches an IRN by working the document's own out: it is the SHA-256 of GSTIN, year ("2020-21"), document type and number joined with nothing between, an order settled against the portal's own decoded sample and tested on it, because the text names the four in another order. So an IRN can only land on its own document, a draft or a cancelled one is said and not recorded, and the browser never sends a document id: the confirmation is matched again. No file layout is claimed: IRNs are found by their shape, a CSV or Excel column the server cannot name is asked for with the file's headings, and two columns that could be the date are no answer. The file's digital signature is NOT checked and the screen says so. A self-invoice's IRN is not matched, because whose GSTIN is the supplier's there is settled by no text held. **A CANCELLED IRN SPENDS THE DOCUMENT'S NUMBER (POST-A-932, 27-12-2026).** GSTN's e-invoice FAQ 1.3, question 80: the number of a cancelled IRN can never be used for another, because the IRN is made of the GSTIN, the number, the document type and the year. `domain/gst/irn_cancellation` is the one rule and four places ask it: the create route refuses a second record (409, in words that say to cancel the document in the books and raise a new number), the upload file leaves the document out by name, the import of many IRNs does not bring a cancelled one back to life from an older file, and the missing-IRN list says the document needs a new number. Only a record that CARRIED an IRN counts. The records list of one document serves the sentence (`number_is_spent`) and what the portal asks before a cancellation (`before_you_cancel`: 24 hours, and no active e-way bill, question 79), so the browser words neither. The database's unique index is unchanged: it never knew whether the cancelled record had carried an IRN.

- **A LIST OF RETURNS IS IN TIME ORDER, A FILED RETURN SHOWS THE DATE THE CA STATED, AND THE SEEDED FIRM HAS FILED A YEAR** (PRE-A-004 slice 3a, 19-10-2026). Seeding a year of approved returns showed defects nothing could show before, because no firm had ever held more than a few. **Order.** `GET /api/gst-workspace/returns` and `GET /api/gst-workspace/filing-history` read each store with `.range()` and no ORDER BY, so Postgres answered in physical order and a status change, which rewrites the row, moved it: the history read April after November, January 2026 wherever it landed, and a client with more filed returns than the window lost an arbitrary slice without a word. Both are now `_window_of_returns`: one read of every row's `id` and `period` (a few dozen a year and no payload, because a return's payload grows with the client's volume), ordered latest first by `return_period.chronological_key` ('MMYYYY' by year then month, the annual 'FY2025-26' row after that March, anything unexpected before every real period and never raising) with the id as the tie-break, then the full rows of just the window by id. The answers carry the client's totals (`gstr1_total`, `gstr3b_total`; `gstr1_filed_total`, `gstr3b_filed_total`) and every row carries `period_order`, `chronological_rank` as one integer, so the Filing History tab merges GSTR-1 and GSTR-3B on the server's ranking and does no period arithmetic (it sorted by `created_at`, the order the filings were keyed in). **Date.** The GSTR-3B tie-out answered `filed_at` from the return row's `submitted_at`, the instant somebody pressed "mark filed" here, and printed its first ten characters beside the ARN as though it were the filing date: a November 2025 return keyed in on 19 October 2026 read "filed 2026-10-19", and a UTC slice is the wrong day for the five and a half hours after midnight in India. The date the CA typed (required, never defaulted, PRE-A-007) lives in `filings.filed_date`, which the period lock reads and no screen did. The tie-out now carries `filed_on`, read by `gst_filing_record_service.stated_filed_date` the way the lock reads it (the filing's window contains the period's first day, not deleted, a date present, GSTR-1 only, this client and firm, the earliest wins, so a QRMP quarter's one filing answers for the quarter's key), beside `filed_at` under its own name; the screen prints "filed 12 Sep 2025" when there is a stated date and "recorded 19 Oct 2026" when there is not. **Whose date it is.** `filings` has no GSTIN and `record_filing` updates the row it finds for (client, type, period window), so a client with two registrations has ONE row per period holding whichever was recorded last, with that return's ARN. The date is therefore stated only when the row carries THIS return's ARN or the client holds one registration; otherwise it is None and the screen says "recorded", never another registration's date beside this one's ARN. An unreadable filing table or registrations read loses the date and not the answer (reported through `capture_soft_failure`). The exception report does NOT carry `filed_on`: nothing there prints a date, and the amendment build calls it once per earlier period. **Seeding.** `seed_demo_firm._gst_returns` is the last stage per client with a GSTIN and files every month (every quarter for a QRMP client) except the draft month and, for a QRMP client, its quarter, through the doors a CA presses: `POST /api/gst/gstr1|gstr3b/from-books`, `POST /api/gst-workspace/gstr1|gstr3b`, then `PATCH .../status` validated, ca_approved, submitted with the stated filed date. **The dates are asked of `compliance_engine`**, not restated: a quarterly GSTR-3B is due the 22nd or the 24th by the registration's STATE (Rule 61A), and a restated "24th" filed the Maharashtra QRMP client's three quarters two days late. A monthly GSTR-3B is built with its filing date and a QRMP one without it, because `gstr3b_computer._interest_5_1` takes the MONTHLY due date for any period key (its own docstring says it cannot tell a quarter apart) and a quarter filed on time would be saved claiming months of interest; that limit is the engine's and is not changed here. The ARN is `SEED-GSTR1-102025`, which nothing validates and no portal would issue. A window whose filing date is still to come is skipped and counted (`returns_not_yet_due`), because the product refuses a future filing date and the return would be left saved and approved but unfiled. **A refusal is reported and counted only when it is a finding** (400, 409, 422, the workspace's 200 with success false, the engine's validation errors); 401, 403, 429 and any 5xx stop the run (`ApiRefusal.status`), a call with no answer is reported as such and says the return may have been saved, and the run exits 2 when any return was not filed. On a real stack six monthly clients filed 11 months each and the QRMP client three quarters; the annual-return working now reads "a consolidation of PART of the year, March outstanding" instead of being empty, which is the true state of a firm whose last month is still being entered. The mock-mode harness cannot build a return (it needs the real database client), so `test_the_seeder_actually_seeds.py` switches the stage off, `test_every_body_the_seeder_sends_is_one_its_door_accepts.py` checks its bodies, its three steps in order and that every GST client files exactly the windows its calendar says, and `test_the_seeders_return_stage_tells_a_finding_from_a_dead_run.py` holds the stage's own rules (which refusals continue, the dates against the engine, the draft quarter, the QRMP build). Deliberately NOT done: `period` was still a bare string on about ten GST routes and a malformed one a 500 (done by the period-type entry at the end of this file); GSTR-9 and 9C are not saved by the seeder; and a return filed in the workspace used to leave its compliance obligation open (closed by the next entry).

- **A RETURN RECORDED AS FILED IN THE WORKSPACE CLOSES ITS COMPLIANCE OBLIGATION THROUGH THE ONE DOOR THAT CLOSES ONE, ONLY WHEN IT CAN TELL WHICH OBLIGATION AND WHETHER THEY ARE ALL FILED, AND NEVER FAILS THE FILING** (POST-A-264, 19-10-2026). A GSTR-1 or GSTR-3B can be recorded as filed in two places. The GST workspace's status door wrote the return row and the `filings` row (the period lock) and never touched `compliance_records`, which Deadlines, the client's Compliance tab and the firm dashboard read; the compliance door (`ComplianceRecordService.mark_filed`) closed the obligation and wrote the same `filings` row, and warned (`_unsubmitted_workspace_return`) when the workspace return was not submitted. Only one direction of one agreement existed, so a CA who filed eleven months in the workspace saw eleven Filed returns beside a calendar calling the same eleven overdue: on a seeded year all 25 GST obligations of one client read Not Started and the dashboard counted 384 of 403 overdue. `services/gst_return_closes_obligation.close_for_filed_return` is asked by both status handlers (through `_answered_with_the_obligation`) after the status moves to submitted and the `filings` row is written, and closes the matching obligation **through `mark_filed`**, so the walk through the lifecycle, the audit and timeline rows and the `filings` write stay the one path they always were; the filing row is idempotent on its window, so the second write refreshes the first (one row, the workspace's tax and summary kept) and the obligation carries the CA's stated filed date and the ARN. The answer carries `compliance_obligation: {state, closed, obligation_id, message}` with one of `closed`, `already_filed`, `waiting_for_other_registrations`, `registrations_on_different_cycles`, `not_on_the_calendar`, `not_allowed`, `not_closed`; every message names the return and its period, and the four screens that record a filing (the two client tabs and the two firm-level pages) show the server's sentence when the calendar was left open (`lib/compliance/obligationNote`, which decides nothing; the tabs keep one note per return until dismissed). **The match is the return's own window**: same obligation type, same first day AND same last day, from `return_period.resolve(period, the registration's frequency)`. A QRMP quarter's return and obligation are both keyed by the quarter's first month, but a monthly obligation left behind by a change of frequency starts on the same day and ends a month later; matching on the first day alone closed that stale row for a quarterly return and wrote a second, narrower `filings` row beside the quarter's. **The decisions.** An obligation already Filed or Completed is not touched, ARN and date included (they are the CA's). The obligation is per client and the returns per registration, so for a client with several registrations that file GSTR-1 and GSTR-3B it stays open until EVERY one that was LIVE in the window (a cancelled registration, or one that starts later, files nothing for it) has this period's return recorded as filed, and the answer names the one outstanding and says the CA can mark it from Compliance; **registrations on different cycles decline** (a monthly registration's three returns and a quarterly one's single return do not line up with one obligation, and closing it on the first quarterly filing locked May and June for the monthly registration while its returns were unfiled). Closing an obligation is a compliance write and the GST approval that got us here is a different permission, decided per person, so a caller without `compliance.write` files the return and is told the obligation was left open. **It never fails the filing**, and a walk through the lifecycle that stops part way (it is several writes) is answered with the status the obligation was really left in ("it now reads Ready To File"), never with "nothing changed", and goes to `capture_soft_failure`; a refusal from the compliance door is an answer and not an error, and one that arrives because someone filed the obligation a moment ago is reported as filed. An empty client or firm matches nothing (`find_all` drops an empty filter, which would read every client's calendar). **Reopening a return does not reopen its obligation**, the same as it leaves the period lock; un-filing is the CA's act. Deliberately NOT done: `compliance_calendar`, the `/gst` tracker's own table, which nothing populates (POST-A-208); a re-filed return with a different ARN or date leaves the obligation as the CA first recorded it while `filings` is refreshed; and each filing now makes about ten to fifteen further round trips and four audit and timeline rows (not measured). The seeder reads the answer, counts `obligations_closed`, lists any filed return that left its obligation open (not one that was already filed), and exits 2 for either. An independent read-only review of the first version found the window match, the cancelled and not-yet-live registrations, the different cycles, the two firm-level screens that dropped the answer, and the misleading message after a part-way failure; all are fixed. Verified on a real Postgres and PostgREST: filing March's GSTR-3B for a seeded client closed its obligation with the stated date and ARN, left one `filings` row, wrote five audit rows and moved the dashboard from 384 to 383 overdue.

- **THE §16(4) RADAR READS ONLY THE BILLS WHOSE CREDIT COULD BE WITHHELD, THE
  VERDICT STAYS IN ONE LANGUAGE, AND A BILL FURNISHED IN A LATER MONTH'S 2B IS
  ONE ROW** (POST-A-062, migration 616). What was wrong: `GET
  /api/gst-workspace/itc/time-bar` (gst-15) read every received bill of the
  window's reconciled months, every stored 2B row of them and the suppliers'
  names, and ran the §16(2)(aa) pass over all of it in Python to keep the few
  it withholds, so what crossed the wire grew with the client's purchases and
  not with the answer. And because the reconciliation matches a 2B month
  against that month's bills only, an April invoice the supplier furnished in
  June's 2B was listed twice (the April bill `not_in_2b`, the June document
  `not_booked`) and its credit counted twice in the totals. What the fix does:
  `public.itc_time_bar_candidates` (SECURITY INVOKER, STABLE, one JSON array)
  joins each bill with the 2B rows matched to it and its month's header in the
  database and returns only the bills the pass would NOT allow, with the inputs
  the pass reads (heads net of §17(5), examined or not, the summed 2B heads, the
  blocked flag and the first reason code, the way `_two_b_by_document` folds
  them); the verdict is still `rule_36_4.assess`, so the function restates only
  which bills the pass allows, and `tests/test_the_16_4_radar_candidates_parity_pg.py`
  holds that equal to the pass over twenty-two bills written once into a
  real database (every verdict kind and every exclusion, and a mutant that
  drops the "examined" or the cess limb of the filter fails it). Where the
  function cannot be called the service reads and judges the bills as before,
  says so in its log, and that read is the twin. `itc_time_bar.join_furnished_later`
  then joins a `not_in_2b` bill to ONE later month's unbooked document on the
  reconciliation's own key (supplier GSTIN, number folded by
  `itc_matching.normalise_document_number`), within the bill's own financial
  year: one row of kind `furnished_later`,
  dated by the bill, carrying the book credit and naming the month and the tax
  that 2B carries; two bills or two documents on one key, an earlier month, a
  document 2B marks unavailable or another supplier's number join nothing, and
  the stored reconciliation is unchanged. **The year is part of the key**:
  CGST Rule 46(b) makes a serial number unique for a financial year and the
  scan spans two, so a document is a candidate only when its own date can be
  read and falls in the bill's year (by the document's date, never the month
  whose 2B carries it, so a March invoice furnished in April's 2B still
  joins), and one that does not is left out BEFORE the one-bill / one-document
  test, so it neither joins nor makes the bill's own year's document
  ambiguous, and stays unbooked. A first version compared no date and joined a
  June 2025 bill '15' to the supplier's May 2026 invoice '15', telling the CA
  that June 2025's credit was communicated; found in review and held by four
  tests in `tests/test_the_16_4_radar_dates_the_credit_that_is_not_yet_claimed.py`.
  The join is Python's alone (`itc_time_bar_candidates` returns bills, never
  2B documents), so migration 616 did not change. The screen labels the new kind and a
  Python-side guard holds every kind the rule answers with to a label there.
  NOT done: the radar still judges each bill against its own month's 2B and
  does not move the claim to the later month's GSTR-3B; it only shows the two
  facts as one. **The BILL side of the key carries the bill's own year too**
  (POST-A-460, no migration): it used to be supplier and number alone, so a
  June 2025 bill '15' and a June 2026 bill '15' of one supplier 'shared a key'
  and joined nothing, and when the 2025 one was furnished late it stayed two
  rows and its credit was counted twice in the totals. Each bill is now keyed
  by (supplier, number, its financial year), matched only against its own
  year's document; two same-numbered bills in ONE year still join nothing, and
  a bill whose date cannot be read joins nothing. Held by two tests in the same
  file, one of which fails on the code before the change.

  **A BILL IS JUDGED BY ITS OWN REGISTRATION'S RECONCILIATION** (migration 873 restates the function). Since migration 794 a client with two
  registrations keeps two reconciliation headers for a month, and the join on the month alone listed each such bill once for each header and
  read one registration's upload as having looked at the other's bills. The bill takes the header of the registration it was received under
  (none named is the main one), once, and a bill whose own registration has not been reconciled is "not assessed" and never "not filed".

  **THE SAME READ, ADDED UP PER SUPPLIER ACROSS THE PRACTICE** (POST-B-105, the owner's decision of 1-12-2026): GST, Suppliers at risk.
  `public.supplier_reliability` sums the candidates of every client in scope by the supplier's GSTIN, beside the months recorded as not filed,
  so a year of purchases never crosses the wire. The scope is the caller's: every client for a Partner, the assigned ones for anybody else, and an
  EMPTY scope is no client and never all of them. The practice's own books are in nobody's list, and no other firm is ever looked at. What says
  nothing about a supplier is in no figure: a month with no GSTR-2B, a bill recorded after its month was reconciled, credit the portal itself
  blocks, and a bill the supplier filed in a later month. A bill whose supplier has no GSTIN is counted apart and said, because it cannot be put
  to anybody.

- **A BULK GSTR-2B DROP NEVER PUTS AN OLDER DOWNLOAD OVER A NEWER
  RECONCILIATION, ACROSS REQUESTS TOO** (POST-A-057, part; no migration). What
  was wrong: the bulk door refused two files for one client and month in ONE
  request, but the screen sends a drop one file per request (the browser aborts
  at 45 seconds and never retries), so a stale download meeting the newer
  reconciliation an earlier request or an earlier day wrote replaced it whole
  and only said so afterwards (`replaced_earlier`, relation `older`). What the
  fix does: before replacing, `gst_2b_bulk_service` compares the two downloads
  by the date the portal generated each (`gstr2b_intake.download_relation`,
  the rule that already wrote the after-the-fact note) and REFUSES a provably
  older one OF THE SAME REGISTRATION (or against a reconciliation that recorded
  none), naming both dates, writing nothing and keeping no upload; a CA who
  means the older file uploads it from the client's own GSTR-2B tab, a
  deliberate act for one client whose answer still says OLDER. The same
  download, a newer one and one whose date cannot be read still replace and
  say so. A client with two registrations holds one reconciliation a month
  (`gstr2b_intake`'s `registration_caveat`), so the other registration's 2B is
  not a stale download of the one reconciled: `previous_reconciliation` reads
  the header's `gstin` and such a file takes the existing replace path with
  its caveat. A first version compared the dates whatever the registration and
  refused it with a false sentence about a stale download; found in review.
  Verified by five new tests and a changed one in
  `tests/test_many_clients_2b_files_are_each_routed_by_the_gstin_inside_them.py`.
  NOT done: two requests for one client and month at the same moment are not
  serialised (each reads before it writes); the job queue and a read-back of a
  drop after the screen closes stay on POST-A-057 (the read-back was built on
  17-11-2026, the next entry).
- **WHAT A BULK GSTR-2B DROP DID TO EACH FILE IS KEPT ON THE SERVER, AND THE
  PERSON WHO MADE IT READS IT BACK AFTER THE SCREEN IS CLOSED** (POST-A-057,
  17-11-2026; migration 715). What was wrong: the screen sends a drop one file
  per request and the per-file answers lived only in that browser; close the tab
  and nothing said what the drop did, and a refused or unmatched file left no
  trace at all (`gstr2b_uploads` keeps a reconciled file only, and not the drop
  it came in). What the fix does: `services/gst_2b_drop_record` opens a drop on
  a drop's first request (`gstr2b_bulk_drops`, the firm and the member) and
  answers its id; every later request of the drop sends it back and a drop that
  is not this member's in this firm is refused in words BEFORE any file is
  touched. Each file the server answered is kept in `gstr2b_bulk_drop_files`
  with the answer's own fields (a reconciled row has counts, any other a
  sentence; the CHECK holds the service's status list, a test holds the two
  equal); the client's NAME is not stored but read at read-back.
  `GET /api/gst-workspace/gstr2b/bulk/drops` (`gst` `read`) answers the
  caller's own latest ten drops, files in the order answered, and a row routed to
  a client the reader cannot see NOW carries its status and nothing about the
  client or what was found. Both tables are the API's alone (privileged client,
  every query naming the firm; no privilege for a signed-in role; a file row
  names a drop of its own firm by a composite key and a client of its own firm
  by `guard_client_firm`). Deploy order: without the tables the drop reconciles
  as before and says it was not recorded, and the read-back says the record
  cannot be read rather than "no drops". The panel shows "Your recent drops"
  to whoever may read GST, and says a file the browser could not read never
  reached the server. How verified:
  `tests/test_a_bulk_gstr2b_drop_can_be_read_back.py` (14),
  two route tests in the 2B routing suite, `tests/test_715_..._pg.py` (6), and
  a browser guard; all 17 new mock, route and browser tests fail on the code
  before. THE REVIEW OF 18-11-2026 FOUND THREE SHORTFALLS AND ALL ARE CLOSED:
  a file the server answered whose row could not be written, and the files of a
  request that failed after its drop was opened, were silently missing from the
  read-back while it said only browser-side files can be missing; they are now
  counted on the drop (`unrecorded_files`, in 715 itself, which had not merged)
  and the read-back says how many, and a drop with nothing answered and
  nothing counted is not listed as "0 file(s)". The page's not-recorded
  sentence pointed "above" from above the table and spoke of the whole drop
  when one request was not recorded; it now sits below the table and names the
  files not recorded where others were (`lib/gst/bulkDropRecord`). The empty
  read-back invited a drop from a reader who may not make one; it says so only
  to someone with `gst` `compute`. 13 more tests (6 mock, 1 real Postgres, 2
  browser source, 4 browser unit), all but the Postgres one failing on the code
  before. NOT done: the job queue that would go on reconciling after the tab is
  closed.

- **A GST RETURN PERIOD IS A TYPE, AND A STRING THAT IS NOT A MONTH IS A 422 AT THE DOOR** (POST-A-270, found by filing a seeded year through the workspace doors). 27 route parameters and request-model fields took a period as a plain string, four query parameters of them behind `pattern=r"^\d{6}$"`, and what a malformed one became depended on the door. Where it reached `return_period.parse_month`, which raises for anything that is not a month, `2026-04`, `4/2026` and a month 13 reached the CA as a 500 (`iff/compute?period=139999` and `=010000` both answered 500 on a real stack); where it was only a key it was not checked at all (`itc/register?period=2026-04` answered 200 with an empty register, and on the two ITC reversal bodies nothing looked at it until the register table's own CHECK refused the insert, migration 285). `models/gst_period.PeriodMMYYYY` (and `OptionalPeriodMMYYYY`, where blank means not said) applies `parse_month`'s own rule and nothing restated: six digits, a month from 01 to 12, and a year of this century (a typo bound, deliberately not a statement of when GST began, which this repository has not read from a primary source). **ASCII DIGITS ONLY**, which `parse_month` itself does not insist on (`str.isdigit` accepts Arabic-Indic and full-width digits), because the text is stored as the key a saved return is found under and a second spelling of April 2026 would open a second row. A typed required query parameter is spelled `*, period: Annotated[PeriodMMYYYY, Query(...)]` with no default: `period: PeriodMMYYYY = Query(...)` validates nothing (the metadata is dropped when `Query` sits in the default) and `= ...` makes a required parameter optional under this FastAPI (b70); the OpenAPI document was compared before and after and no parameter changed its required flag, name or description; the one difference is that the four query parameters that carried a `pattern` no longer publish it, because the type does the refusing and the document describes the string. `tests/test_gst_return_periods_are_validated.py` holds the rule from the AST (every `period` entry point in the routers and models is typed or listed in `EXEMPT` with the reason it is not a GST return period: the analytics windows, the billing and depreciation months in YYYY-MM, the portal snapshot's free label, the MCA form's period), reads the served OpenAPI document for every operation that carries a period and sends each a malformed one expecting a 422 naming `period`, and fails a stale exemption. The purchase-bill-from-2B handler's own period check was deleted: a second statement of the rule behind the type is the drift this entry exists to prevent. Deliberately NOT done: the GSTR-2B upload keeps its own cross-check that the file's period agrees with the one typed; `gst_portal` and `mca_workspace` periods are free-form and exempt.

- **AN AMENDMENT BUILD READS ONCE WHAT EVERY EARLIER PERIOD'S REBUILD WOULD READ AGAIN, AND A REBUILD NEVER READS THE LEDGER** (POST-A-265, 3-11-2026; no migration). **WHAT WAS WRONG:** the main GSTR-1 build asks each earlier filed period what has moved since it was filed, and each answer rebuilds that period's return from the books (`gst_exception_service.drift_since_filing`, the one comparison the amendment build and the GSTR-3B tie-out share). Measured on 19-10-2026 a February build took 9.7 s against 1.0 s for April, about 0.9 s per earlier period. The periods were first made to run four at a time (1-11-2026). A counting double over a seeded client with six filed months (three drifted) then showed what each rebuild read: **105 reads in all**, the client four times a period, the registrations three times, the invoices twice, the credit notes, debit notes, their lines and customers, the year's turnover, and **the whole ledger of the month**: every entry dated in it and then every line of each, in chunks of two hundred, plus the chart of accounts. **THE LEDGER READ WAS FOR NOTHING.** It is `gstr1_from_books`'s reconciliation of the books' output tax to the GST control accounts, and neither consumer of the rebuild reads it (the amendment build ignores the whole result; the tie-out reads the payload and the gaps). It was also by far the heaviest read, proportional to the ledger and not to the answer. **WHAT IT DOES:** (1) `gstr1_from_books(reconcile_to_ledger=...)`, True by default so the main build and every other caller is unchanged; `drift_since_filing` passes False, the reconciliation is returned as None, and a rule over the source holds that no module that calls `drift_since_filing` reads a `"reconciliation"` key. (2) `services/gst_read_memo`: a scope opened by `_exception_reports` when it has more than one period, inside which the client row, its registrations, the year's turnover and whether its advances bear tax are read once (single flight across the pool's threads; a loader that fails is not remembered), and the documents of the whole span the periods cover (invoices, cancelled invoices, credit notes, debit notes, then their lines and customers) are read once by `_prime_reads` and each period is answered by slicing on its date column, the comparison the query's inclusive bounds made. Every value is handed out as a copy; with no scope open every reader reads every time as before; the scope ends with the build. A failed priming costs only the saving. The comparison itself is unchanged: `drift_since_filing` stays the one place a filed return is compared with the books. **RESULT:** the same seeded build made 19 reads, not 105, and the number no longer grows by seventeen for each earlier period (it grows by one filed-return read). **HOW IT IS HELD:** `tests/test_an_amendment_build_reads_what_it_shares_once.py` (the amendments are identical with and without the memo, one at a time and four at a time, on a drifted year, on a year with a gap between two filed months, and with a credit note and a cancelled invoice; the reads bounded by table; the ledger read not at all by a rebuild and still by the main build; the memo's own cases: single flight, failure not remembered, copies, the window's slicing against the query's bounds, absent ids, no scope no memory, the scope closed on return and on failure); twelve mutants (the reconciliation asked for again, either bound of the window made exclusive, no copy, no scope, the window never set, no single flight, a failure remembered, an absent id re-asked, the registrations, the turnover and the cancelled invoices not shared) were each caught. **NOT MEASURED:** latency on the live deployment, which this container cannot reach; the counts are of reads against a counting double, and what a read costs from Singapore to Mumbai is not measured here. **NOT DONE:** the filed return of each period is still one read per period (the payload is what is compared); the classification of each period's documents is still done per period, in memory; a client that bears tax on advances still reads its receipts per period for Table 11; the month-by-month `gstr3b` build and the tie-out for one period are unchanged.

- **A LIVE IRN IS CHECKED AGAINST THE GSTR-1 THE BOOKS BUILD FOR ITS PERIOD, AND A RECORD THAT NO LONGER NAMES ITS INVOICE IS SAID** (POST-A-066, 14-11-2026, no migration). **WHAT WAS MISSING:** the e-invoice rail records an IRN a person obtained on the IRP and the missing-IRN list names the invoices that owe one and have none; nothing looked the other way, so an IRN recorded as live for an invoice the return does not declare, or a record whose number or date is no longer the invoice's, was not seen before filing. **THE SHAPE:** `domain/gst/irn_against_return.compare(payload, records, invoices, start, end)` is pure. A record is LIVE when it is `generated` and carries an IRN (`irn_worklist.irn_state`'s reading). It names its invoice by link, or, unlinked, by its number (exactly, then case aside where only one invoice matches). The invoice's OWN state is asked FIRST, because a number the return declares may be another invoice's: a deleted draft whose number a new invoice reused, or a cancelled invoice differing from a declared one only in case, were both shown clean by the first version, found by an independent read. Reasons: `invoice_deleted`, `invoice_cancelled`, `invoice_not_issued`, `carried_over`, `other_period`, then `declared_elsewhere` (the return declares it as B2CL), `not_declared` (not by number as B2B, an export or B2CL: within a total, B2C small or nil-rated/exempt/non-GST, or not in the return at all, and the check says it cannot tell which) and `no_invoice`. A record whose number or date is not its invoice's is listed apart (`differs`), and more than one live record naming one invoice is `duplicates` (one per invoice, migration 518, which binds linked records only). Numbers are never matched by dropping separators: both records are the client's own and `INV-1` and `INV/1` are two invoices. **THE READS** (`services/irn_return_check_service`) build the GSTR-1 again without the ledger reconciliation and the Table 13 coverage, so the answer is about the books as they stand now and says so; they read the invoices dated in the window, the live records by date and by those invoices, the linked invoices outside the window by id, and the invoices carrying an unlinked record's number. **THE MISSING-IRN LIST WAS LENDING AN IRN BY NUMBER:** it matched a record to an invoice by number even when the record was linked to another invoice, so a new invoice that reused a deleted draft's number read as having the draft's IRN and was not listed; only an unlinked record names its invoice by number now. **WHAT IT DOES NOT CLAIM:** nothing about the IRP or the portal; it mints, cancels and files nothing. Whether a nil-rated or exempt supply to a registered person owes an IRN is owner-list S33: the missing-IRN list treats one as owing, this check reports its IRN as not declared invoice by invoice, and neither changes until the reading. Credit and debit notes were not compared until 23-12-2026: a note whose record names it is now checked against the return's notes to registered persons and for exports (POST-A-067). **SERVED:** `GET /api/gst/gstr1/irn-check?client_id&period&gstin` (a `PeriodMMYYYY`, required; the registration resolved as the GSTR-1 build resolves it); the GSTR-1 screen's summary has a Check, which shows the window the answer covers (a quarter for a QRMP filer).
- **GSTR-8 ASKS EVERY ROW THE OFFLINE UTILITY'S OWN QUESTIONS ABOUT WHO IT NAMES AND HOW LONG ITS AMOUNTS ARE, AND ANSWERS BESIDE THE ROW**
  (POST-A-458, 17-11-2026; no migration). What was wrong: `domain/gst/gstr8.py` checked the tax recorded on each Table 3 / 4 row as the
  GSTN offline utility does and none of the utility's checks on the row's identity or size. The utility's `ValidateMod.bas.txt` refuses a
  supplier GSTIN equal to the collector's (`MainMod.DeductorCheck`), a supplier whose GSTIN's first two characters differ from the
  collector's (`MainMod.samestateCheck`), an Enrolment ID not matching `MainMod.ES_ID_REGEX` (`^[0-9]{12}[E][S][0-9a-zA-Z]{1}$`) or of
  another State, and an amount with more than 13 digits before the decimal point (`length1 = 13`). Migration 421's comment says no
  Enrolment ID shape is recorded; `MainMod.bas.txt` records one (the applied migration's comment is left as it stands). What the fix does:
  `compute_gstr8` takes `collector_gstin` (the service passes the registration's own) and adds each check as a finding beside the row, on
  the tables and columns the VBA loops over: the two identity checks on Table 3's supplier and Table 4's original and revised supplier,
  the Enrolment ID shape and State on Table 3.1 and both of Table 4.1's IDs, and the length on Table 3's four values and net, Table 4's
  four, Table 3.1's two and Table 4.1's two (the tax heads are not in those loops). Without a collector GSTIN the identity checks are
  not asked and say nothing; the shape and length checks still are. Table 3.1 rows now carry findings at all, keyed by the Enrolment ID.
  How verified: `tests/test_gstr8_applies_the_utilitys_own_row_checks.py` (9, all fail before; one reads the constants out of the
  recorded VBA files) and the existing statement test, whose fixtures named a seller of another State and an Enrolment ID "E-1" and now
  carry those findings. Not done: no door refuses such a row on the way in (the findings are the utility's posture, an error in the row,
  not a refusal), and the GSTIN check-digit and shape checks the doors already apply are unchanged.
- **THE RULE 37 REPORT REVERSES THE CREDIT A BILL AVAILED, SO TAX ITS LINES MARKED BLOCKED UNDER S.17(5) IS NEVER IN IT, AND A NOTE NETS ONLY THE TAX IT MOVED** (POST-A-463, 17-11-2026; no migration).
  What was wrong: `services/itc_reversal_service.rule37_report` passed the bill's whole CGST, SGST and IGST to `reversal_for_bill` as the
  credit availed, and `_fold_notes` netted each purchase debit note's and credit note's whole tax against it. A bill line marked blocked
  posts its tax to the cost (migration 240) and since POST-A-459 a purchase note does the same (migration 685), so the report showed
  blocked tax as credit due for reversal. What the fix does: the bill and both note tables are read with their three
  `ineligible_itc_*_paise` heads, and the credit of each head is the head less its blocked part (never below nil, a blocked figure larger
  than its head read as the whole head). The proportion is unchanged (the value of the supply still includes blocked tax, because the
  supplier is owed it), and each bill carries `blocked_itc_paise`, net of its notes, so a reversal smaller than the bill's tax says why.
  How verified: 8 tests in `tests/test_rule37_report.py`, all failing on the code before. Not done: cess is not in the report, before or
  after; the GSTR-3B screen does not draw the new figure.

- **THE DEMO RECORDS AS UNREGISTERED ONLY THE SUPPLIER OF A POSTED REVERSE-CHARGE BILL, AND ISSUES ITS SELF-INVOICE THROUGH THE SCREEN'S DOOR** (PRE-A-004, slice 3f, 17-11-2026). The seeder left every party without a GSTIN with its registration unrecorded, which `domain/gst/rcm_documents` rightly reads as a named gap, so the reverse-charge client's bill from its unregistered supplier never had a section 31(3)(f) self-invoice due and the demo showed none. `fixture._recorded_where_reverse_charge_needs_it` records as unregistered exactly the GSTIN-less vendor of a posted reverse-charge bill (no random draw, so nothing else moves) and leaves every other unregistered party unrecorded, so the gap still shows; `seed_demo_firm._self_invoices` issues the self-invoice for each such received bill at `POST /api/rcm-documents`, sending only the client, the kind and the bill (the door decides that it is due, its number and its date), straight after the documents and before the client's GST returns are filed, because the door asks whether the period is open. Not done: the section 31(3)(g) payment voucher for the payments of those bills. Verified on the recorder; all five new tests fail on the code before.

- **RULE 42 IS BUILT AS A WORKING: THE CA DECLARES T1 TO T4, THE BOOKS GIVE E AND F, AND THE REVERSAL IS D1 + D2 HEAD BY HEAD** (POST-B-093, 12-12-2026; no migration). Read from the CGST Rules as consolidated to 26-12-2022 (`docs/compliance/sources/gst-notifications/`, [P] as that text stands). `domain/gst/rule_42.py` computes Rule 42(1) for one period and one head at a time (42(1)(l)): C1 = T less T1, T2 and T3; C2 = C1 less T4; D1 = (E/F) x C2; D2 = five per cent of C2 only where common inputs are used partly for non-business purposes (42(1)(j)); C3 = C2 less D1 and D2; the reversal is D1 + D2 (42(1)(m)), for GSTR-3B Table 4(B)(1). **T1 to T4 are taken, never derived**, because 42(1)(g) makes them the registered person's own determination "at summary level in FORM GSTR-3B" and no ledger records how a purchase is used: guessing either way is wrong for someone (Rule 43's reasoning about an unclassified asset). E and F come from `gst_return_service.outward_turnover`, the same documents that build Table 3.1, unless the second proviso to 42(1)(i) applies (no turnover in the period), when the CA sends the last period's: a nil F is refused in words, never substituted. **The annual true-up (42(2))** takes the year's own T to T4, E and F and what was reversed month by month: a further reversal is due by the September return after the year with section 50(1) interest "from the first day of April of the succeeding financial year till the date of payment" (`late_filing.interest_on_rule_42_true_up`, at Notification 13/2017's 18%), and a shortfall is claimed back by the same return. `POST /api/gst-workspace/itc/rule-42` and `/itc/rule-42/year` compute and write nothing; D1 + D2 reaches the return only when the CA raises the reversal and registers it with ground 'rule_42'. **NOT MODELLED, and said on every answer:** the real-estate sub-rules (carpet areas project by project), the Explanation to 42(1)(i) (excise and VAT on petroleum, tobacco and alcohol out of E and F), and any rounding the rule does not name (paisa, half up). **The screen:** a Rule 42 panel on the GSTR-3B screen (`components/gst/Rule42Panel.tsx`) takes T to T4 for each head as typed rupees (the one rupee reader), the non-business tick, and shows C2, D1, D2, the reversal and C3 the server worked out, with the caveats; the browser computes nothing. The annual true-up has its route and no panel yet. Held by `tests/test_rule_42_apportions_common_input_credit.py` (a worked example by hand, the refusals, the true-up and its interest, the two routes).

- **A CESS ON A DOCUMENT DATED AFTER ITS RATE WENT NIL IS QUESTIONED, NEVER REFUSED** (POST-A-764, 22-12-2026; no migration). Compensation cess ended in two steps: Notification 2/2025-Compensation Cess (Rate) made the entries it names Nil from 22-09-2025 and 3/2025 made the rest Nil from 01-02-2026 (every notification in the chain is stored; services follow the goods, 2/2017). The product took any cess on any date. `domain/gst/cess_in_force.py` answers with a sentence by date and HSN, asked by the invoice and bill editors (`GET /api/hsn/cess-in-force`, only while a line carries a cess), carried as `cess_notice` on a saved invoice or bill, and named in the warnings of the GSTR-1 and GSTR-3B builds. **It warns and does not block**, because the rate is the time of supply's (s.14) and only the CA knows whether goods supplied earlier were billed late. A credit or debit note is not questioned: s.34 adjusts the original supply, which may rightly have carried the cess.

- **FORM GST ITC-04 HAS ITS OWN LIST OF STATES, AND A JOB WORKER IT CANNOT TAKE IS A NAMED GAP** (POST-A-432, 22-12-2026; no migration). GSTN's ITC-04 offline tool v2.15 (stored) lists 01 to 38 without 28, and 97; it offers no 96. A challan's place of supply may hold 96 (an export's) or 28 (retired), so a job worker identified by either is named (`job_worker_state_not_on_the_form`) on Tables 4 and 5A. The row stays and no State is chosen: whether goods may go for job work outside India at all is s.143's question and the form does not answer it.

- **A FILED GSTR-1 CARRYING MORE TAX THAN THE GSTR-3B NAMES RULE 88C, IN THAT DIRECTION ONLY** (POST-A-765, 22-12-2026; no migration). Rule 88C (Notification 26/2022-CT) has the portal ask a person whose GSTR-1 tax exceeds the GSTR-3B's to pay or explain within seven days. The amount and percentage that trigger it are the Council's and are not held, so the tie-out says the rule exists and that the limits are not known here, and never that they are reached.

- **INVOICES THAT OWE AN IRN AND HAVE NONE ARE LISTED, AND THE TWO LIMBS ARE NOT ONE** (GST-20). `GET /api/einvoice/missing-irn` applies `irn_scope.assess` to issued, live, non-opening invoices and drops those with a live IRN. Rule 48(5) makes an invoice that needed an IRN and has none not an invoice, so the recipient's credit goes with it. **Rule 48(4)'s Rs 5 crore decides whether an IRN is OWED; the IRP's Rs 10 crore decides whether there is a CLOCK**, so a client between them has invoices listed as `no_reporting_limit` with no deadline, never dropped and never given a clock nobody imposes. Six window states, none standing in for another; the thirty days, the floor and the 01-04-2025 start are read from GSTN's advisory of 05-11-2024, which counts D + 29 as the last day. **An unrecorded turnover is a third state and never 'below the floor'**: for one client the invoices are listed as a question with no clock (`owes_an_irn` null, window `not_known`; a clock marked "assumed" was shown until POST-A-998), firm-wide the client is NAMED and not assessed. The e-invoicing ratchet (any preceding year from 2017-18) reaches the clock. `MissingIrnPanel` says in words when it could not check, because an empty panel means 'none do'. Prepare-only. Credit and debit notes are listed too (POST-A-067). **From 1 January 2027 an s.31(3)(f) self-invoice owes an IRN too** (Notification 04/2026-CT; INV-01 types RCMDOM and RCMIMP, 05/2026-CT item 67; POST-A-711): `irn_scope.assess_self_invoice` decides it by the document's own date (the IRP takes one from 15 December 2026, voluntarily), the list carries it, and its record names it by `einvoice_records.rcm_document_id` (migration 844), prepared and recorded on the self-invoice's own panel.

- **A GST SCREEN CHOOSES A REGISTRATION FROM THE SERVER'S LIST AND THE PICKER DOES NOT PRETEND TO FILTER** (GST-17). `components/gst/RegistrationPicker` offers only registrations that file GSTR-1 and GSTR-3B, primary first, and `lib/gst/registrationChoice` holds the three rules (the list's order is kept; a GSTIN the client does not hold is REFUSED, never defaulted to the primary; a registration that files another return is not offered). Every registration in the server's listing carries `documents_not_split_caveat`, and the picker shows it beside the choice **because no invoice, bill or note records its registration (attributing each document to a registration is open work)**: choosing changes the GSTIN a return is filed under and not the documents in it. approve, mark-filed and the download act on the GSTIN the SERVER built the return for; the firm-level reads were keyed on (client, period) only. GSTR-2B has deliberately no picker (the upload names its own recipient GSTIN).

- **A COMPOSITION DEALER'S YEAR IS THE SUM OF ITS OWN REGISTRATION'S QUARTERS, AND TABLE 6 OF ITS ANNUAL RETURN TAKES THE OUTWARD TAX FROM THEM** (POST-C-049, 26-12-2026; no migration). **WHAT WAS MISSING:** GSTR-4 (Annual) named Table 6, the year's supplies by rate, as not built, because its meaning could not be read off the utility. The form is held now (Notification 31/2019-Central Tax paragraph 23, with 05/2026-Central Tax). **WHAT IT DOES:** `gstr4_annual.build_table_6` puts each quarter's outward turnover in the row of the rate that quarter charged, the exempt and nil part of a trader's turnover in a nil row, and Tables 4B, 4C and 4D (the tax the dealer owes itself) in inward rows by rate; Table 4A bears no reverse charge and is not in it. **THE OUTWARD TAX IS THE STATEMENTS' OWN**, never rate times value again: each statement rounds, so a recomputed year would leave a balance of a rupee nobody owes. Table 8's payable, what CMP-08 carried and the difference are read off it. A quarter with no rate (no composition category recorded) goes in no row and is named. **WHAT BUILDING IT FOUND:** `cmp08_statement` read every document of the client, so a client with two composition registrations had both registrations' sales in each one's quarter. It is built inside `gst_registration_scope.for_gstin` now, and a registration that is not the main one says its documents follow the registration recorded on each. Table 7 (TDS and TCS credit) stays the portal's.

- **THE ANNUAL RETURN'S EXTENDED DATES OF THE FIRST THREE YEARS ARE HELD, AND THE RECORDS OF THOSE YEARS ARE KEPT FROM THEM** (POST-A-888, 26-12-2026; no migration). `domain/compliance/due_date_extensions.py` holds the GSTR-9 dates of FY 2017-18 (by State, in three dates of February 2020), 2018-19 (31 December 2020) and 2019-20 (31 March 2021) from Notifications 06/2020, 80/2020 and 04/2021-Central Tax. CGST Act s.36 counts seventy-two months "from the due date of furnishing of annual return", so `domain/dpdp/retention.py` and the correction window ask the same function; with 31 December for every year the product could say a record might be destroyed a year too early. The October 2024 GSTR-3B of a monthly filer in Maharashtra (POST-A-882) is held the same way, as 21 November 2024.

- **AN INVOICE WHOSE SUPPLY TYPE AND INVOICE TYPE DISAGREE IS QUESTIONED, IN THE SERVER'S WORDS, AND NEVER REFUSED** (POST-A-854, 26-12-2026; no migration). `supply_classification` decides which table a document is in from both boxes; an SEZ supply or an export left at "Taxable" is declared in the right row and keeps the CGST or SGST a zero-rated supply cannot carry. `POST /api/sales-invoices/classification-notice` answers the boxes as typed (it reads no row and stores nothing) and the save carries the same sentence. A warning, because both boxes are the CA's.

- **THE BLOCKED-CREDIT CLAUSES CARRY THE DAY THEY BEGAN, AND THE PROVISO ON WHAT AN EMPLOYER MUST PROVIDE REACHES ALL OF CLAUSE (b)** (POST-A-886, migration 908, 26-12-2026). Clause (fa), corporate social responsibility spending, was inserted by the Finance Act 2023 s.139 from 1-10-2023 (Notification 28/2023-Central Tax) and neither list offered it. A bank line dated before that day is refused it in words (`facts_refusal(on_day=...)`), and the bill's and the notes' list leaves it out before that day, keeping it for a line that already names it. Clause (i) now reads as the Finance (No. 2) Act 2024 s.119 left it from 1-11-2024 (17/2024-Central Tax): section 74 for periods up to FY 2023-24, with sections 129 and 130 only until 31-10-2024. Circular 172/04/2022-GST, paragraph 3, says the proviso closing clause (b) applies to the whole of it, so food, clubs, insurance and travel all say that credit stays where a law obliges an employer to provide them.

- **A GSTR-1 AND A GSTR-3B FILE ARE SHAPED AS GSTN'S OWN TOOLS WRITE THEM, AND WHAT THOSE TOOLS WOULD REFUSE IS SAID BEFORE THE UPLOAD** (POST-A-803, 26-12-2026; no migration). Read from the Returns Offline Tool V3.2.4 (`returnStructure.js`) and the GSTR-3B Excel utility V5.8, the deciding lines kept word for word under `docs/compliance/sources/gst-offline-utilities/`. **WHAT WAS WRONG IN GSTR-1:** an export, a note to a registered customer and an export note were written in shapes the tool does not write; the file carried a turnover of nil and the month's own sales in two boxes that exist only for 2017-18; an amended invoice went out at a nil rate with the customer's GSTIN where the State belongs, and an amended B2C total in a shape the tool does not read; a customer's GSTIN corrected after filing was not noticed as an amendment. **IN GSTR-3B:** Table 3.1(d) declared the tax with a taxable value of nil, the late-fee block had a name the utility does not have, and Table 3.2 was still sent for periods after the portal began filling it itself (GSTN advisory 640, November 2025). **WHAT HOLDS IT:** `domain/gst/gstr1_items.py` is the one writer of a rate row; `domain/gst/gstn_offline_rules.refusals` and `domain/gst/gstr3b_utility_rules.findings` ask the tools' own questions of the built file and put each answer on the return as a warning, naming the table in words. The two keys the tool adds for itself (`version`, `hash`) are deliberately not written: they are its signature on its own work. **WHAT IT DOES NOT SAY:** that the department accepted anything. A file with nothing reported has been asked the questions we could read; **BOTH TOOLS WERE THEN RUN ON OUR FILES** (POST-C-032, the same day): the Returns Offline Tool opened 44 months of GSTR-1 and wrote each back with every value the same, and the GSTR-3B utility, given the figures of 48 months, answered "Validation Successful" and wrote each with every value the same. The first asks nothing of a file it opens (a GSTIN that cannot exist, a rate of 17%, a number of 26 characters and an invoice with no tax line all went through), so it proves layout and arithmetic; the second does refuse. Only the portal accepts a return, and no screen or page may say more than that. How they were run is in `tests/fixtures/gstn_tools/README.md`, and `tests/test_the_gst_departments_own_tools_took_our_files.py` holds the product to what they wrote. The first opens a ZIP only, named as the portal names a download; the file the product gives is the JSON itself, for the portal's own upload. Every month of the demo companies' books, built from a real database, reports nothing. The firm's GSTR-1 screen showed only the first rate of a document with two, and the Amendments tab a dash for every date (a return's date is DD-MM-YYYY): `lib/gst/gstr1Rows.ts` draws a row a rate.

- **A REVERSE-CHARGE BILL WHOSE TAX FELL DUE IN ANOTHER PERIOD IS NAMED ON THE RETURN, AND NO BILL IS MOVED** (POST-A-887, 26-12-2026; no migration). The GSTR-3B declares reverse-charge tax in the month of the BILL's date. CGST Act s.12(3) makes the tax on goods due on the earliest of their receipt, the payment, and the day after thirty days from the supplier's invoice; s.13(3) the tax on services on the earlier of the payment and the day after sixty days, or, where the client must issue the invoice itself, on that invoice's date (clause (c), Finance (No. 2) Act 2024 s.117, from 1-11-2024). `domain/gst/rcm_time_of_supply.fell_due` answers a day only where it is BEFORE the bill's own, so the thirty and the sixty days, which come after the invoice, are never its answer; a bill whose lines are of both kinds is judged on its payments alone. `services/rcm_timing_service.build` reads payments in both shapes (`services/bill_payments.paid_by_bill`) and recorded goods receipts, and the return serves `reverse_charge_timing`: bills in this return whose tax fell due earlier (interest runs), and bills dated later whose tax fell due here. **IT MOVES NOTHING**, because the books do not hold every fact the sections ask for (goods received with no note recorded, a payment entered against no bill), and what is not seen is said beside the lists. A bill declared early costs only the cash and is not listed.

- **A GSTR-3B IS CHECKED AGAINST THE PORTAL'S TWO RUNNING STATEMENTS, FROM A BALANCE THE CA RECORDED** (POST-C-031, migration 911, 26-12-2026). GSTN's advisory 643 of 29-12-2025 (stored, with the one it refers to) stops a return from claiming back in Table 4(D)(1) more than the Electronic Credit Reversal and Re-claimed statement holds plus this return's 4(B)(2), and from claiming in 4(A)(2) and 4(A)(3) more reverse-charge credit than the RCM statement holds plus this return's 3.1(d). `domain/gst/portal_statements.py` is that one inequality for both. **Every finding is a WARNING**: the advisory says the portal will refuse "shortly" and gives no day. **The balance is the portal's**: it opens with a figure the taxpayer declared there, so it is known only from a month a CA recorded it (`gst_portal_statement_openings`), and is carried through the GSTR-3Bs saved here. A return missing from the run is NOT RECORDED, never nil; a balance carried through a return not yet filed says it is provisional. A failed read is said and never stops the return.

- **WHAT THE INVOICE FURNISHING FACILITY FURNISHED IS LEFT OUT OF THE QUARTER'S FILE AND NOT OUT OF THE RETURN KEPT HERE** (POST-A-850, migration 911, 26-12-2026). CGST Rule 59(3): what was furnished in the first two months "shall not be furnished in FORM GSTR-1 for the said quarter". The CA furnishes on the portal and records the month (the day, the documents, the reference); `gst_iff_furnished` keeps the very lines. **The saved return stays the whole quarter**, because the tie to the GSTR-3B, the annual return and the amendments all ask what was DECLARED, in the facility and in the return together; only the uploaded file and its totals are what is left. Tables 12 and 13 stay whole (Rule 59(5)). A document changed since is still left out and is NAMED: its correction belongs in Table 9A or 9C. A record made by mistake is taken back with a reason and stays on file.

- **THE CLIENT'S MAIN GST REGISTRATION RECORDS ITS TYPE AND THE DAY IT ENDED** (POST-A-851 and POST-A-900, migration 911, 26-12-2026). An additional registration had both; the main one, the client's own GSTIN, had a type column nothing on any screen wrote (so a composition dealer with one GSTIN was never offered CMP-08 or GSTR-4) and no end date at all (so a final return could not be recorded before its period ended, though GSTN's FAQ 41 allows it). The Client form records both. Periods that began after the end date come off the calendar, except a row somebody has worked on; a refused filing date names GSTN's two exceptions; and the calendar says FORM GSTR-10 is not on it, because CGST s.45 counts from the cancellation ORDER where that is later and its date is not held.

- **FORM GST ITC-04 HAS ALL OF TABLE 5, AND GOODS NOT BACK IN TIME CARRY THE TAX THE ACT SAYS THEY OWE** (POST-C-043, migration 914, 26-12-2026). A lot now says which way the goods were accounted for: back from the worker they were sent to (5A), back from another worker (5B, that worker's GSTIN or State) or sold from the worker's premises (5C, on the client's own invoice). Goods with a period that has run out are listed with the CGST, SGST or IGST and the interest Rule 45(4) asks for, from the day they were SENT (s.143(3) and (4)); the working never posts and says the value is the challan's. **WHAT WAS WRONG:** the rate typed on a job-work challan was thrown away because no tax is charged on it, so the form's rate column was nil for every challan made here and no tax could be worked. New challans keep it; an older one is named.

- **THE E-WAY BILL PORTAL'S TWO FILES ARE WRITTEN AS ITS OWN TOOLS WRITE THEM, A BILL IT WOULD REFUSE IS LEFT OUT BY NAME, AND A NUMBER IS STILL RECORDED BY A PERSON** (POST-B-116, the owner's decision of 14-12-2026, built 27-12-2026; migration 919). The portal takes many bills at once in one JSON file and many changes of vehicle in another. Both formats and the code of the portal's two Excel tools are stored under `docs/compliance/sources/e-way-bill/`. `domain/gst/eway_upload_file` writes an entry and says what a bill still needs, `services/eway_upload_service` reads the DRAFT records and the invoice or challan each names, and `POST /api/eway-bill/upload-file` and `/vehicle-file` answer. They are offered on the client's e-way bill register (Reports), one file for each GSTIN. **THE GOODS, THE VALUE AND THE TAX COME FROM THE DOCUMENT** and never from the record; the movement comes from the record, and a challan's own vehicle and transporter where the record names none. **WHAT EACH DOCUMENT IS:** a tax invoice, a bill of supply where the registration pays under the composition levy (CGST s.31(3)(c)), or a delivery challan. The portal takes no rate of tax on a challan, so one that charges tax is left out and never written with its tax in another box. Job work and lots are the portal's own words for the challan's reason; any other reason is asked, because the portal's list is not Rule 55's. **WHERE THE GOODS REALLY GO** is the record's own address where one is given, and the State, the town and the pincode are then all of that address: a site typed on a challan never takes the master's pincode. **LEFT OUT WITH A REASON:** a kind of tax the two GSTINs' States do not ask for, lines that do not come within Rs 2 of the total, a cess by the unit (the meaning of the portal's box for it is not settled), a transport date outside the document's own date and today, and what each way of moving needs. An address may lose a character the portal does not take, because the portal leaves addresses and names optional; nothing required is altered. **A CHANGE OF VEHICLE** is asked only of a bill that has a number, is not cancelled, whose validity has not ended, and that no transporter holds (the portal's validations 1 to 3); nothing of it is stored. A draft can be completed (`PATCH /records/{id}`) and a numbered bill cannot: what the portal holds is changed there. **FOUND ON THE WAY** (POST-A-914): the form on an invoice opened with the place of supply, the customer's State, in the box the goods LEAVE from. No file made here has been loaded on the portal: that is POST-C-910.
- **THE E-INVOICE PORTAL'S UPLOAD FILE IS WRITTEN AS ITS OWN TOOLS WRITE IT, FROM WHAT THE BOOKS HOLD, AND A DOCUMENT IT WOULD REFUSE IS LEFT OUT BY NAME** (POST-B-115, the owner's decision of 14-12-2026, built 27-12-2026; no migration). GST-32 refused this file because a misremembered field meaning makes a real document with wrong figures. The portal's own two Excel tools (Format A for documents to a customer, Format E for a self-invoice), its bulk schema and its messages have since been read and are stored under `docs/compliance/sources/e-invoice/`, so nothing is remembered: `domain/gst/irp_upload_file` writes the entry, `services/irp_upload_service` reads the books, `POST /api/einvoice/upload-file` answers it, and the list of invoices that need an IRN offers it for ONE client. **WHAT IT WILL NOT DO:** send anything, record an IRN, or put a stand-in where a fact is missing. Where a name, an address or a pincode is missing, or has a character the portal refuses, the document is left out and the sentence says what to correct (only an inch mark in a line's description is written as two apostrophes). A document is also left out where the portal would refuse it for a reason the books show: a number that starts with 0 or has a small letter (the bulk schema takes capitals only, the portal's other door takes both), a date before 1-4-2025 or, for a self-invoice, before 15-12-2026, a GSTIN whose State is not the address's, the wrong kind of tax for the place of supply, lines that do not come to the total, a seller in a Special Economic Zone, a supply the CUSTOMER owes the tax on (our invoice states no rate for it, and the portal asks for the rate and the tax the customer owes). **A PRICE THAT DOES NOT MULTIPLY OUT:** the portal works out quantity times unit price and takes the discount off, so where the recorded price does not reach the taxable value (a price rounded to the paisa, or a line billed in dollars) the price written is the smallest, to the third decimal the schema allows, that does, and the discount is the difference. **A SELF-INVOICE turns the document round:** the client is the buyer, the supplier the seller with URP for a GSTIN, reverse charge is Y, and an import takes services only. The file is under the portal's two megabytes and is split where it is not. The schema's `SupTyp` still has one word for a sale to an SEZ with tax, though Notification 05/2026 divides it; the tools of this date offer only the one, so that is written. **NOT PROVEN:** no file has been loaded on the portal, and the screen says so each time (POST-C-910 is that proof and is the owner's).

- **A SALE THROUGH AN E-COMMERCE OPERATOR SAYS WHO PAYS ITS TAX, AND THREE DIFFERENT SUPPLIES ARE NOT ONE RULE WITH THREE NAMES** (POST-B-094, decided 30-11-2026, built 27-12-2026; migration 920). `client_sales_invoices.ecommerce_supply` is one of three answers or NULL, which is an ordinary sale, and `ecommerce_gstin` names the other party; a note takes both from its invoice (s.34). `domain/gst/ecommerce_operator` is the one place that says what each means.
  **THE OPERATOR COLLECTS TAX AT SOURCE** (s.52): the client pays the tax as always, the sale stays in its own table, and Table 14(a) repeats it by operator. The number there is the operator's separate TCS registration, whose fourteenth character is C; the portal takes no other.
  **THE OPERATOR PAYS THE TAX** (s.9(5)): Table 14(b) and 3.1.1(ii), a value and no tax, and in no other row of either return. The invoice carries no GST, a note against one may carry none, and the printed invoice says who pays it. Table 14(b)'s tax columns are the operator's figures, which the books do not hold: they are written as nil and SAID, never estimated.
  **THE CLIENT IS THAT OPERATOR**: Table 15, by who supplied and who bought, and 3.1.1(i). Its tax is paid IN CASH (Circulars 167/23/2021 and 240/34/2024), so it is outside the set-off, as reverse charge is and for another reason, and no credit is reversed for it. The invoice credits Sales, which the sale is not: the notice asks for the journal and the product passes none.
  **THE LIST OF SERVICES HAS DATES** (Notification 17/2017-Central Tax (Rate) and six amendments). `services_on(day)` prints the list beside the box and NOTHING DECIDES that a sale is one of them, because most entries turn on whether the supplier is liable to register. **AND SO DO THE ROWS**: 3.1.1 is on the form from July 2022 and Tables 14 and 15 from December 2022. Before that a sale whose operator pays the tax is an exempt one (Circular 167, Q.11).
  **WHAT A FILED RETURN SAID IS CORRECTED IN TABLES 14A AND 15A** (POST-A-916, 27-12-2026; `domain/gst/operator_amendments`, no migration). The limits are GSTN's own GSTR-1 manual's, steps 21 and 22: 14A finds a row by its month and operator and may revise the operator's GSTIN, the value and the taxes; 15A finds a document by its number and a consumer row by its month, supplier and place, and re-declares it whole, at nil a rate that place no longer has. So a row nothing was filed for, a document gone from the books and one that would move to another of Table 15's four parts are ASKED of the CA and never drafted, and a Table 15 document the return never had is carried forward. A change in Table 14(a) alone (an operator recorded on a filed sale) is a finding now; the return used to be called clean. Rows 4G1 and 5C1 of GSTR-9 are "net of amendments", so an amendment in the year moves the row itself and one in the next year is Table 10's or 11's.
  **A ROW OF TABLE 15 OR 15A CARRIES `"flag": "N"`** (`gstr1_operator_tables.NEW_ROW`). GSTN's offline tool writes that mark on each new row and, of these two tables alone, leaves a row without it out of the file it makes. It opened ours, added it up and then dropped the table in silence, so a CA who passed our file through the tool would have uploaded a return without it. With the mark, its file matches ours in all six tables that can hold such a sale.
  **EVERY READER OF AN OUTWARD FIGURE WAS ASKED**: the outward turnover counts it (s.2(112)), Rule 43 and the reconciliation read that; GSTR-9 has 4G1 and 5C1 and takes 4G1 off total turnover from FY 2024-25; CMP-08 row 1(b); the tie-out of the GSTR-3B against the GSTR-1; the furnishing facility leaves it out by name; the e-invoice portal's file takes the TCS number and leaves the other two kinds out. **PROVEN** by opening a return with all of it in GSTN's offline tool, which shows each part of the two tables and writes them back value for value. **NOT BUILT**: the amendment tables 14A and 15A, which the Amendments tab names (POST-A-916), and GSTR-9C's rate-wise rows for an operator.

- **A REFUND OF UNUSED CREDIT IS WORKED FROM THE BOOKS AND THE SAVED RETURNS, AND WHAT ONLY THE CA KNOWS IS ASKED FOR AND NEVER GUESSED** (POST-C-039, built 27-12-2026; no migration). `domain/gst/refund_rule_89` is CGST Rule 89(4) (zero-rated) and 89(5) (inverted), read from the rule as consolidated on 31-07-2026 and from Notification 05/2026-Central Tax, paragraph 19 with its forms. `services/gst_refund_service` reads, `routers/gst_refunds` answers the panel on the GSTR-3B screen and makes the PDF and Excel file. It stores, posts and files nothing: FORM GST RFD-01 is filed on the portal.
  **THREE DAYS CHANGE THE ARITHMETIC** and each is a constant with its paragraph: from 01-11-2026 the 1.5-times limit on goods is gone, and the inverted formula takes off the WHOLE tax payable with input services in Net ITC; from 01-04-2027 part of the credit on capital goods counts.
  **AN INVERTED CLAIM FOR MONTHS BEFORE 01-11-2026 IS WORKED UNDER THE NEW SUB-RULE** (POST-A-918, 27-12-2026; no migration), because its own Explanation (ii) counts only services whose credit "has been availed on or after the 1st day of November, 2026", words that have work to do in no other claim. So the credit on earlier services comes off and the whole tax does. The notification does not say so outright: the older formula's figure (Notification 14/2022-Central Tax) is given beside it wherever it differs. The credit on services is SUGGESTED (`services/gst_refund_credit`: the item's own answer, else the HSN or SAC code, less returns to suppliers, plus bank charges) and the CA's figure replaces it. A line with no code is named and nothing is worked out, because leaving it with the goods would make the claim larger than the rule gives.
  **FROM 01-04-2027 A SIXTIETH A MONTH OF THE CREDIT ON CAPITAL GOODS JOINS NET ITC** (rule 89(4)(G)), for sixty months from the month it was availed in, only for credit availed from that day. The clause's second limb takes off the credit reversed on those goods; it is NOT taken off again here, because a reversal is already in Table 4(B) and 4(C) is less by it. The net credit of a zero-rated claim stays within 4(C), which the form's annexure requires; it says nothing of the kind for an inverted one. FORM GST RFD-01's Statement 10 has no column for cess, so none is counted. The declaration that no such goods were sold (clause (p)) is on the list to check.
  **A SERVICE COUNTS WHEN IT IS BOTH INVOICED AND PAID FOR** (89(4)(D)). The clause's three limbs are one question for one payment against one invoice: is the LATER of the two days in the period? The invoice's date stands for the day the service was completed, and the page says so. Only money counts, at the rupees it brought in: not the invoice's own rate, not tax withheld, not a write-off.
  **NET ITC IS TABLE 4(C) OF THE SAVED RETURNS** less the credit on capital goods, because the form's own instruction makes 4(C) the ceiling. A month with no saved return is refused, never read as nil. The capital-goods credit is SUGGESTED from bill lines booked to a fixed-asset ledger or a capital-good item, and the CA's figure replaces all four heads.
  **TWO SUBTRACTIONS ARE NOT ONE**: where the shipping bill's FOB value is lower, the goods are worth less, so the difference comes off the claim AND the total turnover (the rule's Explanation is "for the purposes of this sub-rule"); goods under export duty (s.54(15)) or central-tax drawback (s.54(3)'s third proviso) are not claimed for and STAY in the total. An export on payment of tax and the other kind of zero-rated claim stay in the total too; exempt supplies are out of it (89(4)(E)).
  **NOTHING DECIDES WHICH RATES ARE INVERTED**, and the list of goods and services kept out of that refund by notification is not held: the CA ticks the rates and is told to check the list. Compensation cess is left out of an inverted claim, and said: its credit pays cess and nothing else, so adding it in would let it cover the other taxes. The last day to apply is two years from the EARLIEST day the claim could be counted from (s.54(1)), so it errs early.
- **A SELF-INVOICE HAS THIRTY DAYS FROM RECEIPT, IS DATED THE DAY IT IS ISSUED, AND A SUPPLIER'S REGISTRATION CAN END** (POST-B-109, migration 964, 28-12-2026). **WHAT WAS WRONG.** A client who buys under reverse charge from an unregistered supplier issues the invoice itself (CGST Act s.31(3)(f)), and the credit of the tax rests on it (Rule 36(1)(b)). Nothing listed the bills that had none, nothing said how long was left, the document was dated on the BILL's day whenever it was issued, and a GSTIN was read as a registration for ever.
  **THE CLOCK IS `domain/gst/self_invoice_clock.py`** (Rule 47A, Notification 20/2024-Central Tax, in force 1 November 2024): thirty days "from the date of receipt", so the day of receipt is not counted (General Clauses Act s.9). A receipt note says the day where the bill's purchase order has that one bill; otherwise the bill's date stands in and every answer says so. A supply received before 1 November 2024 has no last day. The rule names no consequence for a late one, so none is worked out.
  **THE DOCUMENT IS DATED TODAY UNLESS THE PERSON SAYS OTHERWISE** (Rule 46(c), "the date of its issue"), never after today. The payment voucher keeps the payment's date, because s.31(3)(g) dates it there. The demo seeder states the bill's day.
  **`rcm_documents.registration_of(supplier, on)` TAKES THE DAY, and every caller states it.** `vendors.gst_registration_ended_on` is read off the portal by the CA: up to the day before, the supplier was registered; from it, not. GSTR-9's 6C and 6D split follows the bill's day and a note follows its own bill's. **Form 3CD clause 44 asks the same function now**: it read the recorded status alone, so a supplier with a GSTIN and no status counted as "unrecorded".
  **THE MONTHLY RETURN NAMES THE CREDIT WITH NO PAPER BEHIND IT** (`papers_behind_the_credit`): a reverse-charge bill with no self-invoice, and a bill that charges GST dated on or after its supplier's registration ended (s.32(1), s.16(2)(a)). No figure moves. **A "since when" day on a supplier can be taken back**: the one for an inoperative PAN was sent as null when unticked and dropped by the route, so the screen said saved and the tax went on being deducted as for no PAN.
  **NOT BUILT, AND NOT ASKED FOR ANY MORE:** the consolidated month-end self-invoice. The proviso to Rule 46 that allowed it was omitted from 1 November 2024.
- **THE ANNUAL RETURN'S LAST THREE TABLES ARE STATED BY THE CA, READ OFF THE CHALLANS, AND ADDED UP BY CODE IN THE DATABASE** (POST-B-098, 28-12-2026,
  migration 970; `domain/gst/gstr9_inward.py`, `services/gstr9_inward_service.py`). FORM GSTR-9's instruction 8 (Notification 74/2018-Central Tax) is the text.
  **Table 15** is the CA's own seven figures: neither how a refund claim ended nor an order confirming a demand is recorded in this product, and one nobody stated is
  said to be left out, never nil. A demand takes interest, penalty and late fee beside the tax; a refund does not (GSTN's offline utility).
  **Table 16A** is the bill lines that say their supplier is under the composition scheme, less what went back; **16B** the goods sent for job work and not back in
  time (section 143, the ITC-04 working's own answer, in the year they were sent, which is the day the section deems them supplied); **16C** the goods sent on approval that
  were neither back nor invoiced by the 180th day. Those sent in one year whose last day falls in the next are put in the year of that last day, and the row says so, because
  the form does not.
  **Table 18** lists a code only where its own value is a tenth or more of the year's inward supplies: `gstr9_inward_by_code` adds a year's bill lines, price rises and
  returns by code, unit and rate, and takes an import off its Bill of Entry's items IN PLACE OF the foreign supplier's bill it names, so it is counted once. An import's
  rate is not kept on the item: the row carries none and says so, and its value is Customs' assessable value before duty, which the form does not settle.
  Codes too short for the client's turnover, goods with no unit from GST's list and a tenth of the year's purchases with no code are gaps.
  All three may be left out (15 and 16 from FY 2017-18, 79/2020; 18 from FY 2021-22, 14/2022; 05/2026 carries both to "2025-26 onwards").
  **TABLE 17 ADDED DIFFERENT UNITS AND RATES OF ONE CODE TOGETHER**, found with it: tonnes and pieces were one quantity and two rates one row, which the portal
  does not take. It has a row for each now, with the rate shown. A Table 12 of before April 2025 names no rate on its row, and none is made up for it.
  ⚠️ Delivery challans and Bills of Entry name no registration, so for a client with several, 16B, 16C and imports are with the main one, and the working says so.
- **AN ASSET IS JUDGED BY WHAT IT WAS USED FOR IN THE PERIOD, AND A CHANGE OF USE IS A DATED ROW** (POST-B-111, 28-12-2026, migration 971;
  `domain/gst/rule_43.py`, `services/fixed_asset_gst_uses.py`). `fixed_assets.rule_43_use` said what a capital good is used for now and not since when, so the figure Rule 43
  gives for the change itself could not be worked. The row and the register's column are written together by one database function, the latest row can be taken back (a
  mistyped day), and a use with a history is no longer typed over by a correction. A part split out of an asset keeps the changes recorded before the split.
  **From exempt use alone to common use** (43(1)(c), first proviso): the period of the change claims the credit A whole and gives back Tie, five percentage points for each
  quarter or part of one since the invoice, counted as rule 40(2) counts them (`section_18_6.quarters_or_part`); A joins Tc from that month. Tie turns on no turnover, so it
  stands where Te is refused. **From taxable use alone to common use** (43(1)(d), proviso): A joins Tc whole. **Any change the other way** the rule gives no computation for: the
  asset leaves Tc and the working says once, in that period, that what becomes of its credit is the CA's. So is a claim after section 16(4)'s day, and an asset sold
  within its five years, which is still counted. The credit A itself is not in the return built here: Table 4(A)(5) is the CA's to add, and the working says so.
  **A credit recorded as taken on an asset used only for exempt supplies is a gap now**; the working used to say no credit had been available.
  **WHAT COMES OUT OF E AND F** (`domain/gst/exempt_turnover.py`, one function for Rules 42 and 43): excise duty and sales tax under entries 84 and 92A of List I and 51 and 54 of
  List II come out of both; interest or discount, duty credit scrips (from 5 July 2022, 14/2022) and ocean freight (until 38/2023 left it out on 4 August 2023) out of the
  exempt supplies alone, because Explanation 1's words do not reach the total turnover. No invoice here says any of them, so the CA states an amount for each tax period on
  the GSTR-3B screen, checked against the turnover it is inside of; nothing stated is said, never assumed nil.
  Whether a quarterly filer attributes a sixtieth a quarter stays open and shown both ways (POST-A-726 point 9).
- **WHAT WAS DECIDED ABOUT A GSTR-2B DIFFERENCE IS A LOG, AND IT MOVES NO CREDIT** (POST-B-096, 28-12-2026, migration 972; `domain/gst/variance_review.py`,
  `services/gst_2b_variance_service.py`, `Gstr2bDifferences.tsx`). A reconciliation said what differs and nothing recorded that anybody had looked. Now each difference takes a decision
  (accepted, with the supplier, books to be corrected, or a note) with the figures it was made on, who made it and when. **The owner's question was whether an accepted difference
  should change what rule 36(4) holds back: it does not.** Section 16(2)(aa) turns on what the supplier furnished, not on what the CA is content with, and nothing that works out a credit
  or a return reads the table. The server may add a row and read it and holds no UPDATE or DELETE (the default grant is taken from `service_role` first): a wrong decision is followed by
  another. Accepting asks `gst.approve`, the rest `gst.compute`.
  **A decision answers its row only while the row reads the same.** Where the supplier amends or the bill is corrected the row opens again and the old decision stays under it with its
  figures; a note adds and never undoes. A row is addressed by the document's own particulars, because an upload replaces the stored documents and their ids, and an unfiled bill by the
  bill, so what was said of the bill is still shown once the supplier's document arrives.
  **THE LIST NEEDS NO FILE.** `gstr2a_records` is the portal's side and holds no unfiled bill, so the list is matched again from the stored documents and the books as they are, by the
  upload's own matcher. Where that reads differently from the stored verdicts the page says so, since the credit held back follows the stored ones until the file is uploaded again.
  Found with it: a supplier's credit note and debit note of one number took each other's verdict when the documents were stored, because the lookup left the kind of document out.
- **A GSTR-1A IS WORKED FROM WHAT THE FILED GSTR-1 LEFT OUT, OPENS THE MONTH FOR IT, AND JOINS THE RETURN ONCE FILED** (POST-B-097, 28-12-2026, migration 974; `domain/gst/gstr1a.py`,
  `services/gstr1a_service.py`, `routers/gstr1a.py`, `Gstr1aPanel.tsx`). The proviso to rule 59(1) (Notification 12/2024-Central Tax) lets a filed GSTR-1 be corrected in FORM GSTR-1A until
  that period's GSTR-3B is filed. The product named the form and could not prepare it, and refused the missed invoice besides, because a filed GSTR-1 closes its month to sales.
  **EACH ENTRY'S TABLE IS AN INSTRUCTION OF THE FORM.** What was left out goes in its ordinary table; a changed document in 9A or 9C whole; a place of supply with any rate already declared
  is corrected in Table 10 or 11(II) with every rate restated and never added to; Table 8 takes only what is more; Table 12 only the difference, with its minus sign. A change of the
  recipient's GSTIN is not taken by the form (instruction 4) and goes in a later month's 9A. Where the text gives no way to say it (a document gone, one that moved to another table, a
  nil-rated total that fell) the entry is asked of the CA with the reason. No description of the form's upload file has been read, so none is written: a list and a CSV to type from.
  **OPENING THE MONTH IS A PERSON'S ACT, AND ONLY THE OUTWARD DOORS READ IT.** `period_lock_service.assert_open(outward=True)` is said by a sales invoice, a note to a customer, an advance's
  receipt and voucher and the issue of an invoice (a list held by a test): it stays shut by a filed GSTR-1 until someone who may approve a GST return opens the month, and by a closed year
  or a filed GSTR-3B whatever is open. A manual journal keeps the wide lock, because no table of the form is what it moved. `filings` names no GSTIN, so opening the month opens it for the
  client's sales documents of every registration, which is how the lock already reads.
  **ONCE FILED THE TWO ARE ONE RETURN.** `as_amended` is the GSTR-1 with the entries the CA ticked applied to it, and `gst_exception_service._filed_return` answers with it, so the comparison,
  a later month's amendments, the GSTR-3B tie-out and the annual return all read what the portal holds. Read alone, the GSTR-1 would have a correction already made proposed again in
  Table 9A. What was not ticked stays a difference. The return as it was filed is untouched (`gstr1_as_filed`). One a period (GSTN's FAQs), held by a partial unique index.
- **A BILL THAT CAME LATE IS IN THE BOOKS ON ONE DAY AND KEEPS ITS SUPPLIER'S DATE** (POST-A-964, 28-12-2026, migration 975; `domain/purchases/supplier_date.py`,
  `services/supplier_dated_bills.py`, `services/late_credit_service.py`, `BookedOnField.tsx`). An invoice of 28 June that arrives on 25 July, after June's GSTR-3B, was refused under its own
  date and could go in only under a false one. CGST Act section 16(4) gives its credit until 30 November after the year, or the annual return if that is earlier.
  **`bill_date` DID NOT CHANGE ITS MEANING: IT IS THE DAY IN THE BOOKS.** The journal, the GSTR-3B that claims the credit, the TDS, the registers, the balances and the locks read it as
  before. `supplier_invoice_date` is written only where the invoice's day is earlier (a CHECK), so every bill there was keeps one date and no reader had to change for it.
  **WHO READS THE SUPPLIER'S DAY, through `document_day`**: the match against GSTR-2B and whether a bill was examined by it; the section 16(4) radar and its SQL twin; the 180 days of rule
  37; the fifteen or forty-five days of the MSMED Act (the YEAR of a section 43B(h) disallowance stays the books'); the time of supply on reverse charge, the thirty days of a self-invoice
  and the supplier's registration on the day; the credit days, so the due date, and the age of a bill with no due date (the Schedule III note's SQL twin too); the search for a second copy.
  A rent bill that came late and names no month is for its invoice's month, because section 194-I is tested on each month's rent.
  **THE GSTR-3B THAT CLAIMS IT READS THE EARLIER MONTH'S GSTR-2B FOR IT.** June's 2B carries the invoice whatever month it was booked in, so its row counts towards July's ceiling and its
  bar withholds July's credit; it is not listed again in July's Table 4(D)(2), which June's return already did. `late_bills` names each one on the return, and says where section 16(4)
  shut before that return could be filed.
  **REFUSED**: a supplier's date after the day in the books, and a credit whose time had ended before that day, until its lines are marked not claimable. **SAID**: that the cost of a bill
  of another year falls in the later one, and that a bill booked in the last month cannot be claimed in time, because that month's return is filed after it ends.
  A draft is in no return, so one found after its month was filed is asked about the new day alone and can be moved. The draft made from a GSTR-2B document or from a scanned bill of a filed
  month is dated today with its own date beside it. FORM GSTR-9 asks the CA for the credit of one year claimed in the next (6A1, 8C, 13): what the books hold of it is said beside the box and
  never put in it, because a supplier may also have filed late.
- **A LIST OF GST RATES SAYS ONLY WHAT A PERSON HAS CHECKED AGAINST THE NOTIFICATION, AND NO TAX IS WORKED FROM IT** (POST-B-107, 29-12-2026, migration 976; `domain/gst/rate_list.py`,
  `services/gst_rate_list_service.py`, `routers/platform_rate_list.py`, `RateListNotes.tsx`, the "GST rate list" page of the administration site). Notification 9/2025-Central Tax (Rate)
  re-made the goods rates from 22-09-2025 and every firm's catalogue kept the old ones. The owner decided on 1-12-2026: a list, narrow, each row citing its notification, a hint and a
  warning and never in arithmetic, each row checked by a person (POST-C-938).
  **ITS 1,195 ROWS WERE READ OFF THE STORED TEXT AND NONE WAS TYPED** (`scripts/read_gst_rate_schedules.py`). A test reads the text again and holds that no word of the seven schedules was
  lost or put in another entry, and that the migration carries exactly that.
  **AN UNCHECKED ROW IS SILENT AND SILENCES EVERY CODE IT REACHES**: with one entry of a code unread the list cannot say that a rate is not in it. The residual entry (Schedule II S. No. 639)
  and fifteen others are for any Chapter, so nothing is said to anybody until those sixteen are ticked; the page puts them first.
  **A CODE DOES NOT DECIDE A RATE.** An entry is a code and a description, so each rate a code can carry is offered with the notification's words. It WARNS where the rate used is none of
  them, and NOTES where the rate is right only for goods the code's own entries do not describe (jewellery at 18%). It never questions nil, because the exempt goods are another
  notification's (10/2025) and are not held; services (Chapter 99) are not asked about; a note is not asked, because section 34 adjusts the original supply.
  **THREE LATER NOTIFICATIONS AMEND IT AND HAVE NOT BEEN READ**: 19/2025, 1/2026 and 2/2026. The first two are known from the GST Council's newsletters of December 2025 and April 2026, the
  third only from what others report. The thirty-one entries they are said to touch carry an open point, and the database refuses a tick beside one.
  The list belongs to no firm and is reached by the server alone. The rate a document was saved with is never changed, and the old rate is still right for a supply made before the change
  (sections 12 and 14), which is why it asks and does not refuse.

- **WHO WAS PAID WITHOUT THE CREDIT COMING BACK IS THE RETURN'S OWN JUDGEMENT LAID AGAINST THE PAYMENTS** (POST-B-231, 29-12-2026, the owner's decision of 30-11-2026: a
  read-only report; no migration). Reports, GST, "Paid, and no GST credit yet". `itc_time_bar_service.judge_the_months` is the per-document section 16(2)(aa) pass over any window
  of reconciled months, moved out of the section 16(4) list so that both ask it and neither matches a second time; `domain/gst/paid_without_credit.py` keeps the bills it withholds
  that were paid inside the year asked for, by the day the money left (`bill_payments.paid_by_bill`, both shapes of a payment), and puts them under their supplier. The year
  before is read too, because a March bill is paid in April. A month nobody compared is named and its bills are not judged; an unpaid bill without credit is counted, not listed.
  It asks `gst:read` and `accounting:read`, because what a supplier was paid is a fact of the books. It changes no credit and no payment.

- **A DISTRIBUTOR'S CREDIT IS SHARED ONCE, ON WHAT SOMEBODY SAID, AND EACH OFFICE'S RETURN TAKES ITS PART IN ITS OWN MONTH** (POST-B-102, 29-12-2026, migration 1003; `domain/gst/isd.py`, `domain/gst/gstr6.py`,
  `services/isd_books_service.py`, `services/isd_service.py`, `services/isd_records_service.py`, `services/isd_credit_service.py`, `services/isd_pdf_service.py`, `routers/isd.py`). GST, Registrations: a registration
  whose type is an Input Service Distributor carries its months there. Section 20 and rule 39 as they stand from 1 April 2025 (Notification 16/2024-Central Tax), rule 54(1) and (1A), FORM GSTR-6 with its
  instructions, GSTN's questions and manual, and CBIC Circular 260/06/2026-GST of 26-10-2026 were read; the circular, the form and GSTN's pages were stored with this.
  **NOTHING IS KEYED TWICE.** A supplier's bill already names the registration that received it (migration 793), so the distributor's credit is the bills recorded under it. A sale cannot name a distributor.
  **WHO USED A SERVICE IS ASKED, NEVER GUESSED.** Rule 39(1)(d) to (f) gives a service to the one that used it, to some, or to all, on turnover. A bill nobody has answered for WAITS and goes out in a later
  month: the circular (its point 3) says credit is "available for distribution" in the month the distributor finds it eligible, so a late one is not a default. A row of an earlier month goes out only when it is ticked.
  **THE BASE IS LAST YEAR'S TURNOVER IN THE STATE, OF THE OFFICES WORKING THIS YEAR**, or the last quarter all of them have where one had none last year (the Explanation to rule 39). It is typed, because it takes in supplies
  no ledger here holds, and a missing figure stops the share and names the office. Paise left by the division go to the largest shares first, so the parts always add up to the bill.
  **THE TAX CHANGES NAME ON THE WAY**: central and State tax reach another State, or a unit in a Special Economic Zone, as integrated tax. One entry moves it between the input ledgers and names the run, and the ledger's
  row opens that month. **ELIGIBLE AND INELIGIBLE GO SEPARATELY** (rule 39(1)(g)), on one document.
  **A MONTH IS ISSUED WHOLE AND TAKEN BACK WHOLE**, by two database functions under one lock, and only while its return is not recorded as filed. After that a wrong share is put right in a later month (rule 39(2) and (3), Table 9): a credit note
  to each that got too much and an invoice to each that is short, worked on the turnover the FIRST month used. A supplier's credit note takes back in the ratio its bill was shared in, whoever has the turnover now.
  **REVERSE CHARGE IS NOT THE DISTRIBUTOR'S** (instruction 4 of the form). The client's registration in the same State pays it and passes the credit on a rule 54(1A) document, which goes in that registration's GSTR-1 and
  3.1(a). The circular (its points 5 to 7) keeps it out of turnover and out of Net ITC in a refund. One that carries integrated tax inside one State has no place in the portal's GSTR-1, so it is named in both returns and put in neither.
  **THE OFFICE THAT RECEIVES** takes it in Table 4(A)(4) of the month whose GSTR-2B shows it, which follows the day the GSTR-6 was FILED (rule 60(7)(ii), the 13th), so nothing is counted until the filing is recorded, and it is
  named as on its way. What is ineligible comes out again in 4(B)(1). Credit taken back past what the month has is added to the output tax (rule 39(1)(n)(ii)), and 4(C) shows below nil as the form does. GSTR-9's Table 6G is the
  year's 4(A)(4). A document from a distributor kept elsewhere is typed.
  **THE GSTR-6 LOCKS NO PERIOD**: it writes no `filings` row, because it is not the return of the registrations whose documents that would lock. Recording it closes the calendar's own GSTR-6. An office whose GSTR-3B was filed
  already is named at that moment, since no later return here would add the credit.
  **THE LISTS THAT COMPARE BILLS WITH GSTR-2B LEAVE A DISTRIBUTOR'S BILLS OUT AND SAY HOW MANY**: it has none (its statement is GSTR-6A). Rule 37 keeps them and says each office gives back its own part (the circular's point 2).
  **NOT DONE**: no upload file is written (no description of the portal's file has been read), so the form's tables are keyed; GSTR-6A is not read; the late fee of a GSTR-6 is not worked out; and a distributor recorded as the client's MAIN
  registration would own every bill that names none, so it is recorded beside the main one (section 24(viii)).

- **A CONTRACT'S WORTH IS ASKED AND A FILED ROW IS SAID AGAIN WHOLE: GST DEDUCTED AT SOURCE** (POST-B-102, 30-12-2026, migration 1004; `domain/gst/gst_tds.py`, `services/gst_tds_books_service.py`, `services/gst_tds_service.py`,
  `services/gst_tds_credit_service.py`, `routers/gst_tds.py`). GST, Registrations: a registration that deducts carries its months there, and "GST customers deducted from this client" is under every client's list. Section 51, the
  proviso to section 39(3), Notifications 50, 57, 61 and 73/2018, 25/2024, 17/2024 and 23/2024-Central Tax, rules 12 and 66, FORM GSTR-7 and GSTN's questions and manual were read and are stored.
  **WHO DEDUCTS IS ONE OF TWO, ASKED FIRST** (`deducts_on`): a Government body, from every taxable supply since 1-10-2018, or a registered buyer of metal scrap, from the scrap alone since 10-10-2024. What is scrap is the tariff's own
  headings; a sub-heading that holds powders and scrap together is asked about with that said, and a line with no code is counted apart.
  **WHETHER TAX IS DUE IS A PERSON'S ANSWER**, because the limit of Rs 2,50,000 is the CONTRACT's and no bill holds that. A bill over it by itself says so. Each bill is deducted from, in whole or as it is paid, or somebody says none is
  due and why, from a list of the reasons the texts give. What the bill answers itself is not asked: no GST on it, or a supply made in another State than the deductor's. A bill on reverse charge is asked with what is known: the section is
  silent.
  **THE ENTRY** debits the supplier and credits GST Deducted at Source Payable, so the bill owes less by the tax. It counts as paid to a small supplier on that day (section 43B(h)), and not as a payment for section 13(3), whose words are
  about the payment for the supply.
  **THE RETURN** is one row for each supplier's invoice from September 2025 and one for each supplier before it. **NO GSTR-7 LEAVES A MONTH OUT**: since November 2024 it is owed with nothing in it, by the Act, though two of GSTN's answers
  still say otherwise. Recording it filed closes the calendar's GSTR-7 and shuts the month to a new deduction. It writes no `filings` row, for the GSTR-6's reason: it is no return of the registrations whose documents that would lock.
  **AFTER THAT A ROW IS SAID AGAIN WHOLE IN A LATER MONTH** (Table 4), never as a difference, and the books move by the difference: the entry of the month said before is what it is measured against. The portal takes it only while the
  supplier has not accepted the row. What a correction adds bears interest from the first month's due date; what it takes away is said and set against nothing, because the manual does not say what the portal does with it.
  **A CUSTOMER'S DEDUCTION IS MONEY AND NOT CREDIT**: it debits GST Deducted by Customers, an asset, and settles the invoice. It is waiting until the client accepts it on the portal. A marketplace's collection under section 52 is the
  same row with another name.
  **A NUMBER IS JUDGED BY ITS KIND.** The fourteenth place of a deductor's or a collector's GSTIN is not a Z, so neither could be recorded, and an operator's GSTR-8 could not be prepared for a real one. `gstin.problem_with_a_number_of`
  asks the shape of the kind, `lib/gst/gstin.gstinProblemOf` mirrors it, and `tests/fixtures/gstin.json` holds the two together.
  **NOT DONE**: no upload file is written, because no description of it has been read; the certificate GSTR-7A is the portal's own; and paying output tax from what customers deducted is a journal the CA makes.
- **A NON-RESIDENT TAXABLE PERSON'S ONE RETURN, FORM GSTR-5, IS LAID OUT FROM ITS MONTH AND KEPT AS IT WAS FILED** (POST-A-966, 31-12-2026; migration 1010). A person with no fixed place of business in India is registered for the
  time it is here (sections 24(v) and 27) and files one return a month in place of the GSTR-1 and the GSTR-3B. Sections 17(5)(f), 27, 39(5), 47, 49(5), 50 and 128, rules 63 and 64, the form with its three later changes (79/2020 item 9,
  12/2024 item 35, 5/2026 item 52) and Notification 5/2018-Central Tax were read and are stored.
  **THE TABLES ARE THE GSTR-1'S OWN ROWS UNDER ANOTHER FORM'S NUMBERS**: `domain/gst/gstr5.outward` takes what `gstr1_from_books` built and places it in 5, 6, 7A, 7B and 8B, so the limit above which a sale to a consumer is listed by
  itself, the place of supply and the rate are decided once. What the form has no table for (an export, an exempt or non-GST sale, an advance, a sale whose buyer pays the tax) is NAMED with its amount and is in no figure.
  **CREDIT IS ON IMPORTED GOODS AND NOTHING ELSE** (section 17(5)(f)): Table 3 is the month's bills of entry, and credit the books took on a purchase in India is named and not counted. Integrated credit pays integrated tax, then central
  and State by halves, which is how `gstr3b_computer` spends it, and a test holds the two together; reverse charge is paid in cash. A bill of entry holds its tax and not its rate, so the rate is worked back: the quarter of a per cent that gives the tax to
  within a rupee, or what the two figures say.
  **A FILED MONTH IS A ROW THAT IS NEVER WORKED OUT AGAIN**: `gstr5_returns` keeps the tables as filed, and the credit left, which the next month opens with. `record_gstr5_return` writes it and the month's `public.filings` row in one
  transaction, so THE MONTH IS CLOSED TO NEW ENTRIES: unlike a GSTR-6 or a GSTR-7 this one form carries the sales and pays the tax. The calendar's own tick closes it too, and the workspace then fills that row in and makes no second.
  Months go in order, and by year before month, because MMYYYY sorts January 2027 before December 2026.
  **WHAT CHANGED AFTER A RETURN GOES IN THE NEXT ONE**: 8A, 8C and 9 come from the same comparison the GSTR-1's amendments use, against what the portal holds NOW (`as_last_said`), and what has no box there is listed for the CA to decide.
  **THE DUE DATE IS THE EARLIER OF TWO** (section 39(5)): the 13th, or seven days after the registration's last day, which is why the panel stays when the registration has ended. The day it ends is a fact the CA records; where it is not,
  the calendar says so.
  **THE LATE FEE IS ITS OWN** (5/2018): Rs 25 a day under each Act, Rs 10 where the central tax is nil, up to section 47's Rs 5,000 each. Interest is worked on what is paid in cash.
  **NOT DONE**: no upload file, because no description of one has been read. Table 4 and its 10B (a bill of entry corrected) stay empty, because a posted bill of entry cannot be changed here.

- **THE STATE HALF OF A COMPOSITION DEALER'S RATE, AND OF THE TAX AN E-COMMERCE OPERATOR COLLECTS, IS READ FOR EVERY STATE AND TAKEN FROM THE CENTRE'S FOR NONE**
  (POST-A-997, closing POST-C-042; 1-1-2027; no migration). `domain/gst/composition.py` and `gstr8.py` held the central half from its own text and Maharashtra's
  State half from its own, and for every other State took the central figure again with a note to check it. The owner's rule is that nothing is assumed, and the
  item was written as a question to the CA for each State. Reading first found that the question need not be asked. Four Government texts speak for every State at
  once, and are stored: the Board's FAQ on GST ("These rates are under one Act, and same rate would be applicable in the other Act also"); the GST Council's minutes of
  10 November 2017, paragraph 66(i) (one rate of 1 per cent for manufacturers and traders, no change for restaurants); its decision of 10 January 2019 ("6% (3% CGST
  +3% SGST)"); and its decision of 22 June 2024 on the operator's tax ("present 1% (0.5% CGST + 0.5% SGST/ UTGST, or 1% IGST) to 0.5 % (0.25% CGST + 0.25% SGST/UTGST, or
  0.5% IGST)"). The Council is the Centre and every State, but a decision of it is not the State's law, so the fifth source is the one that closes it: GSTN's own
  GSTR-4 and GSTR-8 tools, which every State's taxpayer files with, refuse a row whose State tax differs from its central tax, and the GSTR-4 tool sends one combined
  rate and no split at all. No return with any other State half can be filed.
  **What a screen says now** is where each half is read and whether the State's own Rules or notification is held besides (`rate_note`), on every statement and not only
  where something is missing, so the `..._rates_verified` flags are gone from the two answers. A Union Territory without a legislature is told its half is the Union
  Territory tax. What would reopen it: a State's own text with a different half, which would have to be filed on a tool that refuses it.
