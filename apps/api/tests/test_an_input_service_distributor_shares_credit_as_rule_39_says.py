"""How an Input Service Distributor's credit is shared (POST-B-102: `domain/gst/isd.py`, `domain/gst/gstr6.py`).

THE TEXTS are stored: CGST Act section 20 (Notification 16/2024-Central Tax), Rule 39 (Notification 12/2024-Central Tax), CBIC Circular 260/06/2026-GST, FORM GSTR-6 and GSTN's own
questions and manual for it.

THE RULES UNDER TEST
    * a service goes to the recipient that used it, or is shared on turnover in the State in the preceding financial year (Rule 39(1)(d) to (f));
    * where some had none in that year, on the last quarter for which every one of them has said, and where nobody has said, nothing is shared and the answer names who is missing;
    * central and State tax stay themselves inside the distributor's State and become integrated tax outside it; a unit in a Special Economic Zone always gets integrated tax;
    * the shares add up to the credit to the paisa, whatever the figures (a property over random ones);
    * a supplier's credit note goes back in the ratio its bill went out in, whatever the turnover is now;
    * a bill shared wrongly is put right by exactly what each got too much and too little of;
    * FORM GSTR-6's tables hold what was distributed in the month, and its total available equals its total distributed, by GSTN's own two examples.
"""
from __future__ import annotations

from datetime import date

import pytest
from hypothesis import given, settings, strategies as st

from domain.gst import isd
from domain.gst.gstr6 import NEGATIVE_HEAD, gstr6_tables

MH, KA, GJ = "27AAAAA0000A1Z2", "29AAAAA0000A1Z5", "24AAAAA0000A1Z8"
MAY = date(2026, 5, 1)          # the preceding financial year is 2025-26


def _who(key, name, turnover=None, quarters=(None, None, None, None), *, fy="2025-26", sez=False, operating=True):
    return isd.Recipient(key=key, name=name, state_code=key[:2], in_sez=sez, operating=operating, years={fy: isd.YearOfTurnover(turnover, quarters)})


THREE = [_who(MH, "Maharashtra", 5_00_000_00), _who(KA, "Karnataka", 3_00_000_00), _who(GJ, "Gujarat", 2_00_000_00)]


A_BILLS_CREDIT = isd.Credit(cgst=9_000_00, sgst=9_000_00)


def _bill(eligible=A_BILLS_CREDIT, ineligible=isd.NIL, used_by=(), **kw):
    return isd.Brought(isd.BILL, "b1", eligible, ineligible, used_by=used_by, **kw)


def _shares(got):
    assert isinstance(got, list), got
    return {s.recipient: s for s in got}


# ── Who gets it ──────────────────────────────────────────────────────────────

def test_a_service_everyone_used_is_shared_on_last_years_turnover():
    got = _shares(isd.share_a_service(_bill(), THREE, "27", MAY))
    assert got[MH].eligible == isd.Credit(cgst=4_500_00, sgst=4_500_00), "half of the turnover is half of the credit, as the taxes it was"
    assert got[KA].eligible == isd.Credit(igst=5_400_00) and got[GJ].eligible == isd.Credit(igst=3_600_00), "central and State tax reach another State as integrated tax, added together"
    assert (got[KA].turnover_paise, got[KA].turnover_total_paise, got[KA].turnover_of) == (3_00_000_00, 10_00_000_00, "2025-26")


def test_integrated_tax_goes_as_integrated_tax_and_cess_as_cess():
    got = _shares(isd.share_a_service(_bill(isd.Credit(igst=1_000_00, cess=100_00)), THREE, "27", MAY))
    assert got[MH].eligible == isd.Credit(igst=500_00, cess=50_00) and got[KA].eligible == isd.Credit(igst=300_00, cess=30_00)


def test_a_service_one_recipient_used_is_its_alone_and_asks_no_turnover():
    silent = [_who(MH, "Maharashtra"), _who(KA, "Karnataka")]
    got = _shares(isd.share_a_service(_bill(used_by=(KA,)), silent, "27", MAY))
    assert list(got) == [KA] and got[KA].eligible == isd.Credit(igst=18_000_00) and got[KA].turnover_paise is None


