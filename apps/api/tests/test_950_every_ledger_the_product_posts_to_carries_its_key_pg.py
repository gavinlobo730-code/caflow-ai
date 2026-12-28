"""Migration 950 on a real database: the account a posting found by its name carries the key, and no other does (POST-B-174).

WHAT ONLY POSTGRES CAN PROVE
    * for every chart below and every ledger of the vocabulary, the key lands on exactly the account the kernel's own choice
      (`domain/accounting/ledger_choice.choose`, asked of the same rows) gives, and on none where that choice refuses to pick; the SQL is a
      second telling of the Python, so the two are asked the same questions;
    * a firm with no ledger for stock written off or for exchange differences is given it, once, at a free code, and one that has its own keeps it;
    * an account already keyed, or a key the firm already carries, is left alone; an account that answers two questions is left to the CA;
    * it is safe to run twice, and its rollback changes nothing.

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job.
"""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import uuid

import pytest

from domain.accounting import control_accounts as C
from domain.accounting import ledger_choice
from services.coa_seed_service import STANDARD_COA

_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or not shutil.which("psql"), reason="needs HARNESS_PG and psql on PATH")

_MIG = pathlib.Path(__file__).resolve().parents[1] / "migrations"
_FORWARD = _MIG / "950_every_ledger_the_product_posts_to_carries_its_key.sql"
_ROLLBACK = _MIG / "950_every_ledger_the_product_posts_to_carries_its_key_rollback.sql"
_ADDED = {"stock_written_off", "fx_realized", "fx_unrealized"}

#: What a chart from before 950 holds: the standard one without the three ledgers it adds, and no key.
_BEFORE = [row for row in STANDARD_COA if row[1] not in {C.BY_KEY[k].name for k in _ADDED}]


def _renamed(**names):
    """The old standard chart with some ledgers under another name, by code."""
    return [(code, names.get(f"c{code}", name), kind, sub) for code, name, kind, sub in _BEFORE]


#: Each chart: (code, name, type, subtype[, key[, active]]).
CHARTS = {
    "standard": _BEFORE,
    "renamed": _renamed(c5001="Purchase of Traded Goods", c1101="HDFC Bank", c2002="GST Output"),
    "two_of_a_name": [*_BEFORE, ("5021", "Purchase Returns Written Off", "Expense", "Other Expense"), ("1102", "Bank Account - Escrow", "Asset", "Bank")],
    "two_and_neither_is_the_standard": [*_renamed(c1101="HDFC Bank", c5003="Depreciation Expense - Plant"), ("1102", "SBI Bank", "Asset", "Bank"),
                                        ("5031", "Depreciation Expense - Building", "Expense", "Other Expense")],
    "heads_apart": [*[r for r in _BEFORE if r[0] != "2002"], ("2021", "GST Output - CGST", "Liability", "Tax"), ("2022", "GST Output - SGST", "Liability", "Tax"),
                    ("2023", "GST Output - IGST", "Liability", "Tax")],
    "a_wrong_type": [("1101", "Bank Overdraft Interest", "Expense", "Finance Costs"), ("5001", "Purchases in Transit", "Asset", "Current Asset"),
                     ("4900", "Round Off", "Revenue", "Other Income"), ("5400", "Write-offs", "Expense", "Other Expense")],
    "keyed_already": [("5001", "Purchases", "Expense", "Direct Expense", "general_expenses"), ("5002", "Goods bought", "Expense", "Direct Expense", "purchases"),
                      ("5021", "Purchase of Goods", "Expense", "Direct Expense")],
    "inactive": [("5001", "Purchases", "Expense", "Direct Expense", None, False), ("5002", "Local Purchases", "Expense", "Direct Expense")],
    "answers_two": [("5001", "Purchase and General Expense", "Expense", "Direct Expense")],
    "its_own_exchange_ledger": [("5300", "Foreign Exchange Fluctuation", "Expense", "Finance Costs")],
}
FIRM = {name: f"95000000-0000-0000-0000-{i:012d}" for i, name in enumerate(CHARTS, 1)}


def _psql(dsn, sql):
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", "-f", "-"], input=sql, capture_output=True, text=True)


