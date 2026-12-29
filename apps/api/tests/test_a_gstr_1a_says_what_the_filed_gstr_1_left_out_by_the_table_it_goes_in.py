"""FORM GSTR-1A from a filed GSTR-1 and the books as they are now: the table each entry goes in, and what the return says once it is filed (POST-B-097).

Every rule here is an instruction of the form (`docs/compliance/sources/gst-notifications/FORM-GSTR-1A-cbic-forms-page-copy.txt`) or the proviso to rule 59(1), quoted in
`domain/gst/gstr1a.py`. The payloads are the shapes `gstr1_builder` writes.
"""
from __future__ import annotations

import copy
import pathlib

import pytest

from domain.gst import gstr1a as rule

SOURCES = pathlib.Path(__file__).resolve().parents[3] / "docs/compliance/sources/gst-notifications"
ACME, BOLT = "27BBBBB1111B1ZN", "29AABCU9603R1ZJ"


def _items(taxable, rate=18.0, inter=False):
    tax = round(taxable * rate / 100, 2)
    return [{"num": 1, "itm_det": {"txval": taxable, "rt": rate, **({"iamt": tax} if inter else {"camt": tax / 2, "samt": tax / 2}), "csamt": 0.0}}]


def _inv(no, taxable, *, inter=False, day="10-06-2025", rate=18.0, **more):
    return {"inum": no, "idt": day, "val": round(taxable * (1 + rate / 100), 2), "pos": "29" if inter else "27", "rchrg": "N", "inv_typ": "R", "itms": _items(taxable, rate, inter), **more}


def _note(no, taxable, **more):
    return {"nt_num": no, "nt_dt": "20-06-2025", "ntty": "C", "val": taxable * 1.18, "pos": "27", "rchrg": "N", "inv_typ": "R", "itms": _items(taxable), **more}


def _b2b(*docs, ctin=ACME):
    return {"b2b": [{"ctin": ctin, "inv": list(docs)}]}


def _only(filed, books):
    found = rule.entries(filed, books)
    assert len(found) == 1, found
    return found[0]


def test_the_form_and_the_proviso_say_what_the_module_says_they_say():
    form = " ".join((SOURCES / "FORM-GSTR-1A-cbic-forms-page-copy.txt").read_text(encoding="utf-8").split())
    for said in ("the actual date of filing of FORM GSTR -1 ,whichever is later, till filing of corresponding FORM GSTR-3B of the same tax period",
                 "Amendment of a document which is related to change of Recipient‘s GSTIN shall not be allowed in GSTR-1A", "shall be made available in the next open FORM GSTR-2B",
                 "then a new rate cannot be added through Table 7 and the taxpayer will have to use amendment facility in Table 10 for the same",
                 "In case of any downward amendment, entry can be made with the minus sign for the differential part"):
        assert said in form, said
    faqs = " ".join((SOURCES.parent / "gstn-faqs/gst-portal-faqs-gstr-1.txt").read_text(encoding="utf-8").split())
    assert "only once for a particular tax period" in faqs


def test_nothing_moved_is_nothing_to_enter():
    payload = {**_b2b(_inv("A-1", 1000.0)), "b2cs": [{"sply_ty": "INTRA", "pos": "27", "rt": 18.0, "txval": 500.0, "camt": 45.0, "samt": 45.0, "csamt": 0.0}],
               "nil": {"inv": [{"sply_ty": "INTRAB2C", "nil_amt": 10.0, "expt_amt": 0.0, "ngsup_amt": 0.0}]}}
    assert rule.entries(payload, copy.deepcopy(payload)) == []


@pytest.mark.parametrize("section, table", [
    (_b2b(_inv("N-1", 1000.0)), "4A"),
    (_b2b(_inv("N-1", 1000.0, rchrg="Y")), "4B"),
    (_b2b(_inv("N-1", 1000.0, inv_typ="SEWP")), "6B"),
    (_b2b(_inv("N-1", 1000.0, inv_typ="SEWOP")), "6B"),
    (_b2b(_inv("N-1", 1000.0, inv_typ="DE")), "6C"),
    ({"b2cl": [{"pos": "29", "inv": [_inv("N-1", 300000.0, inter=True)]}]}, "5"),
    ({"exp": [{"exp_typ": "WOPAY", "inv": [{"inum": "N-1", "idt": "10-06-2025", "val": 1000.0, "sbpcode": "", "sbnum": "", "sbdt": "", "itms": [
        {"txval": 1000.0, "rt": 0.0, "iamt": 0.0, "csamt": 0.0}]}]}]}, "6A"),
    ({"cdnr": [{"ctin": ACME, "nt": [_note("N-1", 100.0)]}]}, "9B"),
    ({"cdnur": [_note("N-1", 100.0, typ="B2CL")]}, "9B"),
])
def test_a_document_the_return_left_out_is_added_in_its_own_table(section, table):
    e = _only({}, section)
    assert (e["action"], e["table"], e["doc_no"]) == (rule.ADD, table, "N-1")
    assert e["rows"] and e["taxable_paise"] == sum(r["taxable_paise"] for r in e["rows"])
    assert rule.can_be_entered(e)


