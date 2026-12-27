"""How much unused credit an exporter, or a client taxed more on its inputs than on its sales, may claim back (POST-C-039; CGST s.54(3), Rule 89(4) and (5)).

WHAT WAS MISSING
    The books held every figure of the claim but the shipping bill's FOB value, and a CA worked the formula in a spreadsheet.

WHAT THIS HOLDS
    * the two formulas as the rule words them, rounded down, head by head for an export and less the whole tax payable for an inverted claim;
    * a zero-rated service counts when it is both invoiced and paid for, whichever came first;
    * exports and SEZ supplies are separate claims over one adjusted total turnover, which leaves exempt supplies out and keeps exports made on payment of tax in;
    * Net ITC is Table 4(C) of the saved returns less the credit on capital goods, and a month with no saved return is refused, not read as nil;
    * a dollar invoice counts in rupees, and its payment at the rupees it brought in;
    * the periods the rule's own dates put out of reach are refused in words, and what the books cannot say is on the list to check.
"""
from __future__ import annotations

from datetime import date

import pytest

from domain.gst import refund_rule_89 as rule
from domain.reporting import refund_document
from domain.reporting.export_document import ExportRefused
from services import gst_refund_service as svc
from services import report_pdf_service, report_xlsx_service
from tests.e2e_harness import FakeDB

FIRM, CLIENT, GSTIN = "F", "C", "27AAPFU0939F1ZV"
L = 1_00_000_00


# ── the rule ─────────────────────────────────────────────────────────────────

def _turnover(goods=0, services=0, other=0, all_goods=None, all_services=None):
    return rule.Turnover(claimed_goods_paise=goods, claimed_services_paise=services, other_supplies_paise=other,
                         zero_rated_goods_paise=goods if all_goods is None else all_goods, zero_rated_services_paise=services if all_services is None else all_services)


def test_the_export_formula_is_turnover_times_credit_over_adjusted_total_turnover():
    got = rule.zero_rated(_turnover(goods=30 * L, services=10 * L, other=60 * L), {"igst": 5 * L, "cgst": 2 * L, "sgst": 2 * L, "cess": 0})
    assert got.by_head == {"igst": 2 * L, "cgst": 80_000_00, "sgst": 80_000_00, "cess": 0} and got.total_paise == 3 * L + 60_000_00


def test_a_part_of_a_paisa_is_never_claimed():
    got = rule.zero_rated(_turnover(goods=1, other=2), {"igst": 100, "cgst": 0, "sgst": 0, "cess": 0})
    assert got.by_head["igst"] == 33


def test_the_inverted_formula_takes_off_the_whole_tax_and_never_goes_below_nothing():
    t = _turnover(goods=80 * L, other=100 * L, all_goods=0)
    got = rule.inverted(t, {"igst": 0, "cgst": 5 * L, "sgst": 5 * L, "cess": 0}, 4 * L)
    assert (got.before_tax_payable_paise, got.total_paise) == (8 * L, 4 * L)
    assert rule.inverted(t, {"igst": 1 * L, "cgst": 0, "sgst": 0, "cess": 0}, 4 * L).total_paise == 0


@pytest.mark.parametrize("received, invoiced, counts", [
    ("2026-11-10", "2026-10-05", True),      # done before, paid in the period
    ("2026-10-10", "2026-11-05", True),      # paid in advance before, done in the period
    ("2026-11-10", "2026-12-05", False),     # an advance for a service not yet done
    ("2026-12-10", "2026-11-05", False),     # not yet paid
    ("2026-10-10", "2026-10-05", False)])    # an earlier claim's
def test_a_service_counts_when_it_is_both_invoiced_and_paid_for(received, invoiced, counts):
    assert rule.services_turnover([(received, invoiced, 500)], "2026-11-01", "2026-11-30") == (500 if counts else 0)


def test_the_days_the_rule_changed_are_kept():
    assert rule.refuse_a_period(date(2027, 1, 1), date(2027, 4, 30), inverted=False) and rule.refuse_a_period(date(2027, 1, 1), date(2027, 3, 31), inverted=True) is None
    assert "November 2026" in rule.refuse_a_period(date(2026, 10, 1), date(2026, 12, 31), inverted=True)
    assert rule.refuse_a_period(date(2024, 4, 1), date(2024, 6, 30), inverted=False) is None


def test_the_credit_on_capital_goods_comes_off_and_cannot_be_more_than_there_is():
    assert rule.net_itc({"igst": 100, "cgst": -5}, {"igst": 40})["igst"] == 60 and rule.net_itc({"cgst": -5}, {})["cgst"] == 0
    with pytest.raises(rule.RefundRefused, match="more than the IGST credit"):
        rule.net_itc({"igst": 100}, {"igst": 101})


