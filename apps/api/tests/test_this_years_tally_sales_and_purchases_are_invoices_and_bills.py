"""This year's Tally sales and purchases come in as sales invoices and purchase bills, and feed the returns (POST-B-175; 28-12-2026).

The owner decided on 29-11-2026 that they do. The files here are laid out as Tally's own are; none of the owner's sample is in this repository."""
from __future__ import annotations

import pytest

import services.inventory_service as inv
import domain.tally.migration_service as svc
import routers.purchase_bills as pb
import routers.sales_invoices as si
import routers.tally_migration as tm
import services.gst_return_service as grs
import services.party_dependencies as pd
import services.tally_documents_service as tds
import services.tally_import_writer as tiw
import services.tally_ledgers_service as tls
import services.tally_openings_service as tos
import services.tally_vouchers_service as tvs
import services.trial_balance_import_service as tbi
from core import db_provider
from domain.gst.gstin import checksum_char
from domain.tally import documents, export_reader, settlements
from services import opening_balance_service as obs
from services.coa_seed_service import STANDARD_COA, standard_key
from tests.e2e_harness import FakeDB, wire_e2e
from tests import seams
from services.sales_invoices import invoice_issue
from services.purchase_bills import bill_receipt

FIRM, CLIENT = "11111111-1111-1111-1111-111111111111", "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
PARTNER = {"id": "u1", "firm_id": FIRM, "auth_user_id": "au1", "role": "Partner", "email": "p@example.test"}
YEAR = ("2025-04-01", "2026-03-31")


def _gstin(state, pan):
    return f"{state}{pan}1Z" + checksum_char(f"{state}{pan}1Z")


OURS, ASHA, BHARAT = _gstin("27", "AABCU9603R"), _gstin("27", "AAAPL1234C"), _gstin("27", "AABCB1234K")
TAXES = {"cgst": "cgst_paise", "sgst": "sgst_paise", "igst": "igst_paise", "cess": "cess_paise", "tds 194c": "tds", "tcs on scrap": "tcs"}


def _said(tags):
    return "".join(f"<{k}>{v}</{k}>" for k, v in tags.items())


def _rates(percent, cess=None):
    half = percent / 2
    rows = [("CGST", "Based on Value", half), ("SGST/UTGST", "Based on Value", half), ("IGST", "Based on Value", percent)]
    rows += [("Cess", cess[0], cess[1])] if cess else [("Cess", "Not Applicable", "")]
    return "".join(f"<RATEDETAILS.LIST><GSTRATEDUTYHEAD>{h}</GSTRATEDUTYHEAD><GSTRATEVALUATIONTYPE>{t}</GSTRATEVALUATIONTYPE><GSTRATE>{r}</GSTRATE>"
                   f"</RATEDETAILS.LIST>" for h, t, r in rows)


def _item(name, qty, rate, amount, percent=18, *, ledger="Machine sales", kind="Taxable", hsn="7318", given=None, more="", cess=None):
    return (f"<ALLINVENTORYENTRIES.LIST><STOCKITEMNAME>{name}</STOCKITEMNAME><GSTOVRDNTAXABILITY>{kind}</GSTOVRDNTAXABILITY><GSTOVRDNTYPEOFSUPPLY>Goods"
            f"</GSTOVRDNTYPEOFSUPPLY><GSTHSNNAME>{hsn}</GSTHSNNAME><RATE>{rate}</RATE><AMOUNT>{amount}</AMOUNT><ACTUALQTY>{given or qty}</ACTUALQTY><BILLEDQTY>{qty}"
            f"</BILLEDQTY>{more}<ACCOUNTINGALLOCATIONS.LIST><LEDGERNAME>{ledger}</LEDGERNAME><AMOUNT>{amount}</AMOUNT></ACCOUNTINGALLOCATIONS.LIST>"
            + (_rates(percent, cess) if percent is not None else "") + "</ALLINVENTORYENTRIES.LIST>")


def _entry(name, amount, bill=None, more=""):
    allocation = (f"<BILLALLOCATIONS.LIST><NAME>{bill[0]}</NAME><BILLTYPE>{bill[1]}</BILLTYPE><BILLCREDITPERIOD>{bill[2] if len(bill) > 2 else ''}</BILLCREDITPERIOD>"
                  f"<AMOUNT>{amount}</AMOUNT></BILLALLOCATIONS.LIST>") if bill else ""
    return f"<LEDGERENTRIES.LIST><LEDGERNAME>{name}</LEDGERNAME><AMOUNT>{amount}</AMOUNT>{allocation}{more}</LEDGERENTRIES.LIST>"


def _voucher(kind, number, day, party, *parts, **tags):
    head = {"PARTYLEDGERNAME": party, "PLACEOFSUPPLY": "Maharashtra", "STATENAME": "Maharashtra", "COUNTRYOFRESIDENCE": "India", "GSTREGISTRATIONTYPE": "Regular",
            "CMPGSTIN": OURS, **tags}
    return (f'<TALLYMESSAGE><VOUCHER VCHTYPE="{kind}"><DATE>{day}</DATE><GUID>co-{kind}-{number}</GUID><VOUCHERTYPENAME>{kind}</VOUCHERTYPENAME>'
            f"<VOUCHERNUMBER>{number}</VOUCHERNUMBER>{_said(head)}{''.join(parts)}</VOUCHER></TALLYMESSAGE>")


def _file(*parts):
    return "<ENVELOPE><BODY><DATA>" + "".join(parts) + "</DATA></BODY></ENVELOPE>"


#: 100 bolts at 100 and 3 at a rate with no exact paise, freight on a ledger with no rate of its own, and the tax worked out once on the whole.
SALE = _voucher("Sales", "S/7", "20250510", "Asha Traders", _item("Bolt", "100 nos", "100.00/nos", "10000.00"), _item("Nut", "3 nos", "33.33/nos", "100.00"),
                _entry("Asha Traders", "-12508.00", ("S/7", "New Ref", "45 Days")), _entry("Freight outward", "500.00"), _entry("CGST", "954.00"),
                _entry("SGST", "954.00"), PARTYGSTIN=ASHA)
#: The supplier rounded the bill, and dated it three days before it was entered.
PURCHASE = _voucher("Purchase", "1", "20250415", "Bharat Steel", _item("Bolt", "300 nos", "33.3333/nos", "-10000.10", ledger="Machine purchases"),
                    _entry("Bharat Steel", "11800.00", ("BS/247", "New Ref")), _entry("CGST", "-900.01"), _entry("SGST", "-900.01"), _entry("Rounding", "0.12"),
                    PARTYGSTIN=BHARAT, REFERENCE="BS/247", REFERENCEDATE="20250412")