def test_a_document_that_changed_is_amended_whole_and_names_the_original():
    e = _only(_b2b(_inv("A-1", 1000.0)), _b2b(_inv("A-1", 1500.0, day="11-06-2025")))
    assert (e["action"], e["table"], e["taxable_paise"], e["original_no"], e["original_date"]) == (rule.AMEND, "9A", 150_000, "A-1", "10-06-2025")
    note = _only({"cdnr": [{"ctin": ACME, "nt": [_note("C-1", 100.0)]}]}, {"cdnr": [{"ctin": ACME, "nt": [_note("C-1", 80.0)]}]})
    assert (note["action"], note["table"], note["kind"]) == (rule.AMEND, "9C", "note")


def test_another_recipient_is_not_an_amendment_this_form_takes():
    """Instruction 4: an amendment that changes the recipient's GSTIN goes in a later month's GSTR-1."""
    e = _only(_b2b(_inv("A-1", 1000.0)), _b2b(_inv("A-1", 1000.0), ctin=BOLT))
    assert e["action"] == rule.ASK and "GSTIN" in e["why"] and "later month" in e["why"] and not rule.can_be_entered(e)


def test_a_large_supplys_place_and_a_move_between_tables_are_asked():
    moved = _only({"b2cl": [{"pos": "29", "inv": [_inv("L-1", 300000.0, inter=True)]}]}, {"b2cl": [{"pos": "24", "inv": [_inv("L-1", 300000.0, inter=True)]}]})
    assert moved["action"] == rule.ASK
    retabled = _only({"b2cl": [{"pos": "29", "inv": [_inv("L-1", 300000.0, inter=True)]}]}, _b2b(_inv("L-1", 300000.0, inter=True), ctin=BOLT))
    assert retabled["action"] == rule.ASK and "cannot move it" in retabled["why"]


def test_a_document_gone_from_the_books_is_asked_and_may_be_said_to_be_nil():
    e = _only(_b2b(_inv("A-1", 1000.0)), {})
    assert e["action"] == rule.ASK and "credit note" in e["why"] and rule.can_be_entered(e)


def _seven(pos, rate, taxable, kind="INTRA"):
    tax = round(taxable * rate / 100, 2)
    return {"sply_ty": kind, "typ": "OE", "pos": pos, "rt": rate, "txval": taxable, **({"iamt": tax} if kind == "INTER" else {"camt": tax / 2, "samt": tax / 2}), "csamt": 0.0}


def test_a_place_of_supply_already_declared_is_corrected_whole_in_table_10_and_a_new_one_is_added_in_table_7():
    """Instruction 6: a place of supply with ANY rate declared is not added to; it is corrected, every rate of it."""
    filed = {"b2cs": [_seven("27", 18.0, 1000.0), _seven("27", 5.0, 200.0)]}
    books = {"b2cs": [_seven("27", 18.0, 1000.0), _seven("27", 5.0, 200.0), _seven("27", 40.0, 50.0), _seven("29", 18.0, 70.0, "INTER")]}
    out = {e["table"]: e for e in rule.entries(filed, books)}
    assert set(out) == {"10", "7B"}
    assert out["10"]["action"] == rule.AMEND and [(r["rate"], r["taxable_paise"]) for r in out["10"]["rows"]] == [(5.0, 20_000), (18.0, 100_000), (40.0, 5_000)]
    assert out["7B"]["action"] == rule.ADD and out["7B"]["igst_paise"] == 1_260
    assert _only({}, {"b2cs": [_seven("27", 18.0, 10.0)]})["table"] == "7A"


def test_a_place_of_supply_that_went_is_restated_at_nil():
    e = _only({"b2cs": [_seven("27", 18.0, 1000.0)]}, {})
    assert (e["table"], e["action"], [(r["rate"], r["taxable_paise"]) for r in e["rows"]]) == ("10", rule.AMEND, [(18.0, 0)])


def _advance(pos, amount, kind="INTRA"):
    return {"sply_ty": kind, "pos": pos, "itms": [{"rt": 18.0, "ad_amt": amount, "camt": amount * 0.09, "samt": amount * 0.09, "csamt": 0.0}]}


@pytest.mark.parametrize("section, table", [("at", "11A(1)"), ("txpd", "11B(1)")])
def test_an_advance_is_added_for_a_new_place_and_corrected_for_a_declared_one(section, table):
    assert _only({}, {section: [_advance("27", 100.0)]})["table"] == table
    e = _only({section: [_advance("27", 100.0)]}, {section: [_advance("27", 140.0)]})
    assert (e["table"], e["taxable_paise"]) == ("11(II)", 14_000)