def _apply(dsn, path):
    r = subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def _rows(dsn, firm):
    r = _psql(dsn, "SELECT coalesce(json_agg(c ORDER BY account_code), '[]') FROM (SELECT id, client_id, account_code, account_name, account_type, system_account_key, is_active "
                   f"FROM chart_of_accounts WHERE firm_id = '{FIRM[firm]}') c")
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@pytest.fixture(scope="module")
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"k950_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    dsn = f"{admin} dbname={name}"
    try:
        q = lambda v: "NULL" if v is None else "'" + str(v).replace("'", "''") + "'"     # noqa: E731
        sql = [f"INSERT INTO firms (id, name, email) VALUES ('{FIRM[n]}', '{n}', '{n}@t.in');" for n in CHARTS]
        for firm, chart in CHARTS.items():
            for row in chart:
                code, nm, kind, sub, key, active = (*row, *(None, True)[len(row) - 4:])
                sql.append("INSERT INTO chart_of_accounts (firm_id, account_code, account_name, account_type, account_subtype, system_account_key, is_active) "
                           f"VALUES ('{FIRM[firm]}', {q(code)}, {q(nm)}, {q(kind)}, {q(sub)}, {q(key)}, {'TRUE' if active else 'FALSE'});")
        seed = _psql(dsn, "\n".join(sql))
        assert seed.returncode == 0, seed.stderr
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


@pytest.fixture(scope="module")
def keyed(db):
    """What each chart held before, and after 950 has been applied twice."""
    before = {firm: _rows(db, firm) for firm in CHARTS}
    _apply(db, _FORWARD)
    once = {firm: _rows(db, firm) for firm in CHARTS}
    _apply(db, _FORWARD)
    assert {firm: _rows(db, firm) for firm in CHARTS} == once, "a second run changes nothing"
    _apply(db, _ROLLBACK)
    assert {firm: _rows(db, firm) for firm in CHARTS} == once, "and so does the rollback, which says why"
    return before, once


def _kernels_choice(ledger, rows):
    """The account the kernel finds by the name, of the rows as they stood; None where it finds none or refuses to pick."""
    try:
        found = ledger_choice.choose(ledger, key_rows=[], name_rows=[r for r in rows if r["is_active"]], client_id=None, firm_name_first=True)
    except ledger_choice.LedgerAmbiguous:
        return None
    return found.id if found else None


@pytest.mark.parametrize("firm", list(CHARTS))
def test_each_key_lands_on_the_account_the_kernels_own_choice_gives(keyed, firm):
    before, after = keyed[0][firm], keyed[1][firm]
    held = {r["system_account_key"]: r["id"] for r in after if r["system_account_key"]}
    old_ids = {r["id"] for r in before}
    already = {r["system_account_key"]: r["id"] for r in before if r["system_account_key"]}
    wants = {ledger.key: _kernels_choice(ledger, before) for ledger in C.ALL}
    for ledger in C.ALL:
        account, key = wants[ledger.key], ledger.key
        if key in already:
            assert held[key] == already[key], key
        elif account is None or account in already.values():
            assert key not in held or held[key] not in old_ids, (firm, key, "keyed though the kernel would not have chosen it")
        elif sum(1 for other in wants.values() if other == account) > 1:
            named_so = [k for k, a in wants.items() if a == account and next(r for r in before if r["id"] == a)["account_name"].lower() == C.BY_KEY[k].name.lower()]
            assert (held.get(key) == account) is (named_so == [key]), (firm, key)
        else:
            assert held.get(key) == account, (firm, key, "the kernel chose it and it is not keyed")
    assert all(r["system_account_key"] == b["system_account_key"] for b in before if b["system_account_key"] for r in after if r["id"] == b["id"])


def test_the_standard_chart_has_every_key_of_the_vocabulary(keyed):
    assert {ledger.key for ledger in C.ALL} <= {r["system_account_key"] for r in keyed[1]["standard"]}


def test_the_three_missing_ledgers_are_given_once_at_a_free_code_and_a_firms_own_is_kept(keyed):
    for firm in ("standard", "renamed", "heads_apart"):
        given = {r["system_account_key"]: r for r in keyed[1][firm] if r["system_account_key"] in _ADDED}
        assert {k: r["account_name"] for k, r in given.items()} == {k: C.BY_KEY[k].name for k in _ADDED}
        assert len({r["account_code"] for r in keyed[1][firm]}) == len(keyed[1][firm])
    own = [r for r in keyed[1]["a_wrong_type"] if r["system_account_key"] == "stock_written_off"]
    assert [r["account_name"] for r in own] == ["Write-offs"], "a firm that has its own ledger for it is given no second one"


def test_two_that_could_be_it_are_left_to_the_ca(keyed):
    held = {r["system_account_key"] for r in keyed[1]["two_and_neither_is_the_standard"]}
    assert not {"bank", "depreciation_expense"} & held
    assert "purchases" in held, "and the rest of that chart is keyed"
