# 05 — Manual Journals

A production, DB-backed manual journal module that posts through the single kernel. (Before Phase 0.5 the manual-journal endpoint was an in-memory mock that never wrote the database; the mock now serves dev/demo only.)

## Endpoint & flow

`POST /api/accounting/journal` (`routers/accounting.py`, `accounting.write`):
- **Dev/demo** (no `SUPABASE_URL`): the in-memory `domain/accounting_service.AccountingService` (used by unit tests).
- **Production**: `services/manual_journal_service.ManualJournalService.create(db, firm_id, payload, actor_id)` → `phase2_journal_service._create_journal`. No alternative posting path.

## Request model — `JournalEntryIn` (`models/accounting.py`)

```
client_id, entry_date, reference_no?, narration?,
entry_type = "Journal"          # ∈ Journal, Contra, Payment, Receipt, Sales, Purchase, Opening
status     = "draft"            # "draft" (off-books) | "posted" (to the ledger)
attachments = []                # [{name, url}, ...]
lines: [ { account_id, debit_paise, credit_paise, narration? }, ... ]
```

Validation (at the model boundary, so both paths are covered):
- each line has exactly one non-negative side (debit XOR credit);
- **at least 2 lines**;
- **balanced**: Σ debit = Σ credit;
- `entry_type` and `status` restricted to the allowed sets.

## What the service does

`manual_journal_service.create`:
1. re-checks entry_type/status, ≥2 lines, non-empty, and base balance;
2. if `status="posted"`, runs the **FY-lock** check (`validate_posting_date`) — a draft is validated later at approval;
3. generates a unique `reference_no` (`MJ-<8hex>`) when none is given, so the kernel's `(ref, date, client)` dedup never collapses two blank-reference journals. It is a key, not a number: once posted, the entry is cited by its voucher number (`02-posting-kernel.md`, step 6);
4. posts via `_create_journal` with `source_type="manual"`, `created_by=<internal users.id>`, and `attachments`.

## Capabilities

| Capability | How |
|---|---|
| Unlimited balanced lines | list of `lines`, validated + kernel-asserted |
| Draft / Posted | `status` → `is_posted`; drafts are off-books |
| Narration | entry + per-line |
| Attachments | `journal_entries.attachments` JSONB (migration `138`) |
| Approval-ready | drafts approved via `journal_posting_service.post_draft` (`POST /api/accounting/journals/{id}/post`, `accounting.approve`) |
| Reversal | any posted manual journal reverses via `POST /api/accounting/journal/{id}/reverse` (`02-posting-kernel.md`) |
| Audit | `log_event` on create + `trg_audit_capture`; posting/approval audited by the posting service |

## Identification

Manual entries carry `source_type = "manual"`, distinguishing them from auto-generated journals (invoices, receipts, bank, opening balances) in the approval queue and audit trail.

## Recurring journals (ACC-06, migration 377)

A recurring journal template says what to post, to which accounts and how
often. `services/recurring_journal_service.py` turns a due occurrence into a
**DRAFT manual journal** through this same `manual_journal_service.create`, so
there is no second write path and the posting kernel's rules apply unchanged.

Four properties are load-bearing:

- **It produces a draft and never posts.** This product acts unprompted in
  exactly one place — a bank rule a Manager has marked trusted — and that was a
  recorded owner decision, not a default to copy. A recurring journal saves the
  typing, not the judgement.
- **The entry is stamped `source_type = 'manual'`**, which looks wrong and is
  not. Every guard reads that column: `_is_manual` is
  `(source_type or "") == "manual"`, and migrations 275/338 refuse the edit and
  discard paths on anything else. Stamping the template's own source would hand
  the CA a draft they are invited to review and forbidden to amend. The trace
  lives on `journal_entries.recurring_template_id`, which no guard reads.
- **Idempotent per (template, occurrence)**, recorded in
  `recurring_journal_runs` — the history the screen shows and the record that
  makes the daily sweep safe to run twice. A FAILED occurrence is written with
  its reason and the template does **not** advance: a template that cannot post
  needs a CA, and advancing past a failure would skip the month silently.
- **The cadence is `domain/recurrence.py`**, shared with the recurring sales
  invoices rather than copied. A month end clamps against the ORIGINAL day, so
  a monthly template starting 31 January runs 31 Jan, 28 Feb, 31 Mar.

The template holds **lines**, not two account columns, because the kernel takes
N and a rent journal with its GST needs three. The screen writes two today.

## Multi-currency note

When multi-currency lands (`06-multi-currency-phase0.md`), manual journals gain per-line `txn_currency` + `exchange_rate` + foreign amount, balanced in base INR by the kernel; the model/service are the natural place to capture and validate them.

## Tests

`tests/test_manual_journal.py` — draft stays off-books; posted hits the GL balanced; unbalanced / <2-lines / invalid entry_type rejected; unlimited lines + attachments persisted; manual-journal → reverse round-trips to zero. `tests/test_accounting_journal.py` covers the in-memory dev engine.