RECEIPT = _voucher("Receipt", "3", "20250601", "Asha Traders", _entry("State Bank 1234", "-5000.00"), _entry("Asha Traders", "5000.00", ("S/7", "Agst Ref")))
MASTERS = "".join(f'<TALLYMESSAGE><LEDGER NAME="{n}"><PARENT>Duties &amp; Taxes</PARENT><TAXTYPE>{t}</TAXTYPE>{f"<GSTDUTYHEAD>{h}</GSTDUTYHEAD>" if h else ""}</LEDGER>'
                  "</TALLYMESSAGE>" for n, t, h in (("CGST", "GST", "CGST"), ("SGST", "GST", "SGST/UTGST"), ("IGST", "GST", "IGST"), ("Cess", "GST", "Cess"),
                                                    ("TDS 194C", "TDS", ""), ("TCS on scrap", "TCS", ""), ("Rent", "Others", "")))


def _ready(*parts, kinds=(documents.SALES, documents.PURCHASE), taxes=TAXES, charges_tax=True):
    taken = export_reader.read(_file(*parts), year=YEAR).vouchers.taken
    return documents.make_ready(taken, kinds, taxes, charges_tax=charges_tax, due_day=export_reader.due_day)


def _why(*parts, **more):
    invoices, bills, _stay, named = _ready(*parts, **more)
    assert not invoices and not bills and len(named) == 1, (invoices, bills, named)
    return next(iter(named.items()))


# ── what a voucher becomes ────────────────────────────────────────────────────

def test_a_sale_is_the_invoice_it_was_with_every_line_at_what_it_was_charged():
    (sale,), _bills, _stay, named = _ready(SALE)
    assert not named and sale["party"] == "Asha Traders" and sale["bills"][0]["reference"] == "S/7"
    assert sale["fields"] == {"invoice_no": "S/7", "invoice_date": "2025-05-10", "due_date": "2025-06-24", "reference_no": None, "notes": None, "supply_state_code": "27",
                              "supply_type": None, "registration_gstin": OURS, "round_off_enabled": False}
    bolt, nut, freight = sale["lines"]
    assert (bolt["quantity"], bolt["rate_paise"], bolt["discount_paise"], bolt["gst_rate_percent"]) == (100.0, 10000, 0, 18.0)
    # 3 at 33.33 is 99.99 and it was charged 100.00: a paisa up, and what that adds taken off again.
    assert (nut["rate_paise"], nut["discount_paise"], int(nut["quantity"] * nut["rate_paise"]) - nut["discount_paise"]) == (3334, 2, 10000)
    # Tally kept no rate on the freight; the tax that is left is 18% of it.
    assert (freight["goes_with"], freight["rate_paise"], freight["gst_rate_percent"], freight["item"]) == (0, 50000, 18.0, None)
    assert sale["printed"] == {"cgst_paise": 95400, "sgst_paise": 95400, "igst_paise": 0, "cess_paise": 0, "total_paise": 1250800}


def test_a_purchase_is_the_suppliers_bill_under_their_number_their_day_and_their_total():
    _sales, (bill,), _stay, _named = _ready(PURCHASE)
    assert (bill["fields"]["bill_no"], bill["fields"]["bill_date"], bill["fields"]["our_reference"]) == ("BS/247", "2025-04-12", "Purchase 1 of 15 Apr 2025")
    (line,) = bill["lines"]
    assert (line["quantity"], line["rate_paise"], line["printed_value_paise"], line["untaxed_kind"]) == (300.0, 3333, 1000010, None)
    assert bill["printed"] == {"cgst_paise": 90001, "sgst_paise": 90001, "igst_paise": 0, "cess_paise": 0, "total_paise": 1180000, "tds_paise": 0}


def test_a_suppliers_day_in_another_month_stays_in_the_notes_because_the_books_have_it_where_it_was_entered():
    late = PURCHASE.replace("20250412", "20250329")
    _sales, (bill,), _stay, _named = _ready(late)
    assert bill["fields"]["bill_date"] == "2025-04-15"
    assert bill["fields"]["notes"] == "The supplier's bill is dated 29 Mar 2025 and was entered in Tally on 15 Apr 2025."


def test_the_tax_withheld_on_a_bill_is_taken_from_what_is_owed_and_not_from_its_total():
    bill = _voucher("Purchase", "2", "20250415", "Bharat Steel", _item("Labour", "1 nos", "10000.00/nos", "-10000.00", None, kind="Exempt"),
                    _entry("Bharat Steel", "9900.00"), _entry("TDS 194C", "100.00"), REFERENCE="L/1")
    _sales, (made,), _stay, _named = _ready(bill)
    assert (made["printed"]["total_paise"], made["printed"]["tds_paise"], made["lines"][0]["untaxed_kind"]) == (1000000, 10000, "exempt")


def test_a_discount_on_the_whole_comes_off_each_line_in_proportion_and_to_the_paisa():
    sale = _voucher("Sales", "8", "20250510", "Asha Traders", _item("Bolt", "1 nos", "100.00/nos", "100.00"), _item("Nut", "1 nos", "200.00/nos", "200.00"),
                    _entry("Discount given", "-10.01"), _entry("Asha Traders", "-342.19"), _entry("CGST", "26.10"), _entry("SGST", "26.10"))
    (made,), _bills, _stay, named = _ready(sale)
    assert not named and [ln["discount_paise"] for ln in made["lines"]] == [333, 668]


@pytest.mark.parametrize("kind, supply_type", [("Exempt", "exempt"), ("Nil Rated", "nil_rated"), ("Non-GST", "non_gst")])
def test_a_sale_that_bears_no_gst_says_which_kind_it_is(kind, supply_type):
    sale = _voucher("Sales", "9", "20250510", "Asha Traders", _item("Rice", "10 kg", "50.00/kg", "500.00", None, kind=kind), _entry("Asha Traders", "-500.00"))
    (made,), _bills, _stay, _named = _ready(sale)
    assert made["fields"]["supply_type"] == supply_type and made["lines"][0]["gst_rate_percent"] == 0


def _sale(*parts, **tags):
    return _voucher("Sales", tags.pop("number", "9"), "20250510", "Asha Traders", *(parts or (_item("Bolt", "1 nos", "100.00/nos", "100.00"),
                    _entry("Asha Traders", "-118.00"), _entry("CGST", "9.00"), _entry("SGST", "9.00"))), **tags)


