"""Migration 788 — an Executive may raise and post the day-to-day documents, and add the customer or supplier on them (ledger POST-B-349).

WHAT IS HELD, on a database built from every migration
    * Signed in as an Executive assigned to the client, a customer and a supplier can be written under row security. A sales invoice is
      not written from a signed-in session at all (the API's privileged client writes the document tables, and `authenticated` holds no
      INSERT on them); its policies are the second lock and are checked for their tier below, with the ledger functions.
    * A Reviewer cannot write any of them, and an Executive whose own tick on the Team grid says no to `accounting` `write` cannot either:
      the person's answer still outranks the role (`my_permission` reads `user_permissions` first).
    * No row-security policy and no ledger function still names `accounting` `write` at Manager, every function that names the pair names
      it at Executive, and the customer and supplier insert and update policies ask the books' pair.
    * The rollback puts the Manager tier and `client` `write` back, and the migration applies again (idempotent).

The API side of the same rule (`core/permissions.py`, the customer and supplier routes) is held by the mock-mode tests; the parity between
the two is `tests/test_sql_role_tiers_match_python.py`.

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode CI job.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

from tests._signed_in_writes_handed_back import hand_back

API_ROOT = Path(__file__).resolve().parents[1]
RUNNER = API_ROOT / "scripts" / "db" / "apply_migrations.py"
_STEM = "788_an_executive_raises_and_posts_the_day_to_day_documents"
MIGRATION = API_ROOT / "migrations" / f"{_STEM}.sql"
ROLLBACK = API_ROOT / "migrations" / f"{_STEM}_rollback.sql"
_ADMIN = os.environ.get("HARNESS_PG")

_NEEDS_PG = pytest.mark.skipif(
    not _ADMIN or shutil.which("psql") is None or not RUNNER.exists(),
    reason="the row-security and function proofs require HARNESS_PG + psql",
)

FIRM = "78800000-0000-0000-0000-00000000000a"
CLIENT = "78800000-0000-0000-0000-0000000000c1"
CUSTOMER = "78800000-0000-0000-0000-0000000000d1"
PEOPLE = {  # name -> (users.id, auth id, role)
    "exec":     ("78800000-0000-0000-0000-0000000000a1", "78800000-1111-0000-0000-0000000000a1", "Executive"),
    "reviewer": ("78800000-0000-0000-0000-0000000000a2", "78800000-1111-0000-0000-0000000000a2", "Reviewer"),
    "untick":   ("78800000-0000-0000-0000-0000000000a3", "78800000-1111-0000-0000-0000000000a3", "Executive"),
}

_ACC_MANAGER = "my_permission('accounting'::text, 'write'::text, 'Manager'::text)"
_ACC_EXECUTIVE = "my_permission('accounting'::text, 'write'::text, 'Executive'::text)"
_POLICY_TEXT = ("(COALESCE(pg_get_expr(pol.polqual, pol.polrelid), '') || COALESCE(pg_get_expr(pol.polwithcheck, pol.polrelid), ''))")


def _psql(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", "-f", "-"], input=sql, capture_output=True, text=True)


def _ok(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _as(dsn: str, who: str, sql: str) -> subprocess.CompletedProcess:
    claims = json.dumps({"sub": PEOPLE[who][1], "role": "authenticated"})
    return _psql(dsn, f"SET request.jwt.claims = '{claims}'; SET ROLE authenticated; {sql}")


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    dbname = f"exec_m788_{uuid.uuid4().hex[:8]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{dbname}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={dbname}"
    # Migration 823 (POST-A-619) took the signed-in role's writes on customers: this file measures the policies and
    # triggers behind that privilege (the second lock), so the writes are handed back in this throwaway copy.
    assert hand_back(dsn, ["customers"]) == sorted(["customers"])
    try:
        assert f"{_STEM}.sql" not in pg_template.failed, "migration 788 did not apply, so everything below would pass vacuously"
        people = "".join(
            f"INSERT INTO auth.users (id, email) VALUES ('{auth}', '{name}@m788.test');"
            f"INSERT INTO users (id, firm_id, auth_user_id, email, full_name, role, is_active)"
            f"  VALUES ('{uid}', '{FIRM}', '{auth}', '{name}@m788.test', '{name}', '{role}', true);"
            f"INSERT INTO user_client_assignments (user_id, client_id, firm_id) VALUES ('{uid}', '{CLIENT}', '{FIRM}');"
            for name, (uid, auth, role) in PEOPLE.items()
        )
        seed = _psql(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'Firm 788', 'f@m788.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'Client 788', 'Private Limited');
            INSERT INTO customers (id, firm_id, client_id, name) VALUES ('{CUSTOMER}', '{FIRM}', '{CLIENT}', 'Existing Customer');
            {people}
            INSERT INTO user_permissions (firm_id, user_id, resource, action, granted)
              VALUES ('{FIRM}', '{PEOPLE["untick"][0]}', 'accounting', 'write', false);
        """)
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE);')


