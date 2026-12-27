"""What a filed GSTR-1 said of a supply through an e-commerce operator is corrected in Tables 14A and 15A (POST-A-916).

WHAT WAS MISSING
    The Amendments tab found the change and sent the CA to the portal to type it. The shape is GSTN's own offline tool's and the limits are its manual's.

WHAT THIS HOLDS
    * 14A finds a row by its month and operator and re-declares it whole; an operator who is gone is a nil row, one whose GSTIN was corrected is one entry;
    * 15A finds a document by its number and day, and a consumer row by its month, supplier and place, with every rate the place has;
    * a row nothing was filed for, a document gone from the books and one that would move to another part of the table are asked, never drafted;
    * a correction already filed is not proposed again, and the annual return's two rows are net of these amendments.
"""
from __future__ import annotations

import pytest

from domain.gst import ecommerce_operator as eco, exception_report, gstr9_builder as g9, operator_amendments as oa
from domain.gst.amendment_proposal import propose
from domain.gst.amendments import group_amendments, merge_into_payload
from services import gst_amendment_service as gas
from tests.test_a_supply_through_an_ecommerce_operator_is_on_its_own_rows import (  # noqa: F401 - db is the fixture
    APP, APP_TCS, BUYER, CLIENT, FIRM, GSTIN, KITCHEN, PERIOD, _invoice, _number, _one, db)

OTHER_APP = _number("29AAPFU0939F1Z")
OTHER_KITCHEN = _number("27AAFCK5555A1Z")


def _drift(db, filed):  # noqa: F811
    report = exception_report.compare_payloads(filed, _one(db)["payload"])
    return report, propose(report, original_period=PERIOD)


def _row(db, number):  # noqa: F811
    return next(r for r in db.rows("client_sales_invoices") if r["id"] == number)


# ── Table 14A ────────────────────────────────────────────────────────────────

def test_an_operators_total_that_moved_is_declared_whole(db):  # noqa: F811
    db.seed("client_sales_invoices", _invoice("S-1", 10_000_00, eco.PAYS_TAX, APP))
    filed = _one(db)["payload"]
    db.seed("client_sales_invoices", _invoice("S-9", 500_00, eco.PAYS_TAX, APP))
    report, asked = _drift(db, filed)
    assert not report["clean"] and asked["needs_decision"] == []
    [entry] = asked["entries"]
    assert (entry["table"], entry["node"]) == ("14A", {"omon": PERIOD, "oetin": APP, "etin": APP, "suppval": 10_500.0, "igst": 0.0, "cgst": 0.0, "sgst": 0.0, "cess": 0.0})
    assert group_amendments(asked["entries"]) == {"supecoa": {"paytxa": [entry["node"]]}}


def test_an_operator_who_is_gone_is_a_nil_row_and_one_whose_gstin_was_corrected_is_one_entry(db):  # noqa: F811
    db.seed("client_sales_invoices", _invoice("S-1", 10_000_00, eco.PAYS_TAX, APP))
    filed = _one(db)["payload"]
    _row(db, "S-1")["ecommerce_gstin"] = OTHER_APP
    _report, asked = _drift(db, filed)
    [entry] = asked["entries"]
    assert (entry["node"]["oetin"], entry["node"]["etin"], entry["node"]["suppval"]) == (APP, OTHER_APP, 10_000.0) and asked["needs_decision"] == []
    _row(db, "S-1")["status"] = "cancelled"
    _report, asked = _drift(db, filed)
    assert [e["node"]["suppval"] for e in asked["entries"] if e["section"] == "supecoa"] == [0.0]


def test_an_operator_recorded_after_the_return_is_asked_about_and_is_a_finding(db):  # noqa: F811
    """The sale itself was filed, so nothing but Table 14(a) moved: the return was called clean and the row was never spoken of."""
    db.seed("client_sales_invoices", _invoice("S-1", 10_000_00))
    db.seed("client_sales_invoices", _invoice("S-2", 1_000_00, eco.COLLECTS_TCS, APP_TCS))
    filed = _one(db)["payload"]
    _row(db, "S-1").update(ecommerce_supply=eco.COLLECTS_TCS, ecommerce_gstin=APP_TCS)
    report, asked = _drift(db, filed)
    assert (report["clean"], report["finding_count"]) == (False, 1)
    assert [(e["group"], e["node"]["suppval"]) for e in asked["entries"]] == [("clttxa", 11_000.0)]


def test_a_row_the_return_never_had_is_asked_about(db):  # noqa: F811
    db.seed("client_sales_invoices", _invoice("S-1", 10_000_00, eco.PAYS_TAX, APP))
    filed = _one(db)["payload"]
    db.seed("client_sales_invoices", _invoice("S-2", 700_00, eco.PAYS_TAX, OTHER_APP))
    _report, asked = _drift(db, filed)
    assert asked["entries"] == [] and [(q["taxable_paise"], "Table 14A corrects a row that was filed" in q["question"]) for q in asked["needs_decision"]] == [(700_00, True)]


