"""An Input Service Distributor's month over the books: what came in, who used it, what is issued, put right and recorded as filed (POST-B-102: `services/isd_service.py`,
`services/isd_books_service.py`, `services/isd_records_service.py`).

THE RULES UNDER TEST
    * the distributor's own service bills are its credit; one on reverse charge, one with goods and one under another registration is not, and the first two say where they belong;
    * a bill waits, with its reason, until somebody says who used it and what they turned over, and never goes out on a guess;
    * issuing writes one invoice a recipient for what is ready, dated inside the month, once; a bill of an earlier month goes only where a person ticks it;
    * a supplier's note follows its bill; a bill cancelled after its month gives back exactly what each recipient holds;
    * where the books keep input GST by head, what left as integrated tax moves between those ledgers, and taking the documents back reverses it;
    * a month recorded as filed takes nothing more and gives nothing back: a wrong share is put right in a later month, in Table 9;
    * a reverse-charge bill's credit is handed over once, whole, less what section 17(5) blocks, from a registration of the same State alone;
    * a bill whose credit went out is not cancelled under its distribution.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

import services.client_gst_registration_service as registrations
import services.isd_records_service as records
import services.isd_service as service
from tests._isd_books import (
    CLIENT, FIRM, GJ, ISD, JUNE, KA, MAY, MH, OTHER, a_bill, a_client_with_a_distributor, a_suppliers_note, filed, issue, month, turned_over, used_by,
)
from tests.e2e_harness import account_balance, trial_balance


@pytest.fixture
def db(monkeypatch):
    return a_client_with_a_distributor(monkeypatch)


def _refused(call) -> tuple[int, str]:
    with pytest.raises(HTTPException) as e:
        call()
    return e.value.status_code, e.value.detail


def _line(answer, bill_id):
    return next(ln for ln in answer["lines"] if ln["id"] == bill_id)


def _credit(row, side="eligible"):
    return {k.removesuffix("_paise"): v for k, v in row[side].items() if v}


# ── What the month holds ─────────────────────────────────────────────────────

def test_the_recipients_are_the_other_registrations_and_the_distributor_is_none(db):
    got = month(db)
    assert [(r["key"], r["name"], r["registered"]) for r in got["recipients"]] == [(MH, "Maharashtra", True), (GJ, "Gujarat", True), (KA, "Karnataka", True)]
    assert (got["month"], got["first_day"], got["last_day"], got["filed"]) == ("May 2026", "2026-05-01", "2026-05-31", None)
    assert got["recipients"][0]["year_before"] == {"financial_year": "2025-26", "turnover_paise": None}


def test_only_the_distributors_own_service_bills_are_its_credit(db):
    a_bill(db, "b-1")
    a_bill(db, "b-mh", under=None)
    a_bill(db, "b-ka", under=KA)
    a_bill(db, "b-rcm", rcm=True)
    a_bill(db, "b-goods", sac="8471")
    a_bill(db, "b-draft", status="draft")
    a_bill(db, "b-june", day="2026-06-01")
    got = month(db)
    assert [ln["id"] for ln in got["lines"]] == ["b-1"]
    assert {n["id"]: n["why"] for n in got["not_shared"]} == {"b-rcm": service_words("REVERSE_CHARGE"), "b-goods": service_words("GOODS")}


def service_words(name):
    import services.isd_books_service as books
    return getattr(books, name)


def test_a_registration_that_is_no_distributor_has_no_such_month(db):
    code, said = _refused(lambda: records.isd_month_on_screen(db, FIRM, CLIENT, KA, MAY))
    assert code == 422 and said.startswith(f"{KA} is not registered as an Input Service Distributor")


# ── Waiting ──────────────────────────────────────────────────────────────────

def test_a_bill_waits_for_who_used_it_and_then_for_what_they_turned_over(db):
    a_bill(db, "b-1")
    assert (_line(month(db), "b-1")["state"], _line(month(db), "b-1")["why"]) == ("waiting", "Say who used this service: everyone, or the ones you choose.")
    used_by(db, "b-1")
    assert _line(month(db), "b-1")["why"] == "Record what Maharashtra, Gujarat and Karnataka turned over in 2025-26, nil included. The credit is shared on that."
    assert _refused(lambda: issue(db)) == (409, "Nothing of this month is ready to distribute. Each line says what it waits for.")
    turned_over(db, MH=50, KA=30, GJ=20)
    line = _line(month(db), "b-1")
    assert line["state"] == "ready" and [(s["name"], _credit(s)) for s in line["shares"]] == [
        ("Maharashtra", {"cgst": 4_500_00, "sgst": 4_500_00}), ("Gujarat", {"igst": 3_600_00}), ("Karnataka", {"igst": 5_400_00})]


def test_an_answer_names_a_registration_that_can_receive_and_a_bill_of_the_distributor(db):
    a_bill(db, "b-1")
    a_bill(db, "b-ka", under=KA)
    assert _refused(lambda: used_by(db, "b-1", ISD))[0] == 422
    assert _refused(lambda: used_by(db, "b-1", "33AAAAA0000A1Z9"))[1].startswith("33AAAAA0000A1Z9 is not a registration of this client")
    assert _refused(lambda: used_by(db, "b-ka")) == (404, "This is not a service in the distributor's books.")
    assert _refused(lambda: records.record_who_used_an_isd_service(db, FIRM, CLIENT, ISD, source_kind="bill", source_id="b-1", to_all=True, recipients=[KA], by=None))[0] == 422


def test_an_establishment_with_no_registration_can_receive_and_is_named_by_its_state(db):
    a_bill(db, "b-1", rupees=1_000)
    records.record_an_isd_recipients_year(db, FIRM, CLIENT, recipient="33", place="Chennai desk", financial_year="2025-26", turnover_paise=0, quarters=(None,) * 4, operating=True, by=None)
    used_by(db, "b-1", "33")
    assert [(s["recipient"], s["name"], _credit(s)) for s in _line(month(db), "b-1")["shares"]] == [("33", "Chennai desk, not registered", {"igst": 180_00})]
    assert _refused(lambda: records.record_an_isd_recipients_year(db, FIRM, CLIENT, recipient="33", place=" ", financial_year="2025-26", turnover_paise=0, quarters=(None,) * 4,
                                                                  operating=True, by=None))[1].startswith("Say which establishment this is")
    issue(db)
    assert "so it stays" in _refused(lambda: records.forget_an_unregistered_recipient(db, FIRM, CLIENT, "33"))[1]


# ── Issuing ──────────────────────────────────────────────────────────────────

def test_issuing_makes_one_invoice_a_recipient_for_everything_ready_and_leaves_what_waits(db):
    turned_over(db, MH=50, KA=30, GJ=20)
    for b in ("b-1", "b-2", "b-3"):
        a_bill(db, b, rupees=1_000)
    used_by(db, "b-1")
    used_by(db, "b-2", KA)
    before = month(db)
    assert [(p["name"], _credit(p)) for p in before["to_issue"]] == [("Maharashtra", {"cgst": 45_00, "sgst": 45_00}), ("Gujarat", {"igst": 36_00}), ("Karnataka", {"igst": 234_00})]
    issue(db)
    got = month(db)
    assert [(d["document_no"], d["name"], _credit(d)) for d in got["documents"]] == [
        ("ISD/26-27/0001", "Maharashtra", {"cgst": 45_00, "sgst": 45_00}), ("ISD/26-27/0002", "Gujarat", {"igst": 36_00}), ("ISD/26-27/0003", "Karnataka", {"igst": 234_00})]
    assert {ln["id"]: ln["state"] for ln in got["lines"]} == {"b-1": "distributed", "b-2": "distributed", "b-3": "waiting"} and got["to_issue"] == []
    assert got["return"]["agrees"] and [r["number"] for r in got["return"]["table_3"]] == ["INV-b-1", "INV-b-2"], "the return holds what was distributed, and not the one that waits"
    assert _refused(lambda: issue(db))[0] == 409, "a second press has nothing left to issue"


def test_a_document_is_dated_inside_its_month_and_not_on_a_day_to_come(db):
    turned_over(db, MH=1, KA=1, GJ=1)
    a_bill(db, "b-1")
    used_by(db, "b-1")
    for dated in ("2026-04-30", "2026-06-01"):
        assert _refused(lambda dated=dated: issue(db, dated=dated))[1].startswith("Date these inside May 2026.")
    a_bill(db, "b-oct", day="2026-10-05")
    used_by(db, "b-oct", KA)
    assert _refused(lambda: issue(db, "102026", "2026-10-09"))[1] == "These cannot be dated on a day that has not come."


def test_a_bill_of_an_earlier_month_goes_only_where_it_is_ticked(db):
    a_bill(db, "b-may")
    a_bill(db, "b-june", day="2026-06-03")
    used_by(db, "b-may", KA)
    used_by(db, "b-june", KA)
    june = month(db, JUNE)
    assert {ln["id"]: ln["earlier"] for ln in june["lines"]} == {"b-may": True, "b-june": False} and len(june["to_issue"]) == 1
    issue(db, JUNE, "2026-06-30")
    assert [_credit(d) for d in month(db, JUNE)["documents"]] == [{"igst": 18_000_00}] and _line(month(db, JUNE), "b-may")["state"] == "ready", "May's was not ticked"
    service.take_back_isd_month(db, FIRM, CLIENT, ISD, JUNE, "U-1")
    issue(db, JUNE, "2026-06-30", also=["b-may"])
    got = month(db, JUNE)
    assert _credit(got["documents"][0]) == {"igst": 36_000_00}, "both bills, on the one invoice to Karnataka"
    assert [ln["id"] for ln in month(db)["lines"]] == [], "May shows nothing: June distributed it"


def test_somebody_else_distributing_the_same_bill_first_stops_the_second_press(db, monkeypatch):
    a_bill(db, "b-1")
    used_by(db, "b-1", KA)
    held = service.isd_month_worked_out(db, FIRM, CLIENT, ISD, MAY)
    issue(db)
    monkeypatch.setattr(service, "isd_month_worked_out", lambda *a: held)
    code, said = _refused(lambda: issue(db))
    assert code == 409 and "Somebody distributed one of these while this was open" in said and len(db.rows("isd_documents")) == 1


def test_a_bill_past_the_last_day_for_its_years_credit_says_so_and_is_not_held_back(db):
    a_bill(db, "b-old", day="2026-05-02", supplier_invoice_date="2024-06-10")
    used_by(db, "b-old", KA)
    line = _line(month(db), "b-old")
    assert line["state"] == "ready" and "whose credit could be taken until 30 Nov 2025 (section 16(4))" in line["caution"]


# ── The ledger ───────────────────────────────────────────────────────────────

def test_credit_that_left_as_integrated_tax_moves_between_the_input_ledgers_and_back(monkeypatch):
    db = a_client_with_a_distributor(monkeypatch, ledger_per_head=True)
    turned_over(db, MH=50, KA=30, GJ=20)
    a_bill(db, "b-1")
    used_by(db, "b-1")
    issue(db)
    ids = {r["system_account_key"]: r["id"] for r in db.rows("chart_of_accounts")}
    assert [account_balance(db, ids[k]) for k in ("gst_input_igst", "gst_input_cgst", "gst_input_sgst")] == [9_000_00, -4_500_00, -4_500_00]
    entry = db.rows("journal_entries")[0]
    assert (entry["source_type"], entry["reference_no"], entry["entry_date"]) == ("isd_distribution", "ISD/26-27/0001", "2026-05-31")
    assert {d["journal_entry_id"] for d in db.rows("isd_documents")} == {entry["id"]}
    service.take_back_isd_month(db, FIRM, CLIENT, ISD, MAY, "U-1")
    assert [account_balance(db, ids[k]) for k in ("gst_input_igst", "gst_input_cgst", "gst_input_sgst")] == [0, 0, 0]
    totals = trial_balance(db, FIRM, CLIENT)
    assert totals["total_debit_paise"] == totals["total_credit_paise"] != 0 and month(db)["documents"] == []


def test_a_closed_year_refuses_the_ledger_entry_before_a_number_is_used(monkeypatch):
    db = a_client_with_a_distributor(monkeypatch, ledger_per_head=True)
    turned_over(db, MH=50, KA=30, GJ=20)
    a_bill(db, "b-1")
    used_by(db, "b-1")
    db.seed("client_year_locks", {"firm_id": FIRM, "client_id": CLIENT, "financial_year": "2026-27"})
    code, said = _refused(lambda: issue(db))
    assert code == 422 and "2026-27" in said and db.rows("isd_documents") == [] and db.rows("journal_entries") == []


def test_one_input_ledger_for_every_head_needs_no_entry(db):
    turned_over(db, MH=50, KA=30, GJ=20)
    a_bill(db, "b-1")
    used_by(db, "b-1")
    issue(db)
    assert db.rows("journal_entries") == []


# ── A supplier's notes and a bill cancelled ──────────────────────────────────

def test_a_suppliers_credit_note_follows_its_bill_and_answers_the_invoice_it_went_out_on(db):
    turned_over(db, MH=50, KA=50, GJ=0)
    a_bill(db, "b-1", inter=True)
    used_by(db, "b-1", MH, KA)
    issue(db)
    filed(db)
    a_suppliers_note(db, "n-1", bill="b-1", day="2026-06-10", inter=True)
    assert _line(month(db, JUNE), "n-1")["follows_its_bill"]
    issue(db, JUNE, "2026-06-30")
    got = month(db, JUNE)
    assert [(d["document_no"], d["name"], _credit(d), d["against_no"], d["form_table"]) for d in got["documents"]] == [
        ("ISC/26-27/0001", "Maharashtra", {"igst": 900_00}, "ISD/26-27/0001", "8"), ("ISC/26-27/0002", "Karnataka", {"igst": 900_00}, "ISD/26-27/0002", "8")]
    assert got["return"]["table_6b"][0]["note"] == "Credit note" and got["return"]["table_4"]["total"]["igst_paise"] == -1_800_00 and got["return"]["agrees"]


def test_a_note_in_the_same_month_as_its_bill_goes_out_with_it(db):
    a_bill(db, "b-1", inter=True)
    a_suppliers_note(db, "n-1", bill="b-1", inter=True)
    a_suppliers_note(db, "n-2", bill="b-1", inter=True, rise=True, rupees=5_000)
    used_by(db, "b-1", KA)
    issue(db)
    got = month(db)
    assert [(d["kind"], d["form_table"], _credit(d), d["against_no"]) for d in got["documents"]] == [
        ("invoice", "5", {"igst": 18_000_00}, None), ("invoice", "8", {"igst": 900_00}, None), ("credit_note", "8", {"igst": 1_800_00}, "ISD/26-27/0001")]
    assert got["return"]["agrees"] and got["return"]["table_4"]["total"]["igst_paise"] == 17_100_00


def test_a_note_waits_for_its_bill_and_one_with_no_bill_asks_who_used_it(db):
    a_bill(db, "b-1")
    a_suppliers_note(db, "n-1", bill="b-1")
    a_suppliers_note(db, "n-2", bill=None)
    got = month(db)
    assert _line(got, "n-1")["why"] == "The bill this corrects has not been distributed yet. Say who used that service, and this follows it."
    assert _line(got, "n-2")["why"].startswith("Say who used this service")
    used_by(db, "n-2", KA, kind="purchase_return")
    assert _line(month(db), "n-2")["why"].startswith("Karnataka has had no ISD invoice yet, and a credit note answers one.")


def test_a_bill_cancelled_after_its_month_gives_back_what_each_recipient_holds(db):
    turned_over(db, MH=50, KA=30, GJ=20)
    row = a_bill(db, "b-1")
    used_by(db, "b-1")
    issue(db)
    filed(db)
    row.update({"status": "cancelled", "cancelled_at": "2026-06-15T06:00:00+00:00"})
    june = month(db, JUNE)
    assert [(ln["kind"], ln["state"]) for ln in june["lines"]] == [("cancelled_bill", "ready")]
    issue(db, JUNE, "2026-06-30")
    got = month(db, JUNE)
    assert [(d["kind"], d["name"], _credit(d), d["against_no"]) for d in got["documents"]] == [
        ("credit_note", "Maharashtra", {"cgst": 4_500_00, "sgst": 4_500_00}, "ISD/26-27/0001"), ("credit_note", "Gujarat", {"igst": 3_600_00}, "ISD/26-27/0002"),
        ("credit_note", "Karnataka", {"igst": 5_400_00}, "ISD/26-27/0003")]
    assert got["return"]["table_6a"][0]["number"] == "INV-b-1" and got["return"]["agrees"]
    assert [ln["state"] for ln in month(db)["lines"]] == ["distributed"], "May's own return is what it was"


def test_a_bill_is_not_cancelled_under_a_distribution_that_is_not_filed(db):
    a_bill(db, "b-1")
    used_by(db, "b-1", KA)
    issue(db)
    code, said = _refused(lambda: service.refuse_if_isd_credit_went_out(db, FIRM, CLIENT, "bill", "b-1"))
    assert code == 409 and "May 2026 (ISD/26-27/0001). Take that month's distribution back first" in said
    filed(db)
    service.refuse_if_isd_credit_went_out(db, FIRM, CLIENT, "bill", "b-1")
    service.refuse_if_isd_credit_went_out(db, FIRM, CLIENT, "bill", "b-never")


# ── Taken back, filed and put right ──────────────────────────────────────────

def test_a_month_is_taken_back_whole_and_its_numbers_are_not_used_again(db):
    a_bill(db, "b-1")
    used_by(db, "b-1", KA)
    issue(db)
    assert service.take_back_isd_month(db, FIRM, CLIENT, ISD, MAY, "U-1")["documents"] == ["ISD/26-27/0001"]
    assert _refused(lambda: service.take_back_isd_month(db, FIRM, CLIENT, ISD, MAY, "U-1")) == (409, "Nothing is issued in this month.")
    issue(db)
    assert [d["document_no"] for d in month(db)["documents"]] == ["ISD/26-27/0002"]


def test_a_filed_month_takes_nothing_more_and_gives_nothing_back(db):
    a_bill(db, "b-1")
    a_bill(db, "b-2")
    used_by(db, "b-1", KA)
    issue(db)
    filed(db)
    used_by(db, "b-2", KA)
    assert month(db)["filed"] == {"filed_on": "2026-06-12", "arn": "AA270526000001A"}
    assert _refused(lambda: issue(db)) == (409, "The GSTR-6 of May 2026 is recorded as filed on 12 Jun 2026, so nothing more is issued in it.")
    assert _refused(lambda: service.take_back_isd_month(db, FIRM, CLIENT, ISD, MAY, "U-1"))[0] == 409
    assert _refused(lambda: used_by(db, "b-1", MH))[1] == "This was distributed in May 2026 (ISD/26-27/0001). Use Put it right to change who it went to."
    records.take_back_an_isd_filing(db, FIRM, CLIENT, ISD, MAY)
    issue(db)
    assert len(month(db)["documents"]) == 2


@pytest.mark.parametrize("on, said", [("2026-05-31", "is filed after the month ends"), ("2026-10-09", "has not come yet")])
def test_a_filing_is_dated_after_its_month_and_not_ahead_of_today(db, on, said):
    assert said in _refused(lambda: filed(db, on=on))[1]


def test_a_month_with_nothing_in_it_is_recorded_as_filed_too(db):
    assert filed(db)["month"] == "May 2026" and month(db)["filed"]["filed_on"] == "2026-06-12"
    assert _refused(lambda: records.take_back_an_isd_filing(db, FIRM, CLIENT, ISD, JUNE)) == (409, "This month is not recorded as filed.")


def test_recording_a_return_late_names_the_recipients_whose_own_return_is_already_filed(db):
    a_bill(db, "b-1", inter=True)
    used_by(db, "b-1", KA)
    issue(db)
    db.seed("gstr3b_returns", {"firm_id": FIRM, "client_id": CLIENT, "gstin": KA, "period": MAY, "status": "submitted"})
    assert filed(db)["too_late_for"] == (f"The GSTR-3B of May 2026 is already recorded as filed for {KA}. Check that it carries this credit of ₹18,000.00: no later return worked out here "
                                         "will add it.")
    assert filed(db, on="2026-06-14")["too_late_for"] is None, "filed after the 13th it is in June's GSTR-2B, whose GSTR-3B is not filed"


def test_a_bill_that_went_to_the_wrong_registration_is_put_right_in_a_later_month(db):
    a_bill(db, "b-1", inter=True)
    used_by(db, "b-1", KA)
    issue(db)
    filed(db)
    put = lambda **kw: service.set_an_isd_bill_right(db, FIRM, CLIENT, ISD, JUNE, source_id="b-1", by="U-1", **kw)      # noqa: E731
    seen = put(used_by=(GJ,), dated=None, keep=False)
    assert [(s["name"], _credit(s)) for s in seen["take_back"]] == [("Karnataka", {"igst": 18_000_00})] and [(s["name"], _credit(s)) for s in seen["give"]] == [("Gujarat", {"igst": 18_000_00})]
    assert len(db.rows("isd_documents")) == 1, "asked first, nothing is written"
    put(used_by=(GJ,), dated="2026-06-30", keep=True)
    got = month(db, JUNE)
    assert [(d["kind"], d["name"], d["form_table"], d["against_no"]) for d in got["documents"]] == [("invoice", "Gujarat", "9", None), ("credit_note", "Karnataka", "9", "ISD/26-27/0001")]
    assert got["return"]["table_4"]["total"] == {f"{h}_paise": 0 for h in ("igst", "cgst", "sgst", "cess")} and got["return"]["agrees"], "nothing came in, and as much went out as back"
    assert _refused(lambda: put(used_by=(GJ,), dated="2026-06-30", keep=True)) == (409, "This bill already went to those recipients in those shares.")


def test_putting_right_is_for_a_bill_of_an_earlier_month_that_went_out(db):
    a_bill(db, "b-1")
    right = lambda period: service.set_an_isd_bill_right(db, FIRM, CLIENT, ISD, period, source_id="b-1", used_by=(GJ,), dated=None, by=None, keep=False)      # noqa: E731
    assert _refused(lambda: right(MAY))[1].startswith("This bill has not been distributed")
    used_by(db, "b-1", KA)
    issue(db)
    assert _refused(lambda: right(MAY))[1].startswith("This bill was distributed in this same month.")


# ── Credit handed over from a reverse-charge bill (Rule 54(1A)) ──────────────

def test_a_reverse_charge_bill_of_the_same_state_is_handed_over_once_and_then_shared(db):
    a_bill(db, "r-mh", under=None, rcm=True, inter=False)
    a_bill(db, "r-ka", under=KA, rcm=True)
    got = month(db)
    assert [(p["number"], p["from_gstin"], p["credit_paise"]) for p in got["to_pass"]] == [("INV-r-mh", MH, 18_000_00)], "Karnataka's is in another State (Rule 54(1A)(a))"
    passed = records.pass_credit_to_an_isd(db, FIRM, CLIENT, ISD, source_kind="bill", source_id="r-mh", dated="2026-05-15", by="U-1")
    assert passed["document_no"] == "RCI/26-27/0001"
    after = month(db)
    assert after["to_pass"] == [] and [(ln["kind"], ln["number"], ln["taxable_paise"]) for ln in after["lines"]] == [("transfer", "RCI/26-27/0001", 1_00_000_00)]
    assert _refused(lambda: records.pass_credit_to_an_isd(db, FIRM, CLIENT, ISD, source_kind="bill", source_id="r-mh", dated="2026-05-15", by="U-1"))[0] == 404
    used_by(db, passed["id"], KA, kind="transfer")
    issue(db)
    assert _credit(month(db)["documents"][0]) == {"igst": 18_000_00}
    assert "Take that month's distribution back first." in _refused(lambda: records.take_back_passed_credit(db, FIRM, CLIENT, passed["id"], "U-1"))[1]
    assert "on RCI/26-27/0001. Take that document back first" in _refused(lambda: service.refuse_if_isd_credit_went_out(db, FIRM, CLIENT, "bill", "r-mh"))[1]
    service.take_back_isd_month(db, FIRM, CLIENT, ISD, MAY, "U-1")
    records.take_back_passed_credit(db, FIRM, CLIENT, passed["id"], "U-1")
    assert [p["number"] for p in month(db)["to_pass"]] == ["INV-r-mh"] and month(db)["lines"] == []


def _in_dollars(db, bill_id: str, dollars: int) -> None:
    """The bill's lines in dollars, as a bill in another currency keeps them, under the rupee heads its header holds."""
    bill, = [b for b in db.rows("purchase_bills") if b["id"] == bill_id]
    bill.update(txn_currency="USD", txn_taxable=dollars * 100)
    line, = [ln for ln in db.rows("purchase_bill_lines") if ln["bill_id"] == bill_id]
    tax = {f"{h}_paise": dollars * 18 if bill[f"{h}_paise"] else 0 for h in ("igst", "cgst", "sgst")}
    line.update(taxable_amount_paise=dollars * 100, **tax)


