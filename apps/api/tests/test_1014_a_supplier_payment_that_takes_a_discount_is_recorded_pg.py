"""A payment to a supplier that takes a discount is recorded (POST-A-979, migration 1014), over a real Postgres.

The database refused every one: it asks that what a rupee payment says is left of it is its amount less what it gave to bills, and never counted the discount
that makes up the rest. The bench is migration 1009's: the services read a copy of the real rows and the function runs in the database.
"""
from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

import pytest

from tests import test_784_a_supplier_payment_is_recorded_in_one_transaction_pg as book
from tests.test_784_a_supplier_payment_is_recorded_in_one_transaction_pg import db  # noqa: F401  (the fixture)
from tests.test_955_a_foreign_advance_is_put_against_a_later_bill_or_invoice_pg import ACTOR, live  # noqa: F401  (live is the bench)
from tests.test_1009_undoing_and_moving_a_receipt_or_a_payment_is_one_transaction_pg import _everything, _ledger, _paid, _reverse, _row, rupees  # noqa: F401

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
MIGRATION = next(p for p in MIGRATIONS.glob("1014_*.sql") if not p.name.endswith("_rollback.sql"))
ROLLBACK = next(MIGRATIONS.glob("1014_*_rollback.sql"))
BODY = "public.settle_payment_atomic__unguarded(jsonb, jsonb, jsonb, jsonb)"
pytestmark = pytest.mark.skipif(not os.environ.get("HARNESS_PG") or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")


@pytest.fixture
def bench(rupees):  # noqa: F811
    done = book._run(rupees.dsn, f"""INSERT INTO chart_of_accounts (firm_id, client_id, account_code, account_name, account_type)
                                     VALUES ('{book.FIRM}','{book.CLIENT}','4111','Discount Received','Revenue');""")
    assert done.returncode == 0, done.stderr
    return rupees


def _discount_ledger(bench) -> int:
    account = book._scalar(bench.dsn, "SELECT id FROM chart_of_accounts WHERE account_name = 'Discount Received'")
    return _ledger(bench, account)


def _pay(bench, amount, discount, to):
    from services import purchase_payment_service
    return purchase_payment_service.create_payment_core(
        book.FIRM, {"client_id": book.CLIENT, "vendor_id": book.VENDOR, "payment_date": "2026-05-05", "amount_paise": amount, "discount_paise": discount,
                    "allocations": [{"purchase_bill_id": bill, "allocated_paise": paise} for bill, paise in to.items()]}, ACTOR, bench.fresh().twin)


def test_the_bills_are_settled_the_money_leaves_and_the_rest_is_income(bench):
    before = _ledger(bench, book.AP_ACC), _ledger(bench, book.BANK_ACC)
    row = _row(bench, "purchase_payments", _pay(bench, 145_000, 5_000, {book.B_INR: 100_000, book.B_INR_2: 50_000})["id"])
    assert (row["amount_paise"], row["discount_paise"], row["unallocated_paise"]) == (145_000, 5_000, 0)
    assert _paid(bench, "payment", book.B_INR, book.B_INR_2) == [(100_000, "paid"), (50_000, "paid")]
    assert (_ledger(bench, book.AP_ACC) - before[0], _ledger(bench, book.BANK_ACC) - before[1], _discount_ledger(bench)) == (150_000, -145_000, -5_000)
    _reverse(bench, "payment", row["id"])
    assert _paid(bench, "payment", book.B_INR, book.B_INR_2) == [(0, "received"), (0, "received")]
    assert (_ledger(bench, book.AP_ACC), _ledger(bench, book.BANK_ACC)) == before and _discount_ledger(bench) == 0


def test_before_this_migration_every_such_payment_was_refused_and_nothing_was_written(bench):
    assert book._file(bench.dsn, ROLLBACK).returncode == 0
    then = _everything(bench)
    with pytest.raises(Exception, match="the payment says 0 paise are left of it and -3000 are"):
        _pay(bench, 97_000, 3_000, {book.B_INR: 100_000})
    assert _everything(bench) == then
    assert book._file(bench.dsn, MIGRATION).returncode == 0
    assert _pay(bench, 97_000, 3_000, {book.B_INR: 100_000})["discount_paise"] == 3_000


@pytest.mark.parametrize("paid, discount, allocated, says_is_left, words", [
    (97_000, 3_000, 99_000, 0, "0 paise are left of it and 1000 are"),              # the figure does not add up
    (97_000, 3_000, 99_000, 1_000, "a discount received is taken on rupee bills it settles in full"),
    (97_000, 0, 90_000, 0, "0 paise are left of it and 7000 are"),                  # with no discount, the check that was there
    (97_000, 0, 90_000, 7_000, None)])
def test_the_function_itself_asks_that_the_figures_add_up(bench, paid, discount, allocated, says_is_left, words):
    asked = book._rupee("VP-1014", paid, [book._alloc(book.B_INR, allocated)], extra={"discount_paise": discount, "unallocated_paise": says_is_left})
    asked["lines"][0]["debit_paise"] = paid + discount
    if discount:
        account = book._scalar(bench.dsn, "SELECT id FROM chart_of_accounts WHERE account_name = 'Discount Received'")
        asked["lines"].append({**asked["lines"][1], "account_id": account, "credit_paise": discount, "narration": "Discount received"})
    then = _everything(bench)
    done = book._settle(bench.dsn, asked)
    if words is None:
        assert done.returncode == 0, done.stderr
    else:
        assert done.returncode != 0 and words in done.stderr and _everything(bench) == then, done.stderr


def test_the_two_files_run_twice_and_leave_who_may_call_it_as_it_was(bench):
    may = f"SELECT string_agg(r || has_function_privilege(r, '{BODY}', 'EXECUTE')::text, ' ' ORDER BY r) FROM unnest(ARRAY['anon','authenticated','service_role']) r"
    before = book._scalar(bench.dsn, may)
    for path in (ROLLBACK, ROLLBACK, MIGRATION, MIGRATION):
        assert book._file(bench.dsn, path).returncode == 0, path.name
        assert book._scalar(bench.dsn, may) == before == "anonfalse authenticatedfalse service_roletrue"


def _body(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    start = text.index("CREATE OR REPLACE FUNCTION public.settle_payment_atomic__unguarded(")
    return text[start:text.index("\n$$;\n", start)].splitlines()


def test_only_the_check_that_counts_the_discount_differs_from_the_function_it_replaces():
    """A replacement restates the whole function, so what it does not mean to change is held to the last migration that defined it."""
    import difflib
    defined = [p for p in MIGRATIONS.glob("[0-9]*.sql") if not p.name.endswith("_rollback.sql") and int(p.name.split("_")[0]) < 1014
               and re.search(r"CREATE OR REPLACE FUNCTION public\.settle_payment_atomic__unguarded\(", p.read_text(encoding="utf-8"))]
    ancestor = max(defined, key=lambda p: int(p.name.split("_")[0]))
    changed = [line for line in difflib.ndiff(_body(ancestor), _body(MIGRATION)) if line[:2] in ("- ", "+ ")]
    assert changed and all("discount" in line or "left of it" in line or "gave to bills" in line or "carried at" in line or "caller's figure" in line
                           or "unallocated_paise" in line or "advance nobody paid" in line or line[2:].strip() == "END IF;" for line in changed), "\n".join(changed)
    assert _body(ROLLBACK) == _body(ancestor)
