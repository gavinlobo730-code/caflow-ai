"""The GSTR-1 file has the shape GSTN's own tool gives one, and nothing in it is a row that tool refuses (POST-A-803).

The keys below are read off GSTN's Returns Offline Tool V3.2.4, `utility/returnStructure.js`, `getInv` and `getItm`; the lines are kept word for word in
docs/compliance/sources/gst-offline-utilities/gstr1-offline-tool/what-the-tool-writes-and-refuses.txt. Keys the tool itself leaves off when they are
empty (`etin`, `diff_percent`) or adds only for its own screens (`cname`, `diffval`, `chksum` and the like) are not among them.

This proves the shape and the tool's written rules. What the tool itself did with these files is in
`test_the_gst_departments_own_tools_took_our_files.py` (POST-C-032).
"""
from __future__ import annotations

import copy

import pytest

from domain.gst import gstn_offline_rules
from domain.gst.amendment_proposal import propose
from domain.gst.amendments import group_amendments, merge_into_payload
from domain.gst.classifier import TransactionForClassification, classify_transaction
from domain.gst.exception_report import compare_payloads
from domain.gst.gstr1_builder import InvoiceForGSTR1, InvoiceLine, build_gstr1

GSTIN = "27AAAAA0000A1Z2"
CUSTOMER = "27BBBBB1111B1ZN"
PERIOD = "042026"

_ENTRY = {
    "b2b": {"inum", "idt", "val", "pos", "rchrg", "inv_typ", "itms"},
    "b2cl": {"inum", "idt", "val", "itms"},
    "exp": {"inum", "idt", "val", "sbpcode", "sbnum", "sbdt", "itms"},
    "cdnr": {"ntty", "nt_num", "nt_dt", "val", "pos", "rchrg", "inv_typ", "itms"},
    "cdnur": {"typ", "ntty", "nt_num", "nt_dt", "val", "pos", "itms"},
}
_AMENDED = {"b2ba": ("b2b", {"oinum", "oidt"}), "b2cla": ("b2cl", {"oinum", "oidt"}), "expa": ("exp", {"oinum", "oidt"}),
            "cdnra": ("cdnr", {"ont_num", "ont_dt"}), "cdnura": ("cdnur", {"ont_num", "ont_dt"})}
_GROUP = {"b2b": "ctin", "b2ba": "ctin", "cdnr": "ctin", "cdnra": "ctin", "b2cl": "pos", "b2cla": "pos", "exp": "exp_typ", "expa": "exp_typ"}
_INTER, _INTRA = {"txval", "rt", "iamt", "csamt"}, {"txval", "rt", "camt", "samt", "csamt"}