def _buy(*parts, **tags):
    return _voucher("Purchase", "9", "20250510", "Bharat Steel", *(parts or (_item("Bolt", "1 nos", "100.00/nos", "-100.00", ledger="Machine purchases"),
                    _entry("Bharat Steel", "118.00"), _entry("CGST", "-9.00"), _entry("SGST", "-9.00"))), **{"REFERENCE": "B/9", **tags})


@pytest.mark.parametrize("voucher, words, about", [
    (_sale(PLACEOFSUPPLY="", STATENAME="Alabama", COUNTRYOFRESIDENCE="United States of America"), "sale abroad", "United States of America"),
    (_buy(STATENAME="Alabama", PLACEOFSUPPLY=""), "bill of entry", "Alabama"),
    (_sale(GSTREGISTRATIONTYPE="Regular - SEZ"), "recorded here by hand", "Regular - SEZ"),
    (_sale(ISREVERSECHARGEAPPLICABLE="Yes"), "reverse charge", None),
    (_sale(ISECOMMERCESUPPLY="Yes"), "e-commerce operator", None),
    (_buy(_item("Car", "1 nos", "100.00/nos", "-100.00", more="<GSTOVRDNINELIGIBLEITC>Yes</GSTOVRDNINELIGIBLEITC>"), _entry("Bharat Steel", "118.00"),
          _entry("CGST", "-9.00"), _entry("SGST", "-9.00")), "under which clause", None),
    (_sale(_item("Bolt", "1 nos", "100.00/nos", "100.00", None, kind=""), _entry("Asha Traders", "-100.00")), "GSTR-1 has to say", "Bolt"),
    (_sale(number="2025-26/SALES/00001"), "tax invoice may not carry", "sixteen"),
    (_sale(_item("Bolt", "2 box 5 nos", "100.00/nos", "100.00"), _entry("Asha Traders", "-118.00"), _entry("CGST", "9.00"), _entry("SGST", "9.00")), "not read", "Bolt, 2 box 5 nos"),
    (_sale(_item("Bolt", "10 nos", "10.00/nos", "100.00", given="11 nos"), _entry("Asha Traders", "-118.00"), _entry("CGST", "9.00"), _entry("SGST", "9.00")),
     "than were billed", "Bolt, 11 nos moved and 10 nos billed"),
    (_sale(_item("Bolt", "1 nos", "100.00/nos", "100.00"), _entry("Asha Traders", "-128.00"), _entry("CGST", "14.00"), _entry("SGST", "14.00")), "not what its lines come to",
     "₹28.00, and the lines come to ₹18.00"),
    (_sale(_item("Bolt", "1 nos", "100.00/nos", "100.00"), _entry("Asha Traders", "-119.18"), _entry("CGST", "9.00"), _entry("SGST", "9.00"), _entry("TCS on scrap", "1.18")),
     "collected at source", "TCS on scrap"),
    (_sale(_item("Bolt", "1 nos", "100.40/nos", "100.40"), _entry("Asha Traders", "-118.00"), _entry("CGST", "9.04"), _entry("SGST", "9.04"), _entry("Rounding", "-0.48")),
     None, None),
    (_sale(_item("Bolt", "1 nos", "100.60/nos", "100.60"), _entry("Asha Traders", "-118.00"), _entry("CGST", "9.05"), _entry("SGST", "9.05"), _entry("Rounding", "-0.70")),
     "nearest rupee", "₹0.70 to ₹118.00"),
    (_buy(REFERENCE=""), "number of the supplier's own", None),
    (_sale(_item("Soda", "1 nos", "100.00/nos", "100.00", 28, cess=("Based on Quantity", 5)), _entry("Asha Traders", "-133.00"), _entry("CGST", "14.00"), _entry("SGST", "14.00"),
           _entry("Cess", "5.00")), "by quantity", "Soda"),
])
def test_what_tally_does_not_hold_enough_of_is_left_out_with_its_reason(voucher, words, about):
    if words is None:
        (made,), _bills, _stay, named = _ready(voucher)
        assert not named and made["fields"]["round_off_enabled"] is True
        return
    why, which = _why(voucher)
    assert words in why and (about is None or about in which[0]), (why, which)


def test_one_that_is_left_out_is_not_posted_as_an_entry_instead_and_a_note_follows_its_document():
    credit = _voucher("Credit Note", "1", "20250510", "Asha Traders", _entry("Asha Traders", "118.00"), _entry("Machine sales", "-118.00"))
    debit = _voucher("Debit Note", "1", "20250510", "Bharat Steel", _entry("Bharat Steel", "-118.00"), _entry("Machine purchases", "118.00"))
    _i, _b, stay, named = _ready(_sale(ISREVERSECHARGEAPPLICABLE="Yes"), credit, debit, RECEIPT)
    assert [v["name"] for v in stay] == ["Receipt 3 of 01 Jun 2025"]
    assert sorted(n for names in named.values() for n in names) == ["Credit Note 1 of 10 May 2025", "Debit Note 1 of 10 May 2025", "Sales 9 of 10 May 2025"]
    # Only the sales chosen: the purchase and its note stay the entries they would have been.
    _i, bills, stay, _n = _ready(PURCHASE, debit, credit, kinds=(documents.SALES,))
    assert not bills and [v["base_type"] for v in stay] == ["Purchase", "Debit Note"]


def test_a_rate_is_worked_back_only_where_it_can_be_told():
    assert documents._worked_back(9000, 50000) == 18
    assert documents._worked_back(150, 60000) is not None and documents._worked_back(150, 60000) * 60000 / 100 == 150      # a quarter per cent.
    assert documents._worked_back(1300, 10000) == 13 and documents._worked_back(1337, 10000) is None
    assert documents._worked_back(9, 50) is None                                   # half a rupee is too little to tell one rate from the next


def test_an_unregistered_or_composition_clients_sale_need_not_say_why_it_bears_no_tax():
    sale = _sale(_item("Bolt", "1 nos", "100.00/nos", "100.00", None, kind=""), _entry("Asha Traders", "-100.00"), CMPGSTIN="")
    (made,), _b, _s, named = _ready(sale, charges_tax=False)
    assert not named and made["fields"]["supply_type"] is None and made["fields"]["registration_gstin"] is None


def test_which_ledgers_are_tax_ledgers_is_read_from_the_masters_and_asked_for_where_nothing_says():
    assert export_reader.read(_file(MASTERS)).tax_ledgers == TAXES
    why, which = _why(SALE, taxes={})
    assert "All Masters" in why and which == ["Sales S/7 of 10 May 2025"]


# ── recorded, put in the books, on the return, and taken back ─────────────────

LEDGERS = {"State Bank 1234": "Asset", "CGST": "Liability", "SGST": "Liability", "Machine sales": "Revenue", "Freight outward": "Revenue", "Machine purchases": "Expense",
           "Rounding": "Expense"}


