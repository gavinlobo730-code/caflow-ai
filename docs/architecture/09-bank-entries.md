# 09 — Bank entries

The bank module, redesigned 2026-09-03. This is the design the code follows;
where they disagree, fix one of them the same day.

## Why it was redesigned

The Categorize tab was QuickBooks Online's bank feed, near-verbatim: *For
review / Categorized / Excluded*, *Set ledger*, *Apply suggestions*, *Match /
Add*, a Rules tab last. The owner's complaints, in their words:

1. "Even if I apply the suggestions I won't be able to see where they have
   been applied." True. The row's Ledger column had been removed (a trade the
   CA chose at the time), so a line coded by *Apply suggestions* sat in *For
   review* looking like an uncoded one, distinguishable only by a green tint.
   The outcome panel listed them once; dismiss it and the information was gone.
2. "For review / Categorised / Excluded looks fully like QuickBooks." It was.
3. "Set ledger — no problem in it, but doesn't sound too good."

Underneath, the engine is better than QBO's — see the 2026-08-02 audit, Part 4
— and none of that showed. The product spoke QuickBooks over a Tally-grade
kernel.

## Getting the statement in, and knowing it was read whole

Everything below assumes the statement in front of the CA is the whole
statement. Nothing about the rest of the design notices if it is not: a
half-imported month drafts, passes and reconciles exactly like a whole one, and
the client's cash position is simply wrong.

Three checks answer three different questions, and none implies another. All
three live in `domain/banking/`, and the import path runs whichever it can.

| check | the question | blind to |
|---|---|---|
| `normalizer.balance_agreement` | do the rows agree **with each other**? — consecutive deltas against the bank's own running-balance column | a statement with no balance column; rows dropped off either END (a truncated delta chain is still consistent) |
| `tie_out.totals_agreement` | do the rows agree with what the bank **printed on this file** — its "Grand Total" row? | a file that is only part of the period |
| `tie_out.tie_out` | do the rows carry the account from the **opening balance to the closing one**? | nothing, but it needs two figures a human types |

`tie_out.statement_check` runs the last two together and decides: either
failing refuses the import, before anything is written. Its `verified` flag is
what the response and the screen show, because an unverified import and a
verified one must not look the same.

The middle one is the reason the balances can stay optional. Most Indian
statements end with their own totals — the 33-page Cosmos Co-op statement this
was built against prints `Grand Total 251528.32 252361.07` — so the evidence
that every line was read is usually already in the file, and asking the CA to
retype it was asking for something the bank had already written down. It is
picked up on the SAME pass as the transactions (`normalizer.parse_statement_detailed`);
the totals row carries no date, so `_rows_to_txns` has already dropped it by the
time a caller sees the rows, and reading it afterwards would mean parsing the
file twice.

On a **scan**, the same totals are read by a vision model — but by a SECOND
call, given the last page alone and shown no transactions
(`vision.read_printed_totals`). A model asked for a grand total beside a list it
has just written out will add the list up, and a reading that verifies itself is
worth nothing while looking exactly like a passing check. Because the call is
independent, its figures are allowed to gate the import; because it is a single
page-sized probe run BEFORE the pages are read, a scan that nothing could check
is refused one call in rather than twenty. The balances are the fallback on that
path, not the price of entry — but the invariant holds: a scan is never imported
unverified.

It refuses to guess. A totals row does not follow the column mapping — the label
sits in column 0 and the figures wherever the bank put them — so they are read
positionally, and only when there are exactly TWO of them, in the order the
adapter says the debit and credit columns come. Anything else returns nothing
and the balances are the only check left. A totals check that is right most of
the time is worse than one that says it could not find them.

## The model: a statement line becomes a voucher

A CA does not "categorise" a bank line. A bank line **becomes a voucher**, and
Indian accounting has had three words for the three kinds since before
software:

| The bank says | So the entry is a | Bank side | The one question a human ever answers |
|---|---|---|---|
| money **in** | **Receipt** | Dr Bank | *from whom, or which ledger?* — a customer (settles their invoice, possibly short by TDS the customer withheld) or an income ledger (interest, a cash sale) |
| money **out** | **Payment** | Cr Bank | *to whom, or which ledger?* — a vendor (settles their bill, possibly net of TDS we withheld) or an expense ledger (rent; bank charges with their GST) |
| own account ↔ own account | **Contra** | both | *which other account?* — nearly always already found by the transfer matcher |

Three consequences, and they are the whole design:

- **The kind is never chosen.** Direction decides it. The debit/credit side
  is derived. `domain/banking/entry.py::kind_for` is the only place that
  says so, and it is a function of the row, not a stored value.
