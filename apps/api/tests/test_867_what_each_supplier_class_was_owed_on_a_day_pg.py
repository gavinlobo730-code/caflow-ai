"""Migration 867 on real PostgreSQL (POST-A-595): what a client's bills were still owed at the end of a day, by the supplier's MSMED class.

WHAT IS PROVEN HERE
    * a bill's balance on an earlier day is today's with every later movement taken out again, for each way a bill is settled or added to:
      a payment against one bill, one across several, a foreign payment that relieved the bill at its booked rate, a payment since reversed,
      a debit note, a supplier's credit note and a supplier's credit applied;
    * a bill settled beyond its amount counts nil and never takes another's down, a draft, a cancelled or a deleted bill is not counted, and
      neither is one dated after the day;
    * the three classes, with the count of suppliers whose class nobody recorded and who are still owed something;
    * only the firm and client asked for, one read for several days, and no signed-in session may call it;
    * the mapping check takes the three captions and refuses a word that is not one, and the migration runs twice and rolls back.

Runs only when HARNESS_PG is set and psql is on PATH, like every *_pg test.
"""
from __future__ import annotations

import json
import subprocess
import uuid

import pytest

from tests.test_591_an_assets_place_and_keeper_have_a_dated_history_pg import (  # noqa: F401  (dsn is the fixture)
    API_ROOT, CLIENT_A, CLIENT_B, FIRM, FOREIGN, OTHER_FIRM, _ok, _psql, _refused_as, _run, _val, dsn, pytestmark)

MIGRATION = next(p for p in API_ROOT.glob("migrations/867_*.sql") if "rollback" not in p.name)
ROLLBACK = next(API_ROOT.glob("migrations/867_*_rollback.sql"))
FN = "public.trade_payables_by_supplier_class(uuid, uuid, date[])"
END, BEFORE = "2026-03-31", "2025-03-31"
NIL = {"msme_paise": 0, "others_paise": 0, "unclassified_paise": 0, "unclassified_suppliers": 0}


class Books:
    """One client's suppliers, bills and the dated movements against them, written the way the product's own doors leave them."""

    def __init__(self, dsn, firm=FIRM, client=CLIENT_A):  # noqa: F811
        self.dsn, self.firm, self.client = dsn, firm, client

    def _insert(self, table: str, **cols) -> str:
        row = {"id": str(uuid.uuid4()), **cols}
        values = ", ".join("NULL" if v is None else (str(v) if isinstance(v, (int, bool)) else f"'{v}'") for v in row.values())
        # The rows stand as a year's history would, so the doors' own guards (open period, posting functions) are not what is on trial.
        _ok(self.dsn, f"SET session_replication_role = replica; INSERT INTO public.{table} ({', '.join(row)}) VALUES ({values});")
        return row["id"]

    def _mine(self, table: str, **cols) -> str:
        return self._insert(table, firm_id=self.firm, client_id=self.client, **cols)

    def supplier(self, msme=None) -> str:
        return self._mine("vendors", name=f"Supplier {uuid.uuid4().hex[:6]}", msme_status=msme)

    def bill(self, supplier: str, amount: int, on="2025-06-10", *, paid=0, debited=0, added=0, status="received", deleted_at=None) -> str:
        return self._mine("purchase_bills", vendor_id=supplier, bill_no=uuid.uuid4().hex[:10], bill_date=on, total_paise=amount,
                          net_payable_paise=amount, paid_paise=paid, debited_paise=debited, credit_note_paise=added, status=status,
                          deleted_at=deleted_at)

    def payment(self, supplier: str, on: str, amount: int, *, bill=None, against=(), reversed_on=None) -> str:
        entry = self._mine("journal_entries", entry_date=on, reference_no=uuid.uuid4().hex[:12], narration="Payment", entry_type="Payment", is_posted=True)
        pid = self._mine("purchase_payments", vendor_id=supplier, payment_no=uuid.uuid4().hex[:10], payment_date=on, amount_paise=amount,
                         purchase_bill_id=bill, journal_entry_id=entry, is_reversed=reversed_on is not None)
        for bill_id, part in against:
            self._insert("purchase_payment_allocations", purchase_payment_id=pid, purchase_bill_id=bill_id, allocated_paise=part,
                         is_voided=reversed_on is not None)
        if reversed_on:
            self._mine("journal_entries", entry_date=reversed_on, reference_no=uuid.uuid4().hex[:12], narration="Payment", entry_type="Payment", is_posted=True, reversal_of=entry)
        return pid

    def owed(self, *days: str) -> dict:
        asked = ", ".join(f"'{d}'" for d in days)
        return json.loads(_val(self.dsn, f"SELECT public.trade_payables_by_supplier_class('{self.firm}', '{self.client}', ARRAY[{asked}]::date[])"))