def test_table_8_takes_only_what_is_more_and_a_fall_is_asked():
    row = {"sply_ty": "INTRAB2C", "nil_amt": 100.0, "expt_amt": 50.0, "ngsup_amt": 0.0}
    more = _only({"nil": {"inv": [row]}}, {"nil": {"inv": [{**row, "nil_amt": 160.0}]}})
    assert (more["table"], more["action"], more["amounts"]) == ("8D", rule.ADD, [{"what": "nil rated", "paise": 6_000}])
    less = _only({"nil": {"inv": [row]}}, {"nil": {"inv": [{**row, "expt_amt": 10.0}]}})
    assert less["action"] == rule.ASK and not rule.can_be_entered(less)


def _hsn(*rows):
    return {"hsn": {"hsn_b2b": [{"num": i, "hsn_sc": c, "uqc": "NOS", "qty": q, "rt": 18.0, "txval": v, "iamt": 0.0, "camt": v * 0.09, "samt": v * 0.09, "csamt": 0.0}
                                for i, (c, q, v) in enumerate(rows, start=1)]}}


def test_table_12_takes_the_difference_with_its_sign():
    """Instruction 6: the differential part, a minus sign where it falls."""
    e = _only(_hsn(("7308", 10.0, 1000.0), ("9954", 0.0, 300.0)), _hsn(("7308", 7.0, 700.0), ("9954", 0.0, 300.0), ("8431", 1.0, 40.0)))
    assert e["table"] == "12" and [(r["tab"], r["code"], r["quantity"], r["taxable_paise"], r["cgst_paise"]) for r in e["rows"]] == [
        ("B2B", "7308", -3.0, -30_000, -2_700), ("B2B", "8431", 1.0, 4_000, 360)]


def test_a_missed_operator_supply_is_added_and_a_changed_one_amended():
    row = {"etin": "29AABCF1234M1CD", "suppval": 1000.0, "igst": 0.0, "cgst": 0.0, "sgst": 0.0, "cess": 0.0, "flag": "N"}
    added = _only({}, {"supeco": {"clttx": [row]}})
    assert (added["table"], added["action"], added["taxable_paise"]) == ("14", rule.ADD, 100_000)
    changed = _only({"supeco": {"clttx": [row]}}, {"supeco": {"clttx": [{**row, "suppval": 1200.0}]}})
    assert (changed["table"], changed["action"], changed["taxable_paise"]) == ("14A", rule.AMEND, 120_000)


# ── What the return says once the entries are in ─────────────────────────────

_FILED = {**_b2b(_inv("A-1", 1000.0), _inv("A-2", 500.0), _inv("A-3", 70.0)), "b2cs": [_seven("27", 18.0, 1000.0)], "cdnr": [{"ctin": ACME, "nt": [_note("C-1", 100.0)]}],
          "nil": {"inv": [{"sply_ty": "INTRAB2C", "nil_amt": 100.0, "expt_amt": 0.0, "ngsup_amt": 0.0}]}, **_hsn(("7308", 10.0, 1000.0)), "gstin": "27AAAAA0000A1Z2", "fp": "062025"}
_BOOKS = {**_b2b(_inv("A-1", 1200.0), _inv("A-2", 500.0), _inv("A-4", 90.0)), "b2cs": [_seven("27", 18.0, 900.0), _seven("29", 18.0, 50.0, "INTER")],
          "cdnr": [{"ctin": BOLT, "nt": [_note("C-2", 40.0)]}], "nil": {"inv": [{"sply_ty": "INTRAB2C", "nil_amt": 130.0, "expt_amt": 0.0, "ngsup_amt": 0.0}]},
          "at": [_advance("27", 100.0)], **_hsn(("7308", 12.0, 1240.0)), "gstin": "27AAAAA0000A1Z2", "fp": "062025"}


def test_once_everything_is_entered_nothing_is_left_to_correct():
    keys = [e["key"] for e in rule.entries(_FILED, _BOOKS) if rule.can_be_entered(e)]
    before = copy.deepcopy(_FILED)
    after = rule.amended(_FILED, _BOOKS, keys)
    assert rule.entries(after, _BOOKS) == []
    assert before == _FILED, "the filed return is not altered"


@pytest.mark.parametrize("left", range(len(rule.entries(_FILED, _BOOKS))))
def test_what_was_not_entered_is_exactly_what_is_left(left):
    every = [e["key"] for e in rule.entries(_FILED, _BOOKS)]
    after = rule.amended(_FILED, _BOOKS, [k for i, k in enumerate(every) if i != left])
    assert [e["key"] for e in rule.entries(after, _BOOKS)] == [every[left]]


def test_an_entry_the_form_does_not_take_changes_nothing_even_if_named():
    filed, books = _b2b(_inv("A-1", 1000.0)), _b2b(_inv("A-1", 1000.0), ctin=BOLT)
    assert rule.amended(filed, books, [e["key"] for e in rule.entries(filed, books)]) == filed