@pytest.fixture
def world(monkeypatch):
    db = FakeDB()
    wire_e2e(monkeypatch, db, [obs, tos, tbi, tls, tds, si, pb, inv, grs])
    monkeypatch.setattr(svc, "_supabase", lambda: db)
    monkeypatch.setattr(svc, "_service_supabase", lambda: db)
    for mod in (db_provider, pd, tos, obs, tls, tvs, tds, *(m for m in (*seams.modules("sales_invoices"), *seams.modules("purchase_bills")) if hasattr(m, "privileged_for"))):
        monkeypatch.setattr(mod, "privileged_for", lambda _db: db)
    monkeypatch.setattr(tos.period_lock_service, "assert_not_closed", lambda *a, **k: None)
    monkeypatch.setattr(tm, "_assert_job_scope", lambda _u, job_id: next(j for j in db.rows("tally_migration_jobs") if j["id"] == job_id))
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "financial_year_start": "2025-04-01", "gstin": OURS, "state_code": "27", "gst_registration_type": "regular"})
    for code, name, kind, sub in STANDARD_COA:
        db.seed("chart_of_accounts", {"firm_id": FIRM, "client_id": None, "account_code": code, "account_name": name, "account_type": kind, "account_subtype": sub,
                                      "is_active": True, "system_account_key": standard_key(code, name)})
    for at, (name, kind) in enumerate(LEDGERS.items()):
        db.seed("chart_of_accounts", {"id": f"0000000{at}-0000-4000-8000-000000000000", "firm_id": FIRM, "client_id": CLIENT, "account_code": f"T{at}", "account_name": name, "account_type": kind,
                                      "account_subtype": "Bank" if "Bank" in name else None, "is_active": True})
    db.seed("bank_accounts", {"id": "the-bank", "firm_id": FIRM, "client_id": CLIENT, "bank_name": "State Bank", "account_no": "1234", "currency": "INR",
                              "coa_account_id": "00000000-0000-4000-8000-000000000000", "is_active": True})
    db.seed("customers", {"id": "asha", "firm_id": FIRM, "client_id": CLIENT, "name": "Asha Traders", "gstin": ASHA, "state_code": "27", "opening_balance_paise": 0,
                          "is_active": True})
    db.seed("vendors", {"id": "bharat", "firm_id": FIRM, "client_id": CLIENT, "name": "Bharat Steel", "gstin": BHARAT, "state_code": "27", "opening_balance_paise": 0,
                        "is_active": True, "tds_applicable": False})
    for name in ("Bolt", "Nut"):
        db.seed("service_catalogue", {"id": f"item-{name.lower()}", "firm_id": FIRM, "client_id": CLIENT, "name": name, "kind": "service", "unit": "NOS", "is_active": True})
    db.seed("tally_migration_jobs", {"firm_id": FIRM, "client_id": CLIENT, "import_types": ["ledgers"], "target_financial_year": "2025-26", "tax_ledgers": TAXES,
                                     "created_at": "2026-01-01T00:00:00+00:00"})
    return db


def _import(db, *parts, types=("sales_invoices", "purchase_bills", "journals")):
    job = db.seed("tally_migration_jobs", {"firm_id": FIRM, "client_id": CLIENT, "import_types": list(types), "target_financial_year": "2025-26",
                                           "created_at": "2026-01-02T00:00:00+00:00"})
    answer = tm.parse_xml(job["id"], tm.ParseXMLRequest(xml_content=_file(*parts)), current_user=PARTNER)["data"]
    report = svc.execute_import(FIRM, job["id"], "u1", is_dry_run=False, openings=tm._openings_writer(PARTNER))
    return job, answer, report


class _Now:
    """Runs what a route leaves for after its answer, at once."""

    def add_task(self, what, *args, **kwargs):
        what(*args, **kwargs)


def _put_in_the_books(db, job):
    tm.post_documents(job["id"], _Now(), current_user=PARTNER)
    return svc.run_message(next(j for j in db.rows("tally_migration_jobs") if j["id"] == job["id"]))


UNPAID = "No receipt or payment came in with them, so each shows as unpaid until one is recorded against it."


def test_they_come_in_as_drafts_that_move_nothing_and_say_so(world):
    job, answer, report = _import(world, SALE, PURCHASE, RECEIPT)
    assert answer["notes"][:3] == [
        "1 sale of ₹12,508.00, with GST of ₹1,908.00, comes in as a draft to look at before it goes in the books and on the returns.",
        "1 purchase of ₹11,800.00, with GST of ₹1,800.02, comes in as a draft to look at before it goes in the books and on the returns.",
        "1 other voucher comes in as an entry in the books and goes on no return prepared here. What was received and paid goes in against the invoices and bills."]
    assert (report["imported"], report["failed"]) == (3, 0), report["message"]
    (invoice,), (bill,) = world.rows("client_sales_invoices"), world.rows("purchase_bills")
    assert (invoice["status"], invoice["total_paise"], invoice["cgst_paise"], invoice["sgst_paise"], invoice["round_off_paise"]) == ("draft", 1250800, 95400, 95400, 0)
    assert (invoice["invoice_no"], invoice["source_key"], invoice["tax_as_printed"], invoice["due_date"]) == ("S/7", "co-Sales-S/7", True, "2025-06-24")
    assert (bill["status"], bill["total_paise"], bill["cgst_paise"], bill["round_off_paise"], bill["bill_date"]) == ("draft", 1180000, 90001, -12, "2025-04-12")
    # The receipt waits for the invoice it pays.
    assert world.rows("journal_entries") == [] and world.rows("receipts") == []
    assert report["message"] == ("The sales and purchases are drafts: in no ledger, on no return and in nobody's balance yet. Look at them, then choose Put them in "
                                 "the books. What was received from customers and paid to suppliers waits with them, in nothing yet, and goes in when they do, "
                                 "against the invoices and bills Tally set it off to.")
    assert tm.job_drafts(job["id"], current_user=PARTNER)["data"] == {"invoices": 1, "bills": 1, "money": 1}


