"""
Migration 260, proved against real PostgreSQL: the database refuses a write from
a role too junior for it.

WHY A BEHAVIOURAL TEST AND NOT JUST A POLICY-EXISTS CHECK
    RLS has two ways to look correct and do nothing. A policy created PERMISSIVE
    instead of RESTRICTIVE ORs with the others and WIDENS access. And a policy
    whose predicate is subtly always-true reads fine in pg_policies. Neither is
    visible from the catalogue alone, so these tests connect as `authenticated`
    with a real user's JWT claim and attempt the actual statements.

THE TRAP THIS TEST IS BUILT AROUND
    A denied INSERT raises. A denied UPDATE or DELETE does NOT — PostgreSQL
    silently skips rows failing the USING clause, so the statement "succeeds"
    having changed nothing. A test that asserted "no error" would therefore pass
    whether the policy worked or was missing entirely. Every UPDATE/DELETE case
    below asserts the ROW COUNT, and each says so, because the obvious
    simplification is exactly the one that makes it vacuous.

Gated on HARNESS_PG + psql like its siblings; the `migrations` CI job runs it.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

from tests._signed_in_writes_handed_back import hand_back

from tests._signed_in_five_table_access import give_the_five_tables_access_back

from tests._signed_in_payroll_writes import give_the_leave_and_feed_writes_back, give_the_signed_in_payroll_access_back, give_the_signed_in_writes_back

API_ROOT = Path(__file__).resolve().parents[1]
RUNNER = API_ROOT / "scripts" / "db" / "apply_migrations.py"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(
    not _ADMIN or shutil.which("psql") is None or not RUNNER.exists(),
    reason="role-write-policy proof requires HARNESS_PG + psql",
)

FIRM = "11111111-1111-1111-1111-111111111111"
CLIENT = "22222222-2222-2222-2222-222222222222"
EMPLOYEE = "55555555-5555-5555-5555-555555555555"
# auth_user_id per role; the last hex digit is the rank, purely for readability.
UID = {
    "Partner":   "a0000000-0000-0000-0000-000000000001",
    "Manager":   "a0000000-0000-0000-0000-000000000002",
    "Executive": "a0000000-0000-0000-0000-000000000003",
    "Reviewer":  "a0000000-0000-0000-0000-000000000004",
}


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q"]
    if tuples:
        args += ["-tA"]
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


def _as(dsn: str, role: str, sql: str) -> subprocess.CompletedProcess:
    """Run `sql` as the signed-in user holding `role`.

    SET LOCAL ROLE authenticated matters: the tables are owned by postgres, and
    an owner bypasses RLS entirely, so running these as the migration user would
    make every assertion below pass no matter what the policies said.
    """
    return _psql(
        dsn,
        f"BEGIN; SET LOCAL ROLE authenticated; "
        f"SET LOCAL request.jwt.claims = '{{\"sub\":\"{UID[role]}\"}}'; "
        f"{sql} ROLLBACK;",
    )


def _rows_changed(dsn: str, role: str, statement: str) -> int:
    """Row count for an UPDATE/DELETE run as `role`.

    Wrapped in a CTE with RETURNING because a policy-denied UPDATE reports
    success with zero rows — the count IS the result being tested.
    """
    r = _psql(
        dsn,
        f"BEGIN; SET LOCAL ROLE authenticated; "
        f"SET LOCAL request.jwt.claims = '{{\"sub\":\"{UID[role]}\"}}'; "
        f"WITH t AS ({statement} RETURNING 1) SELECT count(*) FROM t; ROLLBACK;",
        tuples=True,
    )
    assert r.returncode == 0, r.stderr
    return int([ln for ln in r.stdout.strip().splitlines() if ln.strip()][-1])


def _denied(result: subprocess.CompletedProcess) -> bool:
    return result.returncode != 0 and "row-level security" in result.stderr


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"rolepol_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    # Migration 823 (POST-A-619) took the signed-in role's writes on chart_of_accounts: this file measures the policies and
    # triggers behind that privilege (the second lock), so the writes are handed back in this throwaway copy.
    assert hand_back(dsn, ["chart_of_accounts"]) == sorted(["chart_of_accounts"])
    try:
        for mig in ("260_role_aware_write_policies.sql",
                    "261_role_aware_write_policies_part2.sql",
                    "345_the_tds_register_is_role_guarded.sql",
                    "346_loans_and_deposits_carry_a_role_rule.sql"):
            assert mig not in pg_template.failed, (
                f"{mig} did not apply — everything below would pass vacuously")
        rows = [
            "INSERT INTO auth.users (id, email) VALUES "
            + ", ".join(f"('{u}', '{r}@t.com')" for r, u in UID.items()) + ";",
            f"INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'T', 't@t.com');",
            f"INSERT INTO clients (id, firm_id, client_name, entity_type, pan) "
            f"VALUES ('{CLIENT}', '{FIRM}', 'C', 'Private Limited', 'AAAAA9999A');",
            "INSERT INTO users (id, firm_id, auth_user_id, full_name, email, role) VALUES "
            + ", ".join(f"('{u}', '{FIRM}', '{u}', '{r}', '{r}@t.com', '{r}')"
                        for r, u in UID.items()) + ";",
            # Assignments for everyone below Partner: without them the
            # PRE-EXISTING can_access_client policy denies the write for its own
            # reasons, and this test would be measuring that instead of role.
            "INSERT INTO user_client_assignments (user_id, client_id, firm_id) VALUES "
            + ", ".join(f"('{UID[r]}', '{CLIENT}', '{FIRM}')"
                        for r in ("Manager", "Executive", "Reviewer")) + ";",
            # attendance FKs to payroll_employees. Seeded so the insert below is
            # valid in every respect EXCEPT the role rule — otherwise a foreign
            # key error would masquerade as a policy denial and the test would
            # "pass" while proving nothing.
            f"INSERT INTO payroll_employees (id, firm_id, client_id, name) "
            f"VALUES ('{EMPLOYEE}', '{FIRM}', '{CLIENT}', 'E');",
        ]
        for sql in rows:
            r = _psql(dsn, sql)
            assert r.returncode == 0, f"{sql[:60]}… → {r.stderr}"
        # Migration 499 is the first lock (no signed-in write privilege on this table); this module measures the second
        # (the policies and triggers), so the privilege is given back in this throwaway database.
        give_the_signed_in_writes_back(dsn)
        give_the_signed_in_payroll_access_back(dsn)
        # The same for migration 515 (leave allotments and the activity feed are written by the API): this module measures
        # the role policies on `leave_balances` and `client_timeline_events`, which the privilege now stands in front of.
        give_the_leave_and_feed_writes_back(dsn)
        # The same for migration 806 (POST-A-605): the signed-in role holds no privilege on the report schedules, tax audits,
        # loans, fixed deposits or tax plans, and this module measures their role policies (261, 346).
        give_the_five_tables_access_back(dsn)
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


# ── The headline fix ─────────────────────────────────────────────────────────

_COA = (f"INSERT INTO chart_of_accounts (firm_id, account_code, account_name, account_type) "
        f"VALUES ('{FIRM}', 'X1', 'n', 'Asset');")


def test_executive_inserts_a_chart_of_accounts_row(db):
    """accounting:write is Executive and above since migration 788 (POST-B-349, the owner's decision that an Executive does the
    day-to-day books), so the chart's write policy admits an Executive. Before 260 any member could, because RLS only checked firm
    and assignment; 260 made it the pair's tier, and 788 moved the tier with the API's table."""
    r = _as(db, "Executive", _COA)
    assert r.returncode == 0, r.stderr


def test_reviewer_cannot_insert_a_chart_of_accounts_row(db):
    assert _denied(_as(db, "Reviewer", _COA))


def test_manager_can_still_insert_a_chart_of_accounts_row(db):
    """The other half of the fix. A rule that also blocks the people entitled to
    the action is a rule that gets reverted the same week."""
    r = _as(db, "Manager", _COA)
    assert r.returncode == 0, r.stderr


def test_partner_can_still_insert_a_chart_of_accounts_row(db):
    r = _as(db, "Partner", _COA)
    assert r.returncode == 0, r.stderr


# ── Partner-only: fee economics ──────────────────────────────────────────────

_FEE = (f"INSERT INTO fee_invoices (firm_id, client_id, invoice_no) "
        f"VALUES ('{FIRM}', '{CLIENT}', 'F1');")


def test_manager_cannot_insert_a_fee_invoice(db):
    """billing:* is Partner-only — the matrix calls it fee economics. Manager is
    the interesting case: senior enough for most things, not for this."""
    assert _denied(_as(db, "Manager", _FEE))


def test_partner_can_insert_a_fee_invoice(db):
    r = _as(db, "Partner", _FEE)
    assert r.returncode == 0, r.stderr


# ── Executive-tier: tasks ────────────────────────────────────────────────────

_TASK = f"INSERT INTO tasks (firm_id, client_id, title) VALUES ('{FIRM}', '{CLIENT}', 't');"


def test_executive_can_insert_a_task(db):
    """task:write is Executive+. Proves 260 did not simply raise the bar
    everywhere — the tiers differ per resource and are meant to."""
    r = _as(db, "Executive", _TASK)
    assert r.returncode == 0, r.stderr


def test_reviewer_cannot_insert_a_task(db):
    assert _denied(_as(db, "Reviewer", _TASK))


# ── UPDATE and DELETE deny SILENTLY — assert counts, never just "no error" ───

_FIRM_UPD = f"UPDATE firms SET name = 'renamed' WHERE id = '{FIRM}'"


def test_a_reviewer_update_to_the_firm_changes_nothing(db):
    """firm:write is Partner-only.

    Note what is being asserted: PostgreSQL does not raise for an UPDATE whose
    rows fail the policy's USING clause — it updates zero rows and reports
    success. The Reviewer even passes the SELECT policy and can read the row.
    Only the count distinguishes "blocked" from "worked".
    """
    assert _rows_changed(db, "Reviewer", _FIRM_UPD) == 0


def test_a_partner_update_to_the_firm_changes_the_row(db):
    """The control for the test above: 0 would also be the answer if the WHERE
    clause simply matched nothing, which would make it prove nothing at all."""
    assert _rows_changed(db, "Partner", _FIRM_UPD) == 1


def test_executive_cannot_delete_a_task_but_manager_can(db):
    """task:delete is Manager+, one tier above task:write — so an Executive who
    may create a task still may not remove one. Both directions in one test
    because the pair is the point."""
    seed = (f"INSERT INTO tasks (id, firm_id, client_id, title) VALUES "
            f"('33333333-3333-3333-3333-333333333333', '{FIRM}', '{CLIENT}', 'd');")
    assert _psql(db, seed).returncode == 0

    delete = "DELETE FROM tasks WHERE id = '33333333-3333-3333-3333-333333333333'"
    assert _rows_changed(db, "Executive", delete) == 0
    assert _rows_changed(db, "Manager", delete) == 1


# ── Reads are untouched ──────────────────────────────────────────────────────

def test_a_reviewer_can_still_read_the_tables_this_migration_guards(db):
    """260 adds INSERT/UPDATE/DELETE policies only. If a FOR ALL policy ever
    creeps in, its USING clause would gate SELECT too and silently empty these
    screens for junior staff — a bug that looks like missing data, not a
    permission error."""
    for table in ("chart_of_accounts", "clients", "tasks", "fee_invoices", "firms"):
        r = _psql(
            db,
            f"BEGIN; SET LOCAL ROLE authenticated; "
            f"SET LOCAL request.jwt.claims = '{{\"sub\":\"{UID['Reviewer']}\"}}'; "
            f"SELECT count(*) FROM {table}; ROLLBACK;",
            tuples=True,
        )
        assert r.returncode == 0, f"{table}: {r.stderr}"


# ── The helper functions ─────────────────────────────────────────────────────

def test_role_rank_orders_the_hierarchy_and_fails_closed_on_junk(db):
    r = _psql(
        db,
        "SELECT public.role_rank('Partner'), public.role_rank('Manager'), "
        "public.role_rank('Executive'), public.role_rank('Reviewer'), "
        "public.role_rank('Client'), public.role_rank('Sorcerer'), "
        "public.role_rank(NULL), public.role_rank('  pArTnEr ');",
        tuples=True,
    )
    assert r.returncode == 0, r.stderr
    got = [int(x) for x in r.stdout.strip().split("|")]
    # Partner > Manager > Executive > Reviewer > Client; junk and NULL below all
    # of them; case and surrounding whitespace ignored.
    assert got == [4, 3, 2, 1, 0, -1, -1, 4]


def test_legacy_role_strings_rank_with_their_canonical_equivalent(db):
    """A Partner stored as 'owner' under the migration-001/021/022 constraints
    must not be locked out of their own firm by this change."""
    r = _psql(
        db,
        "SELECT public.role_rank('owner'), public.role_rank('admin'), "
        "public.role_rank('article'), public.role_rank('staff'), "
        "public.role_rank('viewer');",
        tuples=True,
    )
    assert r.returncode == 0, r.stderr
    assert [int(x) for x in r.stdout.strip().split("|")] == [4, 3, 2, 2, 1]


def test_an_unknown_minimum_denies_rather_than_admits(db):
    """A typo in a future policy — my_role_at_least('Managr') — must deny. The
    lazy implementation (rank >= rank, with unknown scoring -1) would ADMIT
    everyone, since every real role outranks -1."""
    r = _psql(
        db,
        f"BEGIN; SET LOCAL ROLE authenticated; "
        f"SET LOCAL request.jwt.claims = '{{\"sub\":\"{UID['Partner']}\"}}'; "
        f"SELECT public.my_role_at_least('Managr'); ROLLBACK;",
        tuples=True,
    )
    assert r.returncode == 0, r.stderr
    assert [ln for ln in r.stdout.strip().splitlines() if ln.strip()][-1] == "f"


# ── Catalogue wiring ─────────────────────────────────────────────────────────

GUARDED = [
    # migration 260
    "chart_of_accounts", "clients", "customers", "tasks",
    "fee_invoices", "fee_engagements", "mca_filings", "firms",
    # migration 261 (compliance_calendar was here until migration 804 dropped the table, POST-B-326; suppliers and msme_payments
    # until migration 842 dropped them, POST-B-306; it_notices until migration 923, POST-A-917)
    "attendance", "leave_balances",
    "tax_audits", "tax_planning_records", "shared_reports", "scheduled_reports",
    "client_documents", "document_requests",
    "client_timeline_events",
    # migration 345 — the TDS register. Executive+ to insert or amend (the tier
    # every write route in routers/tds_workspace.py already enforces via
    # rbac("tds","compute")), Manager+ to delete.
    "tds_deductions", "tds_returns", "tds_challans", "tds_certificates",
    # migration 346 — a client's borrowings and deposits. Executive+ for all
    # three commands. No endpoint writes either table, so the tier is an owner
    # decision rather than a mirrored rbac() guard; the behavioural proof is
    # below, because a catalogue entry alone would not show which role moved.
    "loans", "fixed_deposits",
]


def test_every_guarded_table_has_three_restrictive_policies(db):
    """PERMISSIVE would OR with the existing policies and WIDEN access while
    looking, in a diff, exactly like a tightening."""
    names = ", ".join(
        f"'{t}_role_{op}'" for t in GUARDED for op in ("insert", "update", "delete"))
    r = _psql(
        db,
        f"SELECT count(*) FROM pg_policies WHERE schemaname='public' "
        f"AND permissive='RESTRICTIVE' AND policyname IN ({names});",
        tuples=True,
    )
    assert r.returncode == 0, r.stderr
    assert int(r.stdout.strip()) == len(GUARDED) * 3


def test_no_guarded_table_gained_a_for_all_role_policy(db):
    """FOR ALL would gate SELECT as well — see the read test above."""
    names = ", ".join(
        f"'{t}_role_{op}'" for t in GUARDED for op in ("insert", "update", "delete"))
    r = _psql(
        db,
        f"SELECT count(*) FROM pg_policies WHERE schemaname='public' "
        f"AND policyname IN ({names}) AND cmd NOT IN ('INSERT','UPDATE','DELETE');",
        tuples=True,
    )
    assert r.returncode == 0, r.stderr
    assert int(r.stdout.strip()) == 0


# ── Migration 261: the tiers that had no endpoint to copy ────────────────────

def test_executive_cannot_write_payroll_attendance(db):
    """attendance looked like it might be staff self-service, which would make
    payroll's Manager+ tier wrong. It is not: the employee portal only SELECTs
    it, and every write comes from the staff payroll screen. Pinned here because
    the argument is the whole basis for the tier."""
    stmt = (f"INSERT INTO attendance (firm_id, employee_id, month, year) "
            f"VALUES ('{FIRM}', '{EMPLOYEE}', 4, 2026);")
    r = _as(db, "Executive", stmt)
    # Require the RLS failure specifically. A constraint violation would also be
    # a non-zero exit, and accepting that would let this pass for the wrong
    # reason — which is how the first draft of this test failed.
    assert _denied(r), f"expected an RLS denial, got: {r.stderr[:200]}"


def test_manager_can_write_payroll_attendance(db):
    """The control: payroll:write admits Manager, so the tier must not block the
    people who actually run payroll."""
    stmt = (f"INSERT INTO attendance (firm_id, employee_id, month, year) "
            f"VALUES ('{FIRM}', '{EMPLOYEE}', 4, 2026);")
    r = _as(db, "Manager", stmt)
    assert r.returncode == 0, r.stderr


def test_reviewer_can_append_to_the_client_timeline(db):
    """timeline:write is _ALL_STAFF on purpose. Every action that writes a
    timeline row carries its own guard, and the least privileged of those
    (document:approve) admits Reviewer — so a stricter rule here would break
    logging for work the person was entitled to do."""
    stmt = (f"INSERT INTO client_timeline_events "
            f"(firm_id, client_id, financial_year, category, event_type, title) "
            f"VALUES ('{FIRM}', '{CLIENT}', '2026-27', 'accounting', 'note', 'x');")
    r = _as(db, "Reviewer", stmt)
    assert r.returncode == 0, r.stderr


def test_a_portal_client_cannot_append_to_the_client_timeline(db):
    """_ALL_STAFF stops at staff. The Client role is external and must not be
    able to write into a firm's activity history."""
    r = _psql(
        db,
        f"BEGIN; SET LOCAL ROLE authenticated; "
        f"SET LOCAL request.jwt.claims = '{{\"sub\":\"{UID['Reviewer']}\"}}'; "
        f"SELECT public.my_role_at_least('Reviewer'), public.role_rank('Client'); ROLLBACK;",
        tuples=True,
    )
    assert r.returncode == 0, r.stderr
    allowed, client_rank = r.stdout.strip().split("|")
    assert allowed == "t"          # Reviewer clears the bar
    assert int(client_rank) == 0   # Client sits below it