def test_a_bill_in_another_currency_is_shared_and_handed_over_in_rupees(db):
    """The lines are in dollars and the return is in rupees: a service of USD 1,000 at Rs. 85 is Rs. 85,000 at 18 per cent. in every table and paper."""
    turned_over(db, MH=50, KA=50)
    a_bill(db, "usd", rupees=85_000, inter=True)
    _in_dollars(db, "usd", 1000)
    a_bill(db, "import", under=MH, rupees=42_500, inter=True, rcm=True)
    _in_dollars(db, "import", 500)

    used_by(db, "usd", KA)
    issue(db)
    row, = month(db)["return"]["table_3"]
    assert [(r["rate_bps"], r["taxable_paise"], r["igst_paise"]) for r in row["rates"]] == [(1800, 85_000_00, 15_300_00)]
    waiting, = month(db)["to_pass"]
    assert waiting["adds_up"] and (waiting["taxable_paise"], waiting["credit_paise"]) == (42_500_00, 7_650_00)
    records.pass_credit_to_an_isd(db, FIRM, CLIENT, ISD, source_kind="bill", source_id="import", dated="2026-05-20", by="U-1")
    paper, = db.rows("isd_transfers")
    assert (paper["taxable_paise"], paper["igst_paise"], paper["items"][0]["taxable_paise"]) == (42_500_00, 7_650_00, 42_500_00)


