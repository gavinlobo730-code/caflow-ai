"""
GSTR-1 amendment tables — declaring a correction to a filed return.

CGST Act §37: a filed GSTR-1 cannot be revised. A correction is an amended entry
in a LATER period's return, and every amended entry has to identify the entry it
supersedes — original document number and date, or for B2C-others the original
month. Without that GSTN has nothing to match against.

Three things in here are easy to get wrong and each has statutory consequences:

  * amending in the table the document was ORIGINALLY filed in, not the one it
    now belongs to
  * the original reference keys — oinum/oidt for invoices, ont_num/ont_dt for
    notes; GSTN will not accept one spelling for the other
  * a document raised after filing is NOT an amendment and must not be given one
"""
from __future__ import annotations

import pytest

from domain.gst.amendment_proposal import propose
from domain.gst.amendments import (
    SECTION_TABLE, amendment_section_for, build_b2cs_amendment, build_document_amendment, group_amendments, merge_into_payload,
)
from domain.gst.exception_report import compare_payloads

AMOUNTS = {"taxable_paise": 100_000, "cgst_paise": 9_000, "sgst_paise": 9_000,
           "igst_paise": 0, "cess_paise": 0}
CUSTOMER = "27BBBBB1111B1ZN"


def _rows(taxable=1000.0, rate=18.0):
    return [{"num": 1, "itm_det": {"txval": taxable, "rt": rate, "camt": taxable * rate / 200, "samt": taxable * rate / 200, "csamt": 0.0}}]


def _invoice(**kw):
    """A registered customer's invoice as `gstr1_builder` writes it."""
    return {"inum": "INV-1", "idt": "10-06-2025", "val": 1180.0, "pos": "27", "rchrg": "N", "inv_typ": "R", "itms": _rows(), **kw}


def _note(**kw):
    return {"ntty": "C", "nt_num": "CN-1", "nt_dt": "11-06-2025", "val": 1180.0, "pos": "27", "rchrg": "N", "inv_typ": "R", "itms": _rows(), **kw}


def _amend(section="b2ba", original_no="INV-1", original_date="10-06-2025", corrected=None):
    return build_document_amendment(section, original_no=original_no, original_date=original_date, corrected=corrected or _invoice())


def _b2b(*invoices, ctin=CUSTOMER):
    return {"b2b": [{"ctin": ctin, "inv": list(invoices)}]}


def _proposed(filed, books):
    return propose(compare_payloads(filed, books), original_period="062025")


# ── which table corrects which ───────────────────────────────────────────────

@pytest.mark.parametrize("original,amendment,table", [
    ("b2b", "b2ba", "9A"),
    ("b2cl", "b2cla", "9A"),
    ("exp", "expa", "9A"),
    ("cdnr", "cdnra", "9C"),
    ("cdnur", "cdnura", "9C"),
])
def test_each_original_table_has_its_amendment_table(original, amendment, table):
    assert amendment_section_for(original) == amendment
    assert SECTION_TABLE[amendment] == table


def test_b2cs_amendments_are_table_10():
    assert SECTION_TABLE["b2csa"] == "10"


def test_an_unknown_section_has_no_amendment_table():
    """Better no proposal than a confidently wrong one."""
    assert amendment_section_for("b2cs") is None
    assert amendment_section_for("nonsense") is None


# ── the original reference ───────────────────────────────────────────────────

def test_an_invoice_amendment_carries_the_original_number_and_date():
    node = _amend()
    assert (node["oinum"], node["oidt"]) == ("INV-1", "10-06-2025")


def test_amending_a_redated_invoice_still_points_at_the_original():
    """What the portal finds the filed entry by is what was filed, never the corrected value."""
    node = _amend(corrected=_invoice(inum="INV-1A", idt="12-06-2025"))
    assert (node["oinum"], node["oidt"]) == ("INV-1", "10-06-2025")
    assert (node["inum"], node["idt"]) == ("INV-1A", "12-06-2025")


def test_a_note_amendment_uses_the_note_reference_keys():
    """ont_num / ont_dt, not oinum / oidt. GSTN will not accept the other."""
    node = _amend("cdnra", "CN-1", "11-06-2025", _note())
    assert (node["ont_num"], node["ont_dt"]) == ("CN-1", "11-06-2025")
    assert "oinum" not in node


@pytest.mark.parametrize("written", ["2025-06-10", "10-06-2025"])
def test_the_original_date_leaves_in_the_gstn_format(written):
    assert _amend(original_date=written)["oidt"] == "10-06-2025"


# ── the corrected entry, whole ───────────────────────────────────────────────

