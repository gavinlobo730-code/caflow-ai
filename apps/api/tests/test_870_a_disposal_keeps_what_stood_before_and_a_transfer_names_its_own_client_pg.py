"""Migration 870 on real PostgreSQL (POST-A-773 and POST-B-221): what an asset stood at before a sale, and the transfers that owe an invoice.

WHAT IS PROVEN HERE
    * what stood before a sale is an object and is held only beside a sale, so an asset that is not sold can never carry one;
    * a transfer's record is of one movement of its own client, out of its own godown, of its own item, between two registrations, and its
      invoice is that client's; one record a movement; an invoice says which way its value was reached, by a word Rule 28 gives;
    * a draft that is deleted leaves the transfer owing one again, and the way it was reached is kept;
    * no signed-in session reads or writes the records, and the migration runs twice, rolls back twice and applies again.

Runs only when HARNESS_PG is set and psql is on PATH, like every *_pg test.
"""
from __future__ import annotations

import uuid

import pytest

from tests.test_591_an_assets_place_and_keeper_have_a_dated_history_pg import (  # noqa: F401  (dsn is the fixture)
    API_ROOT, CLIENT_A, CLIENT_B, FIRM, FOREIGN, OTHER_FIRM, PEOPLE, _ok, _psql, _refused_as, _run, _val, dsn, pytestmark)

MIGRATION = next(p for p in API_ROOT.glob("migrations/870_*.sql") if "rollback" not in p.name)
ROLLBACK = next(API_ROOT.glob("migrations/870_*_rollback.sql"))
T = "public.stock_transfer_supplies"
ITEM, B_ITEM, MH, KA, B_GODOWN, OUT, OUT_2, B_OUT, INVOICE, B_INVOICE, ASSET, BUYER, B_BUYER = (
    f"87000000-0000-0000-0000-0000000000{n:02d}" for n in range(1, 14))
MAIN, OTHER = "27AAPFU0939F1ZV", "29AAPFU0939F1ZR"


@pytest.fixture
def books(dsn):  # noqa: F811
    _ok(dsn, "SET session_replication_role = replica; " + f"""
        INSERT INTO service_catalogue (id, firm_id, client_id, name, kind, unit) VALUES
            ('{ITEM}', '{FIRM}', '{CLIENT_A}', 'Saree 870', 'good', 'PCS'), ('{B_ITEM}', '{FIRM}', '{CLIENT_B}', 'Saree 870', 'good', 'PCS');
        INSERT INTO godowns (id, firm_id, client_id, name, gstin) VALUES ('{MH}', '{FIRM}', '{CLIENT_A}', 'Bhiwandi 870', '{MAIN}'),
            ('{KA}', '{FIRM}', '{CLIENT_A}', 'Hosur 870', '{OTHER}'), ('{B_GODOWN}', '{FIRM}', '{CLIENT_B}', 'Pune 870', '{OTHER}');
        INSERT INTO inventory_stock_ledger (id, firm_id, client_id, service_catalogue_id, godown_id, movement_date, movement_type, quantity_delta,
            unit_cost_paise, value_delta_paise, running_qty_units, running_avg_cost_paise, running_value_paise) VALUES
            ('{OUT}', '{FIRM}', '{CLIENT_A}', '{ITEM}', '{MH}', '2026-11-05', 'transfer', -10, 100, -1000, 0, 0, 0),
            ('{OUT_2}', '{FIRM}', '{CLIENT_A}', '{ITEM}', '{MH}', '2026-11-06', 'transfer', -1, 100, -100, 0, 0, 0),
            ('{B_OUT}', '{FIRM}', '{CLIENT_B}', '{B_ITEM}', '{B_GODOWN}', '2026-11-05', 'transfer', -10, 100, -1000, 0, 0, 0);
        INSERT INTO customers (id, firm_id, client_id, name) VALUES ('{BUYER}', '{FIRM}', '{CLIENT_A}', 'Own 870'), ('{B_BUYER}', '{FIRM}', '{CLIENT_B}', 'Own 870');
        INSERT INTO client_sales_invoices (id, firm_id, client_id, customer_id, invoice_no, invoice_date, status) VALUES
            ('{INVOICE}', '{FIRM}', '{CLIENT_A}', '{BUYER}', 'T-870', '2026-11-05', 'draft'),
            ('{B_INVOICE}', '{FIRM}', '{CLIENT_B}', '{B_BUYER}', 'T-870', '2026-11-05', 'draft');
        INSERT INTO fixed_assets (id, firm_id, client_id, asset_name, asset_category, purchase_date, purchase_cost_paise)
            VALUES ('{ASSET}', '{FIRM}', '{CLIENT_A}', 'Lathe 870', 'Plant & Machinery', '2025-04-01', 100000);""")
    return dsn


def _keep(dsn, **over):  # noqa: F811
    row = {"firm_id": FIRM, "client_id": CLIENT_A, "movement_id": OUT, "service_catalogue_id": ITEM, "from_godown_id": MH, "to_godown_id": KA,
           "from_gstin": MAIN, "to_gstin": OTHER, "movement_date": "2026-11-05", "quantity": 10, "cost_paise": 1000, "created_by": PEOPLE["partner"][0], **over}
    said = ", ".join("NULL" if v is None else f"'{v}'" for v in row.values())
    return _psql(dsn, f"INSERT INTO {T} ({', '.join(row)}) VALUES ({said});")