def test_a_reverse_charge_bill_for_goods_is_not_handed_over(db):
    """A distributor receives invoices "towards the receipt of input services" (section 2(61)), so tax paid on scrap or cashews bought stays where it was paid."""
    a_bill(db, "scrap", under=MH, rcm=True, sac="7204")
    a_bill(db, "lawyer", under=MH, rcm=True, sac="9982")
    assert [p["source_id"] for p in month(db)["to_pass"]] == ["lawyer"]


def test_what_section_17_5_blocks_is_not_handed_over(db):
    a_bill(db, "r-blocked", under=None, rcm=True, blocked=True)
    row = a_bill(db, "r-half", under=None, rcm=True, rupees=1_000)
    row.update({"ineligible_itc_cgst_paise": 45_00, "ineligible_itc_sgst_paise": 45_00})
    line = db.rows("purchase_bill_lines")[-1]
    line.update({"taxable_amount_paise": 500_00, "cgst_paise": 45_00, "sgst_paise": 45_00})
    db.seed("purchase_bill_lines", {**{k: v for k, v in line.items() if k != "id"}, "itc_eligible": False})
    assert [(p["number"], p["credit_paise"], p["taxable_paise"]) for p in month(db)["to_pass"]] == [("INV-r-half", 90_00, 500_00)]