def test_put_in_the_books_they_post_on_their_own_days_and_the_returns_carry_the_tax_tally_charged(world):
    job, _answer, _report = _import(world, SALE, PURCHASE)
    assert _put_in_the_books(world, job) == "1 invoice and 1 bill went in the books. " + UNPAID
    assert {r["status"] for r in world.rows("client_sales_invoices")} == {"issued"} and {r["status"] for r in world.rows("purchase_bills")} == {"received"}
    entries = {e["entry_date"]: e for e in world.rows("journal_entries")}
    assert set(entries) == {"2025-04-12", "2025-05-10"}
    for entry in entries.values():
        lines = [ln for ln in world.rows("journal_lines") if ln["journal_entry_id"] == entry["id"]]
        assert sum(ln["debit_paise"] for ln in lines) == sum(ln["credit_paise"] for ln in lines) > 0
    gstr1 = grs.gstr1_from_books(world, FIRM, CLIENT, "052025", OURS)
    assert (gstr1["total_cgst_paise"], gstr1["total_sgst_paise"], gstr1["total_igst_paise"]) == (95400, 95400, 0)
    gstr3b = grs.gstr3b_from_books(world, FIRM, CLIENT, "042025", OURS)
    (other,) = [r for r in gstr3b["payload"]["itc_elg"]["itc_avl"] if r["ty"] == "OTH"]
    assert (other["camt"], other["samt"]) == (900, 900)                                 # whole rupees, of 900.01 each
    # Nothing is left to put there, and asking again says so.
    assert tm.job_drafts(job["id"], current_user=PARTNER)["data"] == {"invoices": 0, "bills": 0, "money": 0}
    with pytest.raises(tm.HTTPException) as refused:
        tm.post_documents(job["id"], _Now(), current_user=PARTNER)
    assert "nothing to put in the books" in refused.value.detail


def test_a_purchase_goes_in_before_a_sale_of_the_same_day(world, monkeypatch):
    same_day = _buy()
    job, *_ = _import(world, _sale(), same_day)
    order = []
    monkeypatch.setattr(invoice_issue, "issue_invoice", lambda **_: order.append("sale"))
    monkeypatch.setattr(bill_receipt, "receive_purchase_bill", lambda **_: order.append("purchase"))
    _put_in_the_books(world, job)
    assert order == ["purchase", "sale"]


def test_one_the_books_refuse_stays_a_draft_with_why_and_the_rest_go_in(world, monkeypatch):
    job, *_ = _import(world, SALE, PURCHASE)

    def refuse(**_):
        raise tm.HTTPException(status_code=422, detail="The month is filed.")
    monkeypatch.setattr(bill_receipt, "receive_purchase_bill", refuse)
    assert _put_in_the_books(world, job) == ("1 invoice and 0 bills went in the books. 1 is still a draft: Purchase 1 of 15 Apr 2025. The month is filed. "
                                           + UNPAID)


def test_a_run_stops_before_the_sign_in_does_and_says_how_many_are_left(world, monkeypatch):
    job, *_ = _import(world, SALE, PURCHASE)
    monkeypatch.setattr(tiw, "_AS_LONG_AS", -1)
    assert _put_in_the_books(world, job).endswith("2 more were not reached in the time one run is given. Choose Put them in the books again to go on.")


def test_the_file_a_second_time_makes_nothing_and_undoing_it_takes_nothing(world):
    first, *_ = _import(world, SALE, PURCHASE)
    second, _a, report = _import(world, SALE, PURCHASE)
    assert report["failed"] == 0 and len(world.rows("client_sales_invoices")) == len(world.rows("purchase_bills")) == 1
    undone = tm.rollback_import(second["id"], current_user=PARTNER)["data"]
    assert undone["rolled_back"] and len(world.rows("client_sales_invoices")) == 1
    undone = tm.rollback_import(first["id"], current_user=PARTNER)["data"]
    assert undone["rolled_back"] and undone["records_deleted"] == 2
    assert world.rows("client_sales_invoices") == [] and world.rows("purchase_bills") == []


def test_a_run_that_stopped_after_recording_one_finds_it_again(world):
    job, *_ = _import(world, SALE)
    item = next(i for i in world.rows("tally_migration_items") if i["job_id"] == job["id"])
    item.update({"status": "validated", "created_record_id": None, "created_record_type": None})
    svc.execute_import(FIRM, job["id"], "u1", is_dry_run=False, openings=tm._openings_writer(PARTNER))
    (invoice,) = world.rows("client_sales_invoices")
    assert item["created_record_id"] == invoice["id"] or next(
        i for i in world.rows("tally_migration_items") if i["job_id"] == job["id"])["created_record_id"] == invoice["id"]


def test_undoing_keeps_one_that_is_in_the_books_and_names_it(world):
    job, *_ = _import(world, SALE, PURCHASE)
    invoice = world.rows("client_sales_invoices")[0]
    si.issue_invoice(invoice["id"], PARTNER)
    undone = tm.rollback_import(job["id"], current_user=PARTNER)["data"]
    assert undone["rolled_back"] is False and undone["records_deleted"] == 1
    assert "Sales S/7 of 10 May 2025 (in the books since)" in undone["message"]


def test_a_voucher_is_an_entry_or_a_document_and_never_both(world):
    _import(world, SALE, types=("journals",))
    _job, _a, report = _import(world, SALE)
    assert report["failed"] == 1 and "as an entry that goes on no return" in report["message"]
    assert [i["is_opening"] for i in world.rows("client_sales_invoices")] == [True], "only the bill it leaves unpaid, which declares nothing"
    _import(world, PURCHASE)
    _job, _a, report = _import(world, PURCHASE, types=("journals",))
    assert report["failed"] == 1 and "It is in this client's books already, as a bill." in report["message"]


@pytest.mark.parametrize("change, words", [
    (lambda w: w.rows("customers")[0].update(name="Someone else"), "Asha Traders is not a customer of this client"),
    (lambda w: (w.rows("customers")[0].update(name="Someone else"), w.rows("vendors")[0].update(name="Asha Traders")), "is a supplier of this client and not a customer"),
    (lambda w: w.rows("customers")[0].update(gstin=None), f"It has GSTIN {ASHA} for Asha Traders, and their record here has none"),
    (lambda w: w.rows("service_catalogue")[0].update(name="Washer"), "Bolt is not in this client's catalogue"),
    (lambda w: w.rows("clients")[0].update(gstin=BHARAT), "registration"),
])
def test_what_the_client_has_not_got_is_named_and_the_sale_waits(world, change, words):
    change(world)
    _job, _answer, report = _import(world, SALE)
    assert report["failed"] == 1 and words in report["message"], report["message"]
    assert world.rows("client_sales_invoices") == []


def test_the_missing_are_said_before_anything_is_recorded(world):
    world.rows("customers")[0].update(name="Someone else")
    world.rows("service_catalogue")[1].update(name="Washer")
    _job, answer, _report = _import(world, SALE, PURCHASE)
    assert any("name 1 customer (Asha Traders); 1 stock item (Nut) this client has not got" in n for n in answer["notes"]), answer["notes"]