- **The only human input is the counter-side** — a party or a ledger. That is
  what "Set ledger" was asking; the screen now asks it as *Book under…* and
  offers customers with their open invoices on a receipt, vendors with their
  open bills on a payment, and the chart ordered by what this client actually
  uses (`ledger_order`).
- **The verb is Pass.** "Pass the entry" is what every Indian accountant says;
  it is what Tally's users do all day. *Passed* is the state. Not "Post" (our
  internal word, which confused readers), not "Record", not "Add".

A line, or each part of a split, may name one of the client's cost centres until it is passed (`PUT /api/banking/transactions/{id}/cost-centre`, POST-A-965). It goes on the counter ledger alone, never on the bank or the tax, and on nothing where the line settles an invoice or a bill.

## Every line carries a draft, and the CA passes it

The machine always proposes; nothing is a separate "apply suggestions" step.
On import, on a rule change, and on demand, `bank_entry_service.redraft`
writes onto each open line the best proposal it can defend, WITH its grade
and its reason:

| source | what it proposes | grade |
|---|---|---|
| `rule` | the ledger (and GST treatment) a rule the CA wrote names | **ready** — a human wrote it |
| `document` | one open invoice or bill with the same amount, or money already in the books that moved this bank by it (a receipt, a payment, a journal: the line is TIED to its entry and posts nothing) | **ready** when exact and alone, or when the bank printed that document's own number and the others are open documents it did not name; **proposed** when short (TDS?) or when several could fit |
| `history` | how this payee was coded before, with the evidence | **ready** when unanimous over ≥ 3 postings; **proposed** otherwise |
| `transfer` | the counterpart line on another own account | **ready** when high-confidence and unambiguous; **proposed** otherwise |
| `challan` | a debit equal to the total of exactly one recorded TDS challan not yet tied to the ledger, paid within a week of the line (POST-A-272, migration 578) | **proposed**, never ready |
| *(none)* | — | the line **needs you** |

`challan` is the fifth source and deliberately the weakest: an amount is not a payment, two challans of one amount are a question
(so a line two challans fit gets no draft at all), and a round-figure debit can be something else. Its rank within a grade is rule >
document > challan > transfer > history, and a READY draft of any source beats it. **Passing it** codes the line on the ledger the
challan's section clears (TDS Payable, or TDS Payable - Salary for section 192) the way a person's choice does, posts through the
ordinary `bank_posting_service.post`, and only then ties the challan to the entry that posting made, through the challan's own door
(`tds_challan_ledger_service.link_payment`, which asks what a hand-made tie asks and audits it first). A tie that cannot be made never
undoes the pass: the line is in the books and the answer says in words that the challan was not tied. **Nothing is ever posted from
the challan itself**, which would debit the liability twice. A challan recorded, retracted, tied or untied marks the client's open lines
stale so the queue re-proposes them.

The grade is the thing that makes 3,000 lines a day workable. The owner's
objection to "draft then approve" was exactly right — *"a CA can't be
approving 3,000 transactions a day"* — and the answer is that approval is by
**confidence, not by line**:

- **Pass N ready** is one click. It passes every `ready` draft, in chunks of
  fifty with a progress bar, and each line that could not pass says why on
  the line (`draft_error`) and drops to *needs you*.
- *Proposed* lines need a human, one at a time or by selection; the row says
  what it is asking — "short by ₹2,500 — TDS at 10%?", "3 invoices fit
  this amount".
- In a real firm the Executive clears the queue and the Manager or Partner
  reviews; RBAC already has the roles (`banking.write` is Executive+).

Nothing about the posting model changed. `bank_posting_service.post` is
still the one path, still refuses a locked period, still writes an
immutable journal that a correction reverses. What changed is that the
draft is **on the row** — so a CA can see what is about to be passed and
what was — and that the bulk action passes rather than merely codes.

### Where the draft lives

Columns on `bank_transactions` (migration 322): `draft_account_id`,
`draft_category`, `draft_entity_type`, `draft_entity_id`, `draft_source`,
`draft_rule_id`, `draft_grade`, `draft_reason`, `draft_gst_rate_bps`,
`draft_is_interstate`, `draft_error`, `drafted_at`. A draft is never an
answer: passing it applies it (sets `account_id`/`category`, or matches the
document, or pairs the transfer — through the existing services) and then
posts. A CA's own coding (`account_id`, `matched_entity_id`, splits, a
confirmed pair) always outranks it and is itself *ready*.

Materialising it is what makes the state a SQL filter, the counts a SQL
count, and *Pass N ready* a query rather than a recomputation over every
open line. The queue used to rebuild rules, history and candidate pools on
every page read; it now reads stored columns and the detail modal fetches
live candidates for the one line that is open.

### `entry_state`

One column, maintained by a trigger from the row's own columns, with the
Python twin in `domain/banking/entry.py::entry_state` and the two pinned by
`tests/test_bank_entry_state_parity_pg.py`. The states, in the order the
screen shows them:

