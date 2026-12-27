"""A TallyPrime export is read as TallyPrime writes it, and a file nothing can be read from is refused (POST-A-930).

The parser logged an XML error and returned empty lists, and every real TallyPrime file is such an error (`&#4;` before each of Tally's own words
and a raw control character), so a CA who chose a whole practice's masters was told nought rows, no error and "can proceed". The fixture is a cut-down
copy of a real file's layout with made-up names, in UTF-16 as Tally writes it: the masters of `apps/web/lib/migration/readTallyFile.test.ts` too.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.auth import get_current_user
from domain.gst.gstin import is_valid
from domain.tally import export_reader, migration_service, party_identifiers
from routers import tally_migration as router_module

FIXTURE = Path(__file__).parent / "fixtures" / "tally" / "masters-cut-down.xml"
TODAY = date(2026, 12, 27)
MH, KA = "27AAPFU0939F1ZV", "29AAGCB7383J1Z4"


@pytest.fixture(scope="module")
def text() -> str:
    return FIXTURE.read_text(encoding="utf-16")


@pytest.fixture(scope="module")
def masters(text):
    return export_reader.read(text, on=TODAY)


def _named(rows, name):
    return next(r for r in rows if r["name"] == name)


# ── the file as Tally writes it ─────────────────────────────────────────────────────────────

def test_the_fixture_holds_what_xml_forbids_and_its_gstins_are_real_ones(text):
    assert "&#4; Not Applicable" in text and "\x05" in text, "the two things that made every real file unreadable"
    assert is_valid(MH) and is_valid(KA)


def test_only_the_characters_xml_forbids_are_taken_out():
    clean = export_reader.without_forbidden_characters
    assert clean("a&#4;b&#x5;c\x05d\x0be&#0;f") == "abcdef"
    kept = "₹ &#8377; &#x20B9; &#10; \t\n\r &amp; &lt; &#38; \U0001F600"
    assert clean(kept) == kept, "a character the file may hold was changed"
    assert clean("\ufeff<A/>") == "<A/>"


def test_the_parties_are_found_under_a_renamed_group_and_a_group_below_it(masters):
    assert [c["name"] for c in masters.customers] == ["Kaveri Test Stores", "Moved Test Traders"], (
        "Tally's reserved name for the group decides, at any depth, and a ledger may come before its group")
    assert [v["name"] for v in masters.vendors] == ["Closed Test Works", "Crossed Test Supplies"]
    assert [x["name"] for x in masters.ledgers] == ["Test Bank Current A/c"]
    assert [(o["name"], o["account_type"], o["amount_paise"]) for o in masters.opening_balances] == [("Test Bank Current A/c", "Asset", -1_25_000_50)]


def test_a_party_carries_the_details_the_file_gives(masters):
    k = _named(masters.customers, "Kaveri Test Stores")
    assert (k["gstin"], k["pan"], k["state"], k["pincode"]) == (KA, "AAGCB7383J", "Karnataka", "560001")
    assert k["address"] == "12 Sample Road, Test Nagar" and k["email"] == "accounts@kaveri-test.example" and k["phone"] == "9000000001"
    assert k["opening_balance_paise"] == -59_000_00, "a debit balance is negative, as Tally writes it"


def test_the_registration_and_the_address_are_the_ones_in_force_on_the_day(text, masters):
    assert _named(masters.customers, "Moved Test Traders")["gstin"] == MH
    assert _named(masters.customers, "Moved Test Traders")["address"] == "5 New Lane"
    before = export_reader.read(text, on=date(2023, 6, 1))
    assert _named(before.customers, "Moved Test Traders")["gstin"] == KA
    assert _named(masters.vendors, "Closed Test Works")["gstin"] == "", "somebody registered no longer keeps no old GSTIN"
    assert _named(before.vendors, "Closed Test Works")["gstin"] == MH


def test_a_pincode_that_cannot_be_one_stays_in_the_address(masters):
    closed = _named(masters.vendors, "Closed Test Works")
    assert closed["pincode"] == "" and closed["address"] == "Plot 9, Test Estate, 4000011"


def test_an_older_release_s_tags_are_still_read():
    old = export_reader.read("<ENVELOPE><LEDGER NAME='A'><PARENT>Sundry Debtors</PARENT><ADDRESS.LIST><ADDRESS>One,</ADDRESS><ADDRESS>Two</ADDRESS>"
                             f"</ADDRESS.LIST><GSTREGISTRATIONNUMBER>{MH}</GSTREGISTRATIONNUMBER></LEDGER></ENVELOPE>").customers[0]
    assert old["gstin"] == MH and old["address"] == "One, Two"


def test_a_group_that_names_itself_as_its_parent_ends():
    assert export_reader.party_kind("A", {"A": export_reader.Group("B", ""), "B": export_reader.Group("A", "")}) is None


# ── amounts ─────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("said,paise", [
    ("70000.00", 70_000_00), ("-1,250.50", -1_250_50), ("₹ 1,00,000.00", 1_00_000_00), ("Rs. 500", 500_00), ("500.00 Dr", -500_00), ("500 Cr", 500_00),
    ("-$100.00 @ ₹ 80.00/$ = -₹ 8000.00", -8_000_00), ("", 0), ("0.29", 29), ("1.005", 101), ("45000000000000.07", 45_000_000_000_000_07)])
def test_an_amount_is_read_off_its_digits(said, paise):
    assert export_reader.paise(said) == paise


@pytest.mark.parametrize("said", ["abc", "(500)", "12.34.56", "-"])
def test_text_that_is_no_amount_is_refused_and_never_nil(said):
    with pytest.raises(export_reader.UnreadableExport, match="could not be read"):
        export_reader.paise(said)


# ── vouchers ────────────────────────────────────────────────────────────────────────────────

INVOICE_VIEW = """<VOUCHER><VOUCHERTYPENAME>Sales</VOUCHERTYPENAME><DATE>20250430</DATE><VOUCHERNUMBER>7</VOUCHERNUMBER>
<LEDGERENTRIES.LIST><LEDGERNAME>Kaveri Test Stores</LEDGERNAME><AMOUNT>-1180.00</AMOUNT></LEDGERENTRIES.LIST>
<LEDGERENTRIES.LIST><LEDGERNAME>CGST</LEDGERNAME><AMOUNT>90.00</AMOUNT></LEDGERENTRIES.LIST>
<LEDGERENTRIES.LIST><LEDGERNAME>SGST</LEDGERNAME><AMOUNT>90.00</AMOUNT></LEDGERENTRIES.LIST>
<ALLINVENTORYENTRIES.LIST><STOCKITEMNAME>Widget</STOCKITEMNAME><AMOUNT>1000.00</AMOUNT>
<ACCOUNTINGALLOCATIONS.LIST><LEDGERNAME>Sales</LEDGERNAME><AMOUNT>1000.00</AMOUNT></ACCOUNTINGALLOCATIONS.LIST></ALLINVENTORYENTRIES.LIST></VOUCHER>"""


def test_an_invoice_keeps_its_sales_ledger_inside_the_item_lines_and_balances():
    journal, = export_reader.read(f"<ENVELOPE>{INVOICE_VIEW}</ENVELOPE>").vouchers.taken
    assert [(x["ledger_name"], x["amount_paise"], x["is_debit"]) for x in journal["lines"]] == [
        ("Kaveri Test Stores", 1_180_00, True), ("CGST", 90_00, False), ("SGST", 90_00, False), ("Sales", 1_000_00, False)]
    assert journal["date"] == "2025-04-30"


def test_a_voucher_whose_money_is_not_read_is_named_and_one_that_moves_no_account_is_counted():
    x = export_reader.read("""<ENVELOPE><VOUCHER><VOUCHERTYPENAME>Payroll</VOUCHERTYPENAME><DATE>20250831</DATE><VOUCHERNUMBER>1</VOUCHERNUMBER>
