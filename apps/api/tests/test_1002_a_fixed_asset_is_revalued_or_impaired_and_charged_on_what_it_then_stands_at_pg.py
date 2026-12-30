"""Migration 1002: a revaluation, an impairment, its reversal and a surplus moved change the register and leave their own row in ONE step (POST-B-222).

THE RULES UNDER TEST
    * `record_fixed_asset_valuation` writes the asset and the entry's rows together, or neither: an asset that moved since it was read, that is being reversed, or that was sold is
      refused with nothing written, and so is an asset of another client;
    * `turn_fixed_asset_valuation` puts an asset back to how it stood before, only while it stands as the entry left it, once;
    * what the register carries cannot say something impossible: a negative impairment, a surplus on an asset never revalued, a line that does not add up;
    * an amount changed by either moves the register's version, so a month being posted on the figure from before is refused;
    * `fixed_asset_charges_by_year` sums each asset's posted depreciation by financial year, an entry and its reversal netted, and nobody else's;
    * both tables are the server's: a signed-in session reads and writes neither and runs none of the three functions;
    * the migration runs twice, and its rollback is refused while an entry stands and otherwise takes everything back, twice.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

from domain.fixed_assets import value

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_STEM = "1002_a_fixed_asset_is_revalued_or_impaired_and_charged_on_what_it_then_stands_at"
MIGRATION, ROLLBACK = MIGRATIONS / f"{_STEM}.sql", MIGRATIONS / f"{_STEM}_rollback.sql"
TABLES = ("fixed_asset_valuations", "fixed_asset_valuation_lines")
KEYS = ("revaluation_reserve", "asset_value_loss", "asset_value_loss_reversed")

_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM, OTHER = "10020000-0000-0000-0000-000000000001", "10020000-0000-0000-0000-000000000002"
CLIENT, THEIRS = "10020000-1111-0000-0000-000000000001", "10020000-1111-0000-0000-000000000002"
PARTNER = "10020000-2222-0000-0000-000000000001"
AUTH = "10020000-3333-0000-0000-000000000001"
SHOP, STORE = "10020000-4444-0000-0000-000000000001", "10020000-4444-0000-0000-000000000002"
LAKH = 1_00_000_00


def _psql(dsn: str, sql: str, *more: str) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", *more, "-c", sql], capture_output=True, text=True)


def _val(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _file(dsn: str, path: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(path)], capture_output=True, text=True)


def _as_partner(dsn: str, sql: str) -> subprocess.CompletedProcess:
    return _psql(dsn, f"SET request.jwt.claims = '{json.dumps({'sub': AUTH, 'role': 'authenticated'})}'; SET ROLE authenticated; {sql}")


@pytest.fixture()
def dsn(pg_template):
    admin, name = _ADMIN.strip(), f"e1002_{uuid.uuid4().hex[:12]}"
    if _psql(f"{admin} dbname=postgres", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        assert MIGRATION.name not in pg_template.failed
        _val(d, f"""
            INSERT INTO auth.users (id, email) VALUES ('{AUTH}', 'p@m1002.test');
            INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@m1002.in'), ('{OTHER}', 'G', 'g@m1002.in');
            INSERT INTO users (id, firm_id, auth_user_id, email, full_name, role, is_active) VALUES ('{PARTNER}', '{FIRM}', '{AUTH}', 'p@m1002.test', 'P', 'Partner', true);
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{CLIENT}', '{FIRM}', 'C', 'Private Limited'), ('{THEIRS}', '{OTHER}', 'T', 'Private Limited');
            INSERT INTO fixed_assets (id, firm_id, client_id, asset_code, asset_name, asset_category, purchase_date, purchase_cost_paise, salvage_value_paise, depreciation_method,
                                      useful_life_years, accumulated_depreciation_paise, current_wdv_paise)
                 VALUES ('{SHOP}', '{FIRM}', '{CLIENT}', 'FA-0001', 'Shop', 'Buildings', '2020-04-01', {10 * LAKH}, 0, 'SL', 30, {2 * LAKH}, {8 * LAKH}),
                        ('{STORE}', '{FIRM}', '{CLIENT}', 'FA-0002', 'Store', 'Buildings', '2020-04-01', {10 * LAKH}, 0, 'SL', 30, {2 * LAKH}, {8 * LAKH});""")
        yield d
    finally:
        subprocess.run(["psql", f"{admin} dbname=postgres", "-X", "-q", "-c", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);'], capture_output=True, text=True)


def _asset(dsn: str, asset: str) -> dict:
    return json.loads(_val(dsn, f"SELECT to_jsonb(a) FROM fixed_assets a WHERE id = '{asset}';"))


def _line(row: dict, change: value.Change, kind: str, on: str) -> dict:
    after = {**value.register_after(row, change, kind=kind, on=on), "current_wdv_paise": change.after_paise}
    return {"asset_id": row["id"], "version": row["register_version"] or 0, "given_paise": change.after_paise, "stood_at_paise": change.before_paise, "stands_at_paise": change.after_paise,
            "gross_paise": change.gross_paise, "accumulated_paise": change.accumulated_paise, "impairment_paise": change.impairment_paise, "surplus_paise": change.surplus_paise,
            "loss_paise": change.loss_paise, "gain_paise": change.gain_paise, "earnings_paise": change.earnings_paise,
            "before": {k: row.get(k) for k in after}, "after": after}


def _record(dsn, lines, *, kind="revaluation", number="FAV-0001", on="2026-03-31", firm=FIRM, client=CLIENT):
    entry = {"kind": kind, "valuation_no": number, "valued_on": on, "charges_from": "2026-04-01", "particulars": {"note": "n"}, "created_by": PARTNER,
             **({"asset_category": "Buildings", "treatment": "eliminate"} if kind == "revaluation" else {})}
    q = lambda v: "'" + json.dumps(v).replace("'", "''") + "'::jsonb"      # noqa: E731
    return _psql(dsn, f"SELECT public.record_fixed_asset_valuation('{firm}', '{client}', {q(entry)}, {q(lines)});")


def _turn(dsn, entry, back=True):
    return _psql(dsn, f"SELECT public.turn_fixed_asset_valuation('{FIRM}', '{CLIENT}', '{entry}', {'true' if back else 'false'}, '{PARTNER}');")


def _revalued(dsn, to=12 * LAKH, **kw):
    row = _asset(dsn, SHOP)
    return _record(dsn, [_line(row, value.revalue(row, to, "eliminate"), "revaluation", "2026-03-31")], **kw)


def test_the_asset_and_the_entry_are_written_together_and_put_back_together(dsn):
    before = _asset(dsn, SHOP)
    done = _revalued(dsn)
    assert done.returncode == 0, done.stderr
    entry, row = done.stdout.strip(), _asset(dsn, SHOP)
    assert (row["revaluation_paise"], row["accumulated_depreciation_paise"], row["current_wdv_paise"], row["revaluation_surplus_paise"], row["revalued_on"]) == (2 * LAKH, 0, 12 * LAKH, 4 * LAKH, "2026-03-31")
    assert row["purchase_cost_paise"] == 10 * LAKH and row["register_version"] == before["register_version"] + 1
    assert _val(dsn, "SELECT stood_at_paise || ' ' || stands_at_paise || ' ' || surplus_paise FROM fixed_asset_valuation_lines;") == f"{8 * LAKH} {12 * LAKH} {4 * LAKH}"
    assert _turn(dsn, entry).returncode == 0
    back = _asset(dsn, SHOP)
    assert {k: v for k, v in back.items() if k not in ("register_version", "updated_at")} == {k: v for k, v in before.items() if k not in ("register_version", "updated_at")}
    assert back["register_version"] == row["register_version"] + 1
    assert _val(dsn, f"SELECT taken_back_by || ' ' || (taken_back_at IS NOT NULL) FROM fixed_asset_valuations WHERE id = '{entry}';") == f"{PARTNER} true"
    again = _turn(dsn, entry)
    assert again.returncode != 0 and "already taken back" in again.stderr
    # And on again, for a journal that could not be reversed after the register had been put back.
    assert _turn(dsn, entry, back=False).returncode == 0 and _asset(dsn, SHOP)["current_wdv_paise"] == 12 * LAKH


def test_one_asset_that_moved_leaves_the_whole_entry_unwritten(dsn):
    shop, store = _asset(dsn, SHOP), _asset(dsn, STORE)
    lines = [_line(r, value.revalue(r, 12 * LAKH, "eliminate"), "revaluation", "2026-03-31") for r in (shop, store)]
    _val(dsn, f"UPDATE fixed_assets SET accumulated_depreciation_paise = accumulated_depreciation_paise + 1, current_wdv_paise = current_wdv_paise - 1 WHERE id = '{STORE}';")
    refused = _record(dsn, lines)
    assert refused.returncode != 0 and "FA-0002 changed while this was being recorded" in refused.stderr
    assert _asset(dsn, SHOP) == shop and _val(dsn, "SELECT count(*) FROM fixed_asset_valuations;") == "0"


@pytest.mark.parametrize("change, words", [
    (f"UPDATE fixed_assets SET depreciation_reversal_month = '2026-02', depreciation_reversal_claimed_at = now() WHERE id = '{SHOP}'", "changed while this was being recorded"),
    (f"UPDATE fixed_assets SET is_disposed = true, disposal_date = '2026-03-01' WHERE id = '{SHOP}'", "changed while this was being recorded"),
    (f"UPDATE fixed_assets SET deleted_at = now() WHERE id = '{SHOP}'", "Asset not found"),
])
def test_an_asset_being_reversed_sold_or_deleted_is_refused(dsn, change, words):
    _val(dsn, change + ";")
    refused = _revalued(dsn)
    assert refused.returncode != 0 and words in refused.stderr, refused.stderr


def test_an_entry_is_taken_back_only_while_the_asset_stands_as_it_left_it(dsn):
    entry = _revalued(dsn).stdout.strip()
    _val(dsn, f"UPDATE fixed_assets SET accumulated_depreciation_paise = 5, current_wdv_paise = current_wdv_paise - 5 WHERE id = '{SHOP}';")
    refused = _turn(dsn, entry)
    assert refused.returncode != 0 and "FA-0001 has changed since" in refused.stderr
    assert _val(dsn, f"SELECT taken_back_at IS NULL FROM fixed_asset_valuations WHERE id = '{entry}';") == "t"


def test_another_clients_asset_another_firms_client_and_a_member_of_neither_are_refused(dsn):
    row = _asset(dsn, SHOP)
    line = [_line(row, value.revalue(row, 12 * LAKH, "eliminate"), "revaluation", "2026-03-31")]
    assert _record(dsn, line, firm=OTHER, client=THEIRS).returncode != 0
    assert _record(dsn, line, firm=FIRM, client=THEIRS).returncode != 0
    assert _record(dsn, []).returncode != 0
    assert _val(dsn, "SELECT count(*) FROM fixed_asset_valuations;") == "0"


@pytest.mark.parametrize("change", [
    "impairment_paise = -1", "revaluation_surplus_paise = 5", "revaluation_paise = 5", "revalued_on = '2026-01-01', revaluation_paise = -100000001 * 10", "revalued_on = '2026-01-01', revaluation_loss_paise = -1"])
def test_the_register_cannot_hold_what_cannot_be(dsn, change):
    assert _psql(dsn, f"UPDATE fixed_assets SET {change} WHERE id = '{SHOP}';").returncode != 0


def test_a_line_that_does_not_add_up_is_refused(dsn):
    row = _asset(dsn, SHOP)
    line = _line(row, value.impair(row, 5 * LAKH), "impairment", "2026-03-31")
    assert _record(dsn, [{**line, "loss_paise": line["loss_paise"] - 1}], kind="impairment").returncode != 0
    assert _record(dsn, [{**line, "impairment_paise": line["impairment_paise"] - 1}], kind="impairment").returncode != 0
    assert _record(dsn, [line], kind="impairment").returncode == 0
    assert (_asset(dsn, SHOP)["impairment_paise"], _asset(dsn, SHOP)["accumulated_depreciation_paise"]) == (3 * LAKH, 2 * LAKH)


def test_what_each_asset_was_charged_is_summed_by_financial_year(dsn):
    ledgers = {"dep": ("5900", "Depreciation Expense", "Expense"), "acc": ("1590", "Accumulated Depreciation", "Asset")}
    ids = {k: str(uuid.uuid4()) for k in ledgers}
    sql = [f"INSERT INTO chart_of_accounts (id, firm_id, client_id, account_code, account_name, account_type, is_active) VALUES ('{ids[k]}', '{FIRM}', '{CLIENT}', '{c}', '{n}', '{t}', true);"
           for k, (c, n, t) in ledgers.items()]
    for n, (asset, day, paise, source, back, more) in enumerate([
            (SHOP, "2026-03-31", 100, "depreciation", False, ""), (SHOP, "2026-04-30", 7, "depreciation", False, ""), (SHOP, "2026-05-31", 7, "depreciation", False, ""),
            (SHOP, "2026-05-31", 7, "depreciation", True, ""), (STORE, "2025-04-30", 30, "depreciation", False, ""), (STORE, "2025-03-31", 999, "depreciation", False, ""),
            (SHOP, "2026-03-31", 50, "asset_valuation", False, ""), (SHOP, "2026-03-31", 60, "depreciation", False, "draft")]):
        entry = str(uuid.uuid4())
        sql.append(f"INSERT INTO journal_entries (id, firm_id, client_id, entry_date, reference_no, narration, entry_type, is_posted, status, source_type, source_id) VALUES "
                   f"('{entry}', '{FIRM}', '{CLIENT}', '{day}', 'R{n}', 'n', 'Journal', {'false' if more else 'true'}, '{more or 'posted'}', '{source}', '{asset}');")
        first, second = ("acc", "dep") if back else ("dep", "acc")
        sql.append(f"INSERT INTO journal_lines (journal_entry_id, account_id, debit_paise, credit_paise) VALUES ('{entry}', '{ids[first]}', {paise}, 0), ('{entry}', '{ids[second]}', 0, {paise});")
    _val(dsn, "BEGIN; " + " ".join(sql) + " COMMIT;")
    asked = lambda firm, client: json.loads(_val(dsn, f"SELECT public.fixed_asset_charges_by_year('{firm}', '{client}', '2025-04-01');"))      # noqa: E731
    assert asked(FIRM, CLIENT) == {SHOP: {"2025": 100, "2026": 7}, STORE: {"2025": 30}}
    assert asked(OTHER, CLIENT) == asked(FIRM, THEIRS) == {}


def test_a_signed_in_session_reads_writes_and_runs_none_of_it(dsn):
    for table in TABLES:
        for asked in (f"SELECT count(*) FROM {table}", f"DELETE FROM {table}", f"UPDATE {table} SET firm_id = firm_id"):
            assert "permission denied" in _as_partner(dsn, asked + ";").stderr, (table, asked)
    for call in (f"fixed_asset_charges_by_year('{FIRM}', '{CLIENT}', '2025-04-01')", f"record_fixed_asset_valuation('{FIRM}', '{CLIENT}', '{{}}', '[]')", f"turn_fixed_asset_valuation('{FIRM}', '{CLIENT}', '{SHOP}', true, '{PARTNER}')"):
        assert "permission denied" in _as_partner(dsn, f"SELECT public.{call};").stderr, call


def test_a_firm_that_has_a_chart_gets_the_three_ledgers_once_and_a_ledger_of_that_name_is_taken_as_it_is(dsn):
    _val(dsn, f"""INSERT INTO chart_of_accounts (firm_id, client_id, account_code, account_name, account_type, account_subtype, is_active) VALUES
                    ('{FIRM}', NULL, '1000', 'Bank', 'Asset', 'Bank', true), ('{FIRM}', NULL, '3005', 'Some other ledger', 'Equity', 'Capital', true);""")
    for _ in range(2):
        r = _file(dsn, MIGRATION)
        assert r.returncode == 0, r.stderr
    keyed = _val(dsn, f"SELECT string_agg(system_account_key || ' ' || account_code, ', ' ORDER BY system_account_key) FROM chart_of_accounts WHERE firm_id = '{FIRM}' AND system_account_key IS NOT NULL AND system_account_key IN {KEYS};")
    assert keyed == "asset_value_loss 5902, asset_value_loss_reversed 4902, revaluation_reserve 3005-FAV"


def test_the_rollback_is_refused_while_an_entry_stands_and_otherwise_runs_twice(dsn):
    entry = _revalued(dsn).stdout.strip()
    refused = _file(dsn, ROLLBACK)
    assert refused.returncode != 0 and "take each back before this is rolled back" in refused.stderr
    assert _turn(dsn, entry).returncode == 0
    for _ in range(2):
        r = _file(dsn, ROLLBACK)
        assert r.returncode == 0, r.stderr
    left = _val(dsn, "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'public' AND (table_name LIKE 'fixed_asset_valuation%' OR (table_name = 'fixed_assets' "
                     "AND column_name IN ('revaluation_paise', 'impairment_paise', 'revaluation_surplus_paise', 'revaluation_loss_paise', 'revalued_on')));")
    assert left == "0"
    assert "is_value_change" not in _val(dsn, "SELECT pg_get_functiondef('public.cash_flow_report(uuid, uuid, date, date)'::regprocedure);")
    r = _file(dsn, MIGRATION)
    assert r.returncode == 0, r.stderr
    assert "is_value_change" in _val(dsn, "SELECT pg_get_functiondef('public.cash_flow_report(uuid, uuid, date, date)'::regprocedure);")