def test_two_years_from_a_leap_day_is_the_28th():
    assert rule.two_years_after(date(2024, 2, 29)) == date(2026, 2, 28) and rule.two_years_after(date(2026, 11, 5)) == date(2028, 11, 5)


# ── against the books ────────────────────────────────────────────────────────

class World:
    def __init__(self):
        self.db, self.n = FakeDB(), 0
        self.db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "gstin": GSTIN, "entity_type": "Private Limited"})

    def invoice(self, on, lines, *, supply="taxable", kind="Regular", number=None, **over):
        self.n += 1
        iid = f"I{self.n}"
        tax = [ln.get("tax", 0) for ln in lines]
        self.db.seed("client_sales_invoices", {
            "id": iid, "firm_id": FIRM, "client_id": CLIENT, "customer_id": "CU", "invoice_no": number or f"INV-{self.n}", "invoice_date": on, "status": "issued",
            "supply_type": supply, "invoice_type": kind, "is_reverse_charge": False, "is_interstate": True, "supply_state_code": "96" if supply == "zero_rated" and kind == "Regular" else "29",
            "taxable_amount_paise": sum(ln["value"] for ln in lines), "igst_paise": sum(tax), "cgst_paise": 0, "sgst_paise": 0, "cess_paise": 0, "txn_currency": "INR",
            "is_opening": False, "deleted_at": None, "registration_gstin": None, "shipping_bill_no": None, "shipping_bill_date": None, "port_code": None, **over})
        for i, ln in enumerate(lines):
            self.db.seed("client_sales_invoice_lines", {"id": f"{iid}-{i}", "sales_invoice_id": iid, "hsn_sac": ln.get("hsn", "8471"), "is_service": ln.get("service"),
                                                        "taxable_amount_paise": ln.get("own", ln["value"]), "gst_rate_bps": ln.get("rate", 0), "igst_paise": ln.get("tax", 0),
                                                        "cgst_paise": 0, "sgst_paise": 0, "cess_paise": 0, "sort_order": i})
        return iid

    def paid(self, invoice_id, on, paise, **receipt):
        self.n += 1
        rid = f"R{self.n}"
        self.db.seed("receipts", {"id": rid, "firm_id": FIRM, "client_id": CLIENT, "receipt_date": on, "amount_paise": paise, "txn_amount": None, "txn_currency": "INR",
                                  "is_reversed": False, **receipt})
        self.db.seed("receipt_allocations", {"id": f"A{self.n}", "receipt_id": rid, "sales_invoice_id": invoice_id, "allocated_paise": paise,
                                             "allocated_txn": receipt.get("txn_amount"), "is_voided": False})

    def returned(self, period, *, igst=0, cgst=0, sgst=0, zero=0, status="submitted"):
        self.db.seed("gstr3b_returns", {"id": f"3B{period}", "firm_id": FIRM, "client_id": CLIENT, "period": period, "gstin": GSTIN, "status": status, "payload_json": {
            "itc_elg": {"itc_net": {"iamt": igst, "camt": cgst, "samt": sgst, "csamt": 0}}, "sup_details": {"osup_zero": {"txval": zero}}}})

    def work(self, claim="exports", start="112026", end="112026", **over):
        return svc.working(self.db, FIRM, CLIENT, claim=claim, from_month=start, to_month=end, gstin=GSTIN, **over)


@pytest.fixture
def w():
    return World()


def _goods_and_home_sales(w):
    w.invoice("2026-11-05", [{"value": 40 * L}], supply="zero_rated", number="EXP-1", shipping_bill_no="1234567", shipping_bill_date="2026-11-06", port_code="INNSA1")
    w.invoice("2026-11-10", [{"value": 50 * L, "rate": 1800, "tax": 9 * L}])
    w.invoice("2026-11-12", [{"value": 7 * L}], supply="exempt")
    w.returned("112026", igst=3_00_000, cgst=1_00_000, sgst=1_00_000, zero=40_00_000)