# ── Table 15A ────────────────────────────────────────────────────────────────

@pytest.fixture
def filed_15(db):  # noqa: F811
    """One document between two registered persons, one from an unregistered supplier to a registered buyer, and one sale to a consumer from each kind of supplier."""
    for number, value, supplier, customer in (("O-1", 6_000_00, KITCHEN, "OFFICE"), ("O-2", 5_000_00, None, "OFFICE"), ("O-3", 4_000_00, KITCHEN, "WALKIN"), ("O-4", 3_000_00, None, "WALKIN")):
        db.seed("client_sales_invoices", _invoice(number, value, eco.CLIENT_IS_OPERATOR, supplier, customer=customer))
    return _one(db)["payload"]


def _change(db, number, **over):  # noqa: F811
    row = _row(db, number)
    if "taxable" in over:
        value = over.pop("taxable")
        row.update(taxable_amount_paise=value, cgst_paise=value * 25 // 1000, sgst_paise=value * 25 // 1000, total_paise=value * 105 // 100)
    row.update(over)


def test_every_row_of_table_15_carries_the_mark_gstns_tool_keeps_a_row_by(filed_15):
    """Its offline tool opens Table 15 without the mark, adds it up, and leaves it out of the file it makes. The other tables need none."""
    ecom = filed_15["ecom"]
    assert set(ecom) == {"b2b", "b2c", "urp2b", "urp2c"}
    rows = [i for k in ("b2b", "urp2b") for g in ecom[k] for i in g["inv"]] + ecom["b2c"] + ecom["urp2c"]
    assert len(rows) == 4 and all(r["flag"] == "N" for r in rows)


def test_nothing_moved_is_nothing_to_correct(db, filed_15):  # noqa: F811
    report, asked = _drift(db, filed_15)
    assert report["clean"] and not any(asked["counts"].values())


def test_each_part_of_table_15_is_corrected_in_its_own_shape(db, filed_15):  # noqa: F811
    for number, value in (("O-1", 6_600_00), ("O-2", 5_500_00), ("O-3", 4_400_00), ("O-4", 3_300_00)):
        _change(db, number, taxable=value)
    _report, asked = _drift(db, filed_15)
    ecoma = group_amendments(asked["entries"])["ecoma"]
    [b2ba], [b2ca], [urp2ba], [urp2ca] = (ecoma[k] for k in ("b2ba", "b2ca", "urp2ba", "urp2ca"))
    assert (b2ba["stin"], b2ba["rtin"]) == (KITCHEN, BUYER) and urp2ba["rtin"] == BUYER and b2ca["stin"] == KITCHEN
    doc = b2ba["inv"][0]
    assert (doc["oinum"], doc["oidt"], doc["inum"], doc["idt"], doc["val"], doc["pos"]) == ("O-1", "10-06-2025", "O-1", "10-06-2025", 6_930.0, "27")
    assert doc["itms"][0]["itm_det"] == {"txval": 6_600.0, "rt": 5, "camt": 165.0, "samt": 165.0, "csamt": 0.0}
    assert b2ca["posItms"] == [{"omon": PERIOD, "pos": "27", "sply_ty": "INTRA", "itms": [{"rt": 5, "txval": 4_400.0, "camt": 110.0, "samt": 110.0, "csamt": 0.0}], "flag": "N"}]
    assert (urp2ca["omon"], urp2ca["itms"][0]["txval"]) == (PERIOD, 3_300.0) and "stin" not in urp2ca
    assert all(row["flag"] == "N" for row in (doc, urp2ba["inv"][0], urp2ca))


def test_a_rate_the_place_no_longer_has_goes_at_nil(db, filed_15):  # noqa: F811
    _change(db, "O-3", cgst_paise=36_000, sgst_paise=36_000)       # 18%, filed at 5%
    _report, asked = _drift(db, filed_15)
    [entry] = asked["entries"]
    assert [(r["rt"], r["txval"]) for r in entry["node"]["itms"]] == [(5, 0.0), (18, 4_000.0)]


def test_a_date_alone_is_corrected_and_the_filed_day_is_what_it_is_found_by(db, filed_15):  # noqa: F811
    _change(db, "O-1", invoice_date="2025-06-12")
    report, asked = _drift(db, filed_15)
    node = asked["entries"][0]["node"]
    assert not report["clean"] and (node["oidt"], node["idt"]) == ("10-06-2025", "12-06-2025")


def test_a_document_that_went_or_would_change_its_part_is_asked_and_a_new_one_is_carried_forward(db, filed_15):  # noqa: F811
    _change(db, "O-1", status="cancelled")
    _change(db, "O-2", ecommerce_gstin=KITCHEN)
    db.seed("client_sales_invoices", _invoice("O-8", 800_00, eco.CLIENT_IS_OPERATOR, KITCHEN, customer="OFFICE"))
    _report, asked = _drift(db, filed_15)
    assert asked["entries"] == [] and [c["doc_no"] for c in asked["carry_forward"]] == ["O-8"]
    said = {q["doc_no"]: q["question"] for q in asked["needs_decision"]}
    assert "Amend the entry to nil" in said["O-1"] and "cannot move it" in said["O-2"]


def test_a_supplier_with_no_consumer_row_filed_is_asked_and_a_new_place_is_added(db, filed_15):  # noqa: F811
    db.seed("client_sales_invoices", _invoice("O-5", 900_00, eco.CLIENT_IS_OPERATOR, OTHER_KITCHEN))
    db.seed("client_sales_invoices", _invoice("O-6", 1_000_00, eco.CLIENT_IS_OPERATOR, KITCHEN, supply_state_code="29", is_interstate=True, igst_paise=50_00, cgst_paise=0, sgst_paise=0))
    _report, asked = _drift(db, filed_15)
    assert [(e["node"]["pos"], e["node"]["itms"][0]["iamt"]) for e in asked["entries"]] == [("29", 50.0)]
    assert len(asked["needs_decision"]) == 1 and OTHER_KITCHEN in asked["needs_decision"][0]["doc_no"]


# ── once filed ───────────────────────────────────────────────────────────────

def test_what_a_later_return_declared_is_read_back_and_not_proposed_again(db, filed_15):  # noqa: F811
    db.seed("client_sales_invoices", _invoice("S-1", 10_000_00, eco.PAYS_TAX, APP))
    filed = _one(db)["payload"]
    for number in ("O-1", "O-2", "O-3", "O-4"):
        _change(db, number, taxable=9_000_00)
    _change(db, "S-1", taxable=11_000_00, cgst_paise=0, sgst_paise=0)
    _report, asked = _drift(db, filed)
    july = merge_into_payload({}, group_amendments(asked["entries"]))
    assert len(asked["entries"]) == 5 and len(gas.declared_entries(july)) == 5
    fresh, already = gas.split_already_declared(asked["entries"], PERIOD, "082025", [("072025", gas.declared_entries(july))])
    assert fresh == [] and {a["table"] for a in already} == {"14A", "15A"} and all(a["original_ref"] for a in already)


def _year(*months, later=()):
    out = g9.build_gstr9(financial_year="2025-26", gstin=GSTIN, months=[g9.MonthlyReturn(p, gstr1_status="submitted", gstr1_payload=body) for p, body in months],
                         **({"later_returns": [g9.LaterReturn(p, gstr1_status="submitted", gstr1_payload=body) for p, body in later]} if later else {}))
    return out, {r.code: r for t in out.tables.values() for r in (t if isinstance(t, list) else [])}


def test_the_annual_returns_two_rows_are_net_of_these_amendments(db, filed_15):  # noqa: F811
    db.seed("client_sales_invoices", _invoice("S-1", 10_000_00, eco.PAYS_TAX, APP))
    filed = _one(db)["payload"]
    _change(db, "O-1", taxable=6_600_00)
    _change(db, "O-3", taxable=3_000_00)
    _change(db, "S-1", taxable=12_000_00, cgst_paise=0, sgst_paise=0)
    _report, asked = _drift(db, filed)
    july = merge_into_payload({}, group_amendments(asked["entries"]))
    _out, row = _year((PERIOD, filed), ("072025", july))
    assert (row["4G1"].txval, row["5C1"].txval) == (18_000_00 + 600_00 - 1_000_00, 12_000_00)
    assert row["4G1"].camt == 450_00 + 15_00 - 25_00 and row["5C1"].camt == 0
    # Amended twice, the second is measured against the first.
    _out, twice = _year((PERIOD, filed), ("072025", july), ("082025", july))
    assert (twice["4G1"].txval, twice["5C1"].txval) == (row["4G1"].txval, row["5C1"].txval)
    # What it corrects is in a month this product does not hold: named, never guessed.
    out, _row_ = _year(("072025", july))
    assert any("O-1" in g for g in out.gaps)


def test_entries_of_reads_what_was_grouped():
    groups = [{"section": "ecoma", "group": g, "node": {"n": i}} for i, g in enumerate(("b2ba|A|B", "b2ba|A|B", "b2ba|A|C", "b2ca|A", "urp2ba|B", "urp2ca"))]
    groups += [{"section": "supecoa", "group": g, "node": {"n": g}} for g in ("clttxa", "paytxa")]
    payload = group_amendments(groups)
    assert len(payload["ecoma"]["b2ba"]) == 2
    assert sorted(map(str, oa.entries_of(payload))) == sorted(map(str, groups))
