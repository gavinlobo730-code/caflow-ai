"""Migration 536 — the party-credit tables and the stock ledger are written by the API only and read by the members assigned to the
client; `demo_filings`, which nothing uses, is reachable by nobody signed in (ledger POST-A-299, the write side the item named as
the urgent part).

WHAT WAS WRONG
    `party_credit_balances`, `party_credit_ledger` and `inventory_stock_ledger` carried a NOT NULL client and a firm policy and
    nothing else, so any member of the firm, an unassigned Reviewer included, read AND wrote them over PostgREST: a balance of 100
    paise raised to 99,999,999 (`apply_credit` trusts it and settles invoices on paper), ledger rows inserted that nobody could
    remove, and the stock ledger's deltas rewritten to 999,999,999 and the whole ledger deleted (closing stock is summed from
    them and ties to the Inventory control account). `demo_filings` (migration 087) held every privilege for every signed-in
    member and has no reader or writer anywhere.

WHAT THIS HOLDS (real Postgres, as each person)
    * THE PRIVILEGES: a signed-in role effectively holds no INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES or TRIGGER (table,
      column or through PUBLIC) on the three tables and still SELECTs; the service role keeps its writes; proved from the worst
      case too (a database that granted everything to PUBLIC, anon and authenticated, a superset of what production's platform defaults grant (anon, authenticated and service_role), and
      then applied the migration); and `demo_filings` is closed to `authenticated` and `anon` altogether while the service role
      keeps it.
    * THE FORGERIES THE REVIEW REPRODUCED are each refused by the privilege, as a Partner, an assigned Manager, an assigned
      Executive, an assigned Reviewer and two members assigned to nothing: the balance raised, a ledger row inserted, a stock-ledger
      row rewritten and the stock ledger deleted; the rows are untouched afterwards. Six of the eight forgeries tried work
      without this migration (the migrations that created the tables granted them); the other two, deleting a credit-ledger row
      and truncating the stock ledger, were never granted and are asserted so that a later grant fails here.
    * THE POLICIES (for each of the three): the two exist (six in all), RESTRICTIVE and FOR ALL, in the once-per-query form of
      migrations 525 to 532; a Partner reads every row, a Manager, Executive and Reviewer assigned to A read A's and nothing else, a person
      assigned to nothing, a suspended Partner, a Partner of another firm and a principal with no member row read none; the
      internal practice is a Partner's even for a person assigned to it; a firm that never set up its practice still shows an
      assigned member their client's row.
    * THE POLICIES ARE THE SECOND LOCK: with the writes granted back in a throwaway database an assigned Manager writes their own
      client's row and is refused another's and the practice's, an update or a delete of another client's row matches nothing,
      a row cannot be MOVED to a client the person may not see, and a Partner writes for every client. (No role tier is added:
      the revoked grant is the control, and the routes ask the role.)
    * NOTHING THE PRODUCT DOES BREAKS: the service role inserts, updates and deletes all three, an assigned member still reads
      their client's rows, and the closing-stock function (SECURITY DEFINER, its own caller check) still answers for them.
    * THE ROLLBACK gives back what 214, 188 and 087 granted and the forgery works again (the negative control); a re-apply ends
      it; a second run changes nothing; and the plan asks the caller's clients once per query.

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

from tests._tables_before_879 import put_the_dropped_tables_back, put_the_party_credit_tables_back

API_ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = API_ROOT / "migrations"
RUNNER = API_ROOT / "scripts" / "db" / "apply_migrations.py"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(
    not _ADMIN or shutil.which("psql") is None or not RUNNER.exists(),
    reason="the party-credit and stock-ledger proof requires HARNESS_PG + psql",
)

FIRM = "53600000-0000-0000-0000-000000000001"
OTHER_FIRM = "53600000-0000-0000-0000-000000000002"
CLIENT_A = "53600000-0000-0000-0000-0000000000a1"
CLIENT_B = "53600000-0000-0000-0000-0000000000b2"
INTERNAL = "53600000-0000-0000-0000-0000000000c3"
STRANGER = "53600000-1111-0000-0000-0000000000ff"          # an authenticated principal with NO users row (an employee, a portal contact)
PEOPLE = {            # name: (users.id, auth id, role, firm)
    "partner": ("53600000-0000-0000-0000-00000000000a", "53600000-1111-0000-0000-000000000001", "Partner", FIRM),
    "manager_a": ("53600000-0000-0000-0000-00000000000b", "53600000-1111-0000-0000-000000000002", "Manager", FIRM),
    "manager_none": ("53600000-0000-0000-0000-00000000000c", "53600000-1111-0000-0000-000000000003", "Manager", FIRM),
    "executive_a": ("53600000-0000-0000-0000-00000000000e", "53600000-1111-0000-0000-000000000004", "Executive", FIRM),
    "reviewer_a": ("53600000-0000-0000-0000-000000000011", "53600000-1111-0000-0000-000000000007", "Reviewer", FIRM),
    "reviewer_none": ("53600000-0000-0000-0000-000000000012", "53600000-1111-0000-0000-000000000008", "Reviewer", FIRM),
    "suspended": ("53600000-0000-0000-0000-00000000000f", "53600000-1111-0000-0000-000000000005", "Partner", FIRM),
    "other_firm": ("53600000-0000-0000-0000-000000000010", "53600000-1111-0000-0000-000000000006", "Partner", OTHER_FIRM),
}

_STEM = "536_the_party_credit_tables_the_stock_ledger_and_the_demo_filings_are_written_by_the_api_only_and_read_by_the_assigned"
MIGRATION = MIGRATIONS / f"{_STEM}.sql"
ROLLBACK = MIGRATIONS / f"{_STEM}_rollback.sql"

_F = f"'{FIRM}'"


def _cl(client: str) -> str:
    return f"'{client}'"


ITEM = {CLIENT_A: "53600000-0000-0000-0000-0000000001a1", CLIENT_B: "53600000-0000-0000-0000-0000000001b2",
        INTERNAL: "53600000-0000-0000-0000-0000000001c3"}
PARTY = "53600000-0000-0000-0000-0000000002d1"
PARTY_2 = "53600000-0000-0000-0000-0000000002d2"
_LEDGER_COLS = ("(firm_id, client_id, service_catalogue_id, movement_date, movement_type, quantity_delta, unit_cost_paise, "
                "value_delta_paise, running_qty_units, running_avg_cost_paise, running_value_paise)")

# one entry per table: seed(client) is an admin INSERT of the client's row; insert(client) is a FRESH row for that client,
# written as the person under test
SPECS: dict[str, dict] = {
    "party_credit_balances": {
        "seed": lambda c: f"INSERT INTO party_credit_balances (firm_id, client_id, party_type, party_id, balance_paise) VALUES ({_F}, {_cl(c)}, 'customer', '{PARTY}', 100)",
        "insert": lambda c: f"INSERT INTO party_credit_balances (firm_id, client_id, party_type, party_id, balance_paise) VALUES ({_F}, {_cl(c)}, 'customer', '{PARTY_2}', 200)",
        "touch": "balance_paise = balance_paise",
    },
    "party_credit_ledger": {
        "seed": lambda c: f"INSERT INTO party_credit_ledger (firm_id, client_id, party_type, party_id, amount_paise, kind) VALUES ({_F}, {_cl(c)}, 'customer', '{PARTY}', 100, 'grant')",
        "insert": lambda c: f"INSERT INTO party_credit_ledger (firm_id, client_id, party_type, party_id, amount_paise, kind) VALUES ({_F}, {_cl(c)}, 'customer', '{PARTY_2}', 200, 'grant')",
        "touch": "amount_paise = amount_paise",
    },
    "inventory_stock_ledger": {
        "seed": lambda c: f"INSERT INTO inventory_stock_ledger {_LEDGER_COLS} VALUES ({_F}, {_cl(c)}, '{ITEM[c]}', '2026-04-01', 'opening', 10, 100, 1000, 10, 100, 1000)",
        "insert": lambda c: f"INSERT INTO inventory_stock_ledger {_LEDGER_COLS} VALUES ({_F}, {_cl(c)}, '{ITEM[c]}', '2026-04-02', 'purchase', 5, 100, 500, 15, 100, 1500)",
        "touch": "value_delta_paise = value_delta_paise",
    },
}
TABLES = list(SPECS)
POLICIES = {t: [f"{t}_assignment_scope", f"{t}_internal_partner_only"] for t in TABLES}
EXPECTED_READS = {"partner": 3, "manager_a": 1, "manager_none": 0, "executive_a": 1, "reviewer_a": 1, "reviewer_none": 0,
                  "suspended": 0, "other_firm": 0}


def _expected(table: str) -> dict:
    """Migration 1007 closed the kept credit to a Reviewer: the bank screen no longer keeps an overpayment there, and that was
    the one thing of theirs that read it."""
    return {**EXPECTED_READS, "reviewer_a": 0} if table == "party_credit_balances" else EXPECTED_READS


def _psql(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-c", sql], capture_output=True, text=True)


def _psql_file(dsn: str, path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True)


def _rows(dsn: str, sql: str) -> list[list[str]]:
    r = subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-tA", "-F", "\t", "-c", sql], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return [line.split("\t") for line in r.stdout.splitlines() if line.strip()]


def _sub(who: str) -> str:
    return STRANGER if who == "stranger" else PEOPLE[who][1]


def _as(who: str) -> str:
    return f"SET request.jwt.claims = '{{\"sub\": \"{_sub(who)}\", \"role\": \"authenticated\"}}'; SET ROLE authenticated; "


def _lines_as(dsn: str, who: str, sql: str) -> list[str]:
    r = subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-tA", "-c", _as(who) + sql], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return [line.strip() for line in r.stdout.splitlines() if line.strip() and line.strip() != "SET"]


def _count_as(dsn: str, who: str, table: str) -> int:
    return int(_lines_as(dsn, who, f"SELECT count(*) FROM {table};")[-1])


def _count_op(dsn: str, who: str, dml: str) -> str:
    """Run one statement as `who`, report its row count (or `err` when the database refuses it), and undo it."""
    do = (f"DO $$ DECLARE c bigint; BEGIN BEGIN {dml}; GET DIAGNOSTICS c = ROW_COUNT; RAISE NOTICE 'out=%', c; "
          f"RAISE EXCEPTION 'undo' USING ERRCODE = 'P0001'; "
          f"EXCEPTION WHEN SQLSTATE 'P0001' THEN NULL; WHEN OTHERS THEN RAISE NOTICE 'out=err'; END; END $$;")
    r = subprocess.run(["psql", dsn, "-X", "-q", "-c", _as(who) + do], capture_output=True, text=True)
    got = re.findall(r"NOTICE:\s+out=(.*)", r.stderr)
    assert got, r.stderr[-400:]
    return got[-1].strip()


def _grant_writes(dsn: str) -> None:
    """The throwaway database only: give the signed-in role the writes 519 took away, so the policies' WITH CHECK is what is
    being asked (the second lock) and not the missing grant."""
    for table in TABLES:
        done = _psql(dsn, f"GRANT INSERT, UPDATE, DELETE ON public.{table} TO authenticated;")
        assert done.returncode == 0, done.stderr


@pytest.fixture()
def dsn(pg_template):
    admin = _ADMIN.strip()
    name = f"e536_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        put_the_party_credit_tables_back(d)  # 1008 dropped the two this file writes about; the newest rollback goes first
        auth = ", ".join(f"('{a}', '{n}@t.in')" for n, (_i, a, _r, _f) in PEOPLE.items()) + f", ('{STRANGER}', 'employee@t.in')"
        members = ", ".join(
            f"('{i}', '{f}', '{a}', '{n}@t.in', '{n}', '{r}', {'false' if n == 'suspended' else 'true'})"
            for n, (i, a, r, f) in PEOPLE.items())
        seed = _psql(d, f"""
            INSERT INTO auth.users (id, email) VALUES {auth};
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@t.in'), ('{OTHER_FIRM}', 'G', 'g@t.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type)
                 VALUES ('{CLIENT_A}', '{FIRM}', 'A', 'Proprietorship'), ('{CLIENT_B}', '{FIRM}', 'B', 'Proprietorship');
            INSERT INTO clients (id, firm_id, client_name, entity_type, is_internal)
                 VALUES ('{INTERNAL}', '{FIRM}', 'The practice', 'Proprietorship', true);
            UPDATE firms SET internal_client_id = '{INTERNAL}' WHERE id = '{FIRM}';
            INSERT INTO users (id, firm_id, auth_user_id, email, full_name, role, is_active) VALUES {members};
            INSERT INTO user_client_assignments (firm_id, user_id, client_id)
                 VALUES ('{FIRM}', '{PEOPLE["manager_a"][0]}', '{CLIENT_A}'),
                        ('{FIRM}', '{PEOPLE["executive_a"][0]}', '{CLIENT_A}'),
                        ('{FIRM}', '{PEOPLE["reviewer_a"][0]}', '{CLIENT_A}');
        """)
        assert seed.returncode == 0, seed.stderr
        for client, item in ITEM.items():
            done = _psql(d, f"INSERT INTO service_catalogue (id, firm_id, client_id, name, kind) "
                            f"VALUES ('{item}', {_F}, {_cl(client)}, 'Widget', 'good')")
            assert done.returncode == 0, done.stderr
        for table, spec in SPECS.items():
            for client in (CLIENT_A, CLIENT_B, INTERNAL):
                done = _psql(d, spec["seed"](client))
                assert done.returncode == 0, f"seeding {table} for {client}: {done.stderr}"
        put_the_dropped_tables_back(d)      # 536 names `demo_filings`, which migration 879 dropped
        done = _psql(d, f"INSERT INTO demo_filings (firm_id, client_id, compliance_type, demo_reference) "
                        f"VALUES ({_F}, {_cl(CLIENT_A)}, 'GSTR-3B', 'SIM-GST-1')")
        assert done.returncode == 0, done.stderr
        yield d
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


# ── THE POLICIES ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("table", TABLES)
def test_the_policies_are_restrictive_for_all_and_ask_the_callers_clients_once_per_query(dsn, table):
    for name in POLICIES[table]:
        got = _rows(dsn, f"""SELECT p.polpermissive, p.polcmd, regexp_replace(pg_get_expr(p.polqual, p.polrelid), '\\s+', ' ', 'g'),
                                    regexp_replace(pg_get_expr(p.polwithcheck, p.polrelid), '\\s+', ' ', 'g')
                               FROM pg_policy p WHERE p.polrelid = 'public.{table}'::regclass AND p.polname = '{name}'""")
        assert got, f"{table} has no {name} policy"
        permissive, cmd, qual, check = got[0]
        assert permissive == "f" and cmd == "*", f"{name} is not RESTRICTIVE FOR ALL: {got[0]}"
        assert qual and check, f"{name} has no USING or no WITH CHECK"
        assert "can_access_client" not in qual + check, f"{name} calls can_access_client once per row"
        if name.endswith("_assignment_scope"):
            assert "my_assigned_client_ids" in qual and "my_assigned_client_ids" in check, got[0]
            assert "Partner" in qual and "Partner" in check, f"{name}: a Partner's branch is missing from the USING or the WITH CHECK"
        else:
            assert "my_internal_client_id" in qual and "Partner" in qual, got[0]
            assert "my_internal_client_id" in check and "Partner" in check, f"{name}: the WITH CHECK lost the guard or the Partner branch"


# ── WHO SEES WHAT ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("table", TABLES)
def test_each_person_reads_only_the_rows_of_the_clients_they_may_see(dsn, table):
    seen = {who: _count_as(dsn, who, table) for who in PEOPLE}
    assert seen == _expected(table), f"{table}: {seen}"


@pytest.mark.parametrize("table", TABLES)
def test_the_internal_practice_is_a_partners_even_for_a_person_assigned_to_it(dsn, table):
    for who in ("manager_a", "reviewer_a"):
        assert _psql(dsn, f"INSERT INTO user_client_assignments (firm_id, user_id, client_id) "
                          f"VALUES ('{FIRM}', '{PEOPLE[who][0]}', '{INTERNAL}');").returncode == 0
    for who in ("manager_a", "reviewer_a"):
        assert _count_as(dsn, who, table) == _expected(table)[who], (
            f"{table}: an assignment to the internal practice opened its row to {who}")
    assert _count_as(dsn, "partner", table) == EXPECTED_READS["partner"]


@pytest.mark.parametrize("table", TABLES)
def test_in_a_firm_that_never_set_up_its_internal_practice_an_assigned_member_still_reads_their_clients_row(dsn, table):
    """`firms.internal_client_id` is NULL for a firm whose onboarding never provisioned its practice (migration 405 measured one
    of two firms in that state). The guard compares the row's client with it, and `NULL <> x` is NULL, so a guard written with
    `<>` instead of `IS DISTINCT FROM` hid every row from every non-Partner of such a firm. The clients stay behind the scope."""
    assert _psql(dsn, f"UPDATE firms SET internal_client_id = NULL WHERE id = '{FIRM}'").returncode == 0
    assert {who: _count_as(dsn, who, table) for who in ("partner", "manager_a", "executive_a", "reviewer_a", "manager_none", "reviewer_none")} == {
        "partner": 3, "manager_a": 1, "executive_a": 1, "reviewer_a": _expected(table)["reviewer_a"], "manager_none": 0,
        "reviewer_none": 0}, table


@pytest.mark.parametrize("table", TABLES)
def test_the_scope_holds_the_line_without_the_firm_policy(dsn, table):
    """A principal with no member row, a suspended Partner and a person assigned to nothing read none because the FIRM policy
    says so, and they would read none if these policies did not exist. Widen the firm policy in this throwaway database (a
    permissive `USING (true)` for the signed-in role) and ask again: what is left is the scope itself, and a role that is
    NULL (no member row) must come out as a denial and not as a pass."""
    assert _psql(dsn, f'CREATE POLICY "widened" ON public.{table} FOR SELECT TO authenticated USING (true);').returncode == 0
    seen = {who: _count_as(dsn, who, table) for who in ("stranger", "suspended", "manager_none", "reviewer_none", "manager_a", "reviewer_a", "partner")}
    assert seen == {"stranger": 0, "suspended": 0, "manager_none": 0, "reviewer_none": 0, "manager_a": 1,
                    "reviewer_a": _expected(table)["reviewer_a"], "partner": 3}, (
        f"{table}: {seen}")


@pytest.mark.parametrize("table", TABLES)
def test_a_signed_in_principal_with_no_member_row_reads_none_before_and_after(dsn, table):
    """An employee or a portal contact has no `users` row, so the firm policy never gave them these tables: there is no branch
    to keep, and none was lost."""
    assert _count_as(dsn, "stranger", table) == 0
    assert _psql_file(dsn, ROLLBACK).returncode == 0
    assert _count_as(dsn, "stranger", table) == 0, f"{table}: the firm policy let a principal with no member row in"


# ── THE WRITE SIDE ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("table", TABLES)
def test_a_signed_in_role_effectively_holds_no_write_on_the_table_at_any_level_and_still_reads_it(dsn, table):
    for role in ("authenticated", "anon"):
        for verb in ("INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER"):
            assert _rows(dsn, f"SELECT has_table_privilege('{role}', 'public.{table}', '{verb}')") == [["f"]], (table, role, verb)
        for verb in ("INSERT", "UPDATE"):
            assert _rows(dsn, f"SELECT has_any_column_privilege('{role}', 'public.{table}', '{verb}')") == [["f"]], (table, role, verb)
    held = _rows(dsn, f"""SELECT a.privilege_type FROM pg_class c, aclexplode(c.relacl) a
                           WHERE c.oid = 'public.{table}'::regclass AND a.grantee = 0""")          # grantee 0 is PUBLIC
    assert held == [], f"{table}: PUBLIC holds {held}"
    assert _rows(dsn, f"SELECT has_table_privilege('authenticated', 'public.{table}', 'SELECT')") == [["t"]]
    assert _rows(dsn, f"SELECT has_table_privilege('anon', 'public.{table}', 'SELECT')") == [["f"]]
    for verb in ("SELECT", "INSERT", "UPDATE", "DELETE"):
        assert _rows(dsn, f"SELECT has_table_privilege('service_role', 'public.{table}', '{verb}')") == [["t"]], (table, verb)


def test_the_migration_takes_every_privilege_away_from_a_database_that_granted_them_all(dsn):
    """Production's platform defaults grant a good deal more than a database built from the migrations does (anon and
    service_role directly; PUBLIC is added here as a harmless superset), so the revocation is proved from the worst case: grant
    everything first, then apply the migration."""
    for table in (*TABLES, "demo_filings"):
        assert _psql(dsn, f"GRANT ALL ON public.{table} TO PUBLIC, anon, authenticated;").returncode == 0
    assert _rows(dsn, "SELECT has_table_privilege('anon', 'public.party_credit_balances', 'UPDATE')") == [["t"]], "the fixture must start open"
    done = _psql_file(dsn, MIGRATION)
    assert done.returncode == 0, done.stderr
    for table in TABLES:
        for role in ("authenticated", "anon"):
            for verb in ("INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER"):
                assert _rows(dsn, f"SELECT has_table_privilege('{role}', 'public.{table}', '{verb}')") == [["f"]], (table, role, verb)
        held = _rows(dsn, f"SELECT a.privilege_type FROM pg_class c, aclexplode(c.relacl) a "
                          f"WHERE c.oid = 'public.{table}'::regclass AND a.grantee = 0")
        assert held == [], (table, held)
        assert _rows(dsn, f"SELECT has_table_privilege('authenticated', 'public.{table}', 'SELECT')") == [["t"]]
        assert _rows(dsn, f"SELECT has_table_privilege('service_role', 'public.{table}', 'INSERT')") == [["t"]]
    for role in ("authenticated", "anon"):
        for verb in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER"):
            assert _rows(dsn, f"SELECT has_table_privilege('{role}', 'public.demo_filings', '{verb}')") == [["f"]], (role, verb)
    assert _rows(dsn, "SELECT a.privilege_type FROM pg_class c, aclexplode(c.relacl) a "
                      "WHERE c.oid = 'public.demo_filings'::regclass AND a.grantee = 0") == []
    assert _rows(dsn, "SELECT has_table_privilege('service_role', 'public.demo_filings', 'SELECT')") == [["t"]]


def test_the_migration_gives_the_signed_in_role_its_read_back_on_a_database_that_held_none(dsn):
    """The worst case above starts from `GRANT ALL`, where the signed-in role already holds SELECT, so a migration that forgot to
    grant it would pass. Start from the other end: a database where `authenticated` holds nothing on the three tables, and the
    migration must hand back exactly the read (and the service role keeps its writes)."""
    for table in TABLES:
        assert _psql(dsn, f"REVOKE ALL ON public.{table} FROM PUBLIC, anon, authenticated;").returncode == 0
        assert _rows(dsn, f"SELECT has_table_privilege('authenticated', 'public.{table}', 'SELECT')") == [["f"]], "the fixture must start closed"
    done = _psql_file(dsn, MIGRATION)
    assert done.returncode == 0, done.stderr
    for table in TABLES:
        assert _rows(dsn, f"SELECT has_table_privilege('authenticated', 'public.{table}', 'SELECT')") == [["t"]], table
        for verb in ("INSERT", "UPDATE", "DELETE", "TRUNCATE"):
            assert _rows(dsn, f"SELECT has_table_privilege('authenticated', 'public.{table}', '{verb}')") == [["f"]], (table, verb)
        assert _rows(dsn, f"SELECT has_table_privilege('anon', 'public.{table}', 'SELECT')") == [["f"]], table
        assert _rows(dsn, f"SELECT has_table_privilege('service_role', 'public.{table}', 'INSERT')") == [["t"]], table


# ── THE FORGERIES THE REVIEW REPRODUCED ─────────────────────────────────────────

DENIED = "permission denied for table"


@pytest.mark.parametrize("who", ["partner", "manager_a", "executive_a", "reviewer_a", "manager_none", "reviewer_none"])
def test_every_forgery_is_refused_by_the_privilege_and_the_rows_are_untouched(dsn, who):
    def digest(t):       # the row count and a digest of every row's content, so that "untouched" means the values and not just the count
        return _rows(dsn, f"SELECT count(*), md5(coalesce(string_agg(x::text, ',' ORDER BY x::text), '')) FROM {t} x")
    before = {t: digest(t) for t in TABLES}
    forgeries = {
        "raise a balance": f"UPDATE party_credit_balances SET balance_paise = 99999999 WHERE client_id = '{CLIENT_A}'",
        "insert a balance": SPECS["party_credit_balances"]["insert"](CLIENT_A),
        "insert a ledger row": SPECS["party_credit_ledger"]["insert"](CLIENT_A),
        "delete a ledger row": f"DELETE FROM party_credit_ledger WHERE client_id = '{CLIENT_A}'",
        "rewrite a stock movement": f"UPDATE inventory_stock_ledger SET value_delta_paise = 999999999 WHERE client_id = '{CLIENT_A}'",
        "delete the stock ledger": f"DELETE FROM inventory_stock_ledger WHERE client_id = '{CLIENT_A}'",
        "insert a stock movement": SPECS["inventory_stock_ledger"]["insert"](CLIENT_A),
        "truncate the stock ledger": "TRUNCATE inventory_stock_ledger",
    }
    for label, sql in forgeries.items():
        r = subprocess.run(["psql", dsn, "-X", "-q", "-c", _as(who) + sql], capture_output=True, text=True)
        assert r.returncode != 0 and DENIED in r.stderr, (who, label, r.stderr[-200:])
    assert {t: digest(t) for t in TABLES} == before
    assert _rows(dsn, "SELECT balance_paise FROM party_credit_balances WHERE client_id = '%s'" % CLIENT_A) == [["100"]]
    assert _rows(dsn, "SELECT value_delta_paise FROM inventory_stock_ledger WHERE client_id = '%s'" % CLIENT_A) == [["1000"]]


@pytest.mark.parametrize("who", ["partner", "manager_a", "executive_a", "reviewer_a", "manager_none", "stranger"])
def test_nobody_signed_in_reads_or_writes_demo_filings(dsn, who):
    for sql in ("SELECT count(*) FROM demo_filings",
                "INSERT INTO demo_filings (firm_id, client_id, compliance_type, demo_reference) "
                f"VALUES ('{FIRM}', '{CLIENT_A}', 'GSTR-1', 'SIM-GST-9')",
                "DELETE FROM demo_filings", "TRUNCATE demo_filings"):
        r = subprocess.run(["psql", dsn, "-X", "-q", "-c", _as(who) + sql], capture_output=True, text=True)
        assert r.returncode != 0 and DENIED in r.stderr, (who, sql, r.stderr[-200:])
    assert _rows(dsn, "SELECT count(*) FROM demo_filings") == [["1"]]


# ── NOTHING THE PRODUCT DOES BREAKS ─────────────────────────────────────────────

def test_the_service_role_inserts_updates_and_deletes_all_three_tables(dsn):
    def as_service(sql: str) -> subprocess.CompletedProcess:
        return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-c", "SET ROLE service_role; " + sql],
                              capture_output=True, text=True)
    for table in TABLES:
        spec = SPECS[table]
        done = as_service(f"{spec['insert'](CLIENT_A)}; UPDATE {table} SET {spec['touch']} WHERE client_id = '{CLIENT_A}';")
        assert done.returncode == 0, (table, done.stderr)
    assert as_service("DELETE FROM party_credit_balances WHERE client_id = '%s'" % CLIENT_B).returncode == 0
    assert as_service("DELETE FROM party_credit_ledger WHERE client_id = '%s'" % CLIENT_B).returncode == 0
    assert as_service("DELETE FROM inventory_stock_ledger WHERE client_id = '%s'" % CLIENT_B).returncode == 0


def test_the_closing_stock_function_still_answers_for_an_assigned_member_and_for_nobody_else(dsn):
    """`stock_position_as_at` is SECURITY DEFINER with its own caller check, so neither the revoke nor the scope may change what it
    answers: the seeded movement (10 units worth 1000 paise) for an assigned Manager and a Partner, a refusal for anyone else."""
    import json

    def ask(who: str):
        r = subprocess.run(["psql", dsn, "-X", "-tA", "-c",
                            _as(who) + f"SELECT public.stock_position_as_at('{FIRM}', '{CLIENT_A}', '2026-12-31'::date, NULL)::text;"],
                           capture_output=True, text=True)
        return r
    for who in ("partner", "manager_a", "executive_a", "reviewer_a"):
        r = ask(who)
        assert r.returncode == 0, (who, r.stderr)
        body = json.loads([ln for ln in r.stdout.splitlines() if ln.strip().startswith("{")][0])
        assert body["total_value_paise"] == 1000 and body["total_items"] == 1, (who, body)
    r = ask("manager_none")
    assert r.returncode != 0 and "not assigned to the caller" in r.stderr, r.stderr[-200:]


@pytest.mark.parametrize("table", TABLES)
def test_an_assigned_member_writes_for_their_client_and_is_refused_for_another_once_writes_are_granted(dsn, table):
    """The second lock: with the writes granted in this throwaway database the policies' WITH CHECK is what refuses."""
    spec = SPECS[table]
    _grant_writes(dsn)
    for client in (CLIENT_A, CLIENT_B, INTERNAL):          # the unique key holds the client: clear the seeded rows first
        assert _psql(dsn, f"DELETE FROM {table} WHERE client_id = '{client}'").returncode == 0
    assert _count_op(dsn, "manager_a", spec["insert"](CLIENT_A)) == "1", f"an assigned Manager cannot add a {table} row for their own client"
    assert _count_op(dsn, "manager_a", spec["insert"](CLIENT_B)) == "err", f"a {table} row was added for a client the Manager is not assigned to"
    assert _count_op(dsn, "manager_none", spec["insert"](CLIENT_A)) == "err", f"a Manager assigned to nothing added a {table} row"
    assert _count_op(dsn, "manager_a", spec["insert"](INTERNAL)) == "err", f"a Manager (not assigned to it) added a {table} row for the practice"
    # no role tier is added here on purpose: the REVOKED GRANT is the control (the routes ask the role), so with the grant
    # given back an assigned Executive writes their client's row and the scope still refuses every other client's
    assert _count_op(dsn, "executive_a", spec["insert"](CLIENT_A)) == "1", f"an assigned Executive cannot write their own client's {table} row"
    assert _count_op(dsn, "executive_a", spec["insert"](CLIENT_B)) == "err", f"an assigned Executive added a {table} row for another client"
    assert _count_op(dsn, "reviewer_a", spec["insert"](CLIENT_B)) == "err", f"an assigned Reviewer added a {table} row for another client"


