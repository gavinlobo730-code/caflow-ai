"""A client's stock items come in from Tally with their unit, HSN code and rate, and what was on hand when the books began (POST-C-157; 27-12-2026).

The importer had no word for a stock item, so a trader moved over had an empty catalogue and no stock. The file is laid out as Tally's own export of
its sample company is; every name in it is made up. The parse, the import and the undo are the real routes over an in-memory database."""
from __future__ import annotations

import pytest

import services.inventory_service as inv
import services.catalogue_usage as cu
import services.tally_stock_service as tss
from tests.e2e_harness import trial_balance
from tests.test_what_a_party_owed_and_its_unpaid_bills_come_in_from_tally import (  # noqa: F401
    CLIENT, FIRM, PARTNER, _job, _run, _stands, svc, tm, tos, world)

STOCK = ["stock_items"]


def _gst(central, state, integrated, code="", taxability="Taxable", since="20240401"):
    heads = (("CGST", central), ("SGST/UTGST", state), ("IGST", integrated))
    rates = "".join(f"<RATEDETAILS.LIST><GSTRATEDUTYHEAD>{h}</GSTRATEDUTYHEAD><GSTRATE> {r}</GSTRATE></RATEDETAILS.LIST>" for h, r in heads)
    return (f"<GSTDETAILS.LIST><APPLICABLEFROM>{since}</APPLICABLEFROM><TAXABILITY>{taxability}</TAXABILITY><STATEWISEDETAILS.LIST>{rates}</STATEWISEDETAILS.LIST>"
            f"</GSTDETAILS.LIST>" + (f"<HSNDETAILS.LIST><APPLICABLEFROM>{since}</APPLICABLEFROM><HSNCODE>{code}</HSNCODE></HSNDETAILS.LIST>" if code else ""))


def _at(godown, qty, value):
    return (f"<BATCHALLOCATIONS.LIST><GODOWNNAME>{godown}</GODOWNNAME><BATCHNAME>Primary Batch</BATCHNAME><OPENINGBALANCE> {qty}</OPENINGBALANCE>"
            f"<OPENINGVALUE>{value}</OPENINGVALUE></BATCHALLOCATIONS.LIST>")


def _item(name, unit="nos", qty="", value="", more="", supply="Goods"):
    return (f'<TALLYMESSAGE><STOCKITEM NAME="{name}"><GSTTYPEOFSUPPLY>{supply}</GSTTYPEOFSUPPLY><BASEUNITS>{unit}</BASEUNITS>'
            f"<OPENINGBALANCE> {qty}</OPENINGBALANCE><OPENINGVALUE>{value}</OPENINGVALUE>{more}</STOCKITEM></TALLYMESSAGE>")


FILE = "<ENVELOPE><BODY><DATA>" + "".join([
    # The unit is written after an item that uses it, as Tally may.
    _item("Brass Hinge", qty="200 nos", value="-4000.00", more=_gst("9", "9", "18", "8302") + _at("Main Location", "200 nos", "-4000.00")),
    '<TALLYMESSAGE><UNIT NAME="nos"><NAME>nos</NAME><REPORTINGUQCDETAILS.LIST><REPORTINGUQCNAME>NOS-NUMBERS</REPORTINGUQCNAME></REPORTINGUQCDETAILS.LIST></UNIT></TALLYMESSAGE>',
    '<TALLYMESSAGE><UNIT NAME="Coil"><NAME>Coil</NAME></UNIT></TALLYMESSAGE>',
    _item("Steel Wire", unit="Coil", qty="12.5 Coil", value="-31250.00",
          more=_gst("2.50", "2.50", "") + _at("Main Location", "10 Coil", "-25000.00") + _at("Shed 2", "2.5 Coil", "-6250.00")),
    _item("Oversold Lamp", qty="-4 nos", value="1200.00", more=_gst("9", "9", "18", "9405")),
    _item("Free Sample", qty="5 nos", value=""),
    _item("Plain Box"),
    _item("Fitting Charge", unit="&#4; Not Applicable", supply="Services", more=_gst("0", "0", "0", taxability="Exempt")),
]) + "</DATA></BODY></ENVELOPE>"


@pytest.fixture
def shop(world, monkeypatch):  # noqa: F811
    monkeypatch.setattr(inv, "ledger_writer", lambda _db: world)
    monkeypatch.setattr(tss, "ledger_writer", lambda _db: world)
    world.seed("chart_of_accounts", {"id": "stock", "firm_id": FIRM, "client_id": CLIENT, "account_name": "Inventory", "system_account_key": "inventory",
                                     "is_active": True})
    world.seed("firm_hsn_library", {"id": "h1", "firm_id": FIRM, "hsn_code": "8302", "description": "Fittings", "is_active": True})
    return world