def test_an_amendment_restates_every_particular_of_the_entry():
    """It supersedes the filed entry, so what it leaves out is taken off the return. This was rebuilt from five totals: one row at a rate of nil,
    the customer's GSTIN where the place of supply belongs, and every note a credit note."""
    two_rates = _rows() + [{"num": 2, "itm_det": {"txval": 200.0, "rt": 5.0, "camt": 5.0, "samt": 5.0, "csamt": 0.0}}]
    entry = _invoice(pos="29", rchrg="Y", itms=two_rates)
    node = _amend(corrected=entry)
    assert {k: v for k, v in node.items() if k not in ("oinum", "oidt")} == entry
    assert _amend("cdnra", "DN-1", "11-06-2025", _note(ntty="D"))["ntty"] == "D"


def test_an_export_amendment_is_flat_and_carries_its_shipping_bill():
    export = {"inum": "EXP-1", "idt": "10-06-2025", "val": 1180.0, "sbpcode": "INMAA1", "sbnum": "1234567", "sbdt": "12-06-2025",
              "itms": [{"txval": 1000.0, "rt": 18.0, "iamt": 180.0, "csamt": 0.0}]}
    node = _amend("expa", "EXP-1", corrected=export)
    assert (node["sbnum"], node["sbdt"], node["sbpcode"]) == ("1234567", "12-06-2025", "INMAA1")
    assert node["itms"] == export["itms"], "an export's rate rows have no itm_det around them"


def test_a_b2cs_amendment_is_one_entry_for_the_place_with_every_rate():
    row = build_b2cs_amendment(original_month="062025", supply_type="INTRA", place_of_supply="27",
                               rows=[{"rate": 5.0, **{k: 0 for k in AMOUNTS}}, {"rate": 18.0, **AMOUNTS}])
    assert (row["omon"], row["sply_ty"], row["typ"], row["pos"]) == ("062025", "INTRA", "OE", "27")
    assert [(i["rt"], i["txval"]) for i in row["itms"]] == [(5.0, 0.0), (18.0, 1000.0)]
    assert "iamt" not in row["itms"][1] and row["itms"][1]["camt"] == 90.0


# ── grouping, which GSTN validates ───────────────────────────────────────────

def test_b2b_amendments_group_by_counterparty_gstin():
    grouped = group_amendments([{"section": "b2ba", "group": "27AAA", "node": _amend(original_no=n)} for n in ("A", "B")])
    assert len(grouped["b2ba"]) == 1
    assert grouped["b2ba"][0]["ctin"] == "27AAA"
    assert len(grouped["b2ba"][0]["inv"]) == 2


def test_different_counterparties_are_separate_groups():
    grouped = group_amendments([{"section": "b2ba", "group": g, "node": _amend()} for g in ("27AAA", "29BBB")])
    assert {g["ctin"] for g in grouped["b2ba"]} == {"27AAA", "29BBB"}


def test_note_amendments_group_under_nt_not_inv():
    grouped = group_amendments([{"section": "cdnra", "group": "27AAA", "node": _amend("cdnra", corrected=_note())}])
    assert "nt" in grouped["cdnra"][0]
    assert "inv" not in grouped["cdnra"][0]


def test_b2cl_amendments_group_by_place_of_supply():
    grouped = group_amendments([{"section": "b2cla", "group": "29", "node": _amend("b2cla")}])
    assert grouped["b2cla"][0]["pos"] == "29"


@pytest.mark.parametrize("section", ["cdnura", "b2csa"])
def test_the_flat_sections_are_not_grouped(section):
    grouped = group_amendments([{"section": section, "group": "", "node": {"x": 1}}])

    assert grouped[section] == [{"x": 1}]


# ── merging into a payload ───────────────────────────────────────────────────

def test_amendment_sections_are_added_to_the_payload():
    payload = {"gstin": "27AAAAA0000A1Z2", "fp": "072025", "b2b": [{"ctin": "x"}]}

    out = merge_into_payload(payload, {"b2ba": [{"ctin": "y"}]})

    assert out["b2ba"] == [{"ctin": "y"}]
    assert out["b2b"] == [{"ctin": "x"}], "the ordinary tables are untouched"


def test_an_empty_amendment_section_is_omitted_entirely():
    """A present-but-empty amendment table declares "there are no amendments",
    which is a different statement from not amending, and some validators
    reject it outright."""
    out = merge_into_payload({"fp": "072025"}, {"b2ba": [], "cdnra": []})

    assert "b2ba" not in out and "cdnra" not in out


def test_merging_does_not_mutate_the_original_payload():
    """The caller still needs the un-amended payload to show the CA what
    changed."""
    payload = {"fp": "072025"}

    merge_into_payload(payload, {"b2ba": [{"ctin": "y"}]})

    assert "b2ba" not in payload


# ── turning exception findings into proposals ────────────────────────────────