def test_an_exporter_of_goods(w):
    _goods_and_home_sales(w)
    w.invoice("2026-11-15", [{"value": 10 * L, "rate": 1800, "tax": 180_000_00}], supply="zero_rated")      # on payment of tax: in the total, not in the claim
    got = w.work()
    r = got["result"]
    assert (r["claimed_goods_paise"], r["other_supplies_paise"], r["zero_rated_goods_paise"], r["adjusted_total_paise"]) == (40 * L, 50 * L, 50 * L, 100 * L)
    assert r["refund_by_head"] == {"igst": 1_20_000_00, "cgst": 40_000_00, "sgst": 40_000_00, "cess": 0} and r["refund_paise"] == 2 * L
    assert [d["number"] for d in got["goods"]] == ["EXP-1"] and got["apply_by"]["day"] == "2028-11-06"
    assert any("FOB" in t for t in got["to_check"]) and not any("no shipping bill" in t for t in got["to_check"])
    assert any("the saved returns declare" in t for t in got["to_check"])      # the return says 40 lakh, the books 50


def test_what_the_ca_takes_off_the_goods_comes_off_both_sides(w):
    _goods_and_home_sales(w)
    r = w.work(take_off_goods_paise=10 * L)["result"]
    assert (r["claimed_goods_paise"], r["adjusted_total_paise"]) == (30 * L, 80 * L)
    with pytest.raises(rule.RefundRefused, match="more than the goods"):
        w.work(take_off_goods_paise=31 * L, not_claimed_goods_paise=10 * L)


def test_goods_not_claimed_for_stay_in_the_total_turnover(w):
    _goods_and_home_sales(w)
    r = w.work(not_claimed_goods_paise=10 * L)["result"]
    assert (r["claimed_goods_paise"], r["adjusted_total_paise"]) == (30 * L, 90 * L)


def test_a_credit_note_on_an_export_brings_the_claim_down(w):
    _goods_and_home_sales(w)
    w.db.seed("credit_notes", {"id": "CN", "firm_id": FIRM, "client_id": CLIENT, "customer_id": "CU", "sales_invoice_id": "I1", "credit_note_no": "CN-1", "credit_note_date": "2026-11-20",
                               "taxable_amount_paise": 4 * L, "igst_paise": 0, "cgst_paise": 0, "sgst_paise": 0, "cess_paise": 0, "status": "issued", "deleted_at": None})
    w.db.seed("credit_note_lines", {"id": "CNL", "credit_note_id": "CN", "hsn_sac": "8471", "taxable_amount_paise": 4 * L, "gst_rate_bps": 0, "sort_order": 0})
    r = w.work()["result"]
    assert r["claimed_goods_paise"] == 36 * L and r["adjusted_total_paise"] == 86 * L


def test_services_count_as_they_are_paid_for_and_in_the_rupees_received(w):
    one = w.invoice("2026-10-05", [{"value": 83_000_00, "own": 1_000_00, "hsn": "998314"}], supply="zero_rated", txn_currency="USD", txn_taxable=1_000_00)
    w.invoice("2026-11-07", [{"value": 5 * L, "hsn": "998314"}], supply="zero_rated")                        # invoiced, not paid
    w.invoice("2026-11-10", [{"value": 9_15_000_00, "rate": 1800, "tax": 1}])
    w.paid(one, "2026-11-20", 85_000_00, txn_currency="USD", txn_amount=1_000_00)
    w.returned("112026", igst=1_00_000, zero=5_00_000)
    got = w.work()
    r = got["result"]
    assert (r["claimed_services_paise"], r["zero_rated_services_paise"], r["adjusted_total_paise"]) == (85_000_00, 85_000_00, 10 * L)
    assert r["refund_paise"] == 8_500_00 and got["apply_by"]["day"] == "2028-11-20"
    assert [(p["invoice_no"], p["counted_paise"]) for p in got["payments"]] == [("INV-1", 85_000_00)]
    assert any("wait for the claim" in t and "INV-2" in t for t in got["to_check"])


def test_tax_the_customer_withheld_is_not_money_received(w):
    one = w.invoice("2026-11-05", [{"value": 5 * L, "hsn": "998314"}], supply="zero_rated")
    w.invoice("2026-11-10", [{"value": 5 * L, "rate": 1800, "tax": 90_000_00}])
    w.paid(one, "2026-11-20", 5 * L, amount_paise=4_50_000_00, tds_paise=50_000_00)
    w.returned("112026", igst=1_00_000, zero=5_00_000)
    got = w.work()
    assert got["result"]["claimed_services_paise"] == 4_50_000_00 and any("withheld tax" in t for t in got["to_check"])


def test_a_payment_for_goods_and_a_service_is_shared_between_them(w):
    one = w.invoice("2026-11-05", [{"value": 3 * L}, {"value": 1 * L, "hsn": "998314"}], supply="zero_rated")
    w.invoice("2026-11-10", [{"value": 6 * L, "rate": 1800, "tax": 1}])
    w.paid(one, "2026-11-20", 2 * L)
    w.returned("112026", igst=1_00_000, zero=4_00_000)
    r_ = w.work()["result"]
    assert (r_["claimed_goods_paise"], r_["claimed_services_paise"]) == (3 * L, 50_000_00)