def _items(db):
    return {r["name"]: r for r in db.rows("service_catalogue")}


def _opening(db):
    names = {r["id"]: r["name"] for r in db.rows("service_catalogue")}
    return {names[r["service_catalogue_id"]]: (float(r["quantity_delta"]), r["value_delta_paise"]) for r in db.rows("inventory_stock_ledger")}


def test_each_item_comes_in_as_tally_holds_it_and_the_ledger_takes_the_value_once(shop):
    _job(shop, types=STOCK, xml=FILE)
    job = _run(shop)
    assert (job["status"], job["failed_items"], job["imported_items"]) == ("completed", 0, 6), svc.run_message(job)
    got = {n: (r["kind"], r["unit"], r["hsn_sac"], r["gst_rate_bps"]) for n, r in _items(shop).items()}
    assert got == {"Brass Hinge": ("good", "NOS", "8302", 1800), "Steel Wire": ("good", "COIL", None, 500), "Oversold Lamp": ("good", "NOS", None, 1800),
                   "Free Sample": ("good", "NOS", None, None), "Plain Box": ("good", "NOS", None, None), "Fitting Charge": ("service", None, None, 0)}
    assert _opening(shop) == {"Brass Hinge": (200.0, 400_000), "Steel Wire": (12.5, 3_125_000)}
    entry, = shop.rows("journal_entries")
    assert (entry["entry_date"], entry["source_type"], entry["created_by"]) == ("2025-04-01", "InventoryOpening", "u1")
    assert _stands(shop, "inventory") == 3_525_000, "the control account is the stock register's own total"
    sheet = trial_balance(shop, FIRM, CLIENT)
    assert sheet["total_debit_paise"] == sheet["total_credit_paise"]


def test_what_could_not_come_in_is_said_item_by_item(shop):
    _job(shop, types=STOCK, xml=FILE)
    said = svc.run_message(_run(shop))
    assert "2 items came in without opening stock. Free Sample: Tally puts no cost on its 5 nos, Oversold Lamp: Tally shows -4 nos: more had been sold than bought." in said
    assert "The HSN code was left off Oversold Lamp (9405): it is not in your firm's HSN/SAC library" in said
    assert "The unit is not one GST knows on Steel Wire (COIL)" in said
    assert "one quantity with no godown on it: Steel Wire (Main Location 10 Coil, Shed 2 2.5 Coil)" in said


def test_running_the_same_file_again_adds_nothing_and_undoing_that_run_takes_nothing(shop):
    _job(shop, types=STOCK, xml=FILE)
    _run(shop)
    _job(shop, types=STOCK, xml=FILE, job="job-2")
    again = _run(shop, "job-2")
    assert again["failed_items"] == 0 and len(shop.rows("service_catalogue")) == 6 and len(shop.rows("journal_entries")) == 1
    tm.rollback_import("job-2", current_user=PARTNER)
    assert len(shop.rows("service_catalogue")) == 6 and _stands(shop, "inventory") == 3_525_000


def test_an_item_already_in_the_catalogue_is_left_as_it_is_and_the_difference_said(shop):
    shop.seed("service_catalogue", {"id": "mine", "firm_id": FIRM, "client_id": CLIENT, "name": "BRASS  hinge", "kind": "good", "is_active": True})
    _job(shop, types=STOCK, xml=FILE)
    job = _run(shop)
    failed = [i["error_message"] for i in shop.rows("tally_migration_items") if i["status"] == "failed"]
    assert failed == ["Brass Hinge is already in this client's catalogue with no opening stock, and the file says 200 worth ₹4,000.00. It was left as it is."]
    assert job["imported_items"] == 5 and "Brass Hinge" not in _items(shop)


def test_where_the_opening_day_is_shut_the_items_come_in_and_their_stock_does_not(shop, monkeypatch):
    monkeypatch.setattr(tss, "why_the_day_is_shut", lambda *_a: "This client's year-end for 2025-26 is finalised.")
    _job(shop, types=STOCK, xml=FILE)
    said = svc.run_message(_run(shop))
    assert len(shop.rows("service_catalogue")) == 6 and not shop.rows("inventory_stock_ledger") and not shop.rows("journal_entries")
    assert "No opening stock was brought in for Brass Hinge, Steel Wire. This client's year-end for 2025-26 is finalised." in said