def test_a_transfer_is_one_movement_of_its_own_client_between_two_registrations(books):
    assert _keep(books).returncode == 0
    again = _keep(books)
    assert again.returncode != 0 and "stock_transfer_supplies_one_a_movement" in again.stderr
    second = {"movement_id": OUT_2}
    for over, words in (({"movement_id": B_OUT}, "not this client's"), ({"movement_id": str(uuid.uuid4())}, "not this client's"),
                        ({**second, "service_catalogue_id": B_ITEM}, "not this item"), ({**second, "from_godown_id": KA, "to_godown_id": MH}, "leaving this godown"),
                        ({**second, "to_godown_id": B_GODOWN}, "Both godowns"), ({**second, "to_godown_id": MH}, "two different ones"),
                        ({**second, "to_gstin": MAIN}, "stock_transfer_supplies_two_registrations"), ({**second, "quantity": 0}, "moves_something"),
                        ({**second, "client_id": FOREIGN}, "client"), ({**second, "created_by": PEOPLE["other_firm"][0]}, "another firm"),
                        ({**second, "sales_invoice_id": B_INVOICE, "value_basis": "declared"}, "The invoice is not this client's"),
                        ({**second, "sales_invoice_id": INVOICE}, "an_invoice_says_its_basis"), ({**second, "value_basis": "best"}, "basis_is_known")):
        said = _keep(books, **over)
        assert said.returncode != 0 and words in said.stderr, (over, said.stderr)
    for word in ("declared", "open_market", "like_kind", "ninety_percent", "cost_110", "residual"):
        _ok(books, f"UPDATE {T} SET value_basis = '{word}', sales_invoice_id = '{INVOICE}' WHERE movement_id = '{OUT}'")


def test_a_draft_that_is_deleted_leaves_the_transfer_owing_one(books):
    _ok(books, f"DELETE FROM {T}")
    assert _keep(books, sales_invoice_id=INVOICE, value_basis="cost_110").returncode == 0
    _ok(books, f"DELETE FROM client_sales_invoices WHERE id = '{INVOICE}'")
    assert _val(books, f"SELECT coalesce(sales_invoice_id::text, 'none') || ' ' || value_basis FROM {T}") == "none cost_110"


def test_what_stood_before_is_held_only_beside_a_sale(books):
    kept = "'{\"notes\": null}'::jsonb"
    loose = _psql(books, f"UPDATE fixed_assets SET before_disposal = {kept} WHERE id = '{ASSET}'")
    assert loose.returncode != 0 and "fixed_assets_before_disposal_is_beside_a_sale" in loose.stderr
    _ok(books, f"UPDATE fixed_assets SET is_disposed = true, disposal_date = '2026-11-05', before_disposal = {kept} WHERE id = '{ASSET}'")
    for sql in ("is_disposed = false, disposal_date = NULL", "before_disposal = '[]'::jsonb"):
        said = _psql(books, f"UPDATE fixed_assets SET {sql} WHERE id = '{ASSET}'")
        assert said.returncode != 0 and "beside_a_sale" in said.stderr, sql
    _ok(books, f"UPDATE fixed_assets SET is_disposed = false, disposal_date = NULL, before_disposal = NULL WHERE id = '{ASSET}'")


def test_every_column_a_taken_back_sale_writes_is_a_column(books):
    """The service writes these by name from its own tuples, where the column scan cannot read them."""
    from services.fixed_asset_disposal_undo import NOT_SOLD, REGISTER
    names = ", ".join((*NOT_SOLD, *REGISTER, "notes"))
    _ok(books, f"SELECT {names} FROM fixed_assets LIMIT 0")


def test_no_signed_in_session_reaches_the_records_and_the_migration_goes_both_ways(books):
    _keep(books)
    for who in ("partner", "manager_a", "manager_none", "other_firm", "stranger"):
        assert _refused_as(books, who, f"SELECT id FROM {T};") and _refused_as(books, who, f"DELETE FROM {T};"), who
    assert _val(books, f"SELECT string_agg(replace(polname, 'stock_transfer_supplies_', ''), ' ' ORDER BY polname) FROM pg_policy "
                       f"WHERE polrelid = '{T}'::regclass AND NOT polpermissive") == "assignment_scope internal_partner_only ro_delete ro_insert ro_update"
    _run(books, MIGRATION)
    for _ in range(2):
        _run(books, ROLLBACK)
        assert _val(books, f"SELECT to_regclass('{T}') IS NULL AND to_regprocedure('public.stock_transfer_supply_is_one_clients()') IS NULL AND NOT EXISTS "
                           "(SELECT 1 FROM information_schema.columns WHERE table_name = 'fixed_assets' AND column_name = 'before_disposal')") == "t"
    _run(books, MIGRATION)
    assert _val(books, f"SELECT count(*) FROM {T}") == "0"