def test_a_service_two_of_three_used_is_divided_between_those_two():
    got = _shares(isd.share_a_service(_bill(isd.Credit(igst=500_00), used_by=(KA, GJ)), THREE, "27", MAY))
    assert {k: s.eligible.igst for k, s in got.items()} == {KA: 300_00, GJ: 200_00}


def test_eligible_and_ineligible_are_shared_apart():
    got = _shares(isd.share_a_service(_bill(isd.Credit(igst=800_00), isd.Credit(igst=200_00)), THREE, "27", MAY))
    assert (got[MH].eligible.igst, got[MH].ineligible.igst, got[KA].ineligible.igst) == (400_00, 100_00, 60_00)


def test_a_unit_in_a_special_economic_zone_gets_integrated_tax_in_the_distributors_own_state():
    zone = _who(MH, "Maharashtra", 1_00_000_00, sez=True)
    got = _shares(isd.share_a_service(_bill(), [zone, _who(KA, "Karnataka", 1_00_000_00)], "27", MAY))
    assert got[MH].eligible == isd.Credit(igst=9_000_00)


def test_only_those_operating_this_year_share_what_everyone_used():
    shut = [THREE[0], THREE[1], _who(GJ, "Gujarat", 2_00_000_00, operating=False)]
    got = _shares(isd.share_a_service(_bill(isd.Credit(igst=800_00)), shut, "27", MAY))
    assert {k: s.eligible.igst for k, s in got.items()} == {MH: 500_00, KA: 300_00}
    nobody = [_who(MH, "Maharashtra", 1, operating=False)]
    assert "nobody to give this credit to" in isd.share_a_service(_bill(), nobody, "27", MAY)


# ── What it waits for ────────────────────────────────────────────────────────

def test_nothing_is_shared_before_somebody_says_who_used_it():
    assert isd.share_a_service(_bill(used_by=None), THREE, "27", MAY) == "Say who used this service: everyone, or the ones you choose."


def test_a_turnover_nobody_recorded_is_asked_for_by_name_and_never_taken_as_nil():
    said = isd.share_a_service(_bill(), [THREE[0], _who(KA, "Karnataka"), _who(GJ, "Gujarat")], "27", MAY)
    assert said == "Record what Karnataka and Gujarat turned over in 2025-26, nil included. The credit is shared on that."


def test_a_recipient_with_no_turnover_last_year_moves_everyone_to_the_last_quarter_all_have_said():
    new = [_who(MH, "Maharashtra", 5_00_000_00, (None, None, 100_00, 300_00)), _who(KA, "Karnataka", 0, (None, None, 100_00, None))]
    got = _shares(isd.share_a_service(_bill(isd.Credit(igst=1_000_00)), new, "27", MAY))
    assert {k: s.eligible.igst for k, s in got.items()} == {MH: 500_00, KA: 500_00}, "January to March is missing for Karnataka, so October to December is the last quarter all have"
    assert got[MH].turnover_of == "October to December 2025"


def test_with_no_quarter_that_all_have_said_the_latest_is_asked_for():
    new = [_who(MH, "Maharashtra", 5_00_000_00), _who(KA, "Karnataka", 0, (None, None, None, 200_00))]
    said = isd.share_a_service(_bill(), new, "27", MAY)
    assert said.startswith("Karnataka had no turnover in 2025-26") and said.endswith("Record it for January to March 2026: Maharashtra.")


def test_where_nobody_had_any_turnover_at_all_the_rule_has_nothing_to_divide_by_and_it_is_said():
    new = [_who(k, n, 0, (0, 0, 0, 0)) for k, n in ((MH, "Maharashtra"), (KA, "Karnataka"))]
    said = isd.share_a_service(_bill(), new, "27", MAY)
    assert "nothing to divide the credit by" in said and "Name the recipient that used the service instead." in said


def test_a_recipient_that_ended_since_is_named_and_the_question_asked_again():
    assert isd.share_a_service(_bill(used_by=("33AAAAA0000A1ZG",)), THREE, "27", MAY) == \
        "33AAAAA0000A1ZG cannot receive credit this month. Choose who used the service again."