@pytest.mark.parametrize("table", TABLES)
def test_an_assigned_manager_who_is_also_assigned_to_the_practice_is_refused_its_row_by_the_guard_alone(dsn, table):
    spec = SPECS[table]
    _grant_writes(dsn)
    assert _psql(dsn, f"INSERT INTO user_client_assignments (firm_id, user_id, client_id) "
                      f"VALUES ('{FIRM}', '{PEOPLE['manager_a'][0]}', '{INTERNAL}');").returncode == 0
    assert _psql(dsn, f"DELETE FROM {table} WHERE client_id = '{INTERNAL}'").returncode == 0
    assert _count_op(dsn, "manager_a", spec["insert"](INTERNAL)) == "err", (
        f"{table}: a Manager assigned to the practice added its row: only the internal-practice guard can refuse it")


@pytest.mark.parametrize("table", TABLES)
def test_an_update_or_a_delete_of_another_clients_row_matches_nothing_and_a_row_cannot_be_moved(dsn, table):
    spec = SPECS[table]
    _grant_writes(dsn)
    touch = spec["touch"]
    assert _count_op(dsn, "manager_a", f"UPDATE {table} SET {touch} WHERE client_id = '{CLIENT_B}'") == "0", f"updated another client's {table} row"
    assert _count_op(dsn, "manager_a", f"DELETE FROM {table} WHERE client_id = '{CLIENT_B}'") == "0", f"deleted another client's {table} row"
    assert _count_op(dsn, "manager_a", f"UPDATE {table} SET {touch} WHERE client_id = '{CLIENT_A}'") == "1", f"cannot update their own client's {table} row"
    assert _count_op(dsn, "manager_none", f"UPDATE {table} SET {touch} WHERE client_id = '{CLIENT_A}'") == "0", "a person assigned to nothing updated a row"
    assert _count_op(dsn, "manager_none", f"DELETE FROM {table} WHERE client_id = '{CLIENT_A}'") == "0", "a person assigned to nothing deleted a row"
    assert _psql(dsn, f"DELETE FROM {table} WHERE client_id = '{CLIENT_B}'").returncode == 0     # so only a policy can refuse the move
    assert _count_op(dsn, "manager_a", f"UPDATE {table} SET client_id = '{CLIENT_B}' WHERE client_id = '{CLIENT_A}'") == "err", (
        f"an assigned Manager moved a {table} row to a client they are not assigned to")
    assert _count_op(dsn, "manager_a", f"DELETE FROM {table} WHERE client_id = '{CLIENT_A}'") == "1", f"cannot delete their own client's {table} row"