def test_a_hand_over_is_dated_on_or_after_its_bill_and_in_an_open_month(db):
    a_bill(db, "r-1", under=None, rcm=True)
    over = lambda dated: records.pass_credit_to_an_isd(db, FIRM, CLIENT, ISD, source_kind="bill", source_id="r-1", dated=dated, by=None)      # noqa: E731
    assert _refused(lambda: over("2026-05-09"))[1].startswith("The bill is dated 10 May 2026")
    assert _refused(lambda: over("2026-10-09"))[1] == "This cannot be dated on a day that has not come."
    db.seed("filings", {"firm_id": FIRM, "client_id": CLIENT, "filing_type": "GSTR1", "period_start": "2026-05-01", "period_end": "2026-05-31", "status": "filed", "filed_date": "2026-06-11"})
    assert _refused(lambda: over("2026-05-20"))[0] == 422, "it is declared in that registration's GSTR-1, which is filed"
    assert over("2026-06-02")["document_no"] == "RCI/26-27/0001"


def test_a_suppliers_credit_note_on_a_bill_handed_over_is_handed_over_after_it(db):
    a_bill(db, "r-1", under=None, rcm=True)
    a_suppliers_note(db, "n-1", bill="r-1", under=None, rcm=True)
    assert [p["source_id"] for p in month(db)["to_pass"]] == ["r-1"], "the note follows its bill and waits for it"
    first = records.pass_credit_to_an_isd(db, FIRM, CLIENT, ISD, source_kind="bill", source_id="r-1", dated="2026-05-15", by=None)
    second = records.pass_credit_to_an_isd(db, FIRM, CLIENT, ISD, source_kind="purchase_return", source_id="n-1", dated="2026-05-21", by=None)
    assert second["document_no"] == "RCC/26-27/0001"
    assert _refused(lambda: records.take_back_passed_credit(db, FIRM, CLIENT, first["id"], None)) == (409, "Credit note RCC/26-27/0001 answers it. Take that back first.")
    used_by(db, first["id"], KA, kind="transfer")
    issue(db)
    got = month(db)
    assert [(d["kind"], _credit(d)) for d in got["documents"]] == [("invoice", {"igst": 18_000_00}), ("credit_note", {"igst": 1_800_00})]


