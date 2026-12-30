"""A voucher of the books a client came from is posted whole or not at all, and taken back unless something names it (migration 944; POST-C-154).

What only the database can show: that a refused voucher is undone alone, that a closed year stops both directions, that the edit log holds what was taken
back, that nobody signed in reaches any of it, and that a party's opening position and a control account's breakdown both read these vouchers."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

from domain.tally.vouchers import ACCOUNTED
from services import tally_vouchers_service as tvs

pytestmark = pytest.mark.skipif(not os.environ.get("HARNESS_PG") or shutil.which("psql") is None, reason="real-Postgres harness requires HARNESS_PG + psql")
SQL = (Path(__file__).resolve().parents[1] / "migrations" / "944_a_voucher_of_the_old_books_is_posted_as_it_stood_and_names_its_parties.sql").read_text(
    encoding="utf-8")

#: A key to an entry that is not asked, and why: the entry a document of ours posted carries that document's own source, so it is never one of these.
OWN_POSTING = {
    "bills_of_entry", "capital_work_in_progress", "client_sales_invoices", "credit_notes", "customs_duty_refunds", "cwip_additions", "debit_notes", "fixed_assets", "fx_adjustments",
    "fixed_asset_valuations", "goods_accruals", "gst_tds_credits", "gst_tds_deductions", "isd_documents", "party_refunds",
    "fx_revaluations", "inventory_stock_ledger", "payroll_runs", "payroll_settlements", "production_vouchers", "purchase_bills", "purchase_credit_notes",
    "purchase_payments", "receipts", "recurring_journal_runs", "sales_debit_notes", "year_end_adjustments",
}
ITSELF = {"carried_over_vouchers", "journal_lines"}


def _psql(database: str, sql: str, ok: bool = True) -> str:
    done = subprocess.run(["psql", f"{os.environ['HARNESS_PG'].strip()} dbname={database}", "-v", "ON_ERROR_STOP=1", "-X", "-qtA", "-c", sql],
                          capture_output=True, text=True)
    assert (done.returncode == 0) is ok, done.stderr or done.stdout
    return (done.stdout if ok else done.stderr).strip()


class World:
    """One firm with a client, its books and one voucher after another, in a database of its own."""

    def __init__(self, database: str):
        self.database = database
        self.firm, self.client, self.other, self.user, self.auth, self.job = (str(uuid.uuid4()) for _ in range(6))
        self.ar, self.sales, self.bank, self.foreign, self.customer, self.vendor = (str(uuid.uuid4()) for _ in range(6))
        self.sql(f"""
            INSERT INTO firms (id, name, email) VALUES ('{self.firm}', 'F', 'f@t.in');
            INSERT INTO clients (id, firm_id, client_name, entity_type) VALUES ('{self.client}', '{self.firm}', 'C', 'Partnership'),
                                                                               ('{self.other}', '{self.firm}', 'D', 'Partnership');
            INSERT INTO auth.users (id, email) VALUES ('{self.auth}', 'p@t.in');
            INSERT INTO users (id, auth_user_id, firm_id, full_name, email, role) VALUES ('{self.user}', '{self.auth}', '{self.firm}', 'P', 'p@t.in', 'Partner');
            INSERT INTO chart_of_accounts (id, firm_id, client_id, account_code, account_name, account_type) VALUES
              ('{self.ar}', '{self.firm}', '{self.client}', '1100', 'Trade Receivables', 'Asset'), ('{self.sales}', '{self.firm}', '{self.client}', '4000', 'Sales', 'Revenue'),
              ('{self.bank}', '{self.firm}', '{self.client}', '1200', 'Bank', 'Asset'), ('{self.foreign}', '{self.firm}', '{self.other}', '9', 'Another client', 'Asset');
            INSERT INTO customers (id, firm_id, client_id, name, opening_balance_paise) VALUES ('{self.customer}', '{self.firm}', '{self.client}', 'Asha', 70000);
            INSERT INTO vendors (id, firm_id, client_id, name) VALUES ('{self.vendor}', '{self.firm}', '{self.client}', 'Bharat');
            INSERT INTO tally_migration_jobs (id, firm_id, client_id, name, source_file_name, target_financial_year, created_by)
              VALUES ('{self.job}', '{self.firm}', '{self.client}', 'J', 'd.xml', '2025-26', '{self.user}');""")

    def sql(self, text: str, ok: bool = True) -> str:
        return _psql(self.database, text, ok)

    def rows(self, query: str) -> list:
        return json.loads(self.sql(f"SELECT COALESCE(json_agg(q), '[]') FROM ({query}) q"))

    def item(self) -> str:
        item = str(uuid.uuid4())
        self.sql(f"INSERT INTO tally_migration_items (id, firm_id, job_id, item_type, tally_data, status) "
                 f"VALUES ('{item}', '{self.firm}', '{self.job}', 'journal', '{{}}', 'validated')")
        return item

    def voucher(self, key: str, day: str, lines, party=None, base="Sales", number="1", printed="one"):
        total = sum(d for _a, d, _c in lines)
        return {"item_id": self.item(),
                "voucher": {"source_key": key, "voucher_type": base, "base_type": base, "voucher_number": number, "voucher_date": day, "total_paise": total,
                            "fingerprint": printed, "narration": None, "reference": ""},
                "entry": {"firm_id": self.firm, "client_id": self.client, "entry_date": day, "reference_no": f"{base} {number}", "narration": "n",
                          "entry_type": "Sales" if base == "Sales" else "Journal", "is_posted": True, "status": "posted", "created_by": self.user, "posted_by": self.user},
                "lines": [{"account_id": a, "debit_paise": d, "credit_paise": c} for a, d, c in lines],
                "parties": [{"line_order": 0, **party}] if party else []}

    def carry(self, *vouchers) -> list[str]:
        payload = json.dumps(list(vouchers)).replace("'", "''")
        answer = json.loads(self.sql(f"SELECT public.carry_over_vouchers('{self.firm}', '{self.client}', '{self.job}', '{payload}'::jsonb)"))
        assert [a["item_id"] for a in answer] == [v["item_id"] for v in vouchers]
        self.said = answer
        return [a["state"] for a in answer]

    def ids(self) -> list[str]:
        return [r["id"] for r in self.rows("SELECT id FROM carried_over_vouchers ORDER BY source_key")]

    def undo(self, *ids, ok: bool = True):
        listed = ", ".join(f"'{i}'::uuid" for i in ids)
        said = self.sql(f"SELECT public.take_back_carried_over_vouchers('{self.firm}', '{self.client}', '{self.user}', ARRAY[{listed}])", ok)
        return json.loads(said) if ok else said


@pytest.fixture
def world(pg_template):
    name = f"old_books_{uuid.uuid4().hex[:12]}"
    _psql("postgres", f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}"')
    try:
        yield World(name)
    finally:
        _psql("postgres", f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def _sale(w: World, key="a", day="2025-05-10", paise=11800, **more):
    return w.voucher(key, day, [(w.ar, paise, 0), (w.sales, 0, paise)], party={"customer_id": w.customer, "bills": [{"reference": "7"}]}, **more)


def test_a_voucher_the_database_refuses_is_undone_alone_and_each_item_says_what_became_of_it(world):
    another_clients = world.voucher("b", "2025-05-11", [(world.foreign, 500, 0), (world.sales, 0, 500)], number="2")
    somebody_elses_customer = _sale(world, "c", number="3")
    somebody_elses_customer["parties"][0]["customer_id"] = str(uuid.uuid4())
    good = _sale(world)
    assert world.carry(good, another_clients, somebody_elses_customer, _sale(world, "d", number="4")) == ["posted", "refused", "refused", "posted"]
    assert all(a["said"] and a["code"] for a in world.said[1:3])
    # Nothing of the refused two stands: no entry, no line, no row.
    assert [r["reference_no"] for r in world.rows("SELECT reference_no FROM journal_entries ORDER BY 1")] == ["Sales 1", "Sales 4"]
    assert world.rows("SELECT count(*) n FROM journal_lines") == [{"n": 4}]
    items = {r["id"]: (r["status"], r["created_record_type"]) for r in world.rows("SELECT id, status, created_record_type FROM tally_migration_items")}
    assert items[good["item_id"]] == ("imported", "carried_over_vouchers") and items[another_clients["item_id"]] == ("validated", None)
    # The line's own amounts, whatever a caller says of them, and no number of our own series.
    assert world.rows("SELECT debit_paise d, credit_paise c FROM carried_over_voucher_parties ORDER BY 1") == [{"d": 11800, "c": 0}] * 2
    assert world.rows("SELECT DISTINCT voucher_no, source_type, source_id FROM journal_entries") == [
        {"voucher_no": None, "source_type": "carried_over_voucher", "source_id": None}]
    assert world.rows("SELECT count(*) n FROM audit_log WHERE entity_type = 'journal_entry' AND actor_email = 'p@t.in'") == [{"n": 2}]


def test_a_voucher_is_known_by_its_own_id_and_an_entry_of_that_number_is_never_taken_for_it(world):
    assert world.carry(_sale(world)) == ["posted"]
    second = _sale(world)
    assert world.carry(second, _sale(world, printed="another"), _sale(world, "from another copy")) == ["already", "differs", "number_taken"]
    assert world.said[1]["held_paise"] == 11800 and world.said[1]["held_date"] == "2025-05-10"
    assert world.rows("SELECT count(*) n FROM journal_entries") == [{"n": 1}]
    assert world.rows(f"SELECT status, created_record_id FROM tally_migration_items WHERE id = '{second['item_id']}'") == [
        {"status": "imported", "created_record_id": None}]


def test_a_year_somebody_closed_takes_none_and_gives_none_back(world):
    assert world.carry(_sale(world), _sale(world, "last year", "2024-05-10", number="2")) == ["posted", "posted"]
    world.sql(f"UPDATE firms SET locked_financial_years = ARRAY['2024-25'] WHERE id = '{world.firm}'")
    assert world.carry(_sale(world, "z", "2024-06-01", number="9")) == ["refused"] and "2024-25 is locked" in world.said[0]["said"]
    assert "2024-25 is locked" in world.undo(*world.ids(), ok=False)
    assert world.rows("SELECT count(*) n FROM carried_over_vouchers") == [{"n": 2}]


def test_what_is_taken_back_is_on_the_edit_log_and_off_the_monthly_totals_and_one_something_names_stays(world):
    world.carry(_sale(world), _sale(world, "b", number="2"), _sale(world, "c", number="3"))
    kept = world.rows("SELECT journal_entry_id e, id FROM carried_over_vouchers WHERE source_key = 'b'")[0]
    world.sql(f"""INSERT INTO tds_challans (firm_id, client_id, financial_year, quarter, challan_no, bsr_code, payment_date, tds_paise, total_paise, journal_entry_id)
                  VALUES ('{world.firm}', '{world.client}', '2025-26', 'Q1', '1', '1234567', '2025-06-07', 100, 100, '{kept['e']}')""")
    said = world.undo(*world.ids())
    assert len(said["gone"]) == 2 and said["kept"] == {kept["id"]: ["tds_challan"]}
    assert world.rows("SELECT reference_no FROM journal_entries WHERE deleted_at IS NULL") == [{"reference_no": "Sales 2"}]
    log = world.rows("SELECT old_data, actor_email FROM audit_log WHERE action = 'delete' AND metadata->>'migration' = '944' ORDER BY old_data->>'reference_no'")
    assert [(r["old_data"]["reference_no"], len(r["old_data"]["lines"]), r["actor_email"]) for r in log] == [("Sales 1", 2, "p@t.in"), ("Sales 3", 2, "p@t.in")]
    assert world.rows("SELECT debit_paise d FROM account_period_balances WHERE debit_paise > 0") == [{"d": 11800}]
    assert world.rows("SELECT count(*) n FROM carried_over_voucher_parties") == [{"n": 1}]
    # Asked again it is only kept, and another client's id finds nothing.
    assert world.undo(*world.ids())["gone"] == [] and world.undo(str(uuid.uuid4())) == {"gone": [], "kept": {}}


def test_a_partys_opening_position_and_a_control_accounts_breakdown_read_the_vouchers(world):
    receipt = world.voucher("r", "2025-06-01", [(world.ar, 0, 5000), (world.bank, 5000, 0)], party={"customer_id": world.customer}, base="Receipt", number="9")
    receipt["voucher"]["total_paise"] = 5000
    world.carry(_sale(world), receipt)

    def opening(day: str) -> int:
        return json.loads(world.sql(f"SELECT public.party_opening_position('{world.firm}', '{world.client}', '{world.customer}', 'customer', '{day}')"))[
            "opening_balance_paise"]
    assert [opening(d) for d in ("2025-05-10", "2025-05-11", "2025-06-02")] == [70000, 81800, 76800]
    split = json.loads(world.sql(f"SELECT public.party_ledger_as_at('{world.firm}', '{world.client}', '{world.ar}', '2026-03-31')"))
    assert [(r["party_name"], int(r["debit_paise"]), int(r["credit_paise"])) for r in split["rows"]] == [("Asha", 11800, 5000)]
    assert int(split["unattributed_paise"]) == 0


def test_everything_that_can_name_an_entry_is_asked_or_is_a_documents_own_posting(pg_template):
    named = set(_psql(pg_template.name, """
        SELECT c.conrelid::regclass::text || '.' || a.attname FROM pg_constraint c JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = ANY (c.conkey)
         WHERE c.contype = 'f' AND c.confrelid IN ('public.journal_entries'::regclass, 'public.journal_lines'::regclass)
        UNION
        SELECT table_name || '.' || column_name FROM information_schema.columns JOIN information_schema.tables t USING (table_schema, table_name)
         WHERE table_schema = 'public' AND t.table_type = 'BASE TABLE' AND data_type = 'uuid' AND column_name ~ 'journal'""").splitlines())
    asked = {f"{table}.{column}" for table, body in re.findall(r"JOIN public\.(\w+) x ON (.+)", SQL) for column in re.findall(r"x\.(\w+)", body)}
    left = {n for n in named - asked if n.split(".")[0] not in OWN_POSTING | ITSELF}
    assert left == set(), "these can name a carried-over voucher's entry, and undoing the import would not see them"
    assert OWN_POSTING | ITSELF <= {n.split(".")[0] for n in named}, "an exemption for something that is not there"


def test_every_answer_has_words_and_every_type_that_moves_accounts_can_be_kept():
    assert set(re.findall(r"m\.id, '(\w+)'", SQL)) == set(tvs.IN_WORDS)
    allowed = re.search(r"CHECK \(base_type IN \(([^)]+)\)", SQL)
    assert allowed and set(re.findall(r"'([^']+)'", allowed.group(1))) == set(ACCOUNTED.values())


def test_nobody_signed_in_reaches_the_tables_or_the_functions(pg_template):
    said = _psql(pg_template.name, """
        SELECT string_agg(r || ' ' || t || ' ' || p, ', ') FROM unnest(ARRAY['anon', 'authenticated']) r, unnest(ARRAY['carried_over_vouchers', 'carried_over_voucher_parties']) t,
               unnest(ARRAY['SELECT', 'INSERT', 'UPDATE', 'DELETE']) p WHERE has_table_privilege(r, 'public.' || t, p)""")
    assert said == ""
    functions = ("carry_over_vouchers(uuid, uuid, uuid, jsonb)", "take_back_carried_over_vouchers(uuid, uuid, uuid, uuid[])", "party_ledger_as_at(uuid, uuid, uuid, date)")
    for f in functions:
        assert _psql(pg_template.name, f"SELECT has_function_privilege('authenticated', 'public.{f}', 'execute'), has_function_privilege('anon', 'public.{f}', 'execute'), "
                                       f"has_function_privilege('service_role', 'public.{f}', 'execute')") == "f|f|t", f