@pytest.mark.parametrize("table", TABLES)
def test_a_partner_writes_for_every_client_the_internal_practice_included(dsn, table):
    """The WITH CHECK keeps the Partner branch: a slip that dropped it from the scope or the guard would lock the owner out."""
    spec = SPECS[table]
    _grant_writes(dsn)
    for client in (CLIENT_A, CLIENT_B, INTERNAL):
        assert _psql(dsn, f"DELETE FROM {table} WHERE client_id = '{client}'").returncode == 0
    for client in (CLIENT_A, CLIENT_B, INTERNAL):
        assert _count_op(dsn, "partner", spec["insert"](client)) == "1", f"a Partner cannot add a {table} row for {client}"


@pytest.mark.parametrize("table", TABLES)
def test_a_partner_moves_a_row_to_another_client_and_to_the_internal_practice(dsn, table):
    _grant_writes(dsn)
    for client in (CLIENT_B, INTERNAL):
        assert _psql(dsn, f"DELETE FROM {table} WHERE client_id = '{client}'").returncode == 0
    assert _count_op(dsn, "partner", f"UPDATE {table} SET client_id = '{CLIENT_B}' WHERE client_id = '{CLIENT_A}'") == "1", (
        f"a Partner cannot move a {table} row to another client")
    assert _count_op(dsn, "partner", f"UPDATE {table} SET client_id = '{INTERNAL}' WHERE client_id = '{CLIENT_A}'") == "1", (
        f"a Partner cannot move a {table} row to the internal practice")