def test_a_sale_kept_on_a_ledger_alone_is_of_a_service_of_that_name_made_once(world):
    alone = [_voucher("Sales", str(n), "20250510", "Asha Traders", _entry("Machine sales", "1000.00", more="<GSTOVRDNTAXABILITY>Taxable</GSTOVRDNTAXABILITY>" + _rates(18)),
                      _entry("Asha Traders", "-1180.00"), _entry("CGST", "90.00"), _entry("SGST", "90.00")) for n in (21, 22)]
    _job, _a, report = _import(world, *alone)
    assert report["failed"] == 0, report["message"]
    (made,) = [r for r in world.rows("service_catalogue") if r["name"] == "Machine sales"]
    assert made["kind"] == "service" and {ln["service_catalogue_id"] for ln in world.rows("client_sales_invoice_lines")} == {made["id"]}
    ledger = next(a["id"] for a in world.rows("chart_of_accounts") if a["account_name"] == "Machine sales")
    assert {ln["income_account_id"] for ln in world.rows("client_sales_invoice_lines")} == {ledger}


def test_a_machine_sold_through_a_sales_voucher_is_not_made_a_sale_of_goods(world):
    asset = _voucher("Sales", "23", "20250510", "Asha Traders", _entry("State Bank 1234", "1000.00", more="<GSTOVRDNTAXABILITY>Taxable</GSTOVRDNTAXABILITY>" + _rates(18)),
                     _entry("Asha Traders", "-1180.00"), _entry("CGST", "90.00"), _entry("SGST", "90.00"))
    _job, _a, report = _import(world, asset)
    assert report["failed"] == 1 and "State Bank 1234 is not an income ledger" in report["message"]


def test_the_tax_withheld_in_tally_must_be_ours_or_the_bill_waits(world):
    bill = _voucher("Purchase", "2", "20250415", "Bharat Steel", _item("Bolt", "1 nos", "10000.00/nos", "-10000.00", None, kind="Exempt"), _entry("Bharat Steel", "9900.00"),
                    _entry("TDS 194C", "100.00"), REFERENCE="L/1", PARTYGSTIN=BHARAT)
    _job, _a, report = _import(world, bill)
    assert report["failed"] == 1 and "The TDS on this bill works out to ₹0.00 here and ₹100.00 was withheld" in report["message"]


# ── a draft that is edited ────────────────────────────────────────────────────

def test_an_edit_that_leaves_the_value_alone_keeps_the_tax_it_was_issued_with_and_another_value_does_not(world):
    from models.invoices import SalesInvoiceLineIn, SalesInvoiceUpdateIn
    odd = _sale(_item("Bolt", "1 nos", "1001.00/nos", "1001.00", 5), _entry("Asha Traders", "-1051.06"), _entry("CGST", "25.03"), _entry("SGST", "25.03"), number="31", PARTYGSTIN=ASHA)
    _import(world, odd)
    (invoice,) = world.rows("client_sales_invoices")
    assert (invoice["cgst_paise"], invoice["tax_as_printed"]) == (2503, True)

    def edit(rate):
        line = SalesInvoiceLineIn(description="Bolt, checked", quantity=1, rate_paise=rate, gst_rate_percent=5, service_catalogue_id="item-bolt")
        si.update_invoice(invoice["id"], SalesInvoiceUpdateIn(lines=[line]), PARTNER)
        return next(r for r in world.rows("client_sales_invoices") if r["id"] == invoice["id"])
    kept = edit(100100)
    assert (kept["cgst_paise"], kept["sgst_paise"], kept["tax_as_printed"], kept["total_paise"]) == (2503, 2503, True, 105106)
    changed = edit(200000)
    assert (changed["cgst_paise"], changed["tax_as_printed"], changed["total_paise"]) == (5000, False, 210000)


def test_no_request_can_say_what_an_invoice_was_issued_with():
    from models.invoices import SalesInvoiceIn, SalesInvoiceUpdateIn
    for model in (SalesInvoiceIn, SalesInvoiceUpdateIn):
        assert not {"printed", "source_key", "tax_as_printed"} & set(model.model_fields)


# ── what was received and paid against them ───────────────────────────────────

def _money(kind, number, day, party, amount, *bills, through="State Bank 1234", others=(), how="", instrument=""):
    """A receipt or a payment as Tally writes it: the party's line with the bills it is against, and the bank's."""
    sign = 1 if kind == "Receipt" else -1
    allocations = "".join(f"<BILLALLOCATIONS.LIST><NAME>{n}</NAME><BILLTYPE>{k}</BILLTYPE><AMOUNT>{sign * a:.2f}</AMOUNT></BILLALLOCATIONS.LIST>" for n, k, a in bills)
    moved = amount - sum(a for _n, a in others)
    bank = f"<BANKALLOCATIONS.LIST><TRANSACTIONTYPE>{how}</TRANSACTIONTYPE><INSTRUMENTNUMBER>{instrument}</INSTRUMENTNUMBER></BANKALLOCATIONS.LIST>" if how else ""
    return _voucher(kind, number, day, party, _entry(party, f"{sign * amount:.2f}", more=allocations), _entry(through, f"{-sign * moved:.2f}", more=bank),
                    *(_entry(n, f"{-sign * a:.2f}") for n, a in others))


def _received(world):
    return {r["receipt_date"]: r for r in world.rows("receipts")}


def _balance(world, name):
    ids = {a["id"] for a in world.rows("chart_of_accounts") if a["account_name"] == name}
    return sum(ln["debit_paise"] - ln["credit_paise"] for ln in world.rows("journal_lines") if ln["account_id"] in ids)


def test_money_goes_in_against_the_bills_tally_set_it_off_to(world):
    job, *_ = _import(world, SALE, PURCHASE, _money("Receipt", "3", "20250601", "Asha Traders", 5000, ("s/7", "Agst Ref", 5000), how="Cheque/DD", instrument="000123"),
                      _money("Payment", "4", "20250501", "Bharat Steel", 11800, ("BS/247", "Agst Ref", 11800), how="Inter Bank Transfer"))
    assert _put_in_the_books(world, job) == "1 invoice and 1 bill went in the books. 1 receipt and 1 payment went in, against the invoices and bills Tally set them off to."
    (invoice,), (bill,), (receipt,), (payment,) = (world.rows(t) for t in ("client_sales_invoices", "purchase_bills", "receipts", "purchase_payments"))
    assert (invoice["status"], invoice["paid_paise"], bill["status"], bill["paid_paise"]) == ("partially_paid", 500000, "paid", 1180000)
    assert (receipt["amount_paise"], receipt["unallocated_paise"], receipt["payment_mode"], receipt["reference_no"], receipt["bank_account_id"]) == (
        500000, 0, "cheque", "000123", "the-bank")
    assert receipt["notes"] == "Receipt 3 of 01 Jun 2025 in Tally." and (payment["amount_paise"], payment["payment_mode"]) == (1180000, "bank")
    assert _balance(world, "State Bank 1234") == 500000 - 1180000
    items = {i["tally_data"]["name"]: i["created_record_type"] for i in world.rows("tally_migration_items") if i["item_type"] == "journal"}
    assert items == {"Receipt 3 of 01 Jun 2025": "receipts", "Payment 4 of 01 May 2025": "purchase_payments"}
    # The file again: nothing is left to do and nothing is made twice.
    again, _a, report = _import(world, SALE, PURCHASE, _money("Receipt", "3", "20250601", "Asha Traders", 5000, ("s/7", "Agst Ref", 5000)))
    assert report["failed"] == 0 and tm.job_drafts(again["id"], current_user=PARTNER)["data"]["money"] == 0 and len(world.rows("receipts")) == 1