| state | meaning | how it is decided |
|---|---|---|
| `needs_you` | nothing defensible to propose, or a pass failed | no coding, no draft, or `draft_error` set |
| `proposed` | a draft the CA should look at | `draft_grade = 'proposed'` |
| `ready` | can be passed as it stands | coded by the CA (ledger, document, split, pair) or `draft_grade = 'ready'` |
| `covered` | the receiving side of a passed transfer | `transfer_is_primary = false` and the primary is posted |
| `passed` | in the books | `match_status = 'posted'` |
| `set_aside` | deliberately not an entry (a bank error, a reversed line) | `match_status = 'ignored'` |

`has_splits` is trigger-maintained from `bank_transaction_splits`, so a split
line is *ready* without a separate write path having to remember it.

## Trusted rules: the one place the product acts without a click

Decided by the owner 2026-09-03, reversing audit Tier 4.3's "auto-add may
reach draft only". The reasoning:

- A rule is written by a human, for one client, on one narration pattern.
  "Bank charges → Bank Charges + 18% GST, every time" is not a judgement
  the CA wants to re-make three hundred times a year.
- A bank journal is **reversible** — an ordinary append-only reversal — and
  it is not a filing. The government-portal rule ("never auto-submit") is
  about filings and is untouched; it gets stronger, not weaker, when real
  filing is built.
- Zoho Books does this. Tally cannot (no feed). QBO does it badly, by
  writing on click.

So a rule can be **promoted to trusted**:

- Promotion needs `banking.approve` (Manager+). An Executive can write a
  rule; only a Manager or Partner can let it post.
- A trusted rule must name a ledger (`suggested_account_id`) — it cannot
  post without one — and records `trusted_by` and `trusted_at`. The CHECK
  in migration 322 refuses a trusted rule that lacks either.
- **Its lines post on the authority of the person who trusted it.**
  `journal_entries.created_by` and `bank_transactions.posted_by` are
  `trusted_by`; `posted_by_rule_id` names the rule; the audit row carries
  `source = bank_trusted_rule`. "Passed by rule *Bank charges*, trusted by
  Priya on 3 Sep" is the sentence the register shows. There is no system
  user, because there is no such person to answer for it.
- **It posts only while that person still answers for it** (POST-A-339): at
  every read of the trusted set, `trusted_rule_authority` asks that the firm
  is not suspended, that the person is a live member with a role, that they
  still hold `banking.approve` and `banking.write` under the per-person grid
  and that they reach the client. A rule that fails is *waiting*: the sweep
  and the screen's trusted-pending number both skip it, its lines stay READY
  for a person to pass, the Rules screen shows it as "Trusted - waiting"
  (`trusted_waiting` on the rules list) and the run's summary names the rule
  and the reason. Trusting it again, by a person who holds the approval, or
  the person getting their access back, puts it back.
- Un-trusting a rule stops it at once: the sweep reads `is_trusted` from the
  rule at pass time, not from the draft.

When it runs: after an import, the screen passes the trusted drafts with
the same chunked call and progress bar as *Pass N ready*, so the CA sees
them go; and `jobs/scheduler.py`'s daily sweep (`bank_trusted_rules`)
passes any left over — a statement uploaded and the tab closed, a rule
promoted after the import. The CA can see everything a rule passed in the
Rules tab and in the Entries list under *Passed*, filterable by rule, and
can undo any of it.

## The screens

Four tabs: **Entries · Reconcile · Worth a Look · Rules**. The module shipped
on 2026-09-03 with five — Accounts · Entries · Bank Book · Reconcile · Rules —
was collapsed to three the same day after first use, and gained **Worth a Look**
as a fourth on 17-09-2026, an owner decision. The reasoning for the collapse, so
it is not rebuilt: *Accounts* is setup, done once and then occasionally, and a
tab put it in the month's working sequence; *Bank Book* is a report — something
a CA opens to look a figure up, not a step — and the workspace has a Reports
section for exactly that; and the six state chips on Entries (*To do · Needs
me · Proposed · Ready · Passed · Set aside*) made the CA classify their own
queue before working it, when the row already carries the colour.