# ── THE ROLLBACK, AND THE PLAN ──────────────────────────────────────────────────

def test_the_rollback_returns_the_firm_wide_read_and_a_reapply_hides_the_rows_again(dsn):
    before = {t: {who: _count_as(dsn, who, t) for who in ("manager_none", "manager_a")} for t in TABLES}
    assert all(v["manager_none"] == 0 for v in before.values()), before

    rolled = _psql_file(dsn, ROLLBACK)
    assert rolled.returncode == 0, rolled.stderr
    for table in TABLES:
        assert _count_as(dsn, "manager_none", table) == 3, f"after the rollback {table} is not firm-wide again"
        assert not _rows(dsn, f"SELECT 1 FROM pg_policy WHERE polrelid = 'public.{table}'::regclass AND polname = ANY(ARRAY{POLICIES[table]})")

    again = _psql_file(dsn, MIGRATION)
    assert again.returncode == 0, again.stderr
    assert {t: {who: _count_as(dsn, who, t) for who in ("manager_none", "manager_a")} for t in TABLES} == before


def test_the_rollback_brings_the_forgery_back_and_a_reapply_ends_it_again(dsn):
    forge = f"UPDATE party_credit_balances SET balance_paise = 99999999 WHERE client_id = '{CLIENT_A}'"
    r = subprocess.run(["psql", dsn, "-X", "-q", "-c", _as("reviewer_a") + forge], capture_output=True, text=True)
    assert r.returncode != 0 and DENIED in r.stderr
    assert _psql_file(dsn, ROLLBACK).returncode == 0
    r = subprocess.run(["psql", dsn, "-X", "-q", "-c", _as("reviewer_a") + forge], capture_output=True, text=True)
    assert r.returncode == 0, f"after the rollback the Reviewer's forgery works again (the negative control): {r.stderr}"
    assert _rows(dsn, "SELECT has_table_privilege('authenticated', 'public.demo_filings', 'SELECT')") == [["t"]]
    # the rollback gives back exactly what the migrations had granted, table by table (a rollback that forgot one table's
    # grant would leave the forgery closed on it and the test above green)
    restored = {"party_credit_balances": ("SELECT", "INSERT", "UPDATE"), "party_credit_ledger": ("SELECT", "INSERT"),
                "inventory_stock_ledger": ("SELECT", "INSERT", "UPDATE", "DELETE"),
                "demo_filings": ("SELECT", "INSERT", "UPDATE", "DELETE")}
    for table, privileges in restored.items():
        for privilege in privileges:
            assert _rows(dsn, f"SELECT has_table_privilege('authenticated', 'public.{table}', '{privilege}')") == [["t"]], (
                f"the rollback did not give {privilege} on {table} back to the signed-in role")
    for _ in range(2):
        assert _psql_file(dsn, MIGRATION).returncode == 0
    r = subprocess.run(["psql", dsn, "-X", "-q", "-c", _as("reviewer_a") + forge], capture_output=True, text=True)
    assert r.returncode != 0 and DENIED in r.stderr