def test_a_payment_reversed_or_taken_back_counts_nothing(w):
    one = w.invoice("2026-11-05", [{"value": 5 * L, "hsn": "998314"}], supply="zero_rated")
    w.invoice("2026-11-10", [{"value": 5 * L, "rate": 1800, "tax": 90_000_00}])
    w.paid(one, "2026-11-20", 5 * L, is_reversed=True)
    w.returned("112026", igst=1_00_000, zero=5_00_000)
    with pytest.raises(rule.RefundRefused, match="hold no supply"):
        w.work()


def test_a_sez_supply_is_a_claim_of_its_own_over_the_same_turnover(w):
    _goods_and_home_sales(w)
    w.invoice("2026-11-08", [{"value": 10 * L}], supply="zero_rated", kind="SEZ_without_payment", number="SEZ-1")
    got = w.work("sez")
    assert got["result"]["claimed_goods_paise"] == 10 * L and got["result"]["adjusted_total_paise"] == 100 * L and [d["number"] for d in got["goods"]] == ["SEZ-1"]
    assert got["apply_by"]["day"] == "2028-12-20"                                                              # the return for November is due on 20 December
    assert w.work()["result"]["claimed_goods_paise"] == 40 * L


def test_an_inverted_claim_asks_which_rates_and_takes_off_their_tax(w):
    w.invoice("2026-11-05", [{"value": 60 * L, "rate": 500, "tax": 3 * L}])
    w.invoice("2026-11-06", [{"value": 40 * L, "rate": 1800, "tax": 7_20_000_00}])
    w.returned("112026", igst=9_00_000)
    asked = w.work("inverted")
    assert asked["asks_for_rates"] and asked["result"] is None and [r["rate_bps"] for r in asked["rates"]] == [500, 1800]
    r = w.work("inverted", inverted_rates_bps=[500])["result"]
    assert (r["before_tax_payable_paise"], r["tax_payable_paise"], r["refund_paise"]) == (5_40_000_00, 3 * L, 2_40_000_00)


def test_cess_is_left_out_of_an_inverted_claim_and_said(w):
    w.invoice("2026-11-05", [{"value": 60 * L, "rate": 500, "tax": 3 * L}])
    w.returned("112026", igst=9_00_000)
    plain = w.work("inverted", inverted_rates_bps=[500])
    w.db.rows("gstr3b_returns")[0]["payload_json"]["itc_elg"]["itc_net"]["csamt"] = 5_00_000
    got = w.work("inverted", inverted_rates_bps=[500])
    assert got["result"]["refund_paise"] == plain["result"]["refund_paise"] == 6 * L and got["result"]["net_itc"]["cess"] == 0
    assert any("cess is left out" in t for t in got["to_check"]) and not any("cess is left out" in t for t in plain["to_check"])


def test_the_credit_on_capital_goods_is_suggested_from_the_bills_and_the_cas_word_wins(w):
    _goods_and_home_sales(w)
    w.db.seed("chart_of_accounts", {"id": "PM", "firm_id": FIRM, "client_id": CLIENT, "account_type": "Asset", "account_subtype": "Fixed Asset", "schedule_iii_mapping": None})
    w.db.seed("chart_of_accounts", {"id": "EXP", "firm_id": FIRM, "client_id": CLIENT, "account_type": "Expense", "account_subtype": "Indirect", "schedule_iii_mapping": None})
    w.db.seed("purchase_bills", {"id": "PB", "firm_id": FIRM, "client_id": CLIENT, "vendor_id": "V", "bill_no": "B1", "bill_date": "2026-11-03", "status": "received",
                                 "taxable_amount_paise": 10 * L, "igst_paise": 1_80_000_00, "deleted_at": None, "is_opening": False})
    for i, (account, tax) in enumerate((("PM", 90_000_00), ("EXP", 90_000_00))):
        w.db.seed("purchase_bill_lines", {"id": f"PL{i}", "bill_id": "PB", "expense_account_id": account, "service_catalogue_id": None, "itc_eligible": True,
                                          "igst_paise": tax, "cgst_paise": 0, "sgst_paise": 0, "cess_paise": 0})
    got = w.work()
    assert got["result"]["capital_goods"]["igst"] == 90_000_00 and got["result"]["net_itc"]["igst"] == 2_10_000_00 and not got["result"]["capital_goods_said"]
    assert w.work(capital_goods={"igst": 0})["result"]["net_itc"]["igst"] == 3 * L


