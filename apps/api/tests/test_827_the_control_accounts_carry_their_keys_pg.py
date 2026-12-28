"""Migration 827 on a real database: the control accounts carry their keys where exactly one account is the answer (POST-B-174).

WHAT ONLY POSTGRES CAN PROVE
    * the standard chart (unkeyed, as every firm onboarded before POST-B-174 has it) gets the keys of every control account whose
      pattern only one of its accounts matches; "Bank Account" stays unkeyed because "%Bank%" also matches "Bank Charges", and the
      name lookup does not ask the type;
    * an uncertain answer is left to the name as before: two firm-level matches, a client-level match beside the firm's, an inactive
      only match, a match of the wrong type, an account already keyed, or a key the firm already carries elsewhere;
    * it is safe to run twice, and its rollback changes nothing.

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job.
"""
from __future__ import annotations

import os
import pathlib
import shutil
import subprocess
import uuid

import pytest

from domain.accounting import control_accounts as C
from services.coa_seed_service import STANDARD_COA

_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or not shutil.which("psql"), reason="needs HARNESS_PG and psql on PATH")

_MIG = pathlib.Path(__file__).resolve().parents[1] / "migrations"
_FORWARD = _MIG / "827_the_control_accounts_carry_their_keys.sql"
_ROLLBACK = _MIG / "827_the_control_accounts_carry_their_keys_rollback.sql"

STANDARD = "82700000-0000-0000-0000-000000000001"   # the standard chart, unkeyed but for 092's TDS key
TWO_AR = "82700000-0000-0000-0000-000000000002"     # "Trade Receivables" and "Trade Receivables - Exports": not keyed
CLIENT_AP = "82700000-0000-0000-0000-000000000003"  # a client-level payables account beside the firm's: not keyed
ODD = "82700000-0000-0000-0000-000000000004"        # inactive only match; wrong type; already keyed; key held elsewhere
CLIENT = "82700000-0000-0000-0000-0000000000c3"
FIRMS = (STANDARD, TWO_AR, CLIENT_AP, ODD)


def _psql(dsn, sql):
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-c", sql], capture_output=True, text=True)


def _rows(dsn, sql):
    r = subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-tA", "-c", sql], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return [line for line in r.stdout.strip().splitlines() if line]


def _account(firm, code, name, *, atype="Asset", sub="Current Asset", client=None, active=True, key=None):
    return ("INSERT INTO chart_of_accounts (firm_id, client_id, account_code, account_name, account_type, account_subtype, "
            f"is_active, system_account_key) VALUES ('{firm}', {repr(client) if client else 'NULL'}, '{code}', "
            f"'{name}', '{atype}', '{sub}', {'TRUE' if active else 'FALSE'}, {repr(key) if key else 'NULL'});")


def _apply(dsn, path):
    r = subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"k827_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        firms = ", ".join(f"('{f}', 'Firm {i}', 'f{i}@t.in')" for i, f in enumerate(FIRMS))
        standard = "\n".join(
            _account(STANDARD, code, nm.replace("'", "''"), atype=atype, sub=sub,
                     key=("tds_payable" if nm == "TDS Payable" else None))
            for code, nm, atype, sub in STANDARD_COA)
        seed = _psql(dsn, f"""
            INSERT INTO firms (id, name, email) VALUES {firms};
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{CLIENT_AP}', 'C', 'Proprietorship');
            {standard}
            {_account(TWO_AR, '1201', 'Trade Receivables')}
            {_account(TWO_AR, '1203', 'Trade Receivables - Exports')}
            {_account(TWO_AR, '2001', 'Trade Payables', atype='Liability')}
            {_account(CLIENT_AP, '2001', 'Trade Payables', atype='Liability')}
            {_account(CLIENT_AP, '2051', 'Trade Payables - Unit 2', atype='Liability', client=CLIENT)}
            {_account(ODD, '1202', 'Inventory', active=False)}
            {_account(ODD, '5000', 'Cost of Goods Sold', atype='Asset')}
            {_account(ODD, '1201', 'Trade Receivables', key='ar_custom')}
            {_account(ODD, '2001', 'Trade Payables', atype='Liability')}
            {_account(ODD, '2099', 'Old Payables Control', atype='Liability', key='ap')}
        """)
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _keys(dsn, firm):
    return dict(r.split("|") for r in _rows(dsn, f"""SELECT account_name || '|' || coalesce(system_account_key, '-')
                                                     FROM chart_of_accounts WHERE firm_id = '{firm}'"""))


def test_the_standard_chart_gets_every_key_only_one_of_its_accounts_answers(db):
    _apply(db, _FORWARD)
    keys = _keys(db, STANDARD)
    expected = {ledger.name: ledger.key for ledger in C.KEYED_BY_827 if ledger is not C.BANK}
    assert {name: keys[name] for name in expected} == expected
    # "%Bank%" also matches "Bank Charges": the name lookup could find either, so the key is left to the CA and to new charts.
    assert keys["Bank Account"] == "-" and keys["Bank Charges"] == "-"


def test_an_uncertain_answer_is_left_to_the_name_as_before(db):
    _apply(db, _FORWARD)
    two = _keys(db, TWO_AR)
    assert two["Trade Receivables"] == "-" and two["Trade Receivables - Exports"] == "-" and two["Trade Payables"] == "ap"
    assert set(_keys(db, CLIENT_AP).values()) == {"-"}
    odd = _keys(db, ODD)
    assert odd["Inventory"] == "-"                 # the only match is inactive
    assert odd["Cost of Goods Sold"] == "-"        # the only match is not an expense
    assert odd["Trade Receivables"] == "ar_custom"  # an account already keyed keeps its key
    assert odd["Trade Payables"] == "-"            # the firm already carries 'ap' on another account


def test_it_is_safe_to_run_twice_and_the_rollback_changes_nothing(db):
    _apply(db, _FORWARD)
    before = {f: _keys(db, f) for f in FIRMS}
    _apply(db, _FORWARD)
    assert {f: _keys(db, f) for f in FIRMS} == before
    _apply(db, _ROLLBACK)
    assert {f: _keys(db, f) for f in FIRMS} == before


def test_the_migrations_list_is_the_vocabulary():
    sql = _FORWARD.read_text()
    for ledger in C.KEYED_BY_827:
        assert f"('{ledger.key}'," in sql and f"'{ledger.pattern}'" in sql and f"'{ledger.account_type}')" in sql, ledger.key