def test_a_second_run_of_the_migration_changes_nothing(dsn):
    def snapshot() -> list:
        return _rows(dsn, "SELECT c.relname, p.polname, p.polpermissive, p.polcmd, pg_get_expr(p.polqual, p.polrelid), "
                          "pg_get_expr(p.polwithcheck, p.polrelid) FROM pg_policy p JOIN pg_class c ON c.oid = p.polrelid "
                          f"WHERE c.relname = ANY(ARRAY{TABLES}) ORDER BY 1, 2")
    first = snapshot()
    assert _psql_file(dsn, MIGRATION).returncode == 0
    assert snapshot() == first


@pytest.mark.parametrize("table", TABLES)
def test_a_signed_in_scan_asks_the_callers_clients_once(dsn, table):
    lines = _lines_as(dsn, "manager_a", f"EXPLAIN (VERBOSE, COSTS OFF) SELECT count(*) FROM {table};")
    plan = "\n".join(lines)
    assert "can_access_client" not in plan, plan
    assert re.search(r"hashed SubPlan \d+", plan) and "my_assigned_client_ids()" in plan, plan
    # the role and the practice are asked ONCE (an InitPlan), not per row: a bare call would sit in the Filter itself
    filters = " ".join(line for line in lines if "Filter:" in line)
    assert "get_my_role()" not in filters and "my_internal_client_id()" not in filters, (
        f"{table}: a helper is called once per row, not once per query:\n{plan}")
    assert "get_my_role()" in plan and "my_internal_client_id()" in plan and plan.count("InitPlan") >= 2, plan