def _new_customer(name: str) -> str:
    return f"INSERT INTO customers (firm_id, client_id, name) VALUES ('{FIRM}', '{CLIENT}', '{name}') RETURNING name;"


def _new_vendor(name: str) -> str:
    return f"INSERT INTO vendors (firm_id, client_id, name) VALUES ('{FIRM}', '{CLIENT}', '{name}') RETURNING name;"


@_NEEDS_PG
def test_an_executive_adds_and_edits_a_customer_and_adds_a_supplier(db):
    r = _as(db, "exec", _new_customer("Added By Executive"))
    assert r.returncode == 0 and "Added By Executive" in r.stdout, r.stderr
    r = _as(db, "exec", f"UPDATE customers SET name = 'Renamed By Executive' WHERE id = '{CUSTOMER}' RETURNING name;")
    assert r.returncode == 0 and "Renamed By Executive" in r.stdout, r.stderr or "the update reached no row, so it was refused quietly"
    r = _as(db, "exec", _new_vendor("Supplier By Executive"))
    assert r.returncode == 0 and "Supplier By Executive" in r.stdout, r.stderr
    # The document tables stay the server's alone: opening the tier did not open a browser door to them.
    assert _ok(db, "SELECT has_table_privilege('authenticated', 'public.client_sales_invoices', 'INSERT');") == "f"


@_NEEDS_PG
@pytest.mark.parametrize("who", ["reviewer", "untick"])
def test_a_reviewer_and_an_executive_the_partner_unticked_are_refused(db, who):
    for sql in (_new_customer(f"By {who}"), _new_vendor(f"By {who}")):
        r = _as(db, who, sql)
        assert r.returncode != 0, f"{who} wrote where they may not: {sql}"
        assert "row-level security" in r.stderr or "42501" in r.stderr or "permission denied" in r.stderr, r.stderr
    r = _as(db, who, f"UPDATE customers SET name = 'Changed by {who}' WHERE id = '{CUSTOMER}' RETURNING name;")
    assert f"Changed by {who}" not in r.stdout
    assert _ok(db, f"SELECT name FROM customers WHERE id = '{CUSTOMER}';") == "Existing Customer"


@_NEEDS_PG
def test_no_policy_or_ledger_function_names_the_pair_at_manager_any_more(db):
    assert _ok(db, f"SELECT count(*) FROM pg_policy pol WHERE {_POLICY_TEXT} LIKE '%{_ACC_MANAGER.replace(chr(39), chr(39) * 2)}%';") == "0"
    at_executive = int(_ok(db, f"SELECT count(*) FROM pg_policy pol WHERE {_POLICY_TEXT} LIKE '%{_ACC_EXECUTIVE.replace(chr(39), chr(39) * 2)}%';"))
    assert at_executive >= 60, f"only {at_executive} policies ask the pair at Executive; the sweep found 64 when it was written"
    functions = _ok(db, "SELECT string_agg(proname, ',' ORDER BY proname) FROM pg_proc WHERE prosrc LIKE '%[\"accounting\",\"write\",\"%';")
    assert set(functions.split(",")) >= {"post_journal_atomic", "settle_receipt_atomic", "settle_payment_atomic", "issue_sales_invoice_atomic",
                                         "numbered_document_atomic", "edit_posted_journal", "discard_posted_journal"}, functions
    assert _ok(db, "SELECT count(*) FROM pg_proc WHERE prosrc LIKE '%[\"accounting\",\"write\",\"Manager\"]%';") == "0"
    for name in ("customers_role_insert", "customers_role_update", "vendors_role_insert", "vendors_role_update"):
        text = _ok(db, f"SELECT {_POLICY_TEXT} FROM pg_policy pol WHERE pol.polname = '{name}';")
        assert _ACC_EXECUTIVE in text and "'client'::text" not in text, (name, text)
    # Still SECURITY DEFINER with its search path: the rewrite took the live definition whole.
    assert _ok(db, "SELECT bool_and(prosecdef) FROM pg_proc WHERE proname IN ('post_journal_atomic','settle_receipt_atomic');") == "t"


@_NEEDS_PG
def test_the_rollback_restores_the_manager_tier_and_the_migration_applies_again(db):
    _ok(db, ROLLBACK.read_text(encoding="utf-8"))
    assert _as(db, "exec", _new_customer("After Rollback")).returncode != 0, "after the rollback an Executive is refused again"
    assert _ok(db, "SELECT count(*) FROM pg_proc WHERE prosrc LIKE '%[\"accounting\",\"write\",\"Manager\"]%';") != "0"
    _ok(db, MIGRATION.read_text(encoding="utf-8"))
    _ok(db, MIGRATION.read_text(encoding="utf-8"))   # a second run finds nothing to change and is not an error
    r = _as(db, "exec", _new_customer("After Reapply"))
    assert r.returncode == 0 and "After Reapply" in r.stdout, r.stderr