def _shape_problems(payload: dict) -> list[str]:
    """Where the file's keys are not the ones the tool writes."""
    out: list[str] = []

    def rows(section, itms, *, flat, inter):
        for item in itms:
            if not flat and set(item) != {"num", "itm_det"}:
                out.append(f"{section}: a rate row has {sorted(item)}")
                continue
            keys = set(item if flat else item["itm_det"])
            if keys != (_INTER if inter else _INTRA):
                out.append(f"{section}: a rate row carries {sorted(keys)}")

    def entry(section, node, state):
        original, extra = _AMENDED.get(section, (section, set()))
        wanted = _ENTRY[original] | extra
        if original == "cdnur" and node.get("typ") != "B2CL":
            wanted = wanted - {"pos"}
        if set(node) != wanted:
            out.append(f"{section}: an entry has {sorted(set(node) ^ wanted)} too many or too few")
        inter = original in ("b2cl", "exp", "cdnur") or node.get("inv_typ") in ("SEWP", "SEWOP") or node["pos"] != state
        rows(section, node["itms"], flat=original == "exp", inter=inter)

    state = payload["gstin"][:2]
    for section, group_key in _GROUP.items():
        for group in payload.get(section, []):
            nodes = "nt" if section.startswith("cdn") else "inv"
            if set(group) != {group_key, nodes}:
                out.append(f"{section}: a group has {sorted(group)}")
            for node in group[nodes]:
                entry(section, node, state)
    for section in ("cdnur", "cdnura"):
        for node in payload.get(section, []):
            entry(section, node, state)
    for row in payload.get("b2cs", []):
        if set(row) != {"sply_ty", "typ", "pos"} | (_INTER if row["sply_ty"] == "INTER" else _INTRA):
            out.append(f"b2cs: a row has {sorted(row)}")
    for row in payload.get("b2csa", []):
        if set(row) != {"omon", "sply_ty", "typ", "pos", "itms"}:
            out.append(f"b2csa: a row has {sorted(row)}")
        rows("b2csa", row["itms"], flat=True, inter=row["sply_ty"] == "INTER")
    for row in (payload.get("nil") or {}).get("inv", []):
        if set(row) != {"sply_ty", "expt_amt", "nil_amt", "ngsup_amt"}:
            out.append(f"nil: a row has {sorted(row)}")
    for nature in (payload.get("doc_issue") or {}).get("doc_det", []):
        if not {"doc_num", "docs"} <= set(nature):
            out.append(f"doc_issue: a nature has {sorted(nature)}")
        for span in nature["docs"]:
            if set(span) != {"num", "from", "to", "totnum", "cancel", "net_issue"}:
                out.append(f"doc_issue: a series has {sorted(span)}")
    stray = set(payload) - {"gstin", "fp", *_ENTRY, *_AMENDED, "b2cs", "b2csa", "nil", "hsn", "doc_issue", "at", "txpd"}
    if stray:
        out.append(f"the file has {sorted(stray)}, which the tool does not write")
    return out