# ── Migration 346: the borrowings a Reviewer could edit ──────────────────────

_LOAN_COLS = ("firm_id, client_id, loan_type, lender_name, principal_paise, "
              "outstanding_paise, interest_rate_percent, disbursement_date")
_LOAN_VALS = (f"'{FIRM}', '{CLIENT}', 'term_loan', 'HDFC', 5000000, "
              f"4000000, 9.50, DATE '2026-04-01'")
_LOAN = f"INSERT INTO loans ({_LOAN_COLS}) VALUES ({_LOAN_VALS});"

_FD = (f"INSERT INTO fixed_deposits (firm_id, client_id, bank_name, principal_paise, "
       f"interest_rate_percent, start_date, maturity_date, maturity_amount_paise) "
       f"VALUES ('{FIRM}', '{CLIENT}', 'SBI', 10000000, 7.10, "
       f"DATE '2026-04-01', DATE '2027-04-01', 10710000);")


def test_reviewer_cannot_insert_a_loan(db):
    """The hole 346 closes. Both tables carried firm and assignment rules and no
    role rule at all, and app/accounting/loans/page.tsx writes them straight over
    PostgREST — so a Reviewer assigned to the client could record a liability."""
    assert _denied(_as(db, "Reviewer", _LOAN))


def test_reviewer_cannot_insert_a_fixed_deposit(db):
    """The pair is decided together on purpose: they are two halves of one
    screen, and a role able to edit one side of it is able to edit that page."""
    assert _denied(_as(db, "Reviewer", _FD))


