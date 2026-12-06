"""Migration 815: the SQL movement totals must equal the Python ones, exactly, and only the service role may call them.

`public.stock_movement_totals` adds a period's stock movements up by item and kind, and its posted production runs' yields, where
the rows are, because CLAUDE.md's reporting rule forbids reading a year of movements into Python. `domain/reporting/
stock_movement_totals.py` has to exist anyway (mock mode and the in-memory suite have no database), which makes two
implementations of one rule; they are safe only while something proves they agree. Every scenario below is declared once and fed to
both halves.

What only Postgres can prove: NUMERIC(10,3) sums read back through JSON compare equal to Python's Decimal sums; the date window is
inclusive at both ends on both sides; a run's status filter and a component's join agree; the grant is the service role's alone.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from decimal import Decimal
from pathlib import Path

import pytest
from tests._cross_tenant_rows import LEGACY_ROWS_ALLOWED

API_ROOT = Path(__file__).resolve().parents[1]
RUNNER = API_ROOT / "scripts" / "db" / "apply_migrations.py"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(
    not _ADMIN or shutil.which("psql") is None or not RUNNER.exists(),
    reason="SQL/Python parity proof requires HARNESS_PG + psql",
)

from domain.reporting import stock_movement_totals as smt  # noqa: E402

FIRM = "f8150000-0000-0000-0000-000000000001"
CLIENT = "c8150000-0000-0000-0000-000000000001"
OTHER_CLIENT = "c8150000-0000-0000-0000-000000000002"
ITEMS = {
    "steel": "18150000-0000-0000-0000-000000000001",
    "bracket": "18150000-0000-0000-0000-000000000002",
    "offcut": "18150000-0000-0000-0000-000000000003",
}
START, END = "2025-04-01", "2026-03-31"

# (item, date, kind, qty, value, client)
MOVEMENTS = [
    ("steel", "2025-03-31", "purchase", "500", 50_000_00, CLIENT),        # the day before the year: outside
    ("steel", "2025-04-01", "purchase", "1000.250", 1_00_000_00, CLIENT),  # the first day: inside
    ("steel", "2025-05-03", "purchase_return", "-20.125", -2_000_00, CLIENT),
    ("steel", "2025-06-01", "production_consumption", "-400", -40_000_00, CLIENT),
    ("bracket", "2025-06-01", "production_output", "130", 52_000_00, CLIENT),
    ("offcut", "2025-06-01", "production_output", "20.5", 400_00, CLIENT),
    ("steel", "2025-08-01", "production_consumption", "-100", -10_000_00, CLIENT),
    ("bracket", "2025-08-01", "production_output", "30", 12_000_00, CLIENT),
    ("steel", "2025-08-01", "production_reversal", "100", 10_000_00, CLIENT),
    ("bracket", "2025-08-01", "production_reversal", "-30", -12_000_00, CLIENT),
    ("steel", "2026-01-10", "adjustment", "-4", -400_00, CLIENT),
    ("steel", "2026-01-11", "adjustment", "2.5", 250_00, CLIENT),
    ("bracket", "2026-03-31", "sale", "-100", -40_000_00, CLIENT),        # the last day: inside
    ("bracket", "2026-04-01", "sale", "-5", -2_000_00, CLIENT),           # the day after: outside
    ("steel", "2025-06-01", "purchase", "777", 77_700_00, OTHER_CLIENT),   # another client: never counted
]
# (id, date, finished, qty, status, client) and (run, component, qty)
RUNS = [
    ("a8150000-0000-0000-0000-000000000001", "2025-06-01", "bracket", "130", "posted", CLIENT),
    ("a8150000-0000-0000-0000-000000000002", "2025-07-01", "bracket", "140.5", "posted", CLIENT),
    ("a8150000-0000-0000-0000-000000000003", "2025-08-01", "bracket", "30", "reversed", CLIENT),
    ("a8150000-0000-0000-0000-000000000004", "2025-12-01", "bracket", "10", "posting", CLIENT),
    ("a8150000-0000-0000-0000-000000000005", "2025-12-02", "bracket", "10", "reversing", CLIENT),
    ("a8150000-0000-0000-0000-000000000006", "2025-12-03", "bracket", "10", "draft", CLIENT),
    ("a8150000-0000-0000-0000-000000000007", "2026-04-02", "bracket", "10", "posted", CLIENT),   # next year
    ("a8150000-0000-0000-0000-000000000008", "2025-06-01", "bracket", "99", "posted", OTHER_CLIENT),
]
COMPONENTS = [
    ("a8150000-0000-0000-0000-000000000001", "steel", "400"),
    ("a8150000-0000-0000-0000-000000000001", "offcut", "1.5"),
    ("a8150000-0000-0000-0000-000000000002", "steel", "420.75"),
    ("a8150000-0000-0000-0000-000000000003", "steel", "100"),
    ("a8150000-0000-0000-0000-000000000004", "steel", "30"),
    ("a8150000-0000-0000-0000-000000000005", "steel", "30"),
    ("a8150000-0000-0000-0000-000000000006", "steel", "30"),
    ("a8150000-0000-0000-0000-000000000007", "steel", "30"),
    ("a8150000-0000-0000-0000-000000000008", "steel", "30"),
]


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q"]
    if tuples:
        args += ["-tA"]
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


def _seed_sql() -> str:
    # Production triggers and audit capture are off in this throwaway database (LEGACY_ROWS_ALLOWED, tests/_cross_tenant_rows.py)
    # and replication-role 'replica' skips the per-row guards: the function reads rows, and the rows are what is under test.
    out = [LEGACY_ROWS_ALLOWED, "SET session_replication_role = replica;", f"""
INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'Totals Parity', 'a@parity.in');
INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES
  ('{CLIENT}', '{FIRM}', 'Maker Co', 'Private Limited'),
  ('{OTHER_CLIENT}', '{FIRM}', 'Other Co', 'Private Limited');
"""]
    for client in (CLIENT, OTHER_CLIENT):
        for name, item_id in ITEMS.items():
            iid = item_id if client == CLIENT else item_id[:-3] + "9" + item_id[-2:]
            out.append("INSERT INTO service_catalogue (id, firm_id, client_id, name, kind, unit, hsn_sac) "
                       f"VALUES ('{iid}', '{FIRM}', '{client}', '{name}', 'good', 'Nos', '7308');")
    for i, (item, day, kind, qty, value, client) in enumerate(MOVEMENTS):
        iid = ITEMS[item] if client == CLIENT else ITEMS[item][:-3] + "9" + ITEMS[item][-2:]
        out.append(f"""
INSERT INTO inventory_stock_ledger
  (firm_id, client_id, service_catalogue_id, movement_date, movement_type, quantity_delta, unit_cost_paise, value_delta_paise,
   running_qty_units, running_avg_cost_paise, running_value_paise, created_at)
VALUES ('{FIRM}', '{client}', '{iid}', '{day}', '{kind}', {qty}, 0, {value}, 0, 0, 0, NOW() + interval '{i} seconds');""")
    for n, (rid, day, fin, qty, status, client) in enumerate(RUNS, start=1):
        fid = ITEMS[fin] if client == CLIENT else ITEMS[fin][:-3] + "9" + ITEMS[fin][-2:]
        posted = "now()" if status != "draft" else "NULL"
        value = "0" if status != "draft" else "NULL"
        reason = "'undone'" if status in ("reversing", "reversed") else "NULL"
        reversed_at = "now()" if status == "reversed" else "NULL"
        out.append(f"""
INSERT INTO production_vouchers (id, firm_id, client_id, voucher_no, production_date, finished_item_id, quantity_produced, status,
                                 posted_at, output_value_paise, reversal_reason, reversed_at)
VALUES ('{rid}', '{FIRM}', '{client}', 'PRD-{n:04d}', '{day}', '{fid}', {qty}, '{status}', {posted}, {value}, {reason},
        {reversed_at});""")
    client_of = {r[0]: r[5] for r in RUNS}
    for line, (rid, item, qty) in enumerate(COMPONENTS, start=1):
        client = client_of[rid]
        iid = ITEMS[item] if client == CLIENT else ITEMS[item][:-3] + "9" + ITEMS[item][-2:]
        out.append(f"""