- **Entries** — the working list, and the whole day-to-day loop on one
  screen. Three filters: *To do · Passed · Set aside* (Passed lists the
  covered side of a transfer with its paying side — the server's `passed`
  state includes `covered`, since it is done even though it has no journal
  of its own). Under *To do*, one line of text — `173 to do — 128 ready · 12
  proposed · 33 need you` — each part clickable to narrow the list to that
  state. A bank-account filter, search. Toolbar, right: **Accounts** (opens
  the accounts-and-statements panel), **Bank Book** (goes to the report),
  **Import statement** (opens the import modal directly; with no account
  yet, opens the panel), **Propose**, and the one primary action, **Pass N
  ready**. An import proposes for the new lines the moment it finishes.
  Columns: Date · Bank narration (counterparty, channel chip, UTR on hover)
  · **Entry** — the voucher line as it will be passed: `Receipt · Silver Oak
  Industries · INV-042`, `Payment · Bank Charges · 18% GST`, `Contra · Cosmos
  Bank`, or the question in amber — · Spent · Received · Status · Action
  (*Pass* / *Answer* / *Undo* / *Restore*). Clicking a line opens the detail
  modal, which keeps every capability the old one had: ledger, party with
  open documents, TDS-short settlement, GST rate and place of supply, split
  across ledgers or documents, transfer pairing, attachments, the parsed
  narration, and the history evidence sentence.
- **Reconcile** — labelled BRS. Unchanged in substance; it was already to
  accountant standard.
- **Worth a Look** — risk-based review: which *posted* lines carry a reason
  for a partner to test, and why. `domain/banking/exceptions.py` decides and
  writes each sentence, `GET /api/banking/worth-a-look` serves it, and the tab
  renders it and decides nothing. **Read-only by construction**: it has no
  verb and a row does nothing when clicked, because a flag is advice and an
  action here would turn it into a gate. A row shows the payee, the date, the
  amount, the matched document number where there is one and the reasons; it
  does not open the line on Entries, which is not built. It opens on the
  previous whole month and the server requires both dates, so no path asks for
  the whole ledger. The reason a CA would give for the extra tab is that a
  partner tests what is unusual rather than re-performing the junior's work.
- **Rules** — each rule shows what it matches now (*N open lines*), what it
  has passed, and the Trusted switch with who trusted it.

Reached from Entries rather than tabs:

- **Accounts panel** (`components/banking/AccountsPanel.tsx`) — the bank
  accounts and imported statements, add/edit/deactivate, the import modal
  and the column mapper. Unchanged in substance from the old tab.
- **Cash & Bank Book** (`app/clients/[id]/reports/bank-book/page.tsx`) — the
  page keeps the URL it was given as the Bank Book, and now holds two
  registers: the cash book above (`components/banking/CashBook.tsx`,
  `GET /api/accounting/cash-book`) and the **bank book** below
  (`components/banking/BankBook.tsx`): the bank ledger with a running
  balance, cleared status (C/R), and the self-check against the bank's own
  balance column. Read-only, as before. Listed in the Reports directory under
  Operational.

**Not in this module: post-dated cheques.** A cheque dated ahead is a
memorandum until it is presented, so it lives on the screens where the
document it settles lives, as a **Post-dated Cheques** tab on client Sales
(cheques received) and on Purchases (cheques issued), not here
(`components/banking/PostDatedChequesPanel.tsx`, `/api/post-dated-cheques`,
migration 460, the rule in `domain/banking/pdc.py`). Presenting one is an
ordinary receipt or vendor payment (`receipt_service.create_receipt_core` or
`purchase_payment_service.create_payment_core`), **not**
`bank_posting_service.post`, which settles an imported statement line and a
cheque has none.

`app/clients/[id]/bank/page.tsx` is the shell only; each tab is its own file
under `components/banking/`. The 4,964-line page was the reason "make the
row a bit more flexible" changes went unreviewed.
`scripts/bank-entries-is-a-table.test.ts` holds the four-tab shape, the
three filters, the working line, and that Worth a Look cannot act, because
"just add a tab for it" is the drift.

## What this deliberately does not do

- It does not put a percentage on a draft. Grades are *ready* / *proposed*
  and the reason is a sentence with evidence — "coded to Bank Charges 8 of
  the last 9 times" — because a CA cannot audit "92%".
- It does not learn from unposted rows, invent a ledger, or pass a
  *proposed* draft in bulk.
- It does not auto-pair transfers or auto-match documents outside a pass:
  a draft is applied only when it is passed, so a rejected proposal leaves
  no trace to undo.
- It does not touch reconciliation, posting or the register services
  beyond reading `entry_state`.

## Sequence

1. Migration 322 + `entry.py` + `bank_entry_service` + endpoints + tests,
   with the old endpoints still serving the old screen.
2. The five tabs rebuilt on the new endpoints.
3. The old queue/batch endpoints deleted with the old screen — two queues
   of one statement drift — and their tests ported.
4. Collapsed from five tabs to three after first use: Accounts became a
   panel and an Import button on Entries, Bank Book moved under Reports,
   and the six chips became three filters and a line of text.
5. Worth a Look added as a fourth tab (17-09-2026, owner decision): the rules
   deciding which posted lines carry a reason to test already existed in
   `domain/banking/exceptions.py` and had no reader.