def test_the_quarters_before_a_month_run_backwards_across_the_years():
    assert [q[0] for q in isd.quarters_before(date(2026, 5, 1), at_most=5)] == \
        ["January to March 2026", "October to December 2025", "July to September 2025", "April to June 2025", "January to March 2025"]
    assert isd.quarters_before(date(2026, 7, 1), at_most=1) == [("April to June 2026", "2026-27", 0)]


# ── To the paisa ─────────────────────────────────────────────────────────────

@settings(max_examples=200, deadline=None)
@given(st.tuples(*[st.integers(0, 10**12)] * 4), st.lists(st.integers(1, 10**13), min_size=2, max_size=6), st.booleans())
def test_the_shares_are_the_credit_neither_more_nor_less(heads, turnovers, in_sez):
    keys = [f"{code}AAAAA0000A1Z0" for code in ("27", "29", "24", "33", "07", "36")][:len(turnovers)]
    people = [_who(k, k, t, sez=in_sez) for k, t in zip(keys, turnovers, strict=True)]
    credit = isd.Credit(*heads)
    got = isd.share_a_service(_bill(credit), people, "27", MAY)
    whole = isd.credit_total(s.eligible for s in got)
    assert whole.total == credit.total and whole.cess == credit.cess, "Rule 39(1)(a) and (b): all of it, and not a paisa more"
    assert whole.cgst + whole.sgst + whole.igst == credit.cgst + credit.sgst + credit.igst
    given_back = isd.take_away_in_the_same_ratio(isd.Brought(isd.PURCHASE_RETURN, "n1", credit, isd.NIL, original=(isd.BILL, "b1")), got, {p.key: p for p in people}, "27")
    if credit.total:
        assert isd.credit_total(s.eligible for s in given_back).total == credit.total


# ── Credit that goes back ────────────────────────────────────────────────────

def test_a_suppliers_credit_note_goes_back_in_the_ratio_its_bill_went_out_in():
    out = isd.share_a_service(_bill(), THREE, "27", MAY)
    note = isd.Brought(isd.PURCHASE_RETURN, "n1", isd.Credit(cgst=1_000_00, sgst=1_000_00), isd.NIL, original=(isd.BILL, "b1"))
    changed = {r.key: r for r in (_who(MH, "Maharashtra", 1), _who(KA, "Karnataka", 1_000_000_00), _who(GJ, "Gujarat", 1))}
    got = _shares(isd.take_away_in_the_same_ratio(note, out, changed, "27"))
    assert got[MH].eligible == isd.Credit(cgst=500_00, sgst=500_00) and got[KA].eligible == isd.Credit(igst=600_00) and got[GJ].eligible == isd.Credit(igst=400_00), \
        "5 : 3 : 2, the bill's own ratio, and not today's turnover"


def test_a_note_whose_bill_was_never_shared_has_no_ratio_to_follow():
    note = isd.Brought(isd.PURCHASE_RETURN, "n1", isd.Credit(igst=1), isd.NIL, original=(isd.BILL, "b1"))
    assert "there is no ratio to follow" in isd.take_away_in_the_same_ratio(note, [], {}, "27")


# ── Put right ────────────────────────────────────────────────────────────────

def test_a_bill_that_went_to_the_wrong_recipient_is_taken_back_whole_and_given_to_the_right_one():
    went = isd.share_a_service(_bill(used_by=(KA,)), THREE, "27", MAY)
    back, more = isd.set_right(_bill(used_by=(MH,)), went, THREE, "27", MAY)
    assert [(s.recipient, s.eligible) for s in back] == [(KA, isd.Credit(igst=18_000_00))]
    assert [(s.recipient, s.eligible) for s in more] == [(MH, isd.Credit(cgst=9_000_00, sgst=9_000_00))]