INSERT INTO production_voucher_components (firm_id, client_id, production_voucher_id, line_no, component_item_id, quantity)
VALUES ('{FIRM}', '{client}', '{rid}', {line}, '{iid}', {qty});""")
    return "\n".join(out)


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"smtpar_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not clone the migrated template")
    dsn = f"{admin} dbname={name}"
    try:
        seeded = _psql(dsn, _seed_sql())
        assert seeded.returncode == 0, seeded.stderr
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _sql(dsn: str, start: str, end: str, client: str = CLIENT) -> dict:
    r = _psql(dsn, f"SELECT public.stock_movement_totals('{FIRM}'::uuid, '{client}'::uuid, '{start}'::date, '{end}'::date);",
              tuples=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip())


def _python(start: str, end: str) -> dict:
    movements = [{"service_catalogue_id": ITEMS[item], "movement_date": day, "movement_type": kind, "quantity_delta": qty,
                  "value_delta_paise": str(value)} for item, day, kind, qty, value, client in MOVEMENTS if client == CLIENT]
    runs = [{"id": rid, "production_date": day, "finished_item_id": ITEMS[fin], "quantity_produced": qty, "status": status}
            for rid, day, fin, qty, status, client in RUNS if client == CLIENT]
    client_of = {r[0]: r[5] for r in RUNS}
    components = [{"production_voucher_id": rid, "component_item_id": ITEMS[item], "quantity": qty}
                  for rid, item, qty in COMPONENTS if client_of[rid] == CLIENT]
    return smt.totals(movements, runs, components, start, end)


def _normalised(doc: dict) -> dict:
    """Compares the numbers, not their spelling: Postgres writes 1000.250 and Python's Decimal may write 1000.25."""
    def qty(v) -> str:
        return format(Decimal(str(v)).normalize(), "f")
    return {
        "movements": [{**m, "qty": qty(m["qty"]), "increase_qty": qty(m["increase_qty"]),
                       "decrease_qty": qty(m["decrease_qty"]), "value_paise": int(m["value_paise"]),
                       "movements": int(m["movements"])} for m in doc["movements"]],
        "yields": [{**y, "component_qty": qty(y["component_qty"]), "finished_qty": qty(y["finished_qty"]),
                    "runs": int(y["runs"])} for y in doc["yields"]],
        "runs_in_flight": int(doc["runs_in_flight"]),
    }


@pytest.mark.parametrize("window", [(START, END), ("2025-04-01", "2025-04-01"), ("2025-08-01", "2025-08-01"),
                                    ("2026-03-31", "2026-04-30"), ("2024-01-01", "2024-12-31")])
def test_both_halves_give_the_same_totals_for_every_window(db, window):
    sql, py = _normalised(_sql(db, *window)), _normalised(_python(*window))
    assert sql == py


def test_the_year_reads_what_the_scenario_says(db):
    t = _normalised(_sql(db, START, END))
    by = {(m["service_catalogue_id"], m["movement_type"]): m for m in t["movements"]}
    assert by[(ITEMS["steel"], "purchase")]["qty"] == "1000.25", "the day before is out, the first day is in"
    assert by[(ITEMS["bracket"], "sale")]["qty"] == "-100", "the last day is in, the day after is out"
    adj = by[(ITEMS["steel"], "adjustment")]
    assert (adj["increase_qty"], adj["decrease_qty"], adj["qty"]) == ("2.5", "4", "-1.5")
    assert t["yields"] == [
        {"component_item_id": ITEMS["steel"], "finished_item_id": ITEMS["bracket"], "component_qty": "820.75",
         "finished_qty": "270.5", "runs": 2},
        {"component_item_id": ITEMS["offcut"], "finished_item_id": ITEMS["bracket"], "component_qty": "1.5",
         "finished_qty": "130", "runs": 1},
    ]
    assert t["runs_in_flight"] == 2, "one posting and one reversing; the draft and the reversed are neither"


def test_another_clients_rows_are_never_counted(db):
    other = _normalised(_sql(db, START, END, client=OTHER_CLIENT))
    assert [m["qty"] for m in other["movements"]] == ["777"]
    assert [y["finished_qty"] for y in other["yields"]] == ["99"]


def test_an_empty_period_is_three_empty_answers_not_null(db):
    assert _sql(db, "2020-04-01", "2021-03-31") == {"movements": [], "yields": [], "runs_in_flight": 0}


def test_only_the_service_role_may_call_it(db):
    r = _psql(db, """
        SELECT has_function_privilege('authenticated', 'public.stock_movement_totals(uuid, uuid, date, date)', 'EXECUTE'),
               has_function_privilege('anon', 'public.stock_movement_totals(uuid, uuid, date, date)', 'EXECUTE'),
               has_function_privilege('service_role', 'public.stock_movement_totals(uuid, uuid, date, date)', 'EXECUTE'),
               (SELECT prosecdef FROM pg_proc WHERE oid = 'public.stock_movement_totals(uuid, uuid, date, date)'::regprocedure);
    """, tuples=True)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "f|f|t|f"


def test_the_rollback_drops_it_and_the_migration_puts_it_back(db):
    rollback = API_ROOT / "migrations" / "815_a_years_stock_movements_are_totalled_by_item_and_kind_rollback.sql"
    forward = API_ROOT / "migrations" / "815_a_years_stock_movements_are_totalled_by_item_and_kind.sql"
    for path, present in ((rollback, "f"), (forward, "t")):
        ran = subprocess.run(["psql", db, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True)
        assert ran.returncode == 0, ran.stderr
        r = _psql(db, "SELECT to_regprocedure('public.stock_movement_totals(uuid, uuid, date, date)') IS NOT NULL;", tuples=True)
        assert r.stdout.strip() == present