def _doc(no, *, kind="sales_invoice", gstin=None, pos="27", taxable=10_000_00, rate=18.0, taxed=True, **kw):
    """A posted document, classified by the product's own classifier."""
    inter = pos != "27" or kw.get("invoice_type", "Regular").startswith("SEZ")
    tax = int(taxable * rate / 100) if taxed else 0
    igst, half = (tax, 0) if inter else (0, tax // 2)
    invoice_type, supply_type = kw.pop("invoice_type", "Regular"), kw.pop("supply_type", "taxable")
    category = classify_transaction(TransactionForClassification(
        id=no, transaction_type=kind, party_gstin=gstin, is_interstate=inter, taxable_amount_paise=taxable, supply_type=supply_type,
        invoice_type=invoice_type, place_of_supply=pos, invoice_value_paise=taxable + tax, transaction_date="2026-04-10", igst_paise=igst))
    line = InvoiceLine(hsn_sac_code="998314", description="Consulting", quantity=1, unit="NOS", rate_paise=taxable, taxable_paise=taxable,
                       gst_rate=rate if taxed else 0.0, cgst_paise=half, sgst_paise=half, igst_paise=igst, cess_paise=0)
    return InvoiceForGSTR1(
        id=no, transaction_type=kind, reference_no=no, transaction_date="2026-04-10", party_gstin=gstin, party_name="A customer",
        place_of_supply=pos, is_interstate=inter, taxable_amount_paise=taxable, cgst_paise=half, sgst_paise=half, igst_paise=igst, cess_paise=0,
        is_reverse_charge=kw.pop("is_reverse_charge", False), invoice_type=invoice_type, supply_type=supply_type, gst_invoice_category=category,
        original_invoice_ref=None, original_invoice_date=None, lines=[line], **kw)


def _hard_cases():
    return [
        _doc("INV-1", gstin=CUSTOMER),
        _doc("INV-2", gstin="29BBBBB1111B1ZJ", pos="29"),
        _doc("INV-3", gstin=CUSTOMER, invoice_type="SEZ_with_payment"),
        _doc("INV-4", gstin=CUSTOMER, invoice_type="SEZ_without_payment", taxed=False),
        _doc("INV-5", gstin=CUSTOMER, invoice_type="Deemed_export"),
        _doc("INV-6"),
        _doc("INV-7", pos="29"),
        _doc("INV-8", pos="29", taxable=5_00_000_00),
        _doc("INV-9", supply_type="exempt", taxed=False),
        _doc("EXP-1", pos="96", supply_type="zero_rated", shipping_bill_no="1234567", shipping_bill_date="2026-04-12", port_code="INNSA1"),
        _doc("EXP-2", pos="96", supply_type="zero_rated", taxed=False),
        _doc("CN-1", kind="credit_note", gstin=CUSTOMER),
        _doc("CN-2", kind="credit_note", gstin=CUSTOMER, invoice_type="SEZ_with_payment"),
        _doc("DN-1", kind="debit_note", gstin="29BBBBB1111B1ZJ", pos="29"),
        _doc("CN-3", kind="credit_note", pos="29", taxable=5_00_000_00),
        _doc("CN-4", kind="credit_note", pos="96", supply_type="zero_rated"),
        _doc("CN-5", kind="credit_note", pos="96", supply_type="zero_rated", taxed=False),
    ]


def _payload(documents=None):
    return build_gstr1(documents or _hard_cases(), GSTIN, PERIOD, 10_00_00_000_00, cancelled_documents=[]).payload


def _amendments():
    """Every filed document of the hard cases changed afterwards, and what a later return would declare for it."""
    books = [_doc(d.reference_no, kind=d.transaction_type, gstin=d.party_gstin, pos=d.place_of_supply, taxable=d.taxable_amount_paise + 1_000_00,
                  taxed=bool(d.igst_paise + d.cgst_paise), invoice_type=d.invoice_type, supply_type=d.supply_type) for d in _hard_cases()]
    out = propose(compare_payloads(_payload(), _payload(books)), original_period=PERIOD)
    return merge_into_payload({"gstin": GSTIN, "fp": "052026"}, group_amendments(out["entries"]))


def test_every_section_of_the_file_has_the_keys_the_tool_gives_it():
    payload = _payload()
    assert set(_ENTRY) | {"b2cs", "nil", "hsn", "doc_issue"} <= set(payload), "the cases must reach every section"
    assert _shape_problems(payload) == []


def test_every_amendment_section_has_the_keys_the_tool_gives_it():
    payload = _amendments()
    assert set(_AMENDED) | {"b2csa"} <= set(payload), "the cases must reach every amendment section"
    assert _shape_problems(payload) == []


def test_the_tool_would_refuse_no_row_of_either():
    assert gstn_offline_rules.refusals(_payload()) == []
    assert gstn_offline_rules.refusals(_amendments()) == []


def test_an_export_note_names_no_place_of_supply_and_a_registered_note_says_its_supply_type():
    payload = _payload()
    assert {n["typ"]: n.get("pos") for n in payload["cdnur"]} == {"B2CL": "29", "EXPWP": None, "EXPWOP": None}
    notes = {n["nt_num"]: n["inv_typ"] for group in payload["cdnr"] for n in group["nt"]}
    assert notes == {"CN-1": "R", "CN-2": "SEWP", "DN-1": "R"}


def test_the_file_carries_no_turnover():
    """The tool asks for it only for FY 2017-18. The file said 0.00 where none was recorded, and this month's sales as "April to June, 2017"."""
    assert not {"gt", "cur_gt"} & set(_payload())


@pytest.mark.parametrize("section", ["b2b", "exp", "cdnr"])
def test_the_shape_check_sees_the_old_shape(section):
    """The premise: what this file wrote before is a problem to `_shape_problems`."""
    payload = copy.deepcopy(_payload())
    node = payload[section][0]["nt" if section == "cdnr" else "inv"][0]
    if section == "exp":
        node["itms"] = [{"num": 1, "itm_det": {**node["itms"][0], "camt": 0.0, "samt": 0.0}}]
    elif section == "cdnr":
        del node["inv_typ"]
    else:
        node["itms"][0]["itm_det"]["iamt"] = 0.0
    assert _shape_problems(payload)


def _one(section, **kw):
    if section == "exp":
        return {"gstin": GSTIN, "exp": [{"exp_typ": "WPAY", "inv": [{
            "inum": "E-1", "val": 118.0, "sbnum": "", "sbdt": "", "sbpcode": "", "itms": [{"txval": 100.0, "rt": 18, "iamt": 18.0, "csamt": 0}], **kw}]}]}
    if section == "cdnur":
        return {"gstin": GSTIN, "cdnur": [{"typ": "B2CL", "nt_num": "N-1", "val": 118.0, "pos": "29",
                                           "itms": [{"num": 1, "itm_det": {"txval": 100.0, "rt": 18, "iamt": 18.0, "csamt": 0}}], **kw}]}
    return {"gstin": GSTIN, "b2b": [{"ctin": CUSTOMER, "inv": [{
        "inum": "I-1", "val": 118.0, "pos": "27", "rchrg": "N", "inv_typ": "R",
        "itms": [{"num": 1, "itm_det": {"txval": 100.0, "rt": 18, "camt": 9.0, "samt": 9.0, "csamt": 0}}], **kw}]}]}


@pytest.mark.parametrize("payload,field", [
    (_one("b2b", inum="INV 2026 #1"), "reference_no"),
    (_one("b2b", inum="INVOICE/2026-27/00001"), "reference_no"),
    (_one("b2b", inum="0000"), "reference_no"),
    (_one("b2b", val=-1.0), "val"),
    (_one("b2b", itms=[{"num": 1, "itm_det": {"txval": 100.0, "rt": 14, "camt": 7.0, "samt": 7.0, "csamt": 0}}]), "gst_rate"),
    (_one("b2b", itms=[{"num": 1, "itm_det": {"txval": -100.0, "rt": 18, "camt": 9.0, "samt": 9.0, "csamt": 0}}]), "taxable_value"),
    (_one("b2b", inv_typ="DE", rchrg="Y"), "reverse_charge"),
    (_one("exp", sbnum="1234567"), "shipping_bill"),
    (_one("exp", sbnum="SB-12", sbdt="10-04-2026"), "shipping_bill"),
    (_one("exp", sbpcode="INNSA1X"), "shipping_bill"),
    (_one("cdnur", pos="27"), "place_of_supply"),
    (_one("cdnur", itms=[{"num": 1, "itm_det": {"txval": 0.0, "rt": 18, "iamt": 0.0, "csamt": 0}}]), "taxable_value"),
    ({"gstin": GSTIN, "b2cs": [{"rt": 14.0, "txval": 100.0}]}, "gst_rate"),
    ({"gstin": GSTIN, "txpd": [{"pos": "27", "itms": [{"rt": 18.0, "ad_amt": -5.0}]}]}, "taxable_value"),
    ({"gstin": GSTIN, "hsn": {"hsn_b2b": [{"hsn_sc": "998314", "qty": 1.234, "rt": 18}]}}, "quantity"),
    ({"gstin": GSTIN, "doc_issue": {"doc_det": [{"docs": [{"from": "000", "to": "A-9", "totnum": 9, "cancel": 0}]}]}}, "reference_no"),
    ({"gstin": GSTIN, "doc_issue": {"doc_det": [{"docs": [{"from": "A-1", "to": "A-9", "totnum": 9, "cancel": 10}]}]}}, "cancelled"),
])
def test_what_the_tool_refuses_is_named(payload, field):
    found = gstn_offline_rules.refusals(payload)
    assert [r.field for r in found] == [field]
    assert found[0].message.endswith("The GST department's offline tool refuses the row.")


def test_an_advance_received_may_be_negative_and_an_ordinary_row_is_not_reported():
    assert gstn_offline_rules.refusals({"gstin": GSTIN, "at": [{"pos": "27", "itms": [{"rt": 18.0, "ad_amt": -5.0}]}]}) == []
    for section in ("b2b", "exp", "cdnur"):
        assert gstn_offline_rules.refusals(_one(section)) == []


def test_table_12_adds_up_a_quantity_to_two_decimals():
    document = _doc("INV-1", gstin=CUSTOMER)
    line = document.lines[0]
    lines = [type(line)(**{**line.__dict__, "quantity": 1.234, "taxable_paise": 5_000_00, "cgst_paise": 450_00, "sgst_paise": 450_00})] * 2
    payload = _payload([type(document)(**{**document.__dict__, "lines": lines})])
    assert [r["qty"] for r in payload["hsn"]["hsn_b2b"]] == [2.47]
