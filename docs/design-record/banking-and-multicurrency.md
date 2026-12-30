# Design record: Bank entries, credit card accounts, matching rules, multi-currency and the AS 11 revaluation

Moved verbatim from `CLAUDE.md` on 10 October 2026 (the owner asked for the always-loaded file to be slimmed).
Nothing here was rewritten. Wherever the text says "this file" or "CLAUDE.md" it means the design record as a whole
(this directory plus `CLAUDE.md`). Each entry below is one block of the old file, in its original order, under the
section it came from. `CLAUDE.md` lists every entry's headline in its "Design record index".

## From CLAUDE.md section: Where the design is written down

**Bank entries (09) in one paragraph, because it is easy to rebuild the old
thing by accident:** a statement line becomes a voucher — Receipt, Payment or
Contra, decided by direction and never chosen. The machine writes its best
proposal ONTO the row (`draft_*` columns, migration 322), graded `ready` or
`proposed` with a reason sentence, never a percentage. `entry_state` is a
trigger-maintained column (Python twin `domain/banking/entry.py`, pinned by a
parity test) — application code never writes it. The verb is **Pass**; "Pass N
ready" is chunked and resumable; a `proposed` draft is never passed in bulk. A
rule a Manager+ marks **trusted** passes its lines with no click, as
`created_by = trusted_by` — the one place the product acts unprompted, an owner
decision of 2026-09-03 that reversed the earlier "draft only" rule. The
posting path is still only `bank_posting_service.post`, and **which BANK
LEDGER either path posts to comes from one lookup**,
`BankPostingService.bank_account_id_for` — `bank_transactions` carries no
`bank_account_id` of its own, only `statement_id`, so the account is one hop
away through `bank_statements` and `match_and_settle_multi` was building its
receipt and payment payloads without it (ACC-03). `domain/accounting/
payment_account.resolve_payment_account` then fell through to the firm's
generic `%Bank%` ledger, so a line PASSED from the queue and the SAME line
SETTLED against a document landed in two different ledgers — the defect that
module's own docstring says it exists to end. The lookup returns None rather
than raising, because a transaction with no statement must still settle and the
resolver falls back exactly as before AND SAYS it fell back. **AND THE CA IS NOW TOLD, ON THE ROW AND IN THE CONFIRMATION** (D14,
24-09-2026 — that used to read *"`is_fallback` and `reason` still reach no
caller"*, and WHERE to tell them was the open owner decision). The row half is
`payment_account.row_notice`, which ASKS `document_names_no_account` rather
than restating branch 3's predicate — one rule, two callers, because a screen
re-deriving "did this fall back" from its own reading of the columns is how a
disclosure comes to disagree with the posting it describes. `stamp` /
`stamp_all` put it on every receipt and purchase-payment response under
`posting_account_notice`, **always present and null where the posting was
attributable** (`journal_source`'s discipline: an absent key and a null key
read the same to a screen and are different bugs).
**A BROWSER MIRROR EXISTS AND IT IS NOT AN OVERSIGHT**:
`apps/web/lib/accounting/postingAccountNotice.ts`, because the client Sales tab
reads `receipts` STRAIGHT OVER POSTGREST and no API response reaches it —
pinned by `tests/fixtures/posting_account_notice.json`, asserted from the
Python side.
**TWO OF THE THREE FALLBACKS ARE DELIBERATELY INVISIBLE ON A ROW**: a recorded
bank account with no ledger of its own, and a cash payment at a client with no
Cash in Hand, are facts about the chart of accounts at the moment of POSTING,
and seeing them from a list would need a lookup per row. They reach the CA in
the confirmation. A silent row is not a claim that the posting was
attributable.
⚠️ **And the unlinked-account branch was LYING.** It fell through to branch 3
and came back *"No bank account was recorded on this document"* — false, and it
sends the CA to set a field that is already set. `NOTICE_ACCOUNT_NOT_LINKED` is
its own sentence now, and a test asserts the three are three. It was invisible
for as long as nothing rendered them, which is the argument for rendering a
computed disclosure rather than computing one nobody reads.
**WHAT THE PARSER FOUND IN THE NARRATION IS BUILT ONCE**, by
`domain/banking/narration.parsed_view`, because there were two identical dict
literals — one per service — and BOTH omitted `cheque_no` (BANK-28), which
`ParsedNarration` has carried since the module was written and `describe()` has
always named in the summary. A cheque has no UTR, so the leaf number is the only
thing that tells one from the next, and plenty of Indian statements carry no
reference COLUMN at all — only a narration. So `match_and_settle_multi`'s
settlement reference falls back **caller → the file's own `reference_no` → the
parsed UTR → the parsed cheque number**, and that ORDER is the rule: a parse is a
reading of somebody else's document and must never displace what a person or the
statement itself said. The screens drop the cheque number where it merely repeats
`reference_no`.
**`bank_posting_service.post` is
INR-only and refuses rather than converting** — it calls `_create_journal` with
no `txn_currency`, so the kernel takes INR at rate 1 and a USD line reading
1,000.00 would be booked as one thousand RUPEES: balanced, footing, and wrong by
the exchange rate. Both the import (`banking_service._import_core`) and the post
refuse a non-INR `bank_accounts.currency`. `match_and_settle_multi` is
deliberately NOT guarded — it carries currency and exchange_rate through to
receipt/payment creation and is the path that already works; teaching
`post()`/`_plan()` the same needs a rate per statement line and a decision on
where the FX gain or loss leg lands, and `_create_journal`'s balance assertion is
exactly what an unbalanced FX leg breaks. `docs/audits/` and
the batch completion reports are historical records, not current specs.

**MULTI-CURRENCY HAS THREE GATES AND TWO OF THEM ARE NOW WRITABLE** (ACC-19).
`resolve_currency_policy` is `active = L1 AND L2 AND L3` — the environment kill
switch `MULTI_CURRENCY_ENABLED`, `firms.multi_currency_entitled` and
`clients.multi_currency_enabled`. All five multi-currency phases are BUILT and
none of it could be switched on: L2 and L3 (migration 146) were READ by policy.py
and six routers and **WRITTEN BY NOTHING** — no endpoint, no Pydantic field, no
screen, no seed — so only a manual UPDATE against the database could activate
any of it. `PUT /api/currencies/entitlement` and
`PUT /api/currencies/policy?client_id=` write them, Partner-only, and
`/settings/multi-currency` is the screen. **SELF-SERVE is an owner decision of
13-09-2026**: there is no billing or entitlement machinery in this product, so a
commercial gate has nothing to hang off; if it is ever sold the column does not
move and a plan check goes in FRONT of the endpoint. **The platform gate is shown
and never offered** — `core/feature_flags` says "No DB dependency", which is the
point of a kill switch. **The read says WHICH gate is down**, because `active:
false` alone is what made the feature unusable: a Partner ticked something and
could not tell. Turning a client ON is REFUSED with a sentence where it would be
inert — the firm is not entitled, or the client's functional currency is not INR,
Capability B (presentation and translation) being unbuilt — while turning it OFF
is never refused. `GET /api/currencies/entitlement` answers the firm gate with no
client in the request, because a firm with no clients yet is exactly the firm
this gets switched on for.

**THE AS 11 YEAR-END REVALUATION WAS BUILT, TESTED AND UNREACHABLE.** AS 11
paragraph 11 retranslates a MONETARY item held in a foreign currency at the
CLOSING rate on each balance sheet date and paragraph 13 takes the difference
to the profit and loss account, so a client with an open USD receivable at
31 March carries it at the rate it was invoiced at until somebody restates it.
`domain/currency/fx_revaluation_service.py` has done exactly that since
Multi-Currency Phase 4 — idempotent, self-healing, period-aware, posting
through the one kernel and auto-reversing on day 1 of the next period — with
**ZERO production importers**. `revalue()` is the only writer of
`fx_revaluations`, so `GET /api/fx-reports/unrealized` reported a structural
nil for every client however many foreign documents they held, while
`services/fx_reporting_service.py`'s own header claimed those tables were
"written by the Phase-4 settlement + revaluation paths" — true of settlement,
false of revaluation. The `capital_wip` shape again. ACC-19 made migration
122's gates WRITABLE on 13-09-2026, which turned a dormant phase into a live
gap: a firm can now switch multi-currency on and the year-end step it needs
has no door.
`routers/fx_revaluation.py` is that door, and it is **its own router
deliberately** — `routers/fx_reports.py` says "read-only FX reporting" in its
first line, and a POST that writes journals under that prefix would make the
next reader believe the contract still holds. Same reasoning that kept CWIP
off `/api/fixed-assets`.
**THE PREVIEW IS THE POSTING'S OWN WALK.** `plan()` was EXTRACTED from
`revalue()` rather than written beside it, so what a CA is shown before
confirming is what gets posted — two compositions of `_exposure` +
`_prior_runs` would drift, and a test counts the `_exposure` call sites.
`plan()` does **not raise on a missing rate**: a preview is most useful before
any rate is typed, because the whole point of opening it is to learn which
currencies need one, so a row with no rate carries `rate_gap` and no target.
`revalue()` keeps its strict refusal — an exchange difference is a real
posting and a rate nobody supplied cannot be guessed.
**THE PREVIEW REPORTS `closure_reason`, NOT THE FIRM-FY VALIDATOR AND NOT
`lock_reason`** — exactly what will actually refuse the post. The firm-FY
validator alone UNDER-reports, because the kernel asks `period_closure_reason`
for every entry (migration 361) and would refuse a finalised client year-end
the preview had said nothing about; `lock_reason` would OVER-report, because
**CGST Rule 34 fixes the rate of exchange at the TIME OF SUPPLY**, so
restating the rupee carrying amount afterwards cannot change a figure any
filed GSTR-1 or GSTR-3B reported. `revalue`'s own client-lock debt is
pre-existing and stays acknowledged in
`test_every_dated_posting_path_asserts_the_client_lock.py`.
**Nothing schedules it** — the closing rate is a fact somebody records and the
entry hits the P&L, so it is a CA action on a period they named; a test
asserts no job mentions it. **Re-running is the CORRECTION path**, posting
only the delta to the new target, and the panel SAYS so: a CA who believes a
second run duplicates will avoid the button after a rate changes and the
accounts stay wrong.

  **A TRANSACTION ON A FOREIGN-CURRENCY ACCOUNT IS RECORDED ONE AT A TIME, AT THE DAY'S RATE, AND ITS STATEMENT IS STILL NOT IMPORTED** (POST-A-617, 23-12-2026; `domain/banking/foreign_entry.py`, `services/foreign_bank_entry_service.py`; AS 11 paragraphs 9 to 16). Bank > Accounts > Record a transaction, for charges, interest and money moved between the client's own accounts. The account's leg is the amount in its currency at the rate typed or held for the day; the other leg is the rupees at that rate, or, where the other account is a rupee bank or cash, the rupees that actually moved, and then the difference is the exchange gain or loss. The balance keeps no cost of its own: what is left is restated at the year end by the revaluation, which reads the ledger's foreign amounts. Customers' and suppliers' control accounts are refused by name of the screen that clears the invoice or bill; so are two foreign currencies in one entry. No GST is separated, and a GST ledger is refused as the other side (an entry there would reach no return). The entry is shown before it is posted and is reversed as a journal is, **and reversing any foreign-currency entry now takes its foreign amount back at its own rate**: it used to be reversed in rupees alone, which left the dollars standing for the revaluation to restate. Importing and reconciling a statement in the account's own currency is POST-A-777.

**A COMPANY CREDIT CARD IS A BANK ACCOUNT, AND THE DOUBLE ENTRY NEEDED NO
CHANGE** (BANK-21, migration 386). `bank_accounts.account_type` admitted four
values and none of them was a card, so the statement could not be imported, the
spend could not be coded through the bank workflow, and the monthly payment out
of the current account posted to whatever ledger somebody picked.
`domain/banking/account_kind.py` is the authority. **`posting_map.build_lines`
is direction-driven, so a LIABILITY ledger makes it already right both ways
round** — Dr Expense / Cr Card on a purchase (money out of the card account in
exactly the sense the posting map means), Dr Card / Cr Bank on a payment — and
nothing in the posting map, the settlement or the reversal moves. A test asserts
the posting map still does not mention a card, because a branch on the account
type there would be a second rule to keep in step. **What differs is the SIGN OF
THE BALANCE**: a card's is a credit balance and its own statement states it the
other way up, as an amount owed. So there is ONE convention inside the product —
ledger sign, positive is a debit balance — and exactly three translations at the
edge: the opening balance the CA types, the balances read off an imported
statement (`mirror_imported_statement`, which must run BEFORE `statement_check`
or a file that adds up perfectly is refused), and the register's response. A
MOVEMENT never flips: a ₹500 purchase is ₹500 on either kind of account.
**An OVERDRAFT is owed to the bank and is NOT mirrored** — it is drawn against a
bank account whose balance the bank prints the ordinary way, overdrawn as
negative; a card statement never prints a negative. **The Transfer derivation
now asks a FACT** — is this chart row the linked ledger of one of the client's
own bank accounts — because `_looks_like_bank_or_cash` requires `account_type ==
'Asset'`, which a card's and an overdraft's ledger never is, so paying the
company card out of the current account was coded "Other" and posted as an
expense against a liability ledger instead of a Contra. `None` means "not
established" and the name test answers as it always did. `entry_type_for` still
calls a card purchase a "Payment"; that is recorded, not fixed — the three
values are what `journal_entries.entry_type` allows and the accounting is right
either way. ⚠️ The card subtype presents under **Short-term Borrowings** with
the overdraft one; `[S]`, because Schedule III could not be read here and Other
Current Liabilities is defensible — both are current liabilities, so no total
moves, only which caption.

**A MATCHING RULE SAYS WHICH FIELD IT READS AND WHICH RULE WINS** (migration
380, BANK-11 steps 1 and 2). Until then `domain/banking/rules.rule_matches` was
one case-insensitive substring of the NARRATION plus an amount range and a
direction, and precedence was creation order with **no way to change it** — so a
broad rule written in April permanently shadowed the narrow one written in July,
and the only remedy was to delete and re-create the broad rule, which loses its
TRUSTED flag. The row now carries `priority` (lower first, default 100),
`match_field` (`description | reference_no | payee_name | any`), `match_operator`
(`contains | starts_with | equals`) and `description_patterns`, so "NEFT from any
of these three customers" is one rule and a UTR or cheque number is matchable at
all. **Every default reproduces the old behaviour exactly** — `by_precedence` is
`(priority, created_at, id)`, so at the default the order is still creation
order and no existing rule changes which transactions it fires on or which rule
it beats. `MATCH_FIELDS` maps the rule's own value to the KEYS of the
transaction dict, so a caller that renames a field breaks there rather than
silently matching nothing; a rule naming a field its caller did not supply does
not fire, which is the safe direction. **WHAT A RULE MAY PROPOSE IS UNCHANGED
and that is deliberate**: a trusted rule posts unattended, so widening the
PAYLOAD — split legs, a party, a TDS treatment — widens what happens with nobody
watching. That is step 3, an owner decision, and a guard asserts
`RuleSuggestion` gained no field. Matching wider is different in kind: a CA
types every pattern, and the widest case was always reachable (an empty pattern
matches everything). Both doors validate — a validator only on create is one
PATCH from being none — and both read the ENGINE's own maps rather than a third
list.

- **A FOREIGN AMOUNT IS SHOWN WITH ITS CURRENCY'S OWN DECIMALS, TAKEN FROM THE MASTER AND NEVER GUESSED** (POST-A-129, 17-10-2026). A foreign amount is integer MINOR units, and how many make one major unit is a fact about the currency: `currencies.minor_unit` (JPY 0, INR and USD 2, KWD 3). `formatMoney(minor, currency, minorUnits = 2)` honoured the exponent but none of its ten call sites passed it, so every foreign amount was divided by 100: a yen figure read a hundredth of itself and a dinar lost its third decimal (the base INR figure was always exact). The four editors and pages (`InvoiceEditor`, `PurchaseBillEditor`, the sales and purchases screens) already load the master and now pass `currencies.find(...)?.minor_unit`. **The FX reports could not**, because their rows carried only the currency code, so `fx_reporting_service._with_minor_units` attaches the master's exponent to every row of the exposure and open-balances reports (one read of the master, not one per row) and the accounting screen passes `r.minor_unit`. **`null` is the server saying the master does not hold the code, and `formatMoney` shows it as an em dash**, never divided by a guess; `undefined` (a caller that has not loaded the master yet, or a response from before the server sent the field) keeps the old default of 2, which is no worse than before. `scripts/a-foreign-amount-is-formatted-with-its-currencys-own-decimals.test.ts` holds the RULE, not the ten spellings: a scan of the web tree fails any `formatMoney(...)` call that leaves its exponent out, and it counts the call sites it found so a rename cannot make it vacuous. NOT CHECKED: a foreign amount formatted by some function other than `formatMoney` (the scan reads this one function's call sites); the e-invoice and statement PDFs are server-made and were not looked at.

- **A STORED FIGURE THE PRODUCT COMPUTED SAYS SO ON THE ROW, AND THE DOCUMENT OF RECORD OUTRANKS IT** (POST-A-134, second slice, migration 521). The fixed-deposit register computed `maturity_amount_paise` in the browser as annual compounding (P x (1 + r/100)^(days/365)) and inserted it straight into `fixed_deposits` (a table the browser writes over PostgREST, behind the role policies of 346), where the register showed it as "Maturity Amt" and "Total Maturity Value" and the risk register carried it as the amount of an "FD Maturing Soon" row. Nothing said it was an estimate, and the form's preview was headed "Auto-calculated". Banks usually compound a cumulative deposit quarterly and a payout deposit does not compound at all, so the stored figure could differ from the deposit receipt, which is the document of record. The column `maturity_amount_is_estimate BOOLEAN NOT NULL DEFAULT true` records which it is: **true when the figure is the product's estimate, false only when a CA typed the amount printed on the receipt** (the form has the box, read through the one rupee parser, refused when it is not an amount or is below the principal, with a deposit closed early left to the "broken" status). The default is the truthful value for any writer that does not know the column, so the failure of an old browser build against the new database is a row labelled an estimate, never a receipt figure; production held no fixed deposits on 18-10-2026, so the default relabels nothing that exists. The register marks an estimated cell "est.", its total card says "includes estimates" or "per the deposit receipts", the preview is headed "Estimated maturity amount" with the caveat in words, and the risk register's particulars say "Estimated (annual compounding); the receipt governs" or "Per the deposit receipt" (an absent flag, from an older database or a test double, reads as an estimate). The estimate stays a labelled browser calculation, now in `lib/loans/fdMaturity.ts` with unit tests instead of inside the page, in the way `lib/services/currencyPreview` is; ⚠️ **moving it to the server, stating its compounding, is the remaining part of that ledger line, and the EMI calculator, the write-down preview, the recurring-document base and the currency estimate are still browser arithmetic.**

  **A DEPOSIT'S MATURITY AMOUNT IS THE RECEIPT'S, OR WORKED OUT FROM TERMS A PERSON STATED, OR NOT RECORDED** (POST-A-266, migration 882, 24-12-2026). The screen compounded yearly over days/365 and saved the answer as an estimate. How a bank compounds, and what it pays for the days left after the last whole period, are terms of each deposit, and no text held here says what they usually are; so nothing is assumed. `fixed_deposits.interest_terms` says how the interest is paid (`compounded`, `at_maturity` or `paid_out`), `compounding_months` is 1, 3, 6 or 12 exactly when it is compounded, and `days_left_terms` says how the days after the last whole period are paid (simple interest on a 365-day year, on the actual days of the year, or none), all from the receipt. A term that is needed and not given is asked for in words. `domain/loans/deposit_maturity.py` works it out in exact decimal; the route the form asks is the function the save calls. A deposit with neither an amount nor terms shows "Not recorded" and is left out of the total, which says how many it left out. A row saved as an estimate before this keeps its amount and its label until it is edited.

- **A FOREIGN DOCUMENT'S LINES ARE IN ITS OWN CURRENCY, AND WHAT READS THEM IN RUPEES ASKS ONE FUNCTION** (POST-A-913, 27-12-2026; no migration). The header of an invoice or a bill billed in another currency is stored in rupees (`taxable_amount_paise`, `total_paise`), with its own figures beside it (`txn_taxable`, `txn_total`) and the rate; its LINES are stored in the currency they were typed in. **WHAT WAS WRONG:** nine readers took a line's figure for paise. A 1,500 dollar invoice at Rs 83 went into the GSTR-1's rate row and Table 12 as Rs 1,500 while its header said Rs 1,24,500; stock received on a foreign bill was costed at the dollar figure, so it did not tie to the ledger's own entry; the expense ledgers, the self-invoice, the landed cost, GSTR-3B Table 5, CMP-08 and the printed invoice's lines were the same. **THE RULE:** `domain/currency/lines_in_rupees.in_rupees(document, lines)` divides the header's rupees over the lines in proportion to what each is of the document, giving the odd paise to the largest remainders, so the lines always add up to the header and no second rate is applied. A rupee document comes back as it is. `tests/test_a_foreign_documents_lines_are_read_in_rupees.py` holds it, and scans for every reader of a line's money: a new one uses the function or is listed with the reason it reads the line as it is. The printed invoice shows its lines and totals in rupees and says, under the amount in words, what is payable in the currency billed. The same page had never printed a line's cess or discount, though the total included both; it does now.

- **AN ADVANCE IN A FOREIGN CURRENCY IS PUT AGAINST THE BILL OR INVOICE RECORDED AFTER IT, AND ITS EXCHANGE DIFFERENCE IS OF THE DAY IT IS APPLIED**
  (POST-A-957, 28-12-2026; migration 955). **WHAT WAS WRONG.** Re-allocation moves rupees, so it refused anything foreign and said to reverse the payment and
  record it again, which since POST-B-136 would reverse the tax on it too: the bill read as unpaid and the advance as idle for ever. **THE RULE.** The bill
  is relieved at the rate IT was booked at, the advance gives up the same share of the rupees it was carried at
  (`domain/currency/advance_share.py`; the last of the foreign money takes the last of the rupees), and the gap is realised exchange gain or loss (AS 11
  paragraphs 13 and 14). AS 11 does not say whether an advance for goods is itself a monetary item; nothing here values one at a closing rate.
  **WHAT IS BUILT.** `services/foreign_advance_service.py` for both sides, `/api/foreign-advances/{payment|receipt}/{id}` with a preview by the code that
  applies, and `apply_foreign_advance_atomic`: the advance and each document are locked, must read as the caller read them (VP001), and are written with
  one entry (a pair of lines a document, so two that cancel are both seen), one `fx_adjustments` row a document, and the allocation rows, which now carry
  `applied_on`, `advance_paise` and `fx_entry_id`. An allocation written with its payment has none of the three. **THE STATEMENT.** The payment's own line
  stands at what it was carried at and the difference is an event of the day of application, in the printed statement, in `party_opening_position` and in
  the ledger alike; the real-Postgres test asks all three on every day. `trade_payables_by_supplier_class` takes the bill off on that day too. **UNDOING
  ONE** is reversing its payment or receipt, which reverses the exchange entries with it. A single application cannot be taken off alone.
- **WHAT IS LEFT OF AN ADVANCE ABROAD IS SHOWN IN ITS OWN MONEY, COUNTED OFF THE ROWS, AND THAT IS THE MONEY IT IS CHECKED IN** (POST-B-192, 28-12-2026, no migration). The ageing report listed an advance at its stored rupee balance (`unallocated_paise`) with a currency label, because nothing stored the foreign half. Nothing needs to: what was paid (`txn_amount`) less what its live allocation rows took (`allocated_txn`) is the same figure `foreign_advance_service` offers for application, so the report and the dialog cannot disagree, and it is never got by dividing rupees by a rate. `domain/reporting/party_advances` carries it per advance and per currency (`advances_by_currency`), on both ageing screens and their printed forms; the ageing's own `by_currency` still adds up to the DOCUMENTS alone. **A FALSE ALARM WENT WITH IT**: the report compared the stored balance with settlement less allocations in RUPEES for every advance, and a foreign allocation takes a bill off at the bill's booked rate while the money moved at the payment's, so each part-applied foreign payment at another rate was reported as needing reconciliation when it was right. A foreign advance is now compared in its own currency. A foreign document with no amount on record says so, and its currency then shows no total.

- **A CREDIT OR DEBIT NOTE IS IN THE CURRENCY OF THE DOCUMENT IT CORRECTS, IS MEASURED AGAINST WHAT THAT DOCUMENT IS WORTH, AND THE RATE THE BOOKS TAKE IT AT IS ASKED** (POST-A-585, 30-12-2026,
  migration 1006). The four notes held rupees only, so a note against an invoice in dollars was refused (POST-A-579). `domain/accounting/what_a_note_moves.py` is the arithmetic of all four and
  says each rule beside it; `services/note_settlement_service.issue` puts any of them against its document, in one place where four routes had some sixty lines each.
  **TWO RUPEE FIGURES, NOT ONE.** The note's header, which the GST returns read, is at the rate frozen on its document: it corrects the value of that supply, and rule 34 of the CGST Rules took
  that value at the rate of that supply's day. What the BOOKS take it at is a point Accounting Standard 11 leaves open: paragraph 9 records a transaction at its own date's rate, paragraph 14
  finds a difference between a transaction and its settlement, and neither says whether a return is a transaction of its own or the undoing of the first. So the product does not choose. The
  person is shown both paragraphs and what each answer comes to (`GET /api/note-currency/{kind}`), a draft without an answer is not issued, and the answer stays on the note (`rate_basis`:
  `document_rate`, no difference; `own_day_rate`, a gain or loss with its row in `fx_adjustments`). Profit is the same either way.
  **A NOTE CORRECTS A SUPPLY, NOT A BALANCE.** CGST Act s.34(1) does not ask whether the invoice was paid, and the product refused a credit note above what was still owed, so goods sent back
  after payment could be given none. A note is now held to what the document is worth less the notes already on it; what is still owed decides how much is taken off the document, and the rest
  stays on the note (`left_paise`, generated) as the party's credit, put against another document by the same screen and the same database function as an advance
  (`apply_foreign_advance_atomic`, four kinds now, rupee notes too). It is counted in the ageing, the statements, the exchange reports and the year-end revaluation (`domain/accounting/note_credit.py`).
  **A NOTE IS ISSUED ONCE, IN ONE TRANSACTION.** What it takes off its document, its entry, the exchange difference and its own status are written by `issue_note_atomic` or not at all, as an
  invoice's issue is. They were four statements: a second click, or a try again after the last one failed, moved the invoice twice and gave the customer the same money as credit. The
  function is told every figure the issue was worked out from and answers `VP001` where one has moved since, and the service works it out again; it holds a note that lowers to what the
  document charged less the notes on it, counted under the document's lock, so two issued at one moment cannot together take back more. A document an issued note names is not cancelled,
  asked of the notes and not of the document's figures, which a note on a paid document never moved; the TDS register and the check of the books read the notes for the same reason.
  **UNDER REVERSE CHARGE THE SUPPLIER'S ACCOUNT MOVES BY THE TAXABLE VALUE ALONE.** The two purchase notes took the tax off a supplier who never charged it and left the client's own liability standing.
  **THE DATABASE HOLDS THE PAIR TOGETHER.** A `CHECK` on each note table refuses a foreign note with only half its amounts, `txn_outstanding` counts the notes, and the receipt and payment
  functions read them under their lock. **A BANK LINE IS RUPEES, ALWAYS**: "settle several" read the bank's rupees as dollars; it now asks how much of the currency each document takes, fills in none,
  shows the rate they come to beside the document's own and works out the rate the bank gave (`domain/banking/settle_abroad.py`), and refuses tax withheld there. **WHAT IT DOES NOT DO:** an application of a note's rest cannot be undone, a party's
  credit cannot be paid back, and the note lists print a foreign note's rupee total only. Held by `tests/test_a_note_is_in_the_currency_of_the_document_it_corrects.py`, its twin on a real
  database (`test_1006_…_pg.py`, which asks the printed statement, the opening position and the ledger for the same day and wants one figure) and `scripts/drive/scenarios/noteCurrency.mjs`.
- **A PARTY'S CREDIT CAN BE PAID BACK, AN APPLICATION OF IT TAKEN BACK, AND A BANK LINE THAT SETTLES ONE DOCUMENT MAKES THE DOCUMENT IT IS** (POST-A-969 and POST-A-970, 30-12-2026, migration 1007). **A credit** is money of a customer's or a supplier's against no document: what is left of a receipt or a payment, or of an issued credit or debit note. `services/party_refund_service.py` pays it back and undoes an application; `foreign_advance_service` puts it against a document. **A refund is one database transaction** (`refund_party_credit_atomic`): each credit is locked and compared with what was read (VP001 where it moved), goes down by its share of what it is carried at (the last of the money takes the last of the rupees), and the entry must move the party by exactly that. A credit in a foreign currency goes back for the rupees the BANK moved, which are typed and never worked out from a rate, and the gap is the exchange difference of the day (AS 11 paragraph 13). A receipt or a payment counts what left it in `refunded_paise`/`refunded_txn`; a note counts it in its own applied figures. **The refund's line names its party**, so the statement, the party ledger and a statement's opening read it as they read a manual journal's, each in the currency of its own line; it is NOT listed among the journals on account of an ageing report, because the credit it paid back is what went down. **An application taken back keeps its row** with the day: every reader skips it, what was owed on a day in between is what it was (`trade_payables_by_supplier_class`), and the exchange difference is undone by an entry of its own, because the first entry may have been for several documents; reversing the receipt later therefore reverses that entry too. **Refused in words:** a refund of an advance on which GST was due (CGST Act s.13(2); the refund voucher of s.31(3)(e) comes of reversing the receipt, and how a part paid back is shown in the return was in no text read), more than is left, two currencies in one refund, and reversing or re-allocating money that has gone back. The bank line that shows the money is tied to the refund's entry, which the tie list offers. **The bank screen (970):** a line matched to ONE invoice or bill used to post an entry of its own and raise the paid figure, with no receipt: the customer's statement, which reads receipts, still asked for money the ledger said was paid, and money over the invoice went to a store no ageing report reads. Such a line now makes the receipt or the payment, as a line matched to several always did (`services/bank_line_document_service.py`); the document's id is worked out from the line's, so a second request cannot make a second one and a request that died is finished by the next. Lines passed the old way stay and are undone the old way. **The old store is gone** (POST-A-972): its service, routes, dialog and reads were removed first and its two tables, empty in production, were dropped by migration 1008 in the change after, because a migration reaches production before the API that goes with it.
- **UNDOING A RECEIPT OR A PAYMENT IS ONE DATABASE TRANSACTION, AND SO IS MOVING A RUPEE ONE TO OTHER DOCUMENTS, AND WHAT DOES NOT CHANGE KEEPS ITS OWN DAY** (POST-A-971, 31-12-2026, migration 1009). **WHAT WAS
  WRONG.** Recording either was one transaction (781, 784, 1007); undoing one, or moving it, was a write per document and then the allocations, the entry and the document's own mark, so a request that died in
  the middle left an invoice paid by nothing until a person looked. **WHAT IT DOES.** `reverse_settlement_atomic` and `reallocate_settlement_atomic` lock the receipt or the payment first and its documents in
  the order of their ids, ask again what the service asked from a read, and write all of it or none; `services/settlement_door.py` reads and plans again when a figure moved between the two (VP001), and then
  says so in words. The four helpers that wrote one document at a time are gone, and the edit log's row for each invoice or bill is the trigger's, naming the person (`carry_audit_actor`).
  **FOUND WHILE BUILDING IT, each corrected here:** the realised exchange report kept the gain or loss of a receipt that had been undone, while the ledger had taken it back (each row now gets one the other way,
  under `<type>_reversal`, so what a payment relieved a bill of on an earlier day still reads the first name); a receipt that had been undone could still be put against invoices (a payment was refused); a
  reversal could be dated before the document it undoes; and moving a receipt deleted every allocation and wrote it again, so one that had not changed read as made today, which is the day GSTR-1 Table 11 measures
  an advance's adjustment by. An allocation that is not changing is not touched, one that grows gets a row for what is added, one that shrinks loses its newest first, and migration 955's rule of one row to a
  pair is one row to a pair EACH TIME they are put together. No receipt or payment had been undone in production, so nothing there is repaired. **NOT CHANGED:** a statement leaves an undone receipt and its
  reversal out together, so for a day between the two it reads as if the receipt had never been there, while the ledger on that day holds it (POST-A-975).