def test_a_bill_shared_too_widely_takes_back_only_what_each_got_too_much_of():
    went = isd.share_a_service(_bill(isd.Credit(igst=1_000_00)), THREE, "27", MAY)
    back, more = isd.set_right(_bill(isd.Credit(igst=1_000_00), used_by=(MH, KA)), went, THREE, "27", MAY)
    assert [(s.recipient, s.eligible.igst) for s in back] == [(GJ, 200_00)]
    assert {s.recipient: s.eligible.igst for s in more} == {MH: 125_00, KA: 75_00}, "5 : 3 of the whole, less what each already had"


def test_a_bill_that_was_right_changes_nothing():
    went = isd.share_a_service(_bill(), THREE, "27", MAY)
    assert isd.set_right(_bill(), went, THREE, "27", MAY) == ([], [])


# ── The documents ────────────────────────────────────────────────────────────

def test_one_invoice_a_recipient_a_table_and_a_credit_note_for_each_invoice_it_answers():
    bills = [s for i in ("b1", "b2") for s in isd.share_a_service(isd.Brought(isd.BILL, i, isd.Credit(igst=1_000_00), isd.NIL, used_by=()), THREE[:2], "27", MAY)]
    rise = isd.share_a_service(isd.Brought(isd.PRICE_INCREASE, "r1", isd.Credit(igst=80_00), isd.NIL, used_by=()), THREE[:2], "27", MAY)
    fall = isd.take_away_in_the_same_ratio(isd.Brought(isd.PURCHASE_RETURN, "n1", isd.Credit(igst=8_00), isd.NIL, original=(isd.BILL, "b0")), bills, {}, "27")
    got = isd.papers_for([*bills, *rise, *fall], {("n1", MH): "paper-1", ("n1", KA): "paper-2"}, [MH, KA, GJ])
    assert [(p.recipient, p.kind, p.form_table, p.eligible.igst, p.against) for p in got] == [
        (MH, "invoice", "5", 1_250_00, None), (KA, "invoice", "5", 750_00, None), (MH, "invoice", "8", 50_00, None), (KA, "invoice", "8", 30_00, None),
        (MH, "credit_note", "8", 5_00, "paper-1"), (KA, "credit_note", "8", 3_00, "paper-2")]


def test_a_share_of_nil_makes_no_document():
    assert isd.papers_for([isd.Share(isd.BILL, "b1", MH, isd.NIL, isd.NIL)], {}, [MH]) == []


# ── The month a recipient sees it in ─────────────────────────────────────────

@pytest.mark.parametrize("filed_on, month", [(date(2026, 11, 13), "102026"), (date(2026, 11, 14), "112026"), (date(2026, 11, 1), "102026"), (date(2027, 1, 13), "122026"), (date(2026, 12, 31), "122026")])
def test_a_return_filed_by_the_thirteenth_is_in_the_month_before(filed_on, month):
    assert isd.gstr2b_month(filed_on) == month


# ── FORM GSTR-6 ──────────────────────────────────────────────────────────────

def _line(kind, number, eligible, ineligible=isd.NIL, *, state=isd.DISTRIBUTED, earlier=False, dated="2026-05-10"):
    return isd.MonthLine(isd.Brought(kind, f"id-{number}", eligible, ineligible, used_by=()), number, dated, "Airtel", "29DDDDD3333D1ZK", 1_00_000_00, state=state, earlier=earlier)


def _paper(no, recipient, eligible, kind="invoice", table="5", ineligible=isd.NIL, against=None):
    return {"id": no, "document_no": no, "document_date": "2026-05-31", "recipient": recipient, "kind": kind, "form_table": table, "against_id": against,
            **eligible.columns("eligible_"), **ineligible.columns("ineligible_")}


def _return(lines, papers):
    return gstr6_tables("27AAAAA0000A2Z1", "A Ltd", lines, papers, {p["id"]: p for p in papers}, {MH: "Maharashtra", KA: "Karnataka"})


