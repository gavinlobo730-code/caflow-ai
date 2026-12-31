"""The two refund claims CGST Rule 89 left by hand: months before 1 November 2026, and from 1 April 2027 the capital goods' sixtieths (POST-A-918).

READ FROM Notification 05/2026-Central Tax, paragraph 19(v) and (vi) (docs/compliance/sources/gst-notifications/05-2026-central-tax.txt), and for the formula
before it Notification 14/2022-Central Tax. The published text works no example, so the figures here are the formula's own, worked by hand in each test.
"""
from __future__ import annotations

import pytest

from domain.gst import refund_rule_89 as rule
from domain.reporting import refund_document
from tests.test_the_refund_of_unused_credit_is_worked_from_the_books_and_the_returns import CLIENT, FIRM, L, World, _cells, _turnover

ITS_CLIENTS = {"F": ["C"]}

HEADS = ("igst", "cgst", "sgst", "cess")


def _heads(**of):
    return {h: of.get(h, 0) for h in HEADS}


# ── the sixtieths ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("last, first", [("2027-03", None), ("2027-04", "2027-04"), ("2028-01", "2027-04"), ("2032-03", "2027-04"), ("2032-04", "2027-05")])
def test_goods_count_from_april_2027_and_for_sixty_months(last, first):
    assert rule.first_month_of_capital_goods(last) == first


@pytest.mark.parametrize("availed, first, last, months", [
    ("2027-04", "2027-04", "2027-04", 1),    # the month it was availed in is the first of the sixty
    ("2027-04", "2027-04", "2027-06", 3),
    ("2027-05", "2027-04", "2027-06", 2),    # availed in the middle of the claim
    ("2027-04", "2032-03", "2032-03", 1),    # the sixtieth month
    ("2027-04", "2032-02", "2032-04", 0),    # its month is more than fifty-nine before the last one, so the clause leaves it out whole
    ("2027-03", "2027-04", "2027-06", 0),    # availed before 1 April 2027
    ("2027-07", "2027-04", "2027-06", 0)])   # not yet availed
def test_a_sixtieth_for_each_month_of_the_claim(availed, first, last, months):
    assert rule.capital_goods_share({availed: _heads(igst=60_000)}, first, last)["igst"] == months * 1_000