def test_a_value_the_ledger_did_not_take_is_said(shop):
    shop.rows("chart_of_accounts").remove(next(a for a in shop.rows("chart_of_accounts") if a["account_name"] == "Opening Balance Equity"))
    _job(shop, types=STOCK, xml=FILE)
    said = svc.run_message(_run(shop))
    assert len(shop.rows("inventory_stock_ledger")) == 2 and "₹35,250.00, was not posted to the ledger" in said


def test_undoing_takes_back_the_items_their_stock_and_its_value(shop):
    _job(shop, types=STOCK, xml=FILE)
    _run(shop)
    out = tm.rollback_import("job-1", current_user=PARTNER)["data"]
    assert out == {"rolled_back": True, "records_deleted": 6, "records_kept": 0}
    assert not shop.rows("service_catalogue") and _stands(shop, "inventory") == 0


def test_undoing_keeps_an_item_that_was_sold_since_with_its_stock_and_its_value(shop):
    _job(shop, types=STOCK, xml=FILE)
    _run(shop)
    hinge = _items(shop)["Brass Hinge"]
    shop.seed("client_sales_invoices", {"id": "inv", "firm_id": FIRM, "client_id": CLIENT, "status": "issued"})
    shop.seed("client_sales_invoice_lines", {"id": "ln", "sales_invoice_id": "inv", "service_catalogue_id": hinge["id"]})
    out = tm.rollback_import("job-1", current_user=PARTNER)["data"]
    assert out["rolled_back"] is False and out["records_deleted"] == 5 and "Brass Hinge (a sales invoice)" in out["message"]
    assert list(_items(shop)) == ["Brass Hinge"] and _stands(shop, "inventory") == 400_000
    row = next(r for r in shop.rows("inventory_stock_ledger") if r["service_catalogue_id"] == hinge["id"])
    assert row["journal_entry_id"] == shop.rows("journal_entries")[-1]["id"], "what stays is named to the entry that carries it now"


def test_an_item_with_only_its_own_opening_row_is_unused_for_an_undo_and_used_for_a_delete(shop):
    _job(shop, types=STOCK, xml=FILE)
    _run(shop)
    hinge = _items(shop)["Brass Hinge"]["id"]
    assert cu.what_uses_items(shop, FIRM, [hinge]) == {hinge: [cu.LEDGER]}
    assert cu.what_uses_items(shop, FIRM, [hinge], opening_row_counts=False) == {hinge: []}
    shop.seed("inventory_stock_ledger", {"id": "m2", "firm_id": FIRM, "service_catalogue_id": hinge, "movement_type": "adjustment"})
    assert cu.what_uses_items(shop, FIRM, [hinge], opening_row_counts=False) == {hinge: [cu.LEDGER]}
    assert cu.what_uses_items(shop, "another-firm", [hinge]) == {hinge: []}, "nothing of another firm is read"


def test_the_recipes_are_asked_with_the_apis_own_client(shop, monkeypatch):
    """No signed-in session may read the two recipe tables (migration 812), so asked as the person the database refuses, and every permanent delete of an item
    and every undone import with it. Found undoing a real import on a real database."""
    class AsThePerson:
        def table(self, name):
            assert name not in ("bills_of_materials", "bill_of_materials_components"), f"{name} was read as the signed-in person"
            return shop.table(name)
    monkeypatch.setattr(cu, "privileged_for", lambda _db: shop)
    shop.seed("bills_of_materials", {"id": "b1", "firm_id": FIRM, "finished_item_id": "i1"})
    shop.seed("bill_of_materials_components", {"id": "c1", "firm_id": FIRM, "component_item_id": "i2"})
    assert cu.what_uses_items(AsThePerson(), FIRM, ["i1", "i2", "i3"]) == {"i1": ["a recipe (bill of materials)"], "i2": ["a recipe (bill of materials)"], "i3": []}


def test_an_item_with_stock_is_deleted_by_the_apis_own_client(shop, monkeypatch):
    """The database refuses a signed-in session the delete of an item that has stock (migration 543), so an undo made as the person stopped at the first one."""
    class AsThePerson:
        def table(self, name):
            q = shop.table(name)
            if name == "service_catalogue":
                q.delete = lambda: pytest.fail("an item was deleted as the signed-in person")
            return q

        def rpc(self, *a, **k):
            return shop.rpc(*a, **k)
    _job(shop, types=STOCK, xml=FILE)
    _run(shop)
    monkeypatch.setattr(tss, "privileged_for", lambda _db: shop)
    done, kept = tss.undo_stock(AsThePerson(), firm_id=FIRM, client_id=CLIENT, user_id="u1", items=[
        {"id": n, "created_record_id": r["id"]} for n, r in _items(shop).items()])
    assert len(done) == 6 and not kept and not shop.rows("service_catalogue")