def test_the_tables_hold_what_was_distributed_in_the_month_and_nothing_that_waits():
    lines = [_line(isd.BILL, "B-1", isd.Credit(cgst=900_00, sgst=900_00), isd.Credit(cgst=100_00, sgst=100_00)), _line(isd.BILL, "B-2", isd.Credit(igst=5), state=isd.WAITING)]
    papers = [_paper("ISD/26-27/0001", MH, isd.Credit(cgst=450_00, sgst=450_00), ineligible=isd.Credit(cgst=50_00, sgst=50_00)),
              _paper("ISD/26-27/0002", KA, isd.Credit(igst=900_00), ineligible=isd.Credit(igst=100_00))]
    got = _return(lines, papers)
    assert [r["number"] for r in got["table_3"]] == ["B-1"] and got["table_3"][0]["value_paise"] == 1_02_000_00
    assert got["table_4"]["total"] == isd.Credit(cgst=1_000_00, sgst=1_000_00).columns() and got["table_4"]["ineligible"] == isd.Credit(cgst=100_00, sgst=100_00).columns()
    assert [(r["name"], r["igst_paise"], r["cgst_paise"]) for r in got["table_5a"]] == [("Maharashtra", 0, 450_00), ("Karnataka", 900_00, 0)]
    assert [(r["name"], r["igst_paise"], r["cgst_paise"]) for r in got["table_5b"]] == [("Maharashtra", 0, 50_00), ("Karnataka", 100_00, 0)]
    assert got["agrees"] and got["difference_paise"] == 0


def test_a_suppliers_note_is_table_6b_and_its_credit_note_names_the_invoice_it_answers():
    first = _paper("ISD/26-27/0001", KA, isd.Credit(igst=900_00))
    note = _paper("ISC/26-27/0001", KA, isd.Credit(igst=90_00), "credit_note", "8", against="ISD/26-27/0001")
    got = _return([_line(isd.BILL, "B-1", isd.Credit(igst=900_00)), _line(isd.PURCHASE_RETURN, "CN-1", isd.Credit(igst=90_00))], [first, note])
    assert got["table_6b"][0]["note"] == "Credit note" and got["table_8a"] == [
        {"recipient": KA, "name": "Karnataka", "credit_note_no": "ISC/26-27/0001", "credit_note_date": "2026-05-31", "invoice_no": "ISD/26-27/0001", "invoice_date": "2026-05-31",
         **isd.Credit(igst=-90_00).columns()}]
    assert got["table_4"]["total"]["igst_paise"] == 810_00 and got["agrees"]


def test_a_bill_cancelled_after_its_month_is_table_6a():
    got = _return([_line(isd.CANCELLED_BILL, "B-1", isd.Credit(igst=900_00))], [])
    assert got["table_6a"][0]["why"] == "The bill was cancelled after its credit was distributed." and got["table_3"] == []


@pytest.mark.parametrize("igst, back, total", [(1_08_000_00, 43_200_00, 21_600_00), (5_48_400_00, 18_900_00, 5_10_600_00)])
def test_gstns_own_two_examples_of_a_negative_head(igst, back, total):
    """GSTR-6 FAQ 18 (IGST 1,08,000, CGST and SGST -43,200 each, total 21,600) and the manual's Table 4 (5,48,400, -18,900 each, 5,10,600)."""
    lines = [_line(isd.BILL, "B-1", isd.Credit(igst=igst)), _line(isd.PURCHASE_RETURN, "CN-1", isd.Credit(cgst=back, sgst=back))]
    papers = [_paper("ISD/26-27/0001", KA, isd.Credit(igst=igst)), _paper("ISC/26-27/0001", KA, isd.Credit(igst=2 * back), "credit_note", "8", against="ISD/26-27/0001")]
    got = _return(lines, papers)
    assert got["table_4"]["total"] == isd.Credit(igst=igst, cgst=-back, sgst=-back).columns()
    assert sum(got["table_4"]["total"].values()) == total == sum(got["distributed"].values()), "the total available equals the total distributed, whatever the heads"
    assert got["agrees"] and NEGATIVE_HEAD in got["notes"]


def test_a_total_that_does_not_agree_says_by_how_much():
    got = _return([_line(isd.BILL, "B-1", isd.Credit(igst=100))], [_paper("ISD/26-27/0001", KA, isd.Credit(igst=99))])
    assert not got["agrees"] and got["difference_paise"] == 1