def _report(**kw):
    docs = {"missing_from_return": [], "missing_from_books": [],
            "amount_changed": [], "reclassified": []}
    docs.update(kw.pop("documents", {}))
    return {"documents": docs, "b2cs": {"changed": kw.pop("b2cs", [])}}


def test_a_changed_invoice_becomes_an_amendment_in_9A():
    out = _proposed(_b2b(_invoice()), _b2b(_invoice(val=1770.0, itms=_rows(1500.0))))
    assert out["counts"]["amendments"] == 1
    entry = out["entries"][0]
    assert (entry["section"], entry["table"], entry["group"]) == ("b2ba", "9A", CUSTOMER)
    assert entry["node"]["oinum"] == "INV-1"
    det = entry["node"]["itms"][0]["itm_det"]
    assert (det["txval"], det["rt"]) == (1500.0, 18.0)
    assert entry["node"]["pos"] == "27"


@pytest.mark.parametrize("books,words", [
    (_b2b(_invoice(), ctin="27CCCCC2222C1ZB"), "the customer's GSTIN"),
    (_b2b(_invoice(pos="29")), "the place of supply"),
    (_b2b(_invoice(rchrg="Y")), "reverse charge"),
    (_b2b(_invoice(idt="12-06-2025")), "the document's date"),
])
def test_a_particular_corrected_after_filing_is_amended_though_no_tax_moved(books, words):
    """The report used to say "the books still agree with the return as filed" while the customer's credit sat under a GSTIN the books had already
    corrected (CGST Act s.16(2)(aa))."""
    report = compare_payloads(_b2b(_invoice()), books)
    assert not report["clean"]
    assert [c["what"] for c in report["documents"]["particulars_changed"][0]["changed"]] == [words]
    entry = propose(report, original_period="062025")["entries"][0]
    assert entry["group"] == books["b2b"][0]["ctin"]
    assert words in entry["reason"]


def test_a_shipping_bill_that_came_after_filing_is_an_amendment():
    """GSTR-1 FAQ 24: received later, it is declared through the amendment section of the month it comes in."""
    export = {"inum": "EXP-1", "idt": "10-06-2025", "val": 1000.0, "sbpcode": "", "sbnum": "", "sbdt": "",
              "itms": [{"txval": 1000.0, "rt": 0, "iamt": 0.0, "csamt": 0.0}]}
    out = _proposed({"exp": [{"exp_typ": "WOPAY", "inv": [export]}]},
                    {"exp": [{"exp_typ": "WOPAY", "inv": [{**export, "sbnum": "1234567", "sbdt": "14-06-2025"}]}]})
    assert (out["entries"][0]["section"], out["entries"][0]["node"]["sbnum"]) == ("expa", "1234567")


def test_a_line_moved_to_another_rate_is_seen_though_the_totals_agree():
    def rows(first, second):
        return [{"num": n, "itm_det": {"txval": v, "rt": r, "camt": 50.0, "samt": 50.0, "csamt": 0.0}} for n, (r, v) in enumerate((first, second), 1)]
    report = compare_payloads(_b2b(_invoice(itms=rows((5.0, 600.0), (18.0, 400.0)))), _b2b(_invoice(itms=rows((5.0, 400.0), (18.0, 600.0)))))
    assert report["documents"]["particulars_changed"][0]["changed"][0]["what"] == "the rates of tax"


def test_a_return_stored_before_a_field_was_written_is_not_read_as_changed():
    """A note filed before the product wrote `inv_typ`, and an export stored with its rows wrapped, are the same documents."""
    old_note = {k: v for k, v in _note().items() if k != "inv_typ"}
    assert compare_payloads({"cdnr": [{"ctin": CUSTOMER, "nt": [old_note]}]}, {"cdnr": [{"ctin": CUSTOMER, "nt": [_note()]}]})["clean"]
    row = {"txval": 1000.0, "rt": 18.0, "iamt": 180.0, "csamt": 0.0}
    base = {"inum": "EXP-1", "idt": "10-06-2025", "val": 1180.0, "sbpcode": "", "sbnum": "", "sbdt": ""}
    wrapped = {"exp": [{"exp_typ": "WPAY", "inv": [{**base, "itms": [{"num": 1, "itm_det": {**row, "camt": 0.0, "samt": 0.0}}]}]}]}
    assert compare_payloads(wrapped, {"exp": [{"exp_typ": "WPAY", "inv": [{**base, "itms": [row]}]}]})["clean"]


def test_a_supply_now_declared_as_one_to_an_sez_is_amended_in_9A():
    """Tables 4A, 6B and 6C are one section told apart by the supply type, so 9A can carry the move."""
    out = _proposed(_b2b(_invoice()), _b2b(_invoice(inv_typ="SEWP")))
    assert (out["entries"][0]["section"], out["entries"][0]["node"]["inv_typ"]) == ("b2ba", "SEWP")