def test_an_advance_is_set_against_the_invoice_tally_later_took_it_off(world):
    sale = SALE.replace("<NAME>S/7</NAME><BILLTYPE>New Ref</BILLTYPE>", "<NAME>ADV 1</NAME><BILLTYPE>Agst Ref</BILLTYPE><BILLCREDITPERIOD></BILLCREDITPERIOD><AMOUNT>-2000.00"
                        "</AMOUNT></BILLALLOCATIONS.LIST><BILLALLOCATIONS.LIST><NAME>S/7</NAME><BILLTYPE>New Ref</BILLTYPE>").replace(
                            "<AMOUNT>-12508.00</AMOUNT></BILLALLOCATIONS.LIST>", "<AMOUNT>-10508.00</AMOUNT></BILLALLOCATIONS.LIST>")
    job, _a, report = _import(world, sale, _money("Receipt", "1", "20250501", "Asha Traders", 3000, ("ADV 1", "Advance", 3000)))
    assert report["failed"] == 0, report["message"]
    _put_in_the_books(world, job)
    (receipt,), (invoice,) = world.rows("receipts"), world.rows("client_sales_invoices")
    assert (receipt["unallocated_paise"], invoice["paid_paise"]) == (100000, 200000)


def test_the_tax_a_customer_took_off_is_on_the_receipt_and_settles_the_invoice_too(world):
    world.seed("chart_of_accounts", {"id": "00000099-0000-4000-8000-000000000000", "firm_id": FIRM, "client_id": CLIENT, "account_code": "T99", "account_name": "TDS deducted by customers",
                                     "account_type": "Asset", "account_subtype": "Current Asset", "is_active": True})
    job, *_ = _import(world, SALE, _money("Receipt", "3", "20250601", "Asha Traders", 12508, ("S/7", "Agst Ref", 12508), others=[("TDS deducted by customers", 106.00)]))
    _put_in_the_books(world, job)
    (receipt,), (invoice,) = world.rows("receipts"), world.rows("client_sales_invoices")
    assert (receipt["amount_paise"], receipt["tds_paise"], invoice["status"]) == (1240200, 10600, "paid")


def test_cash_goes_through_the_clients_own_cash_ledger_and_another_box_stays_an_entry(world):
    for at, name in ((80, "Cash"), (81, "Petty cash box")):
        world.seed("chart_of_accounts", {"id": f"000000{at}-0000-4000-8000-000000000000", "firm_id": FIRM, "client_id": CLIENT, "account_code": f"T{at}", "account_name": name,
                                         "account_type": "Asset", "account_subtype": "Cash", "is_active": True})
    job, _a, report = _import(world, SALE, _money("Receipt", "3", "20250601", "Asha Traders", 100, through="Cash"),
                              _money("Receipt", "4", "20250602", "Asha Traders", 50, through="Petty cash box"))
    assert "through one bank or cash ledger, came in as an entry, and is set against no invoice or bill." in report["message"]
    assert [e["reference_no"] for e in world.rows("journal_entries")] == ["Receipt 4"]
    _put_in_the_books(world, job)
    (receipt,) = world.rows("receipts")
    assert (receipt["payment_mode"], receipt["unallocated_paise"], _balance(world, "Cash"), _balance(world, "Petty cash box")) == ("cash", 10000, 10000, 5000)


def test_one_with_a_discount_or_a_second_party_on_it_stays_the_entry_it_was(world):
    world.seed("customers", {"id": "chitra", "firm_id": FIRM, "client_id": CLIENT, "name": "Chitra Stores", "state_code": "27", "opening_balance_paise": 0, "is_active": True})
    two = _voucher("Receipt", "6", "20250603", "Asha Traders", _entry("Asha Traders", "100.00"), _entry("Chitra Stores", "100.00"), _entry("State Bank 1234", "-200.00"))
    _import(world, SALE, _money("Receipt", "5", "20250602", "Asha Traders", 100, others=[("Rounding", 1.00)]), two)
    assert sorted(e["reference_no"] for e in world.rows("journal_entries")) == ["Receipt 5", "Receipt 6"]


def test_money_waits_for_its_bank_account_and_for_a_document_that_is_still_a_draft(world, monkeypatch):
    world.rows("bank_accounts")[0]["coa_account_id"] = None
    job, *_ = _import(world, SALE, _money("Receipt", "3", "20250601", "Asha Traders", 5000, ("S/7", "Agst Ref", 5000)))
    said = _put_in_the_books(world, job)
    assert "1 receipt or payment still waits: Receipt 3 of 01 Jun 2025. State Bank 1234 is not a bank account of this client yet" in said
    assert tm.job_drafts(job["id"], current_user=PARTNER)["data"] == {"invoices": 0, "bills": 0, "money": 1}
    world.rows("bank_accounts")[0]["coa_account_id"] = "00000000-0000-4000-8000-000000000000"
    assert _put_in_the_books(world, job) == "1 receipt went in, against the invoices and bills Tally set them off to."

    def refuse(**_):
        raise tm.HTTPException(status_code=422, detail="The month is filed.")
    monkeypatch.setattr(invoice_issue, "issue_invoice", refuse)
    second = _sale(_item("Bolt", "1 nos", "100.00/nos", "100.00"), _entry("Asha Traders", "-118.00", ("9", "New Ref")), _entry("CGST", "9.00"), _entry("SGST", "9.00"))
    job, *_ = _import(world, second, _money("Receipt", "8", "20250602", "Asha Traders", 118, ("9", "Agst Ref", 118)))
    assert "Receipt 8 of 02 Jun 2025. It settles 9, which is not in the books yet." in _put_in_the_books(world, job)


