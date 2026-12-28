"""
Every column the BACKEND names must exist, checked against a real schema.

WHY THIS EXISTS
    A run of production 500s and silent no-ops turned out to be one bug
    repeated: application code naming columns no migration ever created.
    PostgREST rejects those at PARSE time (42703) — before a row is considered
    — and most call sites sit inside `try: … except Exception: pass`, so the
    failures were total AND invisible. Whole features had never worked once:
    the health engine's AI-risk dimension scored a flat 100 for every client,
    two hard overrides could never fire, no portal message had ever been sent,
    and no partner had ever been notified of a tax notice.

    core/schema_guard.py cannot catch this class. It parses MIGRATIONS for
    ADD COLUMN and checks the database has them, which finds "a migration was
    never applied". These columns were never in a migration at all; they were
    invented in code. Opposite direction, and nothing checked it.

    tests/test_frontend_columns_exist_pg.py checks that direction for apps/web.
    This is its counterpart for apps/api, and it exists because a one-off sweep
    is not a check: the sweep that found the first batch missed
    document_requests.document_name in routers/health.py — the SECOND instance
    of a bug it had just fixed twenty lines above — and read only .eq()-style
    filters, so it passed relationships.py clean while it filtered on
    section_186_flagged, a column that did not exist.

THE --continue-on-error PROBLEM, AND WHY IT DOES NOT MAKE THIS CRY WOLF
    The CI template is built with --continue-on-error, so the migrations on
    test_migrations_apply.EXPECTED_MIGRATION_FAILURES never run and their
    columns are absent LOCALLY while present in production. 070_ai_memory.sql
    alone accounts for five. Reporting those would be a false alarm on the
    first run, which is how a check like this gets deleted.

    Two guards, both derived rather than hand-listed, so neither becomes a hole
    someone has to remember to close:

      * a relation absent from the template is skipped — that is
        test_backend_tables_exist_pg.py's job, and reporting it here would
        call one bug two. That file did not exist when this line was
        written — the hand-off was to nobody for as long as it stood.
      * a column DECLARED BY a baseline-failure migration is skipped. When that
        migration is repaired and drops off the baseline, its columns become
        checkable again automatically.

WHAT IT STILL DOES NOT CHECK
    A column that is MISSING — this finds names that do not exist, not a
    NOT NULL column a write forgot. And anything whose table or column name
    arrives as a variable or an f-string, which is counted and budgeted below
    rather than ignored.

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode CI job.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _backend_query_parser import scan, unverifiable_columns  # noqa: E402
from test_migrations_apply import EXPECTED_MIGRATION_FAILURES  # noqa: E402

API_ROOT = Path(__file__).resolve().parents[1]
RUNNER = API_ROOT / "scripts" / "db" / "apply_migrations.py"
MIGRATIONS = API_ROOT / "migrations"
_ADMIN = os.environ.get("HARNESS_PG")

_NEEDS_PG = pytest.mark.skipif(
    not _ADMIN or shutil.which("psql") is None or not RUNNER.exists(),
    reason="backend column check requires HARNESS_PG + psql",
)

# Columns that DID NOT EXIST and were fixed in this change, kept as named
# regression pins. Each made PostgREST reject the whole statement.
FIXED_HERE: dict[str, str] = {
    # routers/lifecycle.py invented a generic entity_id/entity_type/metadata
    # shape across six inserts. The table has had the specific columns all
    # along. Every insert sat in `except Exception: pass`, so no lifecycle
    # event has ever been recorded for a lead stage change.
    "client_lifecycle_events.entity_id": "lead_id / client_id",
    "client_lifecycle_events.entity_type": "(none — lead_id vs client_id says which)",
    "client_lifecycle_events.metadata": "from_stage + to_stage",
    # Both of these failed AFTER their GL journal had already posted, leaving
    # the ledger and the document disagreeing.
    "client_sales_invoices.cancelled_at": "(none — status='cancelled' + updated_at)",
    "credit_notes.issued_at": "(none — status='issued' + updated_at)",
    # The second instance of a bug fixed twenty lines above it.
    "document_requests.document_name": "title",
}

# Offenders NOT fixed, because fixing one needs a decision rather than a
# rename. A ratchet, not an exemption: test_no_unfixed_entry_is_stale fails
# once one is fixed, so the list can only shrink.
#
# Empty, and that is the point — every phantom this check found on its first
# run was a rename or a deletion with an obvious right answer.
UNFIXED: dict[str, str] = {}

# References the parser cannot resolve: a table or column arriving as a
# variable, an f-string, or a **spread. Budgeted so the blind spot has a number
# on it. Set just above the current value — it may shrink freely, and growing
# it is a deliberate act that shows up in a diff.
#
# 430 -> 431: gst_return_service._gl_gst_movements gained
#   .or_(f"client_id.eq.{client_id},client_id.is.null")
# so that the GSTR-3B ledger reconciliation can see FIRM-WIDE GST control
# accounts (client_id NULL) and not just client-scoped ones — without it the
# reconciliation resolved no accounts at all and compared the books against a
# ledger of zero. The clause interpolates a runtime id, so it cannot be a
# string literal and the parser cannot read it; bank_posting_service and
# phase2_journal_service carry the identical idiom and are already inside this
# budget. The COLUMN it names, client_id, is verified elsewhere in the same
# file's select list, so nothing became unchecked that was checked before.
# 431 -> 432: itc_register_service._gst_input_credit_on gained the same
#   .or_(f"client_id.eq.{client_id},client_id.is.null")
# for the same reason — a chart built by coa_seed_service holds the GST Input
# account FIRM-WIDE with client_id NULL, and the register has to find it to
# check a reversal against the ledger movement on its own journal.
#
# The new module added THREE unreadable references and two were removed rather
# than budgeted: its inserts were .insert(row) with the dict built in a
# variable, which hides every column name from this scanner. Both are now
# written inline with literal keys, so the twelve columns they write are
# checked against the real schema. Only the or_ interpolation is genuinely
# unreadable, and it names client_id, which the same file's select lists
# verify.
# 432 -> 433: routers/accounting.list_accounts gained the SAME
#   .or_(f"client_id.eq.{client_id},client_id.is.null")
# a third time, and for the third time for the same reason — a chart seeded by
# seed_firm_coa holds its accounts FIRM-WIDE with client_id NULL (migration
# 057), so an endpoint serving a client's chart has to return those too or it
# shows an empty chart for every client of a normally-seeded firm. Only the
# interpolated client_id is unreadable; the same query's select list names
# client_id literally, so the column itself is still checked.
# 433 -> 434: routers/payroll's two statutory-identity upserts (migration 325).
# Each writes an inline dict of literal column names PLUS a `**update` spread,
# and the spread is unreadable BY CONSTRUCTION: the endpoints are PATCH-shaped,
# so which columns a request writes is decided at runtime from what it sent —
# that is what keeps "leave the TAN alone" and "this client has no TAN"
# different edits. Two calls, one spread each; the count was 432 before them,
# so this budget still carries the one unit of slack it did.
#
# The columns themselves are not unchecked. Both upserts name firm_id,
# client_id, state and updated_by literally, and _read_statutory_identity's two
# select lists name the rest — tan, epf_establishment_code, esic_employer_code,
# lin, ptrc_number, ptec_number, note — rather than "*", precisely so that
# every column of both tables is verified against the real schema.
# 434 -> 436: routers/payroll's attendance write path (migration 326). Two,
# both unreadable by construction rather than by neglect:
#
#   * the attendance upsert takes a LIST COMPREHENSION over the validated rows.
#     The scanner reads a literal list of literal dicts and cannot read a
#     comprehension, and building the list into a variable first would be
#     strictly worse — it hides the same thing and reads no better.
#   * client_payroll_settings' upsert carries a `**update` spread, because that
#     endpoint is PATCH-shaped: which columns a request writes is decided at
#     runtime from what it sent.
#
# Neither leaves a column unchecked. Every column of public.attendance the
# upsert writes — working_days, days_present, casual_leaves, sick_leaves,
# earned_leaves, lop_days, entered_by, entered_at, plus firm_id/employee_id/
# month/year — is named literally in _attendance_for's select list a few lines
# above, and client_payroll_settings' inputs_due_day and note are named in
# _payroll_settings'.
# 436 -> 437: routers/payroll's firm_pt_slabs insert (migration 327) takes a
# LIST COMPREHENSION over the validated bands, which this scanner cannot read —
# and building the list into a variable first would hide the same thing while
# reading no better. The columns are not unchecked: _read_firm_pt_slabs names
# every one of them, recorded_by included, in its select list.
# 437 -> 438: routers/payroll's payroll_salary_revisions insert (migration 330)
# takes a list variable built in a loop, which this scanner cannot read. The
# columns are not unchecked — _salary_in_force names every one of them,
# source_structure_id included, in its select list rather than using "*".
# 438 -> 439: routers/payroll's payroll_one_time_earnings insert (migration 331)
# takes a LIST COMPREHENSION over the validated rows — one row per earning, and
# a request carries several. Same shape as the attendance upsert two notes
# above, unreadable for the same reason, and building the list into a variable
# first would hide the same thing while reading no better. Not one column goes
# unchecked: _one_time_for and get_one_time_earnings name every column of the
# table literally in their select lists — kind, label, amount_paise, pf_wages,
# esi_wages, taxable, payment_interval_months, note, entered_by, entered_at —
# rather than "*", precisely so this scanner verifies them all against the real
# schema.
# 439 -> 441: routers/payroll's employee bulk import (migration 333) writes with
# a **payload spread — one insert built by a list comprehension over the
# validated rows, and one update per employee whose code was already on file.
# Both are unreadable to this scanner for the usual reason: the column names
# come from a dict domain/payroll/employee_import.py built, not from a literal.
#
# The columns are checked, twice over and more strictly than here. The import's
# OWN read names them literally — select("id, employee_code") — so the
# idempotency key is verified against the real schema by this scanner; and
# tests/test_333_an_employee_has_a_code_and_a_dob_pg.py INSERTS employee_code
# and date_of_birth into real PostgreSQL, which proves the columns exist, their
# types accept the values, and their constraints refuse what they should. A
# scanner can only prove the first of those three.
# 441 -> 443: services/epfo_ecr_filing_service.record_filing (migration 335)
# writes one INSERT and one UPDATE whose payload is a dict assembled
# conditionally — trrn, approved_on, run_id and recorded_by go on only when
# given, because writing them as NULL is not the same statement as leaving them
# unset. A literal dict cannot express that, so both are invisible here for the
# usual reason: the keys come from Python, not from source text.
#
# Checked elsewhere, and more strictly. The same module's READS name every
# column literally — select("wage_month, return_type, status, members") and
# select("month, status") — so this scanner verifies those against the real
# schema; and tests/test_335_epfo_ecr_filings_pg.py INSERTs every column this
# payload can carry into real PostgreSQL, which proves they exist, that their
# types accept the values, and that the CHECKs and the one-Regular-per-month
# unique index refuse what they should. A scanner proves only the first.
# 443 -> 446: Phase 6 adds three, and each is a deliberate shape rather than a
# payload someone could have written literally.
#
#   services/numbering.py::next_sequence  —  db.table(table).select(field)
# The table and the number column are ARGUMENTS: seven document series share
# one reader, which is the fix for SALES-04 (seven copies of count("exact") + 1,
# each able to wedge its client's numbering permanently). Writing it literally
# would mean seven copies again, which is the defect.
#
#   routers/fixed_assets.py::correct_asset and ::reverse_depreciation  —
#   .update(update), where `update` is assembled in Python
# A correction sends only the fields the CA actually changed (FA-10's three
# tiers), and a depreciation reversal clears depreciation_fy only when the year
# empties. A literal dict cannot express "these keys and not the others", and
# sending the whole row back would reverse and re-post an acquisition journal
# for a typo in a name field.
#
#   services/statutory_remittance_service.py::record  —  .insert(row) and
#   .update(row), where `row` is assembled in Python
# Filing the return and paying the challan are two calls about ONE remittance
# (migration 365's partial unique index would reject the second as a duplicate),
# so the payload carries only the fields the CA actually supplied. Writing it
# literally would mean spelling the same fifteen-column dict at BOTH call sites,
# and two copies of a column list is the defect most of these guards exist to
# prevent.
#
# Checked elsewhere, and more strictly than a scanner can. The numbering
# helper's tables come from NUMBER_SERIES, a literal dict in the same module,
# and tests/test_document_number_scope_matches_the_constraint_pg.py reads every
# one of them out of real Postgres's unique indexes — which proves the table
# and the number column exist AND that the sequence is computed over the scope
# the constraint covers. The fixed_assets payloads pass through
# tests/production_types.py on every FakeDB write in the suite (it fails a
# column production does not have, and a value its type would reject), and
# tests/test_an_asset_can_be_corrected.py writes all of them end to end;
# migration 351 adds the four new ones and test_schema_matches_production_pg.py
# compares the result against production. The remittance payload is closed from
# the other end: `read()` in the same module names every column of that table in
# one literal select, which the check below DOES verify against the real schema,
# and tests/test_statutory_remittances_are_recorded.py asserts that every key
# `record()` can write appears in that list. Payload keys are a subset of the
# select list; the select list is checked against Postgres. The chain closes
# without duplicating anything.
#
# 446 -> 447 on 2026-09-11. The tree stood at 445 against a budget of 446, so
# the two writes above took the one unit of slack and one more; raised in the
# same commit that added them, which is what the budget is for.
#
# 447 -> 448 on 2026-09-13 for ONE write:
# `services/recurring_journal_service.update_template`'s `.update(fields)`
# (ACC-06, migration 377). A PATCH's key set is variable, so its payload
# cannot be a dict literal and this check cannot read it.
#
# The chain closes from the other end rather than leaving those columns
# unchecked — the same shape the remittance payload uses above:
# `create_template`'s INSERT and `_insert_lines`' are both literals, so THEIR
# columns are verified against the real schema, and
# `test_a_recurring_journal_is_a_template_not_a_browser_note.py` asserts the
# update's field set is a SUBSET of the create's. That test is also what would
# catch a field the table has no column for — which is exactly how the
# `description` / `due_date` gap on `billing_schedules` was found the same day.
#
# The same reasoning applies to `billing_service.update_schedule`, which took
# NO unit: its create path was made a literal in the same commit, freeing one.
#
# 448 -> 449 on 2026-09-13 for ONE write, and for exactly the reason above:
# `services/recurring_purchase_bill_service.update_template`'s `.update(fields)`
# (PUR-26, migration 379). A PATCH's key set is variable, so its payload cannot
# be a dict literal.
#
# The other SIX that service arrived with took no unit at all — they were made
# readable in the same commit rather than budgeted, which is the order this
# check asks for. `create_template`'s INSERT names its columns at the call site
# (`payload` is mutated by the mock branch, so even the payload parser's
# local-binding pass cannot read it); `_insert_lines` is the one place the line
# columns are named, as a comprehension over dict literals, and both the create
# and the update replacement go through it; and `set_status`, `_stamp_recurring`
# and `_record_run` write their fixed key sets inline.
#
# The chain closes from the other end for the survivor, the same way the
# recurring-journal one does:
# `test_a_recurring_bill_is_a_template_the_firm_owns.py` asserts the update's
# field set is a SUBSET of the create INSERT's, whose columns ARE verified
# against the real schema here.
# 449 -> 450 (GST-20). `routers/gst_workspace._existing_return` takes the TABLE
# as a parameter, because one implementation serves both `gstr1_returns` and
# `gstr3b_returns` — and a dynamic table makes every filter on that chain
# invisible here, one unreadable reference per call. Migration 390 narrowed both
# tables' unique key to (client_id, period, gstin), so the lookup gained an
# `.eq("gstin", wanted)`: the +1 is that filter. Splitting the function in two to
# make it readable would put the "which return is already on file" rule in two
# places, which is the larger risk. The registration service's own three went the
# other way and were made LITERAL in the same commit rather than budgeted.
# 450 -> 452 (ACC-14). `services/opening_document_service` inserts a row built
# by `domain/accounting/opening_documents.row_for`, which is the ONE place an
# opening document's columns are named — the sales and purchase shapes differ
# (the payable side has to write `net_payable_paise`, because migration 278
# generates ITS outstanding figure from that and not from `total_paise`) and a
# literal payload at each of the two call sites would be a second copy of that
# rule, which is the larger risk. The four this service arrived with were
# halved first rather than budgeted: both soft-delete payloads are written
# INLINE at their call sites instead of sharing a local.
#
# The chain closes from the other end, as the recurring-bill entry above does:
# `test_an_opening_balance_is_made_of_documents.py` asserts every key `row_for`
# produces is a real column of its table, and `tests/production_types.py` runs
# on the mock write path, so the payload is checked against production's own
# column list and types on every test that writes one.
# 452 -> 455 (SALES-21). `services/sales_cycle_service` has three PATCH paths —
# a quotation, a sales order and a delivery challan — and each builds its
# `.update(...)` payload from whichever fields the caller sent, so the dict is
# genuinely dynamic and no literal exists to read. That is three; the other
# FIFTEEN this service arrived with were removed rather than budgeted, and how
# is the part worth keeping. The first draft shared six module-level column
# constants (`_QUOTE_COLS`, `_CHALLAN_LINE_COLS` and so on) and passed them to
# `.select(...)` — readable to a person, invisible here, on SIX BRAND-NEW
# tables where a typo has nothing else to catch it. They are written out at
# every call site now, `_one` lost its `cols` parameter in favour of three
# literal branches, and the three INSERT payloads were inlined at their
# `.insert(...)` calls instead of being built above and passed by name.
# 455 -> 457 (PUR-25). `services/purchase_cycle_service` has two PATCH paths —
# a purchase order and a goods receipt — and each builds its `.update(...)`
# payload from whichever fields the caller sent, so the dict is genuinely
# dynamic and no literal exists to read. Every other query in that module is
# readable: the projections are written out at each call site rather than
# shared through a constant, and both INSERT payloads are inline.
# 457 -> 458. `routers/firms.py`'s PATCH builds its `.update(...)` payload from
# whichever of the thirteen profile fields the caller sent — a screen editing one
# box must not blank the twelve it did not send — so the dict is genuinely
# dynamic and no literal exists to read. That is ONE; the other THREE the router
# arrived with were removed rather than budgeted, the same way the two entries
# above describe. Both `.select(...)` calls were reaching the projection through
# a name (first `", ".join(firm_identity.COLUMNS)`, then a module constant) and
# are written out at each call site now, and `routers/practice.py`'s firms read
# went back to a literal with it. Removing them paid twice: that router's own
# guard, `test_a_firms_projection_names_gstin_and_never_the_dropped_column`, matches a LITERAL
# `.select("…gstin…")`, so behind the join it had never fired on the two reads it
# was written for. It now does, and carries a floor saying how many it must see.
# 458 -> 459. PAY-26's declaration VERIFY path in `routers/payroll.py` builds its
# `.update(...)` payload conditionally: `proof_attachments` is omitted from the
# dict ENTIRELY when the request did not send it, because `None` means unchanged
# and `[]` removes — an `or []` there wipes an employee's uploaded proofs every
# time a CA saves a verified amount. So the payload is genuinely dynamic and no
# literal exists to read. That is the whole of the increase; the four columns
# migrations 409 and 410 added are named literally everywhere else they appear.
# 459 -> 463, all four in `services/hub_service.py`, and this is the first entry
# where the whole increase is ONE DESIGN rather than one payload.
#
# The hub asks fifteen questions through one code path — `_count(table, …)` and
# `_sum_paise(table, column, …)` — so `db.table(table)` is a VARIABLE by
# construction and every filter hung off it is invisible to this scanner. That
# is the point of the module: the alternative is fifteen near-identical
# functions, which is fifteen places for a firm filter to be forgotten, and the
# service-role key bypasses RLS so that filter is the primary isolation control.
# Two arrived with the hub (`_count`'s `.select("id", count="exact")` and its
# `.eq("firm_id", …)`); two are added here, because fixing `_sum_paise`'s call
# to `fetch_all` moved the projection INTO the query, where it belongs — before,
# it was passed as fetch_all's `key` argument and the query had no `.select()`
# at all, which is exactly why those three money tiles were dead.
#
# ⚠️ THE COMPENSATING CONTROL IS STRONGER THAN THE ONE IT REPLACES, which is
# why this is budgeted rather than refactored away.
# `tests/test_the_hub_asks_the_right_table_pg.py` asserts every column the hub
# filters on against the LIVE schema, and `..._table.py` pins each to the table
# it belongs to — so the columns this scanner cannot read are checked by name
# somewhere it can. A string scan would only have told us they parse.
# 463 -> 469, three independent additions from Phase 8's long-tail fix pass.
# `services/phase2_journal_service.py` +4: `_party_name(db, firm_id, client_id,
# table, party_id, fallback)` is a single-row lookup by id shared by
# `journal_for_sales_invoice` (table="customers") and `journal_for_purchase_bill`
# (table="vendors") — the `party_identifiers.py` shape this file already
# budgets for above: one generic helper over `db.table(table)` rather than two
# near-identical copies. Its one `.select("name")` plus three `.eq(...)` calls
# (id, firm_id, client_id) are each their own AST node in the chain and each
# invisible once `table` is a parameter.
# `services/ageing_schedule_service.py` +1: `_fetch_unbilled`'s
# `.or_(f"client_id.eq.{client_id},client_id.is.null")` — a firm-level
# (client_id IS NULL) chart-of-accounts row must be visible to every one of the
# firm's clients, and an f-string is not the `ast.Constant` this scanner reads
# a `.or_()` argument as. Firm-scoping still applies via `.eq("firm_id", ...)`
# on the same query; `tests/test_the_unbilled_dues_fetch_reaches_firm_level_accounts.py`
# is the compensating control for the predicate this cannot read.
# `routers/lifecycle.py` +1: `update_onboarding_status`'s
# `db.table("onboarding_workflows").update(update)` builds its payload as an
# ordinary local dict (`update = {"status": "cancelled", "updated_at": now}`)
# rather than an inline literal, the same "genuinely dynamic, no literal exists
# to read" shape already budgeted above for `routers/payroll.py`'s declaration
# VERIFY path.
# `services/timeline_service.py` +2 (18-10-2026, POST-A-228): `log_timeline_event` and `record_event` insert
# `{**self._stored(row), "firm_id": row["firm_id"]}`, a payload assembled from the row `_row` builds, so there is no
# literal to read. It used to be one literal dict with the optional columns added by item assignment. The compensating
# control is `tests/test_a_leave_allotment_and_a_timeline_event_are_written_through_the_server.py`, which asserts that every
# key `_row` can produce is a column of `client_timeline_events` in the production snapshot.
# 471 -> 470 (1-11-2026, POST-A-272): the one reader of a journal entry's state (`statutory_remittance_service.entry_states`) now serves both the
# remittance's and the TDS challan's link, and spells its column list as a literal (a test holds it equal to the rule's columns), so the
# challan service's own built select is gone and the two reads the remittance door and the stale-link list needed add none.
# 470 -> 471 (POST-A-442): `routers/mca_workspace.py` `update_filing_status` writes through the privileged client in two
# `.update(updates)` branches, one naming the row's `client_id` and one testing for a null one (`.eq("client_id", None)` is not a null
# test to PostgREST), because the privileged-write scope guard needs each update chain to name the client itself. `updates` is assembled
# from the status the CA moves to, as it was before, so there is still no literal to read; the second branch is the +1. The firm-level
# trackers' new calendar routes (POST-A-208) add none: their select and insert are written as literals.
# 470 -> 472 (17-11-2026, POST-A-437, found by running this file on its branch): `routers/fixed_assets._pass_a_nil_month` writes
# `changed` after `_adopting_a_dead_marker`, which adds the two reversal-marker columns only when a dead marker is on the row, and
# `_reverse_a_passed_month` writes `update`, whose `depreciation_fy` pair is added only when the reversal leaves the year. Both are the
# shape of the posting's own `.update(changed)` above (the payload is decided at run time, so no literal exists to read), and every
# column either can write (depreciation_posted_through, depreciation_fy, depreciation_fy_start_accum_paise, updated_at,
# depreciation_reversal_month, depreciation_reversal_claimed_at) is named in a literal payload or filter of the same file, so the
# columns are still checked.
# Together (17-11-2026, both branches combined): 470 + 1 (POST-A-442) + 2 (POST-A-437) = 473.
# 475 (17-11-2026, POST-A-050 and POST-A-090): two more, each unreadable by construction. `nightly_exception_results_service.store`
# inserts the rows `_row` builds, whose keys are literal there and are migration 660's columns; and the received-against-output-tax
# check's chart read filters `or_(f"client_id.eq.{client_id},client_id.is.null")`, the interpolated client_id the other chart reads
# use, with the select list beside it naming the columns.
# 476 (19-11-2026, POST-A-489): one more, unreadable by construction. The bulk pass's chart read for a client's ledgers filters
# `or_(f"client_id.eq.{client_id},client_id.is.null")`, the interpolated client_id the other chart reads already use, with the select
# list beside it naming the columns.
# 477 (5-12-2026, POST-B-009): two more, unreadable by construction. The data-protection registers' change of a request and of a
# breach is PATCH-shaped (`.update(change)` with the fields the request sent, so no literal payload exists to read), one per register;
# every column either can write is named in the select list or the insert payload of the same file, so the columns are still checked.
# 478 (5-12-2026, POST-B-147): one more, unreadable by construction. A salary TDS certificate's three steps (assigning it to an
# employee, showing it, withdrawing it) go through one conditional write, `.update(change)` with the step's own fields, so no literal
# payload exists to read; every column a step can write is named in the select list or the insert payload of the same router.
# 482 (12-12-2026, POST-A-619): four more, the build-and-keep's insert and update of the GSTR-1 and GSTR-3B row it built
# (routers/gst_workspace._keep_built_return), which decides insert or update for both tables from one record, as the
# plain saves beside it do. Its columns are the ones lib/data/gst.ts wrote as literals until this change, which the
# frontend scan checked against the schema, and the mock test pins every key it writes.
# 483 (13-12-2026, POST-A-202): one more, the document acceptance's write while a request is still sent
# (services/document_acceptance_service._update_while_sent), one conditional `.update(changes)` for the four steps that answer
# or withdraw a request; every column a step writes is named in the same module's select lists and insert payload.
# 484 (13-12-2026, POST-A-203): one more, a document's details edit (routers/client_documents.update_document_details), which
# writes only the fields the request sent (name, folder, type, year) to every live version; each is named in the module's model.
# 485 (13-12-2026, POST-B-082): one more, the client AI's overdue-obligation lookup (services/ai_book_lookups), which filters
# `or_(overdue_filter(today))`: the shared predicate every reader uses to say overdue (an obligation is overdue by its date, and
# one function says so), so no literal or_ string exists to read; its select list beside it names the columns.
# 486 (23-12-2026, POST-B-227): one more, the register's comparison with the ledger (services/register_tie_out_service._ledgers), whose chart
# read filters `or_(f"client_id.eq.{client_id},client_id.is.null")`, the interpolated client_id the other chart reads already use, with
# the select list beside it naming the columns.
# 488 (23-12-2026, POST-A-113): two more, a disposal's claim and its rollback (routers/fixed_assets.dispose_asset), which spread the register's own
# figures after depreciation to the sale, or as they were before it, and nothing where the sale moves none. `_register_after_the_sale` names the
# five columns, which the posting of a month writes as literals in the same module.
# 489 (23-12-2026, POST-A-750): one more, the ledgers clause 40 may mark (services/clause_40_service._accounts), whose chart read filters
# `or_(f"client_id.eq.{client_id},client_id.is.null")`, as the others do, with the select list beside it naming the columns. That list is why
# this test is run before a push: it named a column that does not exist, and only this said so.
# 491 (23-12-2026, POST-A-773): two more, both in services/fixed_asset_disposal_undo: the row an asset stood at before a sale, and the same
# row put back when the reversal fails. Their keys are that module's two literal tuples, and tests/test_870_*_pg.py asks the table for each.
#
# 462 (27-12-2026, POST-A-924): DOWN by twenty-nine. The parser reads an `or_()` written as an f-string now (`_or_expression`): the columns
# are plain text and only the values are filled in, so every `or_(f"client_id.eq.{client_id},client_id.is.null")` above is checked.
# 466 (27-12-2026, POST-A-942): four more, all `services/party_dependencies.recorded_against`, which asks a list of tables one question. The list's
# own tables and columns are asked of the schema by tests/test_undoing_a_tally_import_asks_every_table_that_names_a_party_pg.py.
# 467 (28-12-2026, POST-A-201): one more, the letter an accepted proposal leads to: the row is built in one place, stored, and handed back as it was
# stored, so the insert takes the name and not a literal. Its columns were read against the migrated table when it was written.
# 469 (28-12-2026, POST-A-204): two more, a document a workflow asks a client for (stored and handed back as one row) and the one schedule of a workflow
# that runs on days, moved when it is saved again. The columns of both were read against the migrated tables when they were written.
# 471 (28-12-2026, POST-A-614): two more, a partner of an LLP added and changed: the columns are the request model's own fields, each a column of
# `llp_partners` (read against migration 956 when it was written).
# 471 -> 459 (28-12-2026, POST-A-008): the related-party loans are named outright, and the letters are changed in one function.
MAX_UNREADABLE = 459


def _psql(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", "-c", sql],
        capture_output=True, text=True)


@pytest.fixture(scope="module")
def schema(pg_template):
    """{'table.column'} for every relation in public, from a real migrated db."""
    admin = _ADMIN.strip()
    dbname = f"bcols_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{dbname}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={dbname}"
    try:
        r = _psql(dsn, "SELECT table_name||'.'||column_name FROM information_schema.columns "
                       "WHERE table_schema='public';")
        assert r.returncode == 0, r.stderr
        yield set(r.stdout.split())
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE);')


def _offenders(schema: set[str]) -> dict[str, set[str]]:
    found, _ = scan(API_ROOT)
    relations = {s.split(".", 1)[0] for s in schema}
    unverifiable = unverifiable_columns(MIGRATIONS, EXPECTED_MIGRATION_FAILURES)
    bad: dict[str, set[str]] = {}
    for path, rel, col in found:
        ref = f"{rel}.{col}"
        if rel not in relations:
            continue          # unknown RELATION — a different check's job
        if ref in unverifiable:
            continue          # the migration that creates it fails locally
        if ref not in schema:
            bad.setdefault(ref, set()).add(str(Path(path).relative_to(API_ROOT)))
    return bad


# ── Vacuity guards ───────────────────────────────────────────────────────────

@_NEEDS_PG
def test_the_scan_finds_enough_to_be_meaningful(schema):
    """A parser that silently stopped matching would make every assertion below
    pass while checking nothing — the most likely way this file rots, because
    it would look exactly like a clean bill of health."""
    found, _ = scan(API_ROOT)
    assert len(found) >= 4000, f"only {len(found)} column refs found — parser likely broke"
    assert len(schema) >= 3000, f"only {len(schema)} columns in schema — migrations likely failed"


@_NEEDS_PG
def test_the_unverifiable_set_is_derived_and_not_swallowing_everything(schema):
    """The baseline-failure exclusion is the one place this check gives ground.
    It must stay small, and it must actually be derived — an empty set would
    mean the derivation broke and the first CI run would cry wolf."""
    unverifiable = unverifiable_columns(MIGRATIONS, EXPECTED_MIGRATION_FAILURES)
    assert unverifiable, "derived nothing — the migration parser likely broke"
    assert len(unverifiable) < len(schema) * 0.15, (
        f"{len(unverifiable)} columns excluded against {len(schema)} known — "
        "the exclusion has grown into a blind spot"
    )
    # The five that made this necessary, all from 070_ai_memory.sql.
    for ref in ("client_profiles.is_current", "client_profiles.profile_version",
                "client_profiles.compliance_score", "firm_profiles.is_current",
                "firm_profiles.last_computed_at"):
        assert ref in unverifiable, f"{ref} should be excluded but is not"


# ── The check itself ─────────────────────────────────────────────────────────

@_NEEDS_PG
def test_no_backend_query_names_a_column_that_does_not_exist(schema):
    bad = _offenders(schema)
    unexpected = {k: v for k, v in bad.items() if k not in UNFIXED}
    assert not unexpected, "backend queries name columns that do not exist:\n" + "\n".join(
        f"  {ref:48} {', '.join(sorted(paths))}" for ref, paths in sorted(unexpected.items())
    )


@_NEEDS_PG
def test_the_columns_fixed_here_stay_fixed(schema):
    """Named pins. A generic 'no phantoms' assertion would go green again if
    someone reintroduced one AND added it to UNFIXED; these would not."""
    for ref in FIXED_HERE:
        rel, col = ref.split(".", 1)
        assert ref not in schema, (
            f"{ref} now EXISTS — it was fixed by renaming the query. If a "
            f"migration has since added it, remove it from FIXED_HERE."
        )
    bad = _offenders(schema)
    regressed = sorted(set(FIXED_HERE) & set(bad))
    assert not regressed, f"these were fixed and have come back: {regressed}"


@_NEEDS_PG
def test_no_unfixed_entry_is_stale(schema):
    """UNFIXED may only shrink. An entry that no longer offends must be deleted,
    or the list slowly becomes a place bugs go to be forgotten."""
    bad = _offenders(schema)
    stale = sorted(set(UNFIXED) - set(bad))
    assert not stale, f"UNFIXED entries no longer offend — delete them: {stale}"


def test_every_unfixed_entry_says_which_column_is_real():
    """Reading the list must tell you what to do about each entry."""
    for ref, note in UNFIXED.items():
        assert note.strip(), f"{ref} has no explanation"


def test_the_parser_reads_the_shapes_that_hid_real_bugs():
    """Source-only, so it runs in the mock-mode job too — the shapes below are
    exactly the ones a naive parser misses, and a regression here would make
    the pg checks above quietly weaker rather than fail."""
    from _backend_query_parser import split_or_clause, split_select

    # The or_() miss: section_186_flagged was invisible to an .eq()-only sweep.
    assert split_or_clause("section_185_flagged.eq.true,section_186_flagged.eq.true") == [
        "section_185_flagged", "section_186_flagged"]
    # A comma inside in.(…) does not start a new clause.
    assert split_or_clause("status.in.(a,b),kind.eq.x") == ["status", "kind"]
    # Nested boolean groups name columns, not "and".
    assert split_or_clause("and(a.eq.1,b.eq.2)") == ["a", "b"]
    # An or_() written as an f-string names its columns in plain text; one whose COLUMN is filled in cannot be read.
    import ast
    from _backend_query_parser import _or_expression
    call = lambda text: _or_expression(ast.parse(text, mode="eval").body)       # noqa: E731
    assert split_or_clause(call('q.or_(f"assigned_to.eq.{who},assignee_id.eq.{who},due.in.({days})")')) == ["assigned_to", "assignee_id", "due"]
    assert call('q.or_(f"{column}.eq.{who}")') is None and call('q.or_(f"a.eq.1,x_{column}.is.null")') is None
    assert call("q.or_(overdue_filter(today))") is None

    cols, embeds = split_select("id, alias:real_col, lines(amount), *")
    assert cols == ["id", "real_col"]
    assert embeds == 1, "an embedded resource is a relation, not a column"


@_NEEDS_PG
def test_unreadable_references_stay_within_budget():
    """The blind spot, with a number on it."""
    _, unreadable = scan(API_ROOT)
    assert unreadable <= MAX_UNREADABLE, (
        f"{unreadable} unreadable column references, budget {MAX_UNREADABLE}. "
        "Dynamic table/column names are invisible to this check — if this grew "
        "deliberately, raise the budget in the same commit and say why."
    )
