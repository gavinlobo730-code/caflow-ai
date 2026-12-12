"""
Every column the frontend selects must exist, checked against a real schema.

WHY THIS EXISTS
    test_frontend_tables_exist.py checks the name in `.from("x")`. It never
    looked inside `.select(...)`, and that is where the same class of bug was
    still living. /portal/employee asked for:

        payroll_employees:  bank_account_number, ifsc_code
                            (real columns: bank_account_no, bank_ifsc)
        leave_balances:     leave_type, total_days, used_days
                            (real shape: one row per employee-year holding
                             casual_/sick_/earned_leave_balance)

    PostgREST rejects the WHOLE select when one column is unknown, so this was
    not a missing field in a corner of the page — the employee record never
    loaded at all, and the leave tab could not load for anyone, staff included.
    It looked like an RLS problem, and the RLS problem (migration 262) was real
    and separate, which is exactly how one bug hides behind another.

    tsc cannot catch it: `.select("id, ifsc_code")` is a string.

WHY IT USES A REAL DATABASE
    The sibling test replays migrations with regexes, which is good enough for
    relation names. Columns are not: they arrive via CREATE TABLE, ALTER TABLE
    ADD/DROP/RENAME COLUMN and view definitions spread over 250 files, and a
    regex model of that would be wrong often enough to be ignored — the failure
    mode that gets a test deleted. Applying the migrations and reading
    information_schema is exact, and the harness for it already exists.

WHAT IT CHECKS
    Three places a column name is written, all failing the same way:

        .select("a, b")          read    — PostgREST rejects the whole select
        .eq("a", …) .order("a")  filter  — rejects the request
        .insert({ a: … })        write   — rejects the write

    Filters and writes were added after /reports/cash-flow was found filtering
    `.in("filing_type", …)` on compliance_calendar (the column is
    compliance_type) — a third bad name on a query this file had already
    flagged for two others, invisible to a select-only checker and found only
    by reading the code. Widening it turned up 13 more across five pages.

WHAT IT STILL DOES NOT CHECK
    A column that is MISSING. This finds names that do not exist; it cannot
    find a NOT NULL column a write forgot — /clients/documents omitted
    client_documents.file_name, so that upload could not have worked even with
    every name corrected. Comparing write payloads against NOT NULL columns is
    the obvious next widening.

    Also unread: `.match({…})`, and any query whose table or column arrives as
    a variable or template literal.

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
from _frontend_select_parser import (  # noqa: E402
    scan, scan_filters, scan_writes, unreadable_selects,
)

API_ROOT = Path(__file__).resolve().parents[1]
RUNNER = API_ROOT / "scripts" / "db" / "apply_migrations.py"
WEB = API_ROOT.parents[1] / "apps" / "web"
_ADMIN = os.environ.get("HARNESS_PG")

# Applied per-test rather than as a module-level `pytestmark`, so that the one
# check in this file which reads only source code is not silently skipped
# everywhere Postgres is absent — that would make the check that catches an
# invisible select itself invisible.
_NEEDS_PG = pytest.mark.skipif(
    not _ADMIN or shutil.which("psql") is None or not RUNNER.exists() or not WEB.is_dir(),
    reason="frontend column check requires HARNESS_PG + psql + apps/web",
)

# Selects that name a non-existent column ON PURPOSE. Not debt — each is a
# deliberate probe, and "fixing" it would break the thing it protects.
#
# Keep this list tiny and make each entry earn its place: it is a hole in the
# check, so an accidental typo added here stops being caught.
INTENTIONAL: dict[str, str] = {
    # Empty, and that is the point. The one entry this list ever held —
    # chart_of_accounts.opening_balance_dr_paise, the trial-balance import's
    # capability probe — is gone because the wizard no longer needs a probe:
    # it posts a real opening journal through /api/accounting/trial-balance/import
    # instead of writing to a column that was never going to exist.
    #
    # Adding anything here is a hole in the check below. An entry must be a
    # query that MEANS to fail, never a typo someone did not want to fix.
}

# Filter/write offenders NOT fixed yet, because fixing them needs a decision
# rather than a rename. A ratchet, not an exemption: test_no_unfixed_entry_is_stale
# fails once one is fixed, so the list can only shrink.
#
# Empty. It held the whole /tds cluster — seven wrong column names, an insert of
# client_id: null into a NOT NULL column, and an `fy` with nowhere to go. All
# three are resolved: migration 263 adds tds_deductions.financial_year (which
# repositories/tds_repository.py had always filtered by), the page now has a
# client picker, and the names are corrected.
UNFIXED: dict[str, str] = {}

# Columns that DID NOT EXIST and were fixed in this change, kept as a named
# regression pin. Every one made PostgREST reject the entire select, so the
# query 400'd and took the page's load() with it.
FIXED_HERE: dict[str, str] = {
    "ai_insights.type": "insight_type",
    "client_documents.label": "description",
    "client_documents.storage_path": "file_path",
    "client_documents.file_size_bytes": "file_size",
    "loans.next_emi_date": "disbursement_date + maturity_date",
    "compliance_calendar.tax_amount_paise": "(no equivalent — leg removed)",
    # Found in production, not by this file: the client Overview page rendered
    # "Couldn't load this client's overview" and the console showed a 400 on
    # /rest/v1/tasks. `task_type` has never existed in any migration. The select
    # was the app's only template literal, which this parser could not read, and
    # the "unreadable select" budget it landed in was set to 120 against an
    # actual value of 73 — so it counted the miss and passed anyway.
    "tasks.task_type": "(no equivalent — the concept does not exist on tasks)",
}


def _psql(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", "-c", sql],
                          capture_output=True, text=True)


@pytest.fixture(scope="module")
def schema(pg_template):
    """{'table.column'} for every relation in public, from a real migrated db."""
    admin = _ADMIN.strip()
    dbname = f"cols_{uuid.uuid4().hex[:12]}"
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
    found, _ = scan(WEB)
    relations = {s.split(".", 1)[0] for s in schema}
    bad: dict[str, set[str]] = {}
    for path, rel, col in found:
        # Unknown RELATIONS are test_frontend_tables_exist.py's job; checking
        # them here too would report one bug as two.
        if rel in relations and f"{rel}.{col}" not in schema:
            bad.setdefault(f"{rel}.{col}", set()).add(path)
    return bad


@_NEEDS_PG
def test_the_scan_finds_enough_to_be_meaningful(schema):
    """Vacuity guard. A parser that silently stops matching would make every
    assertion below pass while checking nothing — the most likely way this file
    rots, because it would look like a clean bill of health."""
    found, unparsed = scan(WEB)
    assert len(found) >= 800, f"only {len(found)} select columns found — parser likely broke"
    assert len(schema) >= 2000, f"only {len(schema)} columns in schema — migrations likely failed"
    # `unparsed` counts every .from() with no readable select, and MOST of those
    # are inserts/updates/deletes that have no select at all (70 of 73 when this
    # was written). So it is a weak tripwire, and it was set weaker still: the
    # bound used to be 120 against an actual value of 73, which is to say it
    # could not fail. It caught nothing when lib/data/tasks.ts moved its select
    # to a template literal naming `task_type` — a column that has never existed
    # — and shipped a 400 that blanked the client Overview page.
    #
    # Kept only as a coarse "did the parser stop working" signal, now bounded
    # near the real value. The sharp check is the next test.
    assert unparsed <= 80, f"{unparsed} .from() calls had an unreadable select"


@pytest.mark.skipif(not WEB.is_dir(), reason="needs apps/web")
def test_every_select_the_frontend_writes_can_actually_be_read():
    """The check that would have caught `tasks.task_type`.

    Deliberately NOT under this module's HARNESS_PG skip: it reads source, not a
    database. Inheriting that skip would make the one check that catches an
    invisible select itself invisible in every environment without Postgres —
    the same shape of failure it exists to prevent.

    A `.select(...)` this parser cannot read is a column list nobody is
    verifying — it passes every assertion in this file by being invisible to
    them. There is no acceptable number of those but zero, so unlike the count
    above this has no budget to hide in.

    If a legitimately dynamic select ever appears (`.select(cols)` where cols is
    built at runtime), the answer is to make the column list static or to check
    it another way — not to raise a threshold."""
    unreadable = unreadable_selects(WEB)
    lines = [f"{f}:{line}  {snippet}" for f, line, snippet in unreadable]
    assert not unreadable, (
        "these .select() calls name columns this checker cannot read, so none of "
        "them are being verified against the schema:\n  " + "\n  ".join(lines)
    )


@_NEEDS_PG
def test_no_frontend_select_names_a_column_that_does_not_exist(schema):
    new = {k: v for k, v in _offenders(schema).items() if k not in INTENTIONAL}
    lines = [f"{col}  ({', '.join(sorted(files))})" for col, files in sorted(new.items())]
    assert not new, (
        "these selects name columns that do not exist. PostgREST rejects the "
        "ENTIRE select on one bad column, so the query fails at runtime and "
        "takes the page's load() with it:\n  "
        + "\n  ".join(lines)
        + "\n\nFix the name. Only add to INTENTIONAL if the query is a probe "
          "that MEANS to fail — every entry there is a hole in this check."
    )


@_NEEDS_PG
def test_the_columns_fixed_here_stay_fixed(schema):
    """Names the specific regressions, so a revert reports itself instead of
    arriving as an anonymous line in the list above."""
    for col, _real in FIXED_HERE.items():
        assert col not in schema, (
            f"{col} now exists in the schema — this pin assumed it did not. "
            f"If a migration added it, delete the entry; do not weaken the test.")
    found, _ = scan(WEB)
    selected = {f"{rel}.{col}" for _, rel, col in found}
    still_wrong = sorted(set(FIXED_HERE) & selected)
    assert not still_wrong, (
        "these column names came back into the frontend: "
        + ", ".join(f"{c} (should be {FIXED_HERE[c]})" for c in still_wrong))


@_NEEDS_PG
def test_both_client_documents_pages_use_the_real_columns(schema):
    """client_documents has TWO consumers, and the first pass at this fix
    reported only one of them — the offender map printed a single file per
    column. Both are pinned so a partial fix cannot look complete."""
    for col in ("client_documents.description", "client_documents.file_path",
                "client_documents.file_size"):
        assert col in schema

    # POST-A-010: the vault, the Documents tab and the Client Portal page ask GET /api/client-documents now, and the server's
    # own selects are read against the schema by test_backend_columns_exist_pg. What is pinned here is that NO page reads the
    # table from the browser again; if one does, its columns are still held to the schema below.
    found, _ = scan(WEB)
    pages = {f for f, rel, _c in found if rel == "client_documents"}
    assert not pages, f"{sorted(pages)} read client_documents from the browser again (POST-A-010)"
    for f, rel, c in found:
        if rel == "client_documents":
            assert f"client_documents.{c}" in schema, f"{f} selects bogus {c}"


@_NEEDS_PG
def test_the_employee_portal_columns_are_right(schema):
    """Pins the specific fix, so a revert names itself instead of arriving as
    one line in a generic list."""
    for col in ("payroll_employees.bank_account_no", "payroll_employees.bank_ifsc",
                "leave_balances.casual_leave_balance", "leave_balances.sick_leave_balance",
                "leave_balances.earned_leave_balance"):
        assert col in schema, f"{col} should exist — the portal now selects it"
    for gone in ("payroll_employees.bank_account_number", "payroll_employees.ifsc_code",
                 "leave_balances.leave_type", "leave_balances.total_days",
                 "leave_balances.used_days"):
        assert gone not in schema, (
            f"{gone} now exists — the portal fix assumed it did not; recheck it")

    # Since POST-A-010 (25-10-2026) the page selects nothing itself: its record, payslips and leave come from the server, whose
    # own selects `test_backend_columns_exist_pg.py` reads against this schema. A select back on the page is a browser read of a
    # payroll table, which `test_a_sensitive_table_is_not_read_from_the_browser.py` refuses; this says it from the columns' side.
    found, _ = scan(WEB)
    portal = {(rel, col) for path, rel, col in found if path == "app/portal/employee/page.tsx"}
    assert not portal, f"the employee portal page selects {sorted(portal)} from the browser again"


@_NEEDS_PG
def test_no_intentional_entry_is_stale(schema):
    """An exemption for a query that now resolves is a hole: the name can come
    back into use later and skip the check entirely."""
    stale = sorted(set(INTENTIONAL) - set(_offenders(schema)))
    assert not stale, (
        "these are exempted as deliberate probes but the column now resolves — "
        f"delete them from INTENTIONAL: {stale}")


@_NEEDS_PG
def test_every_intentional_entry_says_which_page_and_why():
    for col, why in INTENTIONAL.items():
        assert "app/" in why, f"{col}: name the page"
        assert len(why) > 120, (
            f"{col}: an exemption is a hole in this check — explain why the "
            f"query means to fail, or fix the name instead")


# ── filters and writes ──────────────────────────────────────────────────────

def _bad(refs, schema: set[str]) -> dict[str, set[str]]:
    relations = {s.split(".", 1)[0] for s in schema}
    out: dict[str, set[str]] = {}
    for path, rel, col in refs:
        if rel in relations and f"{rel}.{col}" not in schema:
            out.setdefault(f"{rel}.{col}", set()).add(path)
    return out


@_NEEDS_PG
def test_the_filter_and_write_scans_find_enough_to_be_meaningful(schema):
    """Vacuity guards, one per scan. The filter walk once matched only its first
    chain step (a stray \\A anchored it to the start of the whole file) and so
    found NOTHING while reporting a clean result — exactly the failure a floor
    like this catches."""
    assert len(scan_filters(WEB)) >= 400, "filter scan found too little — parser likely broke"
    # Raised from 200 on 2026-09-09. blank_comments() made the scan see writes
    # it had been silently skipping — an apostrophe in a comment inside a
    # payload used to desynchronise _skip_args and drop the whole call — and
    # the count went from ~230 to 256. Leaving the floor at 200 would let the
    # fix be reverted without this noticing.
    #
    # LOWERED from 250 to 242 on 2026-09-13. PUR-15 rewrote
    # app/accounting/msme-tracker/page.tsx to render a server-computed §43B(h)
    # working instead of asking the CA to re-key every bill into
    # `msme_payments` over PostgREST, which deleted that page's eight writes —
    # the whole point of the finding. The floor still protects what it was
    # raised for: reverting blank_comments() drops ~26, which lands below 242.
    #
    # LOWERED again, 242 -> 241, later the same day. PUR-16 repointed
    # app/accounting/suppliers/page.tsx from `public.suppliers` — a second
    # supplier master no purchase path reads — at /api/vendors, so `rbac()`
    # runs on a screen that sets a TDS section. Diagnosed the way this comment
    # says to: the per-file tally against the previous commit moved on exactly
    # one page, `app/accounting/suppliers/page.tsx: 1 -> 0`, and nothing else
    # changed. One page that legitimately stopped writing, not a broken parser.
    #
    # LOWERED 241 -> 222 on 2026-09-17, the biggest single drop so far and the
    # same shape as both of the above. The firm's own GSTIN was written by two
    # screens straight over PostgREST into `firms.gst_number`, while every
    # backend reader read `firms.gstin` — so the practice's own fee invoice
    # carried no supplier GSTIN and taxed a local supply as IGST. Both screens
    # now PATCH /api/firms/profile, so `rbac()` runs and the check digit is
    # tested at the door. Diagnosed exactly as this comment says to: the
    # per-file tally against aae8fdd4 moved on precisely two pages and nothing
    # else —
    #
    #   app/onboarding/page.tsx: 8 -> 0
    #   app/settings/page.tsx:  11 -> 0
    #
    # 19 columns across two payloads, not a spread across the tree. The floor
    # still protects what it was raised for in the first place: reverting
    # blank_comments() drops ~26, which lands below the floor.
    #
    # LOWERED 222 -> 214 on 2026-09-24, the same shape again and diagnosed the
    # same way. `shareToPortal` on the client accounting screen inserted into
    # `shared_reports` straight over PostgREST — publishing a client's Profit &
    # Loss, Balance Sheet or Trial Balance to that client's own portal with
    # `rbac()` running on neither that write nor the storage upload beside it.
    # It now posts to POST /api/accounting/shared-reports. The per-file tally
    # moved on precisely ONE page and nothing else:
    #
    #   app/clients/[id]/accounting/page.tsx: 8 -> 0
    #
    # Eight columns in one payload. That this floor tripped is independent
    # evidence the browser really did lose the write, which is the point of
    # the change.
    #
    # A drop here is not by itself a broken parser. Diagnose it the way those
    # were — tally scan_writes() PER FILE against the previous commit and
    # see whether the delta is one page that legitimately stopped writing (fix
    # the floor, and say which page) or a spread across many (fix the parser):
    #
    #   collections.Counter(path for path, _, _ in scan_writes(WEB))
    # 214 -> 207 on 24-09-2026, and diagnosed the way the paragraph above says
    # to. The billing screen INSERTed `fee_engagements` straight over PostgREST,
    # so `rbac()` never ran and — the half that mattered — the engagement state
    # machine had no door (G2). It posts to POST /api/engagements now. The
    # per-file tally moved on precisely ONE page:
    #
    #   app/billing/page.tsx: 7 -> 0
    #
    # Seven columns in one payload: firm_id, client_id, service_type, fee_paise,
    # billing_cycle, start_date, status. 207 + 7 = 214 exactly, which is the
    # independent evidence that the browser really did lose the write.
    #
    # 220 -> 204 on 14-10-2026 (POST-A-223 to -225), diagnosed the same way. Three screens stopped writing a filing
    # state straight over PostgREST and send it to the API, where rbac, the state machine and the period lock run:
    #
    #   app/income-tax/page.tsx: 16 -> 8   (the ITR filed tick, single and bulk)
    #   app/mca/page.tsx:        18 -> 12  (an MCA filing recorded as filed, single and bulk)
    #   lib/data/gst.ts:         50 -> 48  (the CA-approval stamp on a GSTR-1 / GSTR-3B)
    #
    # 8 + 6 + 2 = 16 columns, and 220 - 16 = 204 exactly.
    #
    # 204 -> 194 on 18-10-2026 (POST-A-235 and POST-A-228), diagnosed the same way. Two places stopped writing a table
    # straight over PostgREST and send it to the API, where `payroll:write` and the per-person grid run (the leave
    # allotment) and where the firm and the actor are set from the signed-in person (the client activity feed):
    #
    #   app/payroll/attendance/page.tsx: 6 -> 0   (the leave allotment upsert: firm_id, employee_id, year and the
    #                                               three balances)
    #   lib/services/timeline.ts:        4 -> 0   (severity, actor_type, is_pinned and visibility, the defaults the
    #                                               insert filled in)
    #
    # 6 + 4 = 10 columns, and 204 - 10 = 194 exactly. The per-file tally against the previous commit moved on these
    # two files and nothing else, which is the evidence that the browser really did lose the writes.
    #
    # 194 -> 188 on 18-10-2026 (POST-A-227), diagnosed the same way. The tasks screen stopped writing `tasks` straight over
    # PostgREST (a status change, a reassignment, a client link, a due date and a delete) and sends each to the API, where
    # `tasks:write`, the assignment scope and the state machine run:
    #
    #   lib/data/tasks.ts: 6 -> 0   (status, updated_at, due_date, firm_id, created_at, updated_at)
    #
    # 194 - 6 = 188 exactly, and the per-file tally against the previous commit moved on that one file and nothing else.
    #
    # 189 -> 154 on 25-10-2026 (POST-A-010), diagnosed the same way. Four screens stopped writing `documents`,
    # `client_documents` and `document_requests` straight over PostgREST and send each to the API (the Documents permission
    # and the client assignment run there, and the server builds the storage key and names the file):
    #
    #   app/documents/page.tsx:                 10 -> 0
    #   app/clients/documents/page.tsx:          9 -> 0
    #   app/clients/[id]/documents/page.tsx:     9 -> 0
    #   app/client-portal/page.tsx:              7 -> 0
    #
    # 10 + 9 + 9 + 7 = 35 columns, and 189 - 35 = 154 exactly (the floor stood at 188 with the count one above it). The
    # per-file tally against the previous commit moved on these four files and nothing else. The floor is the count: it
    # exists to catch a parser that stopped finding writes, and this value is what the parser finds today.
    #
    # 154 -> 144 on 29-10-2026 (POST-A-293), diagnosed the same way. One screen stopped writing straight over PostgREST:
    # components/tds/TdsWorkspace.tsx 10 -> 0, the §197 lower-deduction certificate insert, which is now
    # `POST /api/tds-workspace/lower-deduction-certificates` (the table's tier, the client assignment, the section and the supplier
    # are asked there). 154 - 10 = 144 exactly, and the per-file tally against the previous commit moved on that one file only.
    #
    # 144 -> 120 (POST-A-208, POST-A-442), diagnosed the same way. The count stood at 150, and three screens stopped writing straight
    # over PostgREST:
    #
    #   app/gst/page.tsx:         8 -> 0   (the calendar insert went to POST /api/compliance/calendar)
    #   app/income-tax/page.tsx:  8 -> 0   (the same)
    #   app/mca/page.tsx:        14 -> 0   (Add Filing went to POST /api/mca-workspace/filings)
    #
    # 8 + 8 + 14 = 30 columns, and 150 - 30 = 120 exactly. The per-file tally against the merge base, and against main of
    # 17-11-2026, moved on these three files and nothing else.
    # 120 -> 112 on 3-12-2026 (PRE-B-002): app/settings/scheduled-reports/page.tsx 8 -> 0, the schedule's insert (seven columns) and
    # its switch (one) went to POST and PATCH /api/scheduled-reports/schedules. 120 - 8 = 112 exactly.
    # 112 -> 83 on 4-12-2026 (POST-B-014), diagnosed the same way against main:
    #
    #   app/accounting/loans/page.tsx:  27 -> 0   (the loan and deposit inserts went to POST /api/accounting/loans and /fixed-deposits)
    #   lib/data/income-tax.ts:          2 -> 0   (the Section 80 plan's upsert went to PUT /api/income-tax/tax-planning)
    #
    # 112 - 29 = 83 exactly. The Tax Audit tracker's writes went to the server too, and were never counted (its payload was a named
    # object, which this scan cannot read).
    # 83 -> 72 on 8-12-2026 (POST-B-309, step one): lib/data/gst.ts saveGSTR3BReturn stopped writing the fourteen per-head
    # gstr3b_returns columns nothing reads, ahead of migration 818 dropping them. The scan counted eleven of the fourteen (83 on
    # main's file, 72 on this one, measured both ways); the other three sat under comment lines it does not count.
    # 72 -> 35 on 12-12-2026 (POST-A-619): lib/data/gst.ts's two draft-return saves moved to the server's build-and-keep
    # (routers/gst_workspace), taking their literal columns with them: the old file alone counts 37, so 72 - 37 = 35,
    # measured both ways. The columns those saves wrote are now written by the server and held by
    # tests/test_a_gst_return_is_built_and_kept_by_the_server.py.
    # 35 -> 18 the same day (POST-A-619, second part): the client form, the client import and the customer switch write
    # through the server now, taking their 17 literal columns with them (35 on the first part's files, 18 here).
    # 18 -> 17 (POST-A-619, third part): the timeline pin's literal column left with it; the chart import's rows were built in
    # a .map callback, which this scan never counted (18 on the second part's files, 17 here).
    assert len(scan_writes(WEB)) >= 17, "write scan found too little — parser likely broke"


@_NEEDS_PG
def test_no_filter_names_a_column_that_does_not_exist(schema):
    new = {k: v for k, v in _bad(scan_filters(WEB), schema).items() if k not in UNFIXED}
    assert not new, (
        "these FILTER arguments name columns that do not exist, so the request "
        "is rejected and the page's load() fails:\n  "
        + "\n  ".join(f"{c}  ({', '.join(sorted(f))})" for c, f in sorted(new.items()))
    )


@_NEEDS_PG
def test_no_write_payload_names_a_column_that_does_not_exist(schema):
    new = {k: v for k, v in _bad(scan_writes(WEB), schema).items() if k not in UNFIXED}
    assert not new, (
        "these INSERT/UPDATE payload keys name columns that do not exist, so the "
        "WRITE fails and nothing is saved:\n  "
        + "\n  ".join(f"{c}  ({', '.join(sorted(f))})" for c, f in sorted(new.items()))
    )


@_NEEDS_PG
def test_no_unfixed_entry_is_stale(schema):
    """Makes UNFIXED a ratchet. Fix one and this tells you to delete its line,
    so the list can only shrink and cannot become a silent permanent exemption."""
    seen = set(_bad(scan_filters(WEB), schema)) | set(_bad(scan_writes(WEB), schema))
    stale = sorted(set(UNFIXED) - seen)
    assert not stale, f"these are listed as unfixed but no longer appear — delete them: {stale}"


@_NEEDS_PG
def test_every_unfixed_entry_names_its_real_column_or_says_there_is_none():
    for col, real in UNFIXED.items():
        assert real, f"{col}: say what the real column is"