def test_a_bill_brought_in_with_the_opening_balances_is_settled_by_its_own_reference(world):
    world.seed("client_sales_invoices", {"id": "old", "firm_id": FIRM, "client_id": CLIENT, "customer_id": "asha", "invoice_no": "1 (Asha Traders)", "invoice_date": "2025-02-01",
                                         "status": "issued", "is_opening": True, "total_paise": 40000, "paid_paise": 0, "credited_paise": 0, "debit_note_paise": 0})
    job, *_ = _import(world, SALE, _money("Receipt", "3", "20250601", "Asha Traders", 500, ("1", "Agst Ref", 450), ("gone", "Agst Ref", 50)))
    said = _put_in_the_books(world, job)
    assert "1 names a bill that is not here, so that much stays on the party's account: Receipt 3 of 01 Jun 2025 (gone)." in said
    old = next(r for r in world.rows("client_sales_invoices") if r["id"] == "old")
    assert (old["paid_paise"], old["status"], world.rows("receipts")[0]["unallocated_paise"]) == (40000, "paid", 10000)


def test_tax_the_advance_should_have_borne_and_did_not_stops_the_payment(world):
    world.rows("vendors")[0].update(tds_applicable=True, tds_section="194C", pan="AABCB1234K", entity_type="company", is_resident=True)
    job, *_ = _import(world, PURCHASE, _money("Payment", "4", "20250501", "Bharat Steel", 200000))
    said = _put_in_the_books(world, job)
    assert "is an advance, on which the TDS works out to" in said and "₹0.00 was withheld. Record this payment here by hand, for the sum before the tax." in said, said
    assert world.rows("purchase_payments") == []


def test_undoing_forgets_what_waits_and_keeps_what_is_in_the_books(world):
    receipt = _money("Receipt", "3", "20250601", "Asha Traders", 5000, ("S/7", "Agst Ref", 5000))
    job, *_ = _import(world, SALE, receipt)
    undone = tm.rollback_import(job["id"], current_user=PARTNER)["data"]
    assert undone["rolled_back"] and tm.job_drafts(job["id"], current_user=PARTNER)["data"]["money"] == 0
    job, *_ = _import(world, SALE, receipt)
    _put_in_the_books(world, job)
    undone = tm.rollback_import(job["id"], current_user=PARTNER)["data"]
    assert "Receipt 3 of 01 Jun 2025 (in the books since)" in undone["message"] and len(world.rows("receipts")) == 1


def test_where_only_the_vouchers_are_chosen_a_receipt_is_the_entry_it_was(world):
    _import(world, _money("Receipt", "3", "20250601", "Asha Traders", 5000), types=("journals",))
    assert [e["reference_no"] for e in world.rows("journal_entries")] == ["Receipt 3"]


def test_one_that_is_a_receipt_here_is_not_posted_again_as_an_entry(world):
    receipt = _money("Receipt", "3", "20250601", "Asha Traders", 5000, ("S/7", "Agst Ref", 5000))
    job, *_ = _import(world, SALE, receipt)
    _put_in_the_books(world, job)
    _job, _a, report = _import(world, receipt, types=("journals",))
    assert report["failed"] == 1 and "It is in this client's books already, as a receipt." in report["message"], report["message"]


# ── the arithmetic of setting off, alone ─────────────────────────────────────

def _ref(name, kind, paise):
    return {"reference": name, "kind": kind, "amount_paise": paise}


def test_no_document_is_settled_for_more_than_it_has_left_or_than_the_reference_carries():
    first, second = settlements.paper("a", "1", 1000, [_ref("R1", "New Ref", 1000)]), settlements.paper("b", "2", 600, [_ref("ADV", "Agst Ref", 250), _ref("R2", "New Ref", 350)])
    against = settlements.set_off([_ref("r1", "Agst Ref", 1500), _ref("adv", "Advance", 900), _ref("", "On Account", 70)], [first, second], 2470)
    assert (against.paise, against.unknown, against.drafts) == ({"a": 1000, "b": 250}, [], [])
    # Nothing is taken off a document until the money is in the books, and then it is not there to settle again.
    assert first.left_paise == 1000
    against.recorded()
    assert (first.left_paise, second.left_paise, second.against) == (0, 350, {"adv": 0})
    assert settlements.set_off([_ref("R1", "Agst Ref", 1), _ref("ADV", "Advance", 1)], [first, second], 2).paise == {}


def test_a_credit_note_set_off_in_the_same_voucher_is_not_counted_as_money():
    invoice = settlements.paper("a", "1", 1000, [_ref("R1", "New Ref", 1000)])
    against = settlements.set_off([_ref("R1", "Agst Ref", 1000), _ref("CN 4", "Agst Ref", -100)], [invoice], 900)
    assert (against.paise, against.unknown) == ({"a": 900}, [])


def test_a_draft_and_a_bill_that_is_not_here_are_named():
    draft = settlements.paper("a", "INV 1", 1000, [_ref("R1", "New Ref", 1000)], draft=True)
    against = settlements.set_off([_ref("R1", "Agst Ref", 400), _ref("R9", "Agst Ref", 5)], [draft], 405)
    assert (against.drafts, against.unknown) == (["INV 1"], ["R9"])


def test_a_payment_the_wrong_way_round_or_through_two_ledgers_is_no_receipt_here():
    held = {"asha": ("customer", "c1"), "bank": ("account", {"account_subtype": "Bank Accounts", "account_name": "Bank"}),
            "tds": ("account", {"account_subtype": "Current Asset", "account_name": "TDS receivable"}), "discount": ("account", {"account_name": "Discount"})}

    def money(*lines, kind="Receipt"):
        said = [{"ledger_name": n, "is_debit": d, "amount_paise": a} for n, d, a in lines]
        return settlements.as_money({"base_type": kind, "lines": said}, lambda n: held.get(n, (None, None)))
    whole = money(("asha", False, 1000), ("bank", True, 900), ("tds", True, 100))
    assert (whole.party_id, whole.paid_paise, whole.tds_paise, whole.how, whole.cash) == ("c1", 900, 100, "bank", False)
    for other in (money(("asha", True, 1000), ("bank", False, 1000)), money(("asha", False, 1000), ("bank", True, 500), ("bank", True, 500)),
                  money(("asha", False, 1000), ("bank", True, 990), ("discount", True, 10)), money(("asha", False, 1000), ("nobody", True, 1000)),
                  money(("asha", True, 1000), ("bank", False, 1000), kind="Payment"), money(("asha", False, 1000), ("bank", True, 1000), kind="Contra")):
        assert other is None