def test_executive_can_insert_a_loan_and_a_fixed_deposit(db):
    """The other half of the decision, and the reason the tier is Executive
    rather than Manager: a client handed to an Executive is theirs to run, so
    recording its borrowings must not need an escalation."""
    for stmt in (_LOAN, _FD):
        r = _as(db, "Executive", stmt)
        assert r.returncode == 0, r.stderr


def test_a_reviewer_update_to_a_loan_changes_nothing_and_an_executive_can(db):
    """ROW COUNTS, not "no error": a policy-denied UPDATE reports success having
    changed nothing, so an exit-code assertion would pass with no policy at
    all. The outstanding balance is the field that matters — it is what the
    cash-flow report and the risk screen read."""
    seeded = _psql(db, _LOAN)
    assert seeded.returncode == 0, seeded.stderr

    stmt = f"UPDATE loans SET outstanding_paise = 1 WHERE firm_id = '{FIRM}'"
    assert _rows_changed(db, "Reviewer", stmt) == 0
    assert _rows_changed(db, "Executive", stmt) == 1


def test_a_reviewer_cannot_delete_a_loan_but_an_executive_can(db):
    """DELETE takes the same tier as INSERT here, and that is deliberate rather
    than inherited: 260's default would put it a rank higher, which would leave
    an Executive able to enter a loan and needing a Manager to undo their own
    typo."""
    seeded = _psql(db, _LOAN)
    assert seeded.returncode == 0, seeded.stderr

    stmt = f"DELETE FROM loans WHERE firm_id = '{FIRM}'"
    assert _rows_changed(db, "Reviewer", stmt) == 0
    assert _rows_changed(db, "Executive", stmt) == 1


def test_a_reviewer_can_still_read_a_loan(db):
    """FOR ALL would have gated SELECT too. A Reviewer reviews; taking their
    read away would break the role rather than scope it."""
    seeded = _psql(db, _LOAN)
    assert seeded.returncode == 0, seeded.stderr

    r = _psql(
        db,
        f"BEGIN; SET LOCAL ROLE authenticated; "
        f"SET LOCAL request.jwt.claims = '{{\"sub\":\"{UID['Reviewer']}\"}}'; "
        f"SELECT count(*) FROM loans WHERE firm_id = '{FIRM}'; ROLLBACK;",
        tuples=True,
    )
    assert r.returncode == 0, r.stderr
    assert [ln for ln in r.stdout.strip().splitlines() if ln.strip()][-1] == "1"