@pytest.fixture()
def books(dsn):  # noqa: F811
    return Books(dsn)


def test_each_class_is_its_own_sum_and_an_unrecorded_one_is_counted_by_supplier(books):
    for cls, amount in (("micro", 100), ("small", 20), ("medium", 3000), ("not_registered", 400)):
        books.bill(books.supplier(cls), amount)
    unknown = books.supplier()
    books.bill(unknown, 7), books.bill(unknown, 8)
    books.bill(books.supplier(), 5, paid=5)          # settled, so its unrecorded class stops nothing
    assert books.owed(END)[END] == {"msme_paise": 120, "others_paise": 3400, "unclassified_paise": 15, "unclassified_suppliers": 1}


def test_a_day_is_answered_as_it_stood_and_not_as_it_stands_now(books):
    small = books.supplier("small")
    bill = books.bill(small, 1000, "2025-02-01", paid=700)
    books.payment(small, "2025-03-20", 200, bill=bill)
    books.payment(small, "2025-08-01", 500, against=((bill, 500),))
    assert {d: r["msme_paise"] for d, r in books.owed(BEFORE, "2025-01-31", END).items()} == {"2025-01-31": 0, BEFORE: 800, END: 300}


def test_a_payment_on_the_day_itself_is_off_and_one_the_day_after_is_not(books):
    small = books.supplier("small")
    bill = books.bill(small, 1000, paid=300)
    books.payment(small, END, 100, bill=bill)
    books.payment(small, "2026-04-01", 200, bill=bill)
    assert books.owed(END)[END]["msme_paise"] == 900


def test_a_payment_since_reversed_was_off_the_bill_until_the_day_it_came_back(books):
    small = books.supplier("small")
    for shape in ("one", "several"):
        bill = books.bill(small, 1000, "2025-02-01")
        books.payment(small, "2025-03-01", 400, reversed_on="2025-05-01", **({"bill": bill} if shape == "one" else {"against": ((bill, 400),)}))
    out = books.owed("2025-02-28", BEFORE, "2025-05-01", END)
    assert [out[d]["msme_paise"] for d in ("2025-02-28", BEFORE, "2025-05-01", END)] == [2000, 1200, 2000, 2000]


def test_a_foreign_payment_relieved_the_bill_at_the_rate_it_was_booked_at(books):
    small = books.supplier("small")
    bill = books.bill(small, 1000, paid=1000)          # booked at 1,000, paid 1,050 after the year: a loss of 50 beside the payable
    pid = books.payment(small, "2026-05-01", 1050, bill=bill)
    books._mine("fx_adjustments", kind="realized", document_type="purchase_payment", document_id=pid, currency="USD", base_delta_paise=-50)
    assert books.owed(END)[END]["msme_paise"] == 1000


