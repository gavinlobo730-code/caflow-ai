"""Migration 820: the database's sales and purchase registers equal the Python twin, exactly, and no signed-in session can call
the function (POST-A-681).

WHY THIS FILE
    `public.document_register` sums a client's invoices or bills where the rows are, because the answer is a few dozen numbers
    (CLAUDE.md's reporting rule). `domain.reporting.document_register.register` survives for mock mode and local development, which
    makes two implementations of one rule; they are safe only while something proves they agree. Every scenario is declared once
    and fed to both.

WHAT ONLY POSTGRES CAN PROVE
    * that a date compares as a date, both ends of the range counted;
    * that the per-party order (largest total first, then by id, no party last) is the same as Python's;
    * that EXECUTE is refused to `authenticated` and `anon` and allowed to `service_role`.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

API_ROOT = Path(__file__).resolve().parents[1]
RUNNER = API_ROOT / "scripts" / "db" / "apply_migrations.py"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(
    not _ADMIN or shutil.which("psql") is None or not RUNNER.exists(),
    reason="SQL/Python parity proof requires HARNESS_PG + psql",
)

from domain.reporting.document_register import register  # noqa: E402

FIRM = "f8200000-0000-0000-0000-000000000001"
OTHER_FIRM = "f8200000-0000-0000-0000-0000000000ff"
CLIENT = "c8200000-0000-0000-0000-000000000001"
OTHER_CLIENT = "c8200000-0000-0000-0000-000000000002"
P1 = "a8200000-0000-0000-0000-000000000001"
P2 = "a8200000-0000-0000-0000-000000000002"
P3 = "a8200000-0000-0000-0000-000000000003"


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q"]
    if tuples:
        args += ["-tA"]
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


def _doc(day, party, taxable, *, status=None, kind="sales", cgst=0, sgst=0, igst=0, cess=0, opening=False,
         firm=FIRM, client=CLIENT, total=None, no_figures=False):
    status = status or ("issued" if kind == "sales" else "received")
    figures = {"taxable_amount_paise": taxable, "cgst_paise": cgst, "sgst_paise": sgst, "igst_paise": igst, "cess_paise": cess,
               "total_paise": total if total is not None else taxable + cgst + sgst + igst + cess}
    return {"kind": kind, "firm_id": firm, "client_id": client, "status": status, "is_opening": opening,
            ("invoice_date" if kind == "sales" else "bill_date"): day,
            ("customer_id" if kind == "sales" else "vendor_id"): party, **figures}


SALES = [
    _doc("2026-04-01", P1, 100000, cgst=9000, sgst=9000),                 # the year's first day
    _doc("2026-04-15", P2, 50000, igst=9000),
    _doc("2026-05-03", P1, 250000, cgst=22500, sgst=22500, status="partially_paid"),
    _doc("2026-05-20", P3, 70000, igst=12600, cess=1000, status="paid"),
    _doc("2027-03-31", P2, 30000, igst=5400),                             # the year's last day
    _doc("2027-04-01", P1, 999999),                                       # the next year
    _doc("2026-03-31", P1, 888888),                                       # the year before
    _doc("2026-06-01", P1, 777777, status="draft"),                       # off the books
    _doc("2026-06-02", P1, 666666, status="cancelled"),                   # reversed
    _doc("2026-06-03", P2, 555555, opening=True),                         # carried over
    _doc("2026-06-04", P3, 0),                                            # a document worth nothing: counted, nil
    _doc("2026-07-01", P1, 444444, client=OTHER_CLIENT),                  # another client's
    _doc("2026-07-01", P1, 333333, firm=OTHER_FIRM),                      # another firm's
    _doc("2026-08-10", P3, 70000, igst=12600, cess=1000, status="paid"),  # P3's second invoice: its total is 167,200 paise
]
PURCHASES = [
    _doc("2026-04-02", P1, 40000, kind="purchases", cgst=3600, sgst=3600),
    _doc("2026-09-09", P2, 90000, kind="purchases", igst=16200, status="paid"),
    _doc("2026-09-10", P2, 10000, kind="purchases", igst=1800, status="draft"),
    _doc("2026-10-01", P3, 5000, kind="purchases", status="partially_paid"),
    _doc("2026-10-02", P3, 7000, kind="purchases", opening=True),
    _doc("2026-11-11", P1, 1000, kind="purchases", status="cancelled"),    # reversed
]
RANGES = [("2026-04-01", "2027-03-31"), ("2026-05-01", "2026-05-31"), ("2026-04-01", "2026-04-01"), ("2025-04-01", "2026-03-31")]


def _lit(v):
    return "NULL" if v is None else ("true" if v is True else "false" if v is False else f"'{v}'" if isinstance(v, str) else str(v))


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"regpar_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not clone the migrated template")
    dsn = f"{admin} dbname={name}"
    figs = "taxable_amount_paise, cgst_paise, sgst_paise, igst_paise, cess_paise, total_paise"
    inv = ",\n".join(
        f"({_lit(d['firm_id'])}, {_lit(d['client_id'])}, {_lit(d['customer_id'])}, {_lit(d['invoice_date'])}, 'INV-{i}', "
        f"{_lit(d['status'])}, {_lit(d['is_opening'])}, "
        + ", ".join(_lit(d[k]) for k in figs.split(", ")) + ")" for i, d in enumerate(SALES))
    bills = ",\n".join(
        f"({_lit(d['firm_id'])}, {_lit(d['client_id'])}, {_lit(d['vendor_id'])}, {_lit(d['bill_date'])}, 'B-{i}', "
        f"{_lit(d['status'])}, {_lit(d['is_opening'])}, "
        + ", ".join(_lit(d[k]) for k in figs.split(", ")) + ")" for i, d in enumerate(PURCHASES))
    # The documents only: triggers and foreign keys (a firm, a client, a party row each) are not what is being proved, so the seed
    # runs with them off, in this throwaway copy alone.
    seeded = _psql(dsn, "SET session_replication_role = replica;\n"
                        f"INSERT INTO client_sales_invoices (firm_id, client_id, customer_id, invoice_date, invoice_no, status, is_opening, {figs}) VALUES\n{inv};\n"
                        f"INSERT INTO purchase_bills (firm_id, client_id, vendor_id, bill_date, bill_no, status, is_opening, {figs}) VALUES\n{bills};")
    assert seeded.returncode == 0, seeded.stderr
    try:
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _sql(dsn: str, kind: str, start: str, end: str) -> dict:
    r = _psql(dsn, f"SELECT public.document_register('{FIRM}'::uuid, '{CLIENT}'::uuid, '{kind}', '{start}'::date, '{end}'::date);",
              tuples=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip())


def _python(kind: str, start: str, end: str) -> dict:
    rows = [d for d in (SALES if kind == "sales" else PURCHASES) if d["firm_id"] == FIRM and d["client_id"] == CLIENT]
    return register(rows, kind, start, end)


@pytest.mark.parametrize("kind", ["sales", "purchases"])
@pytest.mark.parametrize("start,end", RANGES, ids=[f"{a}..{b}" for a, b in RANGES])
def test_the_database_and_the_twin_give_the_same_register(db, kind, start, end):
    assert _sql(db, kind, start, end) == _python(kind, start, end)


def test_the_parity_is_about_something(db):
    """Not two empty answers agreeing: the year's figures are the ones the scenario was built to produce."""
    year = _sql(db, "sales", "2026-04-01", "2027-03-31")
    assert year["totals"]["documents"] == 7
    assert year["totals"]["taxable_paise"] == 100000 + 50000 + 250000 + 70000 + 30000 + 0 + 70000
    assert [m["month"] for m in year["by_month"]] == ["2026-04", "2026-05", "2026-06", "2026-08", "2027-03"]
    assert [p["party_id"] for p in year["by_party"]] == [P1, P3, P2]
    bills = _sql(db, "purchases", "2026-04-01", "2027-03-31")
    assert bills["totals"]["documents"] == 3 and bills["totals"]["total_paise"] == 47200 + 106200 + 5000


def test_no_signed_in_session_can_call_it_and_the_service_role_can(db):
    call = f"SELECT public.document_register('{FIRM}'::uuid, '{CLIENT}'::uuid, 'sales', '2026-04-01', '2027-03-31');"
    for role in ("authenticated", "anon"):
        r = _psql(db, f"SET ROLE {role}; {call}")
        assert r.returncode != 0 and "permission denied" in r.stderr, (role, r.stderr)
    ok = _psql(db, f"SET ROLE service_role; {call}", tuples=True)
    assert ok.returncode == 0, ok.stderr