def test_a_move_to_another_section_is_for_the_ca_to_decide():
    """Filed as a supply to a registered customer and now an export: 9A's B2B table has nowhere to say what an export needs, and `expa` would amend an
    entry that was never there. This used to build an amended B2B entry with no customer, no date and no figures."""
    export = {"exp": [{"exp_typ": "WOPAY", "inv": [{"inum": "INV-1", "idt": "10-06-2025", "val": 1000.0, "sbpcode": "", "sbnum": "", "sbdt": "",
                                                    "itms": [{"txval": 1000.0, "rt": 0, "iamt": 0.0, "csamt": 0.0}]}]}]}
    out = _proposed(_b2b(_invoice()), export)
    assert out["entries"] == []
    question = out["needs_decision"][0]
    assert question["doc_no"] == "INV-1" and question["taxable_paise"] == 100_000
    assert "exports" in question["question"] and "registered customers" in question["question"]


def test_a_large_consumer_supply_cannot_change_its_place_by_amendment():
    """GSTR-1 manual, "9A - Amended B2C (Large) Invoice", step 14.3."""
    entry = {"inum": "L-1", "idt": "10-06-2025", "val": 354000.0,
             "itms": [{"num": 1, "itm_det": {"txval": 300000.0, "rt": 18.0, "iamt": 54000.0, "csamt": 0.0}}]}
    out = _proposed({"b2cl": [{"pos": "29", "inv": [entry]}]}, {"b2cl": [{"pos": "33", "inv": [entry]}]})
    assert out["entries"] == []
    assert "place of supply" in out["needs_decision"][0]["question"]


def test_a_b2cs_change_restates_every_rate_of_the_place():
    """The portal opens a month and place of supply as one (GSTR-1 manual, step 18.2), so a rate left out would read as withdrawn."""
    def row(rate, taxable, pos="27"):
        return {"sply_ty": "INTRA", "typ": "OE", "rt": rate, "pos": pos, "txval": taxable, "camt": taxable * rate / 200,
                "samt": taxable * rate / 200, "csamt": 0.0}
    out = _proposed({"b2cs": [row(5.0, 400.0), row(12.0, 100.0), row(18.0, 1000.0)]}, {"b2cs": [row(5.0, 400.0), row(18.0, 1300.0)]})
    assert len(out["entries"]) == 1
    node = out["entries"][0]["node"]
    assert (out["entries"][0]["section"], node["omon"], node["pos"]) == ("b2csa", "062025", "27")
    assert [(i["rt"], i["txval"]) for i in node["itms"]] == [(5.0, 400.0), (12.0, 0.0), (18.0, 1300.0)]


def test_an_invoice_raised_after_filing_is_carried_forward_not_amended():
    """It was never declared, so there is nothing to supersede. And it would
    otherwise fall through the floor entirely: gstr1_from_books selects by date
    range, so it is outside the current period's window as well as inside a
    closed one."""
    report = _report(documents={"missing_from_return": [{
        "doc_no": "INV-LATE", "doc_date": "10-06-2025", "section": "b2b",
        "counterparty": "27BBBBB1111B1ZN", **AMOUNTS,
    }]})

    out = propose(report, original_period="062025")

    assert out["counts"]["amendments"] == 0
    assert out["counts"]["carry_forward"] == 1
    assert out["carry_forward"][0]["doc_no"] == "INV-LATE"
    assert "ordinary table" in out["carry_forward"][0]["reason"]


def test_a_cancelled_document_is_not_resolved_silently():
    """Amend to nil, or raise a credit note? Different liabilities, and it
    depends on why it was cancelled. That is the CA's call."""
    report = _report(documents={"missing_from_books": [{
        "doc_no": "INV-1", "doc_date": "10-06-2025", "section": "b2b", **AMOUNTS,
    }]})

    out = propose(report, original_period="062025")

    assert out["counts"]["amendments"] == 0
    assert out["counts"]["needs_decision"] == 1
    assert "credit note" in out["needs_decision"][0]["question"]


def test_a_clean_period_proposes_nothing():
    out = propose(_report(), original_period="062025")

    assert out["counts"] == {"amendments": 0, "carry_forward": 0, "needs_decision": 0}


def test_the_proposal_names_the_rule_and_asks_for_review():
    out = propose(_report(), original_period="062025")

    assert "§37" in out["rule"]
    assert out["ca_review_required"] is True, "this proposes; it files nothing"


def test_an_empty_report_does_not_crash():
    assert propose({}, original_period="062025")["counts"]["amendments"] == 0
    assert propose(None, original_period="062025")["counts"]["amendments"] == 0