def test_notes_and_a_suppliers_credit_move_the_bill_on_their_own_dates(books):
    small = books.supplier("small")
    bill = books.bill(small, 1000, "2025-02-01", debited=300, added=70, paid=50)
    debit = books._mine("debit_notes", vendor_id=small, debit_note_no="D1", debit_note_date="2025-04-10", status="issued", total_paise=300)
    books._insert("debit_note_allocations", firm_id=FIRM, debit_note_id=debit, purchase_bill_id=bill, allocated_paise=300)
    credit = books._mine("purchase_credit_notes", vendor_id=small, credit_note_no="C1", credit_note_date="2025-05-10", status="issued", total_paise=70)
    books._insert("purchase_credit_note_allocations", firm_id=FIRM, credit_note_id=credit, purchase_bill_id=bill, allocated_paise=70)
    # 20:00 UTC on 31 March 2026 is 1 April in India, so the year end does not have it yet.
    books._mine("party_credit_ledger", party_type="vendor", party_id=small, amount_paise=-50, kind="application",
                applied_to_type="purchase_bill", applied_to_id=bill, created_at="2026-03-31 20:00:00+00")
    out = books.owed(BEFORE, "2025-04-10", "2025-05-10", END, "2026-04-01")
    assert [out[d]["msme_paise"] for d in (BEFORE, "2025-04-10", "2025-05-10", END, "2026-04-01")] == [1000, 700, 770, 770, 720]


def test_what_is_not_a_payable_is_not_counted(books):
    small = books.supplier("small")
    books.bill(small, 500)
    books.bill(small, 100, paid=400)                   # settled beyond its amount: an advance, never minus 300 against the other bill
    books.bill(small, 900, status="draft"), books.bill(small, 900, status="cancelled")
    books.bill(small, 900, deleted_at="2025-07-01T00:00:00Z"), books.bill(small, 900, "2026-04-01")
    assert books.owed(END)[END]["msme_paise"] == 500


def test_another_client_and_another_firm_are_not_in_the_answer(dsn, books):  # noqa: F811
    for other in (Books(dsn, FIRM, CLIENT_B), Books(dsn, OTHER_FIRM, FOREIGN)):
        other.bill(other.supplier("small"), 999)
    assert books.owed(END, BEFORE) == {END: NIL, BEFORE: NIL}
    assert Books(dsn, FIRM, FOREIGN).owed(END) == {END: NIL}, "a firm asking for another firm's client"


def test_no_signed_in_session_may_call_it(dsn):  # noqa: F811
    for who in ("partner", "manager_a"):
        assert _refused_as(dsn, who, f"SELECT public.trade_payables_by_supplier_class('{FIRM}', '{CLIENT_A}', ARRAY['{END}']::date[]);")
    assert _val(dsn, f"SELECT has_function_privilege('service_role', '{FN}', 'EXECUTE')") == "t"
    assert _val(dsn, f"SELECT prosecdef FROM pg_proc WHERE oid = '{FN}'::regprocedure") == "f"


NEW = ("Money received against share warrants", "Share application money pending allotment", "Intangible assets under development")


def _account(dsn, mapping: str) -> subprocess.CompletedProcess:  # noqa: F811
    code = uuid.uuid4().hex[:8]
    return _psql(dsn, "INSERT INTO public.chart_of_accounts (firm_id, client_id, account_code, account_name, account_type, schedule_iii_mapping) "
                      f"VALUES ('{FIRM}', '{CLIENT_A}', '{code}', 'An account {code}', 'Equity', '{mapping}');")


def test_the_mapping_check_takes_the_three_captions_and_the_migration_runs_twice_and_rolls_back(dsn):  # noqa: F811
    for caption in NEW:
        r = _account(dsn, caption)
        assert r.returncode == 0, r.stderr
    assert _account(dsn, "Share money").returncode != 0
    _run(dsn, MIGRATION)
    _run(dsn, ROLLBACK)
    assert _val(dsn, f"SELECT to_regprocedure('{FN}') IS NULL") == "t"
    assert _account(dsn, NEW[0]).returncode != 0 and _account(dsn, "Share capital").returncode == 0
    _run(dsn, MIGRATION)
    assert _account(dsn, NEW[0]).returncode == 0