# ── Another client's ─────────────────────────────────────────────────────────

def test_a_registration_the_papers_name_is_not_removed(db):
    """Its number is on an ISD document, a hand-over or a recorded GSTR-6, and those would name a registration the client is no longer recorded as holding."""
    held = {r["gstin"]: r["id"] for r in db.rows("client_gst_registrations")}

    def removed(gstin):
        return _refused(lambda: registrations.withdraw(db, FIRM, held[gstin], client_id=CLIENT))
    a_bill(db, "rc-1", under=MH, rcm=True)
    records.pass_credit_to_an_isd(db, FIRM, CLIENT, ISD, source_kind="bill", source_id="rc-1", dated="2026-05-12", by="U-1")
    assert removed(ISD) == (409, removed(ISD)[1]) and "documents of an Input Service Distributor" in removed(ISD)[1]
    used_by(db, db.rows("isd_transfers")[0]["id"], KA, kind="transfer")
    issue(db)
    assert "documents of an Input Service Distributor" in removed(KA)[1]
    assert registrations.withdraw(db, FIRM, held[GJ], client_id=CLIENT)["gstin"] == GJ, "one no paper names can be"
    filed(db)
    assert removed(ISD)[1].startswith("A GSTR-6 has been prepared under")


def test_nothing_of_another_client_is_found_by_its_id(db):
    a_bill(db, "b-1")
    used_by(db, "b-1", KA)
    issue(db)
    paper = db.rows("isd_documents")[0]["id"]
    assert _refused(lambda: records.take_back_passed_credit(db, FIRM, OTHER, "t-1", None)) == (404, "Document not found.")
    assert _refused(lambda: records.take_back_a_received_isd_document(db, FIRM, CLIENT, paper, None)) == (404, "Document not found."), "one issued here is taken back with its month"