def test_a_month_with_no_saved_return_is_refused_and_one_not_filed_is_said(w):
    _goods_and_home_sales(w)
    with pytest.raises(rule.RefundRefused, match="Oct 2026"):
        w.work(start="102026")
    w.returned("102026", status="draft")
    assert any("not recorded as filed here: Oct 2026" in t for t in w.work(start="102026")["to_check"])


def test_a_line_nobody_classified_is_named_and_nothing_is_worked_out(w):
    w.invoice("2026-11-05", [{"value": 5 * L, "hsn": ""}], supply="zero_rated", number="EXP-9")
    w.returned("112026", igst=1_00_000)
    with pytest.raises(rule.RefundRefused, match="EXP-9"):
        w.work()


@pytest.mark.parametrize("start, end, said", [("122026", "112026", "before the first"), ("112025", "112026", "at most 12"), ("xx", "112026", "Choose the first")])
def test_months_that_are_not_a_period_are_refused(w, start, end, said):
    with pytest.raises(rule.RefundRefused, match=said):
        w.work(start=start, end=end)


# ── the page ─────────────────────────────────────────────────────────────────

def _cells(doc):
    return {str(row.cells[0]): row.cells for t in doc.tables for row in t.rows}


def test_the_page_carries_the_workings_own_figures(w):
    _goods_and_home_sales(w)
    got = w.work(take_off_goods_paise=10 * L)
    doc = refund_document.document(got)
    cells = _cells(doc)
    assert cells["Turnover claimed for"][1] == 30 * L and cells["Adjusted total turnover"][1] == 80 * L
    assert cells["The most that can be claimed"][1] == got["result"]["refund_paise"]
    assert cells["Net credit that counts"][1:] == (3 * L, 1 * L, 1 * L, 0)
    assert any("filed on the portal" in n for n in doc.notes) and all(t in doc.notes for t in got["to_check"])
    who = {"holder": {"name": "Made-up Exports"}, "firm": {"name": "Made-up & Co"}}
    assert report_xlsx_service.build_report_xlsx(doc, **who)[:2] == b"PK" and report_pdf_service.build_report_pdf(doc, **who)[:4] == b"%PDF"


def test_nothing_is_printed_before_the_rates_are_chosen(w):
    w.invoice("2026-11-05", [{"value": 60 * L, "rate": 500, "tax": 3 * L}])
    w.returned("112026", igst=9_00_000)
    with pytest.raises(ExportRefused, match="Choose the rates"):
        refund_document.document(w.work("inverted"))
    doc = refund_document.document(w.work("inverted", inverted_rates_bps=[500]))
    assert _cells(doc)["5%"][1:] == (60 * L, 3 * L)


# ── the door ─────────────────────────────────────────────────────────────────

def test_the_route_reads_the_figures_and_refuses_in_words(w, monkeypatch):
    from fastapi.testclient import TestClient

    import main
    from core.auth import get_current_user
    from routers import gst_refunds
    _goods_and_home_sales(w)
    monkeypatch.setattr(gst_refunds.db_provider, "service_db_or_503", lambda _d: w.db)
    main.app.dependency_overrides[get_current_user] = lambda: {"id": "U", "auth_user_id": "A", "firm_id": FIRM, "role": "Partner", "permissions": None}
    try:
        web = TestClient(main.app)
        q = {"client_id": CLIENT, "claim": "exports", "from_month": "112026", "to_month": "112026"}
        ok = web.get("/api/gst-workspace/refund/working", params={**q, "take_off_goods_paise": 10 * L, "capital_igst_paise": 1 * L})
        assert ok.status_code == 200, ok.text
        r = ok.json()["data"]["result"]
        assert (r["claimed_goods_paise"], r["net_itc"]["igst"], r["capital_goods_said"]) == (30 * L, 2 * L, True)
        no = web.get("/api/gst-workspace/refund/working", params={**q, "to_month": "122026"})
        assert no.status_code == 422 and "Dec 2026" in no.text
        file = web.get("/api/gst-workspace/refund/export", params={**q, "format": "xlsx"})
        assert file.status_code == 200 and file.content[:2] == b"PK" and "gst-refund-exports" in file.headers["content-disposition"]
        assert web.get("/api/gst-workspace/refund/working", params={**q, "claim": "other"}).status_code == 422
    finally:
        main.app.dependency_overrides.pop(get_current_user, None)