<CATEGORYENTRY.LIST><EMPLOYEEENTRIES.LIST><AMOUNT>-7338.71</AMOUNT></EMPLOYEEENTRIES.LIST></CATEGORYENTRY.LIST></VOUCHER>
<VOUCHER><VOUCHERTYPENAME>Attendance</VOUCHERTYPENAME><DATE>20250830</DATE></VOUCHER></ENVELOPE>""")
    assert x.vouchers.taken == [] and x.vouchers.unread == ["Payroll 1 of 31 Aug 2025"]
    said = migration_service.reading_notes(x, ["journals"], [{"item_type": "journal"}])
    assert said == ["1 voucher in this file is not brought in: 1 Attendance. Orders, deliveries, stock movements and attendance move no account in Tally "
                    "either.", "1 voucher in this file is laid out in a way that is not read yet, so it is not in the counts here: Payroll 1 of 31 Aug 2025."]


# ── refused, in words, and nothing saved ────────────────────────────────────────────────────

USER = {"id": "u", "firm_id": "F", "role": "Partner", "auth_user_id": "a", "email": "u@f"}


@pytest.fixture()
def api(monkeypatch):
    monkeypatch.setattr(migration_service, "_USE_MOCK", True)
    monkeypatch.setattr(migration_service, "_MOCK_JOBS", {})
    monkeypatch.setattr(migration_service, "_MOCK_ITEMS", {})
    monkeypatch.setattr(router_module, "can_access_client", lambda *_a: True)
    monkeypatch.setattr(router_module, "assert_client_access", lambda *_a: None)
    app = FastAPI()
    app.include_router(router_module.router)
    app.dependency_overrides[get_current_user] = lambda: USER
    return TestClient(app, raise_server_exceptions=False)


def _job(types=("customers", "vendors")):
    return migration_service.create_migration_job("F", "Import", "masters.xml", "2025-26", "u", list(types), client_id="C")["id"]


@pytest.mark.parametrize("bad,words", [
    ("<ENVELOPE><LEDGER NAME='a'>", "could not be read as a Tally XML export"), ("{}", "could not be read as a Tally XML export"),
    ("<html><body>hello</body></html>", "holds no Tally ledgers"), ("   ", "nothing in this file"),
    ("<!DOCTYPE a [<!ENTITY x 'y'>]><a>&x;</a>", "defines XML entities")])
def test_a_file_that_cannot_be_read_is_refused_and_leaves_the_job_as_it_was(api, bad, words):
    job = _job()
    r = api.post(f"/api/tally-migration/jobs/{job}/parse", json={"xml_content": bad})
    assert r.status_code == 422 and words in r.json()["detail"], r.text
    assert migration_service._MOCK_ITEMS[job] == []


def test_the_real_layout_goes_through_the_door_and_says_what_was_left_out(api, text):
    job = _job()
    data = api.post(f"/api/tally-migration/jobs/{job}/parse", json={"xml_content": text}).json()["data"]
    assert data["total_items"] == 4 and data["can_proceed"] is True and data["notes"] == []
    withheld = api.get(f"/api/tally-migration/jobs/{job}/preview").json()["data"]["withheld_identifiers"]
    assert [w["name"] for w in withheld] == ["Crossed Test Supplies"]
    assert "Karnataka" in withheld[0]["reasons"][0] and "a registration in Maharashtra" in withheld[0]["reasons"][0]


def test_a_file_with_nothing_of_the_chosen_kind_is_not_ready_to_import(api):
    job = _job()
    data = api.post(f"/api/tally-migration/jobs/{job}/parse", json={"xml_content": f"<ENVELOPE>{INVOICE_VIEW}</ENVELOPE>"}).json()["data"]
    assert data["can_proceed"] is False and data["total_items"] == 0
    assert data["notes"] == ["Nothing in this file can be imported for this job. The job brings in customers and vendors; the file holds 1 voucher."]


# ── the State ───────────────────────────────────────────────────────────────────────────────

def test_a_state_is_matched_to_gsts_list_or_left_out_and_named():
    code = party_identifiers.state_code_for
    assert code("Karnataka", KA) == ("29", None) and code("Jammu & Kashmir", None) == ("01", None)
    assert code("Andaman & Nicobar Islands", None) == ("35", None) and code("", KA) == (None, None)
    left, why = code("Karnataka", MH)
    assert left is None and "Check which is right" in why
    left, why = code("Utopia", None)
    assert left is None and "not on GST's list of States" in why
    left, why = code("Alabama", None, "United States of America")
    assert left is None and why.startswith("Tally has them in United States of America") and code("Karnataka", None, " India ") == ("29", None)


class _Rows:
    def __init__(self):
        self.rows = {}

    def table(self, name):
        store = self.rows.setdefault(name, [])

        class Q:
            def insert(self, row):
                store.append(row)
                self.data = [{"id": "new"}]
                return self

            def execute(self):
                return self
        return Q()


@pytest.mark.parametrize("kind,table", [("customer", "customers"), ("vendor", "vendors")])
def test_what_is_written_to_the_master(monkeypatch, masters, kind, table):
    db = _Rows()
    monkeypatch.setattr(migration_service.db_provider, "privileged_for", lambda sb: sb)
    party = _named(masters.customers, "Kaveri Test Stores")
    migration_service._import_single_item("F", "C", {"item_type": kind, "tally_data": party}, db)
    row, = db.rows[table]
    assert (row["gstin"], row["state"], row["state_code"], row["pincode"], row["phone"]) == (KA, "Karnataka", "29", "560001", "9000000001")
    crossed = _named(masters.vendors, "Crossed Test Supplies")
    migration_service._import_single_item("F", "C", {"item_type": kind, "tally_data": crossed}, db)
    assert db.rows[table][1]["state_code"] is None and db.rows[table][1]["state"] == "Karnataka"