def test_the_share_is_added_up_before_a_part_of_a_paisa_is_dropped_and_has_no_cess():
    got = rule.capital_goods_share({"2027-04": _heads(cgst=100, sgst=100, cess=6_000), "2027-05": _heads(cgst=100, sgst=100)}, "2027-04", "2027-06")
    assert got == _heads(cgst=(300 + 200) // 60, sgst=(300 + 200) // 60)


def test_an_exporters_credit_is_held_to_the_returns_and_an_inverted_claims_is_not():
    credit, share = _heads(igst=90), _heads(igst=20)
    assert rule.with_capital_goods(credit, share, _heads(igst=100)) == (_heads(igst=100), True)
    assert rule.with_capital_goods(credit, share, _heads(igst=500)) == (_heads(igst=110), False)
    assert rule.with_capital_goods(credit, share) == (_heads(igst=110), False)


# ── the months before 1 November 2026 ────────────────────────────────────────

def test_the_older_formula_takes_off_the_tax_in_the_proportion_of_goods_to_all_credit():
    # 80 of 100 turnover; credit 10 L on goods and 2 L 50 on services; tax 4 L. 8 L less 4 L x 10 / 12.5 = 3 L 20.
    t = _turnover(goods=80 * L, other=100 * L, all_goods=0)
    assert rule.inverted_before_the_change(t, 10 * L, 12 * L + 50_000_00, 4 * L) == 8 * L - 3 * L - 20_000_00
    assert rule.inverted_before_the_change(t, 0, 0, 4 * L) == 0
    assert rule.inverted_before_the_change(_turnover(goods=1, other=1, all_goods=0), 2, 3, 1) == 1     # two-thirds of a paisa of tax comes off as one


def test_services_come_off_after_capital_goods_and_neither_can_be_more_than_there_is():
    assert rule.net_itc(_heads(igst=100), _heads(igst=40), _heads(igst=50))["igst"] == 10
    with pytest.raises(rule.RefundRefused, match="IGST on services is more than"):
        rule.net_itc(_heads(igst=100), _heads(igst=40), _heads(igst=61))


@pytest.fixture
def w():
    world = World()
    world.db.seed("chart_of_accounts", {"id": "PM", "firm_id": FIRM, "client_id": CLIENT, "account_type": "Asset", "account_subtype": "Fixed Asset", "schedule_iii_mapping": None})
    world.db.seed("chart_of_accounts", {"id": "EXP", "firm_id": FIRM, "client_id": CLIENT, "account_type": "Expense", "account_subtype": "Indirect", "schedule_iii_mapping": None})
    return world


def _bill(w, number, on, lines, **over):
    w.db.seed("purchase_bills", {"id": number, "firm_id": FIRM, "client_id": CLIENT, "vendor_id": "V", "bill_no": number, "bill_date": on, "status": "received", "txn_currency": "INR",
                                 "taxable_amount_paise": sum(ln.get("value", 0) for ln in lines), "igst_paise": sum(ln["tax"] for ln in lines), "cgst_paise": 0, "sgst_paise": 0,
                                 "cess_paise": 0, "deleted_at": None, "is_opening": False, **over})
    for i, ln in enumerate(lines):
        w.db.seed("purchase_bill_lines", {"id": f"{number}-{i}", "bill_id": number, "hsn_sac": ln.get("hsn"), "expense_account_id": ln.get("account", "EXP"),
                                          "service_catalogue_id": ln.get("item"), "itc_eligible": ln.get("eligible", True), "taxable_amount_paise": ln.get("value", 0),
                                          "igst_paise": ln.get("own", ln["tax"]), "cgst_paise": 0, "sgst_paise": 0, "cess_paise": 0})


def _returned(w, month, igst, zero=0):
    """A saved return's payload is in rupees."""
    w.returned(month, igst=igst // 100, zero=zero // 100)


def _inverted_sales(w, on):
    w.invoice(on, [{"value": 80 * L, "rate": 500, "tax": 4 * L}])
    w.invoice(on, [{"value": 20 * L, "rate": 1800, "tax": 3 * L + 60_000_00}])


def _october(w):
    _inverted_sales(w, "2026-10-05")
    _returned(w, "102026", 12 * L + 50_000_00)


def test_october_2026_leaves_out_the_credit_on_services_and_gives_the_older_figure_beside_it(w):
    _october(w)
    _bill(w, "B1", "2026-10-03", [{"hsn": "5208", "tax": 10 * L}, {"hsn": "998821", "tax": 2 * L + 50_000_00}, {"hsn": "998821", "tax": 9 * L, "eligible": False}])
    got = w.work("inverted", "102026", "102026", inverted_rates_bps=[500])
    r = got["result"]
    assert (r["services_apply"], r["services"]["igst"], r["net_itc"]["igst"]) == (True, 2 * L + 50_000_00, 10 * L)
    assert r["refund_paise"] == 8 * L - 4 * L
    assert any("which would give Rs. 4,80,000" in t or "which would give ₹4,80,000" in t for t in got["to_check"]), got["to_check"]
    assert _cells(refund_document.document(got))["Less: credit on services before 1 November 2026"][1] == -(2 * L + 50_000_00)


def test_a_bill_with_no_code_is_named_until_it_is_coded_or_the_ca_says_the_figure(w):
    _october(w)
    _bill(w, "B1", "2026-10-03", [{"hsn": None, "tax": 1 * L}])
    with pytest.raises(rule.RefundRefused, match="B1"):
        w.work("inverted", "102026", "102026", inverted_rates_bps=[500])
    r = w.work("inverted", "102026", "102026", inverted_rates_bps=[500], services_before_november_2026={"igst": 1 * L})["result"]
    assert r["services_said"] and r["net_itc"]["igst"] == 11 * L + 50_000_00


def test_the_items_own_answer_comes_before_the_code(w):
    _october(w)
    w.db.seed("service_catalogue", {"id": "IT", "firm_id": FIRM, "client_id": CLIENT, "kind": "service"})
    _bill(w, "B1", "2026-10-03", [{"hsn": None, "item": "IT", "tax": 1 * L}])
    assert w.work("inverted", "102026", "102026", inverted_rates_bps=[500])["result"]["services"]["igst"] == 1 * L


def test_a_service_sent_back_to_its_supplier_takes_its_credit_back(w):
    _october(w)
    _bill(w, "B1", "2026-10-03", [{"hsn": "998821", "tax": 2 * L}])
    w.db.seed("debit_notes", {"id": "DN", "firm_id": FIRM, "client_id": CLIENT, "debit_note_no": "DN-1", "debit_note_date": "2026-10-20", "status": "issued", "purchase_bill_id": "B1",
                              "igst_paise": 50_000_00, "taxable_amount_paise": 0, "deleted_at": None})
    w.db.seed("debit_note_lines", {"id": "DL", "debit_note_id": "DN", "hsn_sac": "998821", "service_catalogue_id": None, "itc_eligible": True, "igst_paise": 50_000_00,
                                   "cgst_paise": 0, "sgst_paise": 0, "cess_paise": 0})
    assert w.work("inverted", "102026", "102026", inverted_rates_bps=[500])["result"]["services"]["igst"] == 1 * L + 50_000_00


def test_a_claim_across_the_change_leaves_out_only_the_earlier_services_and_has_no_older_figure(w):
    _october(w)
    _returned(w, "112026", 3 * L)
    _bill(w, "B1", "2026-10-03", [{"hsn": "998821", "tax": 2 * L}])
    _bill(w, "B2", "2026-11-03", [{"hsn": "998821", "tax": 1 * L}])
    got = w.work("inverted", "102026", "112026", inverted_rates_bps=[500])
    assert got["result"]["services"]["igst"] == 2 * L and got["result"]["net_itc"]["igst"] == 13 * L + 50_000_00
    assert not any("The rule before it" in t for t in got["to_check"])


def test_an_exporters_claim_and_a_later_inverted_one_leave_out_no_services(w):
    _october(w)
    _returned(w, "112026", 3 * L)
    _inverted_sales(w, "2026-11-05")
    w.invoice("2026-10-06", [{"value": 40 * L}], supply="zero_rated", number="EXP-1", shipping_bill_no="1", shipping_bill_date="2026-10-06", port_code="INNSA1")
    _bill(w, "B1", "2026-10-03", [{"hsn": None, "tax": 1 * L}])
    _bill(w, "B2", "2026-11-03", [{"hsn": None, "tax": 1 * L}])
    for claim, month in (("exports", "102026"), ("inverted", "112026")):
        r = w.work(claim, month, month, inverted_rates_bps=[500], services_before_november_2026={"igst": 1 * L})["result"]
        assert not r["services_apply"] and r["services"]["igst"] == 0 and not r["services_said"]


# ── from April 2027 ──────────────────────────────────────────────────────────

def _exporter_in(w, month, on, credit):
    w.invoice(on, [{"value": 50 * L}], supply="zero_rated", number=f"EXP-{month}", shipping_bill_no="1", shipping_bill_date=on, port_code="INNSA1")
    w.invoice(on, [{"value": 50 * L, "rate": 1800, "tax": 9 * L}])
    _returned(w, month, credit, 50 * L)


def test_a_machine_bought_in_april_2027_gives_a_sixtieth_in_each_later_month(w):
    _bill(w, "M", "2027-04-10", [{"hsn": "8445", "account": "PM", "tax": 60 * L}])
    _exporter_in(w, "042027", "2027-04-05", 63 * L)
    _exporter_in(w, "052027", "2027-05-05", 3 * L)
    april = w.work("exports", "042027", "042027")
    r = april["result"]
    assert (r["capital_goods"]["igst"], r["capital_share"]["igst"], r["net_itc"]["igst"], r["refund_paise"]) == (60 * L, 1 * L, 4 * L, 2 * L)
    assert _cells(refund_document.document(april))["Add: a sixtieth a month of the credit on capital goods"][1] == 1 * L
    assert any("there are none" in t for t in april["to_check"])
    may = w.work("exports", "052027", "052027")
    # Nothing bought in May, so nothing comes off; the April machine's share joins, and the returns' own 3 L is the most that counts.
    assert (may["result"]["capital_goods"]["igst"], may["result"]["capital_share"]["igst"], may["result"]["net_itc"]["igst"]) == (0, 1 * L, 3 * L)
    assert any("held to Table 4(C)" in t for t in may["to_check"])


def test_the_ca_may_say_the_share_and_march_2027_has_none(w):
    _bill(w, "M", "2027-03-10", [{"hsn": "8445", "account": "PM", "tax": 60 * L}])
    _exporter_in(w, "032027", "2027-03-05", 63 * L)
    _exporter_in(w, "042027", "2027-04-05", 5 * L)
    march = w.work("exports", "032027", "032027", capital_goods_share={"igst": 1 * L})["result"]
    assert not march["capital_goods_count"] and march["capital_share"]["igst"] == 0 and march["net_itc"]["igst"] == 3 * L
    april = w.work("exports", "042027", "042027")["result"]
    assert april["capital_goods_count"] and april["capital_share"]["igst"] == 0
    assert w.work("exports", "042027", "042027", capital_goods={"igst": 2 * L}, capital_goods_share={"igst": 50_000_00})["result"]["net_itc"]["igst"] == 3 * L + 50_000_00


def test_a_foreign_suppliers_machine_is_read_in_rupees(w):
    # USD 1,000 at Rs. 90: the line holds 18,000 of its own cents of tax, the header Rs. 16,200.
    _bill(w, "F", "2027-04-10", [{"hsn": "8445", "account": "PM", "value": 1_000_00, "tax": 16_200_00, "own": 180_00}], txn_currency="USD", txn_taxable=1_000_00,
          taxable_amount_paise=90_000_00)
    _exporter_in(w, "042027", "2027-04-05", 5 * L)
    assert w.work("exports", "042027", "042027")["result"]["capital_goods"]["igst"] == 16_200_00


def test_the_route_takes_the_two_new_figures(w, monkeypatch):
    from fastapi.testclient import TestClient

    import main
    from core.auth import get_current_user
    from routers import gst_refunds
    _october(w)
    _exporter_in(w, "042027", "2027-04-05", 5 * L)
    monkeypatch.setattr(gst_refunds.db_provider, "service_db_or_503", lambda _d: w.db)
    main.app.dependency_overrides[get_current_user] = lambda: {"id": "U", "auth_user_id": "A", "firm_id": FIRM, "role": "Partner", "permissions": None}
    try:
        web = TestClient(main.app)
        old = web.get("/api/gst-workspace/refund/working", params={"client_id": CLIENT, "claim": "inverted", "from_month": "102026", "to_month": "102026", "rate_bps": 500,
                                                                   "services_igst_paise": 1 * L})
        assert old.status_code == 200 and old.json()["data"]["result"]["net_itc"]["igst"] == 11 * L + 50_000_00, old.text
        new = web.get("/api/gst-workspace/refund/working", params={"client_id": CLIENT, "claim": "exports", "from_month": "042027", "to_month": "042027", "capital_igst_paise": 1 * L,
                                                                   "share_igst_paise": 100})
        assert new.status_code == 200 and new.json()["data"]["result"]["net_itc"]["igst"] == 4 * L + 100, new.text
    finally:
        main.app.dependency_overrides.pop(get_current_user, None)
