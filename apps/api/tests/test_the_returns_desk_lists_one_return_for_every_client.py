"""One return for every client on one page, and a pasted list of reference numbers read against it (POST-B-328).

WHAT WAS MISSING
    Every return is prepared, approved and recorded as filed on its own client's page. A practice preparing forty GSTR-1s opened forty pages on the 9th and forty again on the 12th to
    type the acknowledgement numbers, and nothing said which of the forty was left.

WHAT THIS HOLDS
    * a GST page has a row for each registration that files the return in that month, live in it, a quarterly filer's in its quarter's last month; what is not listed is said in words;
    * a row says where the return stands from what is kept here and what the calendar says, and which steps are open; a return with something to look at cannot be approved from a list;
    * a return nobody put on the calendar is listed and says so, and a client whose register holds deductions is not missed because no statement was ever saved;
    * the caller's own clients only, never the firm's own practice, an archived client or another firm's;
    * reading a pasted list records nothing, and a line that names no return, two, one not approved or one already filed is said and not used;
    * no door of the page changes a return, so nothing can approve or record several at once.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import core.authz as authz
from core.auth import get_current_user
from core.exceptions import ValidationError
from domain.compliance import returns_desk as rule
from domain.gst.gstin import checksum_char
from services import returns_desk_service as svc
from tests.e2e_harness import FakeDB

FIRM = "11111111-1111-4111-8111-111111111111"
PARTNER = {"firm_id": FIRM, "id": "u1", "role": "Partner", "email": "p@f.test", "auth_user_id": "a1"}
JUNE, MAY = "062026", "052026"


def gstin(n: int, state: str = "27") -> str:
    body = f"{state}AAAC{'ABCDEFGHIJ'[n % 10]}{1000 + n}K1Z"
    return body + checksum_char(body)


@pytest.fixture
def db():
    return FakeDB()


def client(db, name, *, n=1, **over):
    return db.seed("clients", {"firm_id": FIRM, "client_name": name, "legal_name": None, "entity_type": "Private Limited", "status": "active", "is_internal": False, "deleted_at": None,
                               "gstin": gstin(n), "state_code": "27", "gst_registration_type": "regular", "gst_filing_frequency": "monthly", **over})["id"]


def calendar(db, cid, kind, start, end, *, status="Pending", due="2026-07-11", **over):
    return db.seed("compliance_records", {"firm_id": FIRM, "client_id": cid, "obligation_type": kind, "period_start": start, "period_end": end, "status": status, "due_date": due,
                                          "deleted_at": None, "filed_date": None, "acknowledgement_no": None, **over})


def gstr1(db, cid, status, *, n=1, period=JUNE, problems=(), taxable="1000.50", **over):
    return db.seed("gstr1_returns", {"firm_id": FIRM, "client_id": cid, "period": period, "gstin": gstin(n), "status": status, "arn": None, "validation_errors": list(problems),
                                     "return_type": "gstr1", "summary_json": {"totals_rupees": {"taxable": taxable, "igst": "0.00", "cgst": "90.05", "sgst": "90.05"}}, **over})


def rows_of(got):
    return {r["client_name"]: r for r in got["rows"]}


# ── the rule ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_where_a_return_stands_is_read_from_what_is_kept_and_what_the_calendar_says():
    assert rule.standing_of(None, None).state == rule.NOT_PREPARED
    assert rule.standing_of("draft", "Pending").state == rule.READY and rule.standing_of("draft", "Pending", to_look_at=1).state == rule.DRAFT
    assert rule.standing_of("validated", None).state == rule.READY and rule.standing_of("ca_approved", None, to_look_at=2).state == rule.APPROVED
    assert rule.standing_of("submitted", "Pending") == rule.Standing(rule.FILED)
    # Filed from Compliance with nothing kept here, or with a draft left behind: the period is closed either way, and the row says where that is known from.
    assert rule.standing_of(None, "Filed") == rule.Standing(rule.FILED, True) and rule.standing_of("draft", "Completed") == rule.Standing(rule.FILED, True)
    assert rule.standing_of(None, "Not Required").state == rule.NOT_OWED and rule.standing_of("ca_approved", "Not Required").state == rule.APPROVED


def test_the_steps_open_are_one_at_a_time_and_a_list_never_approves_what_wants_looking_at():
    gst = {"prepares": True, "approves": True}
    assert [rule.steps_open(s, **gst) for s, _ in rule.STATES] == [["prepare"], ["prepare"], ["prepare", "approve"], ["record"], [], []]
    form = {"prepares": False, "approves": False}
    assert [rule.steps_open(s, **form) for s, _ in rule.STATES] == [["record"], ["record"], ["record"], ["record"], [], []]
    assert rule.steps_open(rule.NOT_PREPARED, prepares=False, approves=True) == []       # a statement that is not built from the books


# ── GSTR-1 and GSTR-3B ────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_each_registration_that_files_the_return_has_a_row(db):
    a = client(db, "Asha Traders", n=1)
    client(db, "Bina Stores", n=2, gst_filing_frequency="quarterly")
    client(db, "Chetan Foods", n=3, gst_registration_type="composition")
    client(db, "Divya Consultants", n=4, gstin=None)
    db.seed("client_gst_registrations", {"firm_id": FIRM, "client_id": a, "gstin": gstin(5, "29"), "state_code": "29", "registration_type": "regular", "filing_frequency": "monthly",
                                         "trade_name": "Asha South", "deleted_at": None})
    got = svc.gst(db, PARTNER, "gstr1", MAY)
    assert [(r["client_name"], r["gstin"], r["period"]) for r in got["rows"]] == [("Asha Traders", gstin(1), MAY), ("Asha Traders", gstin(5, "29"), MAY)]
    assert got["beside"] == ["1 registration files every quarter: the return is listed under the quarter's last month, June 2026.",
                             "1 registration files another return (a composition dealer, an input service distributor, a person who deducts or collects tax), so GSTR-1 is not owed.",
                             "1 client has no GST registration recorded."]
    june = rows_of(svc.gst(db, PARTNER, "gstr1", JUNE))
    # A quarter's return is kept under the quarter's first month (`domain/gst/return_period`), and is due when the quarter's is.
    assert june["Bina Stores"]["period"] == "042026" and "quarter" in june["Bina Stores"]["period_label"] and june["Bina Stores"]["due_date"] == "2026-07-13"


def test_a_due_date_the_department_extended_is_the_one_shown_for_the_returns_and_the_states_it_covers(db, monkeypatch):
    from datetime import date

    from domain.compliance import due_date_extensions as recorded

    def extended(kind, start, until, states=None):
        return recorded.Extension(obligation_type=kind, covers_from=start, covers_to=start, extended_due_date=until, notification="Notification No. 99/2026-Central Tax",
                                  notification_date=date(2026, 7, 9), source="docs/compliance/sources/x.txt", read_on=date(2026, 7, 10), also_moves=frozenset(), state_codes=states)
    monkeypatch.setattr(recorded, "EXTENSIONS", (extended("GSTR1", date(2026, 6, 1), date(2026, 7, 18)), extended("GSTR3B", date(2026, 6, 1), date(2026, 7, 28), frozenset({"29"})),
                                                 extended("TDS26Q", date(2026, 4, 1), date(2026, 8, 14))))
    here, there = client(db, "Mumbai", n=1), client(db, "Bengaluru", n=2, gstin=gstin(2, "29"), state_code="29")
    assert {n: r["due_date"] for n, r in rows_of(svc.gst(db, PARTNER, "gstr1", JUNE)).items()} == {"Mumbai": "2026-07-18", "Bengaluru": "2026-07-18"}
    assert {n: r["due_date"] for n, r in rows_of(svc.gst(db, PARTNER, "gstr3b", JUNE)).items()} == {"Mumbai": "2026-07-20", "Bengaluru": "2026-07-28"}
    for cid, form in ((here, "26Q"), (there, "27Q")):
        db.seed("tds_deductions", {"firm_id": FIRM, "client_id": cid, "return_type": form, "financial_year": "2026-27", "quarter": "Q1"})
    assert {r["form"]: r["due_date"] for r in svc.tds(db, PARTNER, "2026-27", "Q1")["rows"]} == {"26Q": "2026-08-14", "27Q": "2026-07-31"}


def test_a_registration_is_listed_only_for_months_it_was_live_in(db):
    client(db, "Ended in May", n=1, gst_registration_end_date="2026-05-20")
    client(db, "Begins in July", n=2, gst_registration_date="2026-07-01")
    client(db, "Begins in June", n=3, gst_registration_date="2026-06-30")
    assert set(rows_of(svc.gst(db, PARTNER, "gstr3b", JUNE))) == {"Begins in June"} and set(rows_of(svc.gst(db, PARTNER, "gstr3b", MAY))) == {"Ended in May"}


def test_a_row_says_its_figures_its_day_and_whether_the_calendar_holds_it(db, monkeypatch):
    from datetime import date
    monkeypatch.setattr(svc, "ist_today", lambda: date(2026, 7, 12))
    a, b, c = client(db, "A", n=1), client(db, "B", n=2), client(db, "C", n=3)
    calendar(db, a, "GSTR1", "2026-06-01", "2026-06-30", due="2026-07-15")                          # a day moved by the department
    gstr1(db, a, "validated", n=1)
    gstr1(db, b, "draft", n=2, problems=[{"message": "Invoice 7 has no HSN code."}, "The place of supply is missing."])
    gstr1(db, c, "draft", n=3)
    got = svc.gst(db, PARTNER, "gstr1", JUNE)
    row = rows_of(got)
    assert got["figure_labels"] == ["Taxable value", "Tax"] and row["A"]["figures"] == [100_050, 18_010]
    assert (row["A"]["due_date"], row["A"]["overdue"], row["A"]["on_the_calendar"]) == ("2026-07-15", False, True)
    assert (row["B"]["due_date"], row["B"]["overdue"], row["B"]["on_the_calendar"]) == ("2026-07-11", True, False)
    assert row["A"]["steps"] == ["prepare", "approve"] and row["B"]["steps"] == row["C"]["steps"] == ["prepare"]
    assert row["B"]["notes"] == ["Invoice 7 has no HSN code.", "The place of supply is missing."] and row["B"]["left_out"] is None
    assert row["C"]["notes"] == [] and row["C"]["left_out"] == svc.LEFT_OUT
    assert got["counts"] == {"not_prepared": 0, "draft": 2, "ready": 1, "approved": 0, "filed": 0, "not_owed": 0}


def test_a_filed_return_shows_the_day_the_ca_stated_and_never_another_registrations(db):
    a, b = client(db, "One", n=1), client(db, "Two", n=2)
    db.seed("client_gst_registrations", {"firm_id": FIRM, "client_id": b, "gstin": gstin(6, "29"), "state_code": "29", "registration_type": "regular", "filing_frequency": "monthly",
                                         "deleted_at": None})
    for cid, arn, day in ((a, "AA270626000001A", "2026-07-10"), (b, "AA290626000002B", "2026-07-09")):
        db.seed("filings", {"firm_id": FIRM, "client_id": cid, "filing_type": "GSTR-1", "period_start": "2026-06-01", "period_end": "2026-06-30", "filed_date": day,
                            "acknowledgement_number": arn, "deleted_at": None})
    gstr1(db, a, "submitted", n=1, arn=None)
    gstr1(db, b, "submitted", n=2, arn="AA270626000003C")
    gstr1(db, b, "submitted", n=6, gstin=gstin(6, "29"), arn="AA290626000002B")
    days = {r["gstin"]: (r["filed_on"], r["reference"]) for r in svc.gst(db, PARTNER, "gstr1", JUNE)["rows"]}
    assert days == {gstin(1): ("2026-07-10", None), gstin(2): (None, "AA270626000003C"), gstin(6, "29"): ("2026-07-09", "AA290626000002B")}


def test_a_return_recorded_only_on_the_calendar_says_so_and_offers_no_step(db):
    a, b = client(db, "Filed elsewhere", n=1), client(db, "Not owed", n=2)
    calendar(db, a, "GSTR3B", "2026-06-01", "2026-06-30", status="Filed", filed_date="2026-07-19", acknowledgement_no="AB2706260000019")
    calendar(db, b, "GSTR3B", "2026-06-01", "2026-06-30", status="Not Required")
    row = rows_of(svc.gst(db, PARTNER, "gstr3b", JUNE))
    assert row["Filed elsewhere"]["only_on_the_calendar"] and (row["Filed elsewhere"]["filed_on"], row["Filed elsewhere"]["reference"]) == ("2026-07-19", "AB2706260000019")
    assert row["Not owed"]["state"] == rule.NOT_OWED and row["Filed elsewhere"]["steps"] == row["Not owed"]["steps"] == []
    assert row["Not owed"]["figures"] == [None, None, None]                                          # not prepared is not nil


def test_a_gstr3b_shows_its_tax_its_credit_and_what_is_left_to_pay_in_cash(db):
    a = client(db, "A", n=1)
    db.seed("gstr3b_returns", {"firm_id": FIRM, "client_id": a, "period": JUNE, "gstin": "", "status": "draft", "arn": None, "validation_errors": [], "tax_liability_paise": 500,
                               "itc_claimed_paise": 300, "cash_payable_paise": 200})
    row = rows_of(svc.gst(db, PARTNER, "gstr3b", JUNE))["A"]
    assert row["figures"] == [500, 300, 200] and row["state"] == rule.READY                          # kept before the number was part of its key: the main registration's


def test_an_annual_return_in_the_same_store_is_not_a_gstr1_and_an_old_number_is_not_lost(db):
    a = client(db, "A", n=1)
    gstr1(db, a, "submitted", n=1, return_type="gstr9")
    gstr1(db, a, "ca_approved", n=9)
    got = svc.gst(db, PARTNER, "gstr1", JUNE)
    assert {(r["gstin"], r["state"]) for r in got["rows"]} == {(gstin(1), rule.NOT_PREPARED), (gstin(9), rule.APPROVED)}
    old = next(r for r in got["rows"] if r["gstin"] == gstin(9))
    assert old["steps"] == [] and old["notes"] == ["This registration number is not recorded on the client."]


# ── the quarterly statements ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def _statement(db, cid, key, status, **over):
    return db.seed("tds_returns", {"firm_id": FIRM, "client_id": cid, "return_type": key, "financial_year": "2026-27", "quarter": "Q1", "status": status, "prn": None, "filed_at": None,
                                   "total_deductions_paise": 1000, "total_deposits_paise": 900, "deductee_count": 2, "validation_errors": [], **over})


def test_a_quarters_statements_are_the_calendars_the_saved_and_those_the_register_shows(db):
    a, b, c, d = (client(db, name, n=i) for i, name in enumerate(("A", "B", "C", "D"), 1))
    db.seed("client_statutory_identity", {"firm_id": FIRM, "client_id": a, "tan": "MUMA12345B"})
    calendar(db, a, "TDS24Q", "2026-04-01", "2026-06-30", due="2026-07-31")
    calendar(db, a, "TDS27EQ", "2026-04-01", "2026-06-30", due="2026-07-31")
    _statement(db, b, "26Q", "filed", prn="123456789012345", filed_at="2026-07-29T00:00:00+00:00")
    db.seed("tds_deductions", {"firm_id": FIRM, "client_id": c, "return_type": "27Q", "financial_year": "2026-27", "quarter": "Q1"})
    db.seed("tds_deductions", {"firm_id": FIRM, "client_id": c, "return_type": "27Q", "financial_year": "2026-27", "quarter": "Q1"})
    db.seed("tds_deductions", {"firm_id": FIRM, "client_id": d, "return_type": "26Q", "financial_year": "2026-27", "quarter": "Q2"})
    got = svc.tds(db, PARTNER, "2026-27", "Q1")
    seen = {(r["client_name"], r["form"]): r for r in got["rows"]}
    assert set(seen) == {("A", "24Q"), ("A", "27EQ"), ("B", "26Q"), ("C", "27Q")}
    # The form is called what the year's own Act calls it, and is kept under the key it always was.
    assert seen[("A", "24Q")]["form_label"] == "Form 138 (24Q)" and svc.tds(db, PARTNER, "2025-26", "Q1")["total"] == 0
    assert seen[("A", "24Q")]["steps"] == ["prepare"] and seen[("A", "27EQ")]["steps"] == [] and seen[("A", "24Q")]["identifiers"] == ["MUMA12345B"]
    assert (seen[("B", "26Q")]["filed_on"], seen[("B", "26Q")]["reference"], seen[("B", "26Q")]["figures"]) == ("2026-07-29", "123456789012345", [1000, 900])
    assert not seen[("C", "27Q")]["on_the_calendar"] and seen[("C", "27Q")]["due_date"] == "2026-07-31"
    with pytest.raises(ValidationError):
        svc.tds(db, PARTNER, "2026-27", "Q5")


# ── the yearly forms ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _company(db, cid, name, cin, **over):
    return db.seed("mca_companies", {"firm_id": FIRM, "client_id": cid, "company_name": name, "cin": cin, "is_active": True, **over})["id"]


def _filing(db, cid, form, status, **over):
    return db.seed("mca_filings", {"firm_id": FIRM, "client_id": cid, "company_id": None, "company_cin": None, "cin": None, "form_type": form, "financial_year": "2025-26",
                                   "period": None, "status": status, "srn": None, "filed_date": None, "due_date": "2026-10-30", **over})


def test_a_company_form_has_a_row_for_each_company_and_its_filing_is_only_recorded(db):
    a, b, llp = client(db, "Two companies", n=1), client(db, "None recorded", n=2), client(db, "A partnership", n=3)
    one, two = _company(db, a, "First Pvt Ltd", "U11111MH2010PTC111111"), _company(db, a, "Second Pvt Ltd", "U22222MH2012PTC222222")
    _company(db, a, "Closed Pvt Ltd", "U33333MH2001PTC333333", is_active=False)
    for cid in (a, b):
        calendar(db, cid, "MCA_MGT7", "2025-04-01", "2026-03-31", due="2026-11-29")
    calendar(db, llp, "LLP_FORM_11", "2025-04-01", "2026-03-31", due="2026-05-30")
    _filing(db, a, "MGT-7A", "filed", company_id=two, srn="AB1234567", filed_date="2026-11-01")
    _filing(db, a, "AOC-4", "not_started", period="FY 2025-26", financial_year=None)                 # the older screen's spelling, and no company named
    _filing(db, a, "MGT-7", "filed", company_id=one, financial_year="2024-25")
    got = svc.mca_forms(db, PARTNER, "2025-26")
    seen = {(r["client_name"], r["company_name"], r["form_label"]): r for r in got["rows"]}
    assert set(seen) == {("Two companies", "First Pvt Ltd", "MGT-7 or MGT-7A"), ("Two companies", "Second Pvt Ltd", "MGT-7A"), ("Two companies", "First Pvt Ltd", "AOC-4"),
                         ("Two companies", "Second Pvt Ltd", "AOC-4"), ("Two companies", None, "AOC-4"), ("None recorded", None, "MGT-7 or MGT-7A"),
                         ("A partnership", None, "LLP Form 11")}
    first, second = seen[("Two companies", "First Pvt Ltd", "MGT-7 or MGT-7A")], seen[("Two companies", "Second Pvt Ltd", "MGT-7A")]
    assert first["steps"] == ["record"] and first["form_choices"] == ["MGT-7", "MGT-7A"] and first["return_id"] is None and first["company_id"] == one
    assert (second["state"], second["reference"], second["filed_on"]) == (rule.FILED, "AB1234567", "2026-11-01")
    assert seen[("Two companies", None, "AOC-4")]["state"] == rule.READY and not seen[("Two companies", None, "AOC-4")]["on_the_calendar"]
    # MGT-7A began with FY 2020-21, so an older year offers only the form that existed.
    calendar(db, b, "MCA_MGT7", "2018-04-01", "2019-03-31")
    assert svc.mca_forms(db, PARTNER, "2018-19")["rows"][0]["form_choices"] == ["MGT-7"]


# ── whose, how many, and which part ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_only_the_callers_clients_and_never_the_practice_an_archived_client_or_another_firms(db, monkeypatch):
    mine, theirs = client(db, "Mine", n=1), client(db, "A colleague's", n=2)
    client(db, "Archived", n=3, status="archived")
    client(db, "Our own practice", n=4, is_internal=True)
    db.seed("clients", {"firm_id": "other", "client_name": "Another firm's", "status": "active", "is_internal": False, "deleted_at": None, "gstin": gstin(5)})
    gstr1(db, theirs, "validated", n=2)
    _statement(db, theirs, "26Q", "ca_approved")
    calendar(db, theirs, "MCA_AOC4", "2025-04-01", "2026-03-31", due="2026-10-30")
    for page in (svc.gst(db, PARTNER, "gstr1", JUNE), svc.tds(db, PARTNER, "2026-27", "Q1"), svc.mca_forms(db, PARTNER, "2025-26")):
        assert "A colleague's" in rows_of(page) and not {"Archived", "Our own practice", "Another firm's"} & set(rows_of(page))
    monkeypatch.setattr(authz, "assigned_client_ids", lambda user: {mine})
    member = {**PARTNER, "role": "Executive"}
    got = svc.gst(db, member, "gstr1", JUNE)
    assert set(rows_of(got)) == {"Mine"} and got["total"] == 1 and got["counts"]["ready"] == 0
    assert svc.tds(db, member, "2026-27", "Q1")["rows"] == [] and svc.mca_forms(db, member, "2025-26")["rows"] == []
    # A pasted line about a colleague's client is about nothing on this member's page, and says no more than that.
    line = svc.references(svc.gst_rows(db, member, "gstr1", JUNE)[0], f"{gstin(2)}\tAA270626000001A\t11-07-2026")
    assert line["found"] == [] and line["not_used"][0]["said"] == "No return on this page is named on this line."


def test_a_page_is_a_part_of_the_list_and_its_counts_are_the_whole_lists(db):
    for i in range(12):
        gstr1(db, client(db, f"Client {i:02d}", n=i), "validated" if i % 2 else "ca_approved", n=i)
    got = svc.gst(db, PARTNER, "gstr1", JUNE, state="ready", limit=2, offset=1)
    assert [r["client_name"] for r in got["rows"]] == ["Client 03", "Client 05"] and got["matching"] == 6 and got["total"] == 12 and got["counts"]["approved"] == 6
    assert [r["client_name"] for r in svc.gst(db, PARTNER, "gstr1", JUNE, search=gstin(7).lower(), limit=1)["rows"]] == ["Client 07"]
    with pytest.raises(ValidationError):
        svc.gst(db, PARTNER, "gstr1", JUNE, state="submitted")


# ── a pasted list ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_pasted_list_is_read_against_the_page_and_records_nothing(db):
    a, b, c, d = (client(db, name, n=i) for i, name in enumerate(("Asha Traders", "Bina Stores", "Chetan Foods", "Divya & Co"), 1))
    for cid, n in ((a, 1), (b, 2)):
        gstr1(db, cid, "ca_approved", n=n)
    gstr1(db, c, "validated", n=3)
    gstr1(db, d, "submitted", n=4)
    before = [dict(r) for r in db.rows("gstr1_returns")]
    rows, _about = svc.gst_rows(db, PARTNER, "gstr1", JUNE)
    text = "\n".join([
        "GSTIN\tTrade name\tARN\tDate",
        f"{gstin(1)}\tAsha Traders\tJune 2026\tAA270626000001A\t10-07-2026",
        "bina stores;aa2706260000 02b;2026-07-11",
        f"{gstin(3)}, AA270626000003C, 10/07/2026",
        f"{gstin(4)}  AA270626000004D  10-07-2026",
        f"{gstin(1)}\tAA270626000009Z\t10-07-2026",
        "",
        "Somebody Else\tAA270626000005E\t10-07-2026"])
    got = svc.references(rows, text)
    assert [(f["row"]["client_name"], f["reference"], f["filed_on"]) for f in got["found"]] == [
        ("Asha Traders", "AA270626000001A", "2026-07-10"), ("Bina Stores", "AA270626000002B", "2026-07-11")]
    assert [n["said"] for n in got["not_used"]] == [
        "No return on this page is named on this line.",
        "Chetan Foods: the return is not approved yet (ready to approve), so it is not recorded as filed from a list.",
        "Divya & Co: already recorded as filed.", "Asha Traders is on an earlier line too, and that one is kept.", "No return on this page is named on this line."]
    assert [dict(r) for r in db.rows("gstr1_returns")] == before


def test_what_cannot_be_told_from_a_line_is_said(db):
    a = client(db, "Asha Traders", n=1)
    db.seed("client_gst_registrations", {"firm_id": FIRM, "client_id": a, "gstin": gstin(5, "29"), "state_code": "29", "registration_type": "regular", "filing_frequency": "monthly",
                                         "deleted_at": None})
    for n, number in ((1, gstin(1)), (5, gstin(5, "29"))):
        gstr1(db, a, "ca_approved", n=n, gstin=number)
    rows, _about = svc.gst_rows(db, PARTNER, "gstr1", JUNE)
    said = lambda line: svc.references(rows, line)["not_used"][0]["said"]                             # noqa: E731
    assert said("Asha Traders\tAA270626000001A\t10-07-2026") == "This line names 2 returns of this page, so it is not used. Add the registration number or the form to it."
    assert said(f"{gstin(1)}\t10-07-2026") == "Asha Traders: no single reference number was found on this line."
    assert said(f"{gstin(1)}\tAA270626000001A\tAA270626000002B\t10-07-2026") == "Asha Traders: no single reference number was found on this line."
    assert said(f"{gstin(1)}\tAA270626000001A") == "Asha Traders: no filing date was found on this line."
    assert said(f"{gstin(1)}\tAA270626000001A\t10/07/26").startswith("Asha Traders: 10/07/26 is not read as a day: write it as dd-mm-yyyy")
    many = "\n".join(["nobody"] * (rule.MOST_LINES + 3))
    assert svc.references(rows, many)["not_used"][-1]["line"] == "3 more lines"


def test_a_statement_is_told_apart_by_its_form_in_either_acts_words(db):
    a = client(db, "Asha Traders", n=1)
    db.seed("client_statutory_identity", {"firm_id": FIRM, "client_id": a, "tan": "MUMA12345B"})
    for key in ("24Q", "26Q"):
        _statement(db, a, key, "ca_approved")
    rows, _about = svc.tds_rows(db, PARTNER, "2026-27", "Q1")
    got = svc.references(rows, "MUMA12345B\tForm 140\t123456789012345\t29-07-2026\nAsha Traders\t24Q\t223456789012345\t30-07-2026\nMUMA12345B\t27Q\t323456789012345\t30-07-2026")
    assert [(f["row"]["form"], f["reference"], f["filed_on"]) for f in got["found"]] == [("26Q", "123456789012345", "2026-07-29"), ("24Q", "223456789012345", "2026-07-30")]
    assert [n["said"] for n in got["not_used"]] == ["No return on this page is named on this line."]


def test_a_company_form_filed_on_either_of_two_forms_says_which(db):
    a = client(db, "A", n=1)
    _company(db, a, "First Pvt Ltd", "U11111MH2010PTC111111")
    calendar(db, a, "MCA_MGT7", "2025-04-01", "2026-03-31")
    rows, _about = svc.mca_rows(db, PARTNER, "2025-26")
    got = svc.references(rows, "U11111MH2010PTC111111\tAB1234567\t01-11-2026")
    assert got["found"] == [] and got["not_used"][0]["said"] == "A: say which form it was filed on, MGT-7 or MGT-7A."
    (found,) = svc.references(rows, "First Pvt Ltd\tForm MGT-7A\tAB1234567\t01-11-2026")["found"]
    assert (found["form"], found["reference"], found["filed_on"]) == ("MGT-7A", "AB1234567", "2026-11-01")


# ── the doors ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def api(db, monkeypatch):
    import routers.returns_desk as door
    from core import db_provider
    monkeypatch.setattr(db_provider, "service_db_or_503", lambda detail: db)
    app = FastAPI()
    app.include_router(door.router)
    state = {"user": {**PARTNER}}
    app.dependency_overrides[get_current_user] = lambda: state["user"]
    return TestClient(app, raise_server_exceptions=False), state


def test_the_doors_answer_and_refuse_in_words(api, db):
    http, _ = api
    client(db, "A", n=1)
    got = http.get("/api/returns-desk/gst", params={"form": "gstr1", "period": JUNE})
    assert got.status_code == 200 and got.json()["data"]["total"] == 1
    assert http.get("/api/returns-desk/tds", params={"financial_year": "2026-27", "quarter": "Q1"}).json()["data"]["total"] == 0
    assert http.get("/api/returns-desk/mca", params={"financial_year": "2025-26"}).status_code == 200
    for path, params in (("gst", {"form": "gstr9", "period": JUNE}), ("gst", {"form": "gstr1", "period": "132026"}), ("tds", {"financial_year": "2026-28", "quarter": "Q1"}),
                         ("gst", {"form": "gstr1", "period": JUNE, "state": "nope"}), ("mca", {}), ("tds", {"financial_year": "2026-27", "quarter": "Q7"})):
        assert http.get(f"/api/returns-desk/{path}", params=params).status_code == 422, (path, params)
    read = http.post("/api/returns-desk/gst/references", json={"form": "gstr1", "period": JUNE, "text": "nobody"})
    assert read.status_code == 200 and read.json()["data"] == {"found": [], "not_used": [{"line": "nobody", "said": "No return on this page is named on this line."}]}
    assert http.post("/api/returns-desk/tds/references", json={"financial_year": "2026-27", "quarter": "Q1", "text": "x"}).status_code == 200
    assert http.post("/api/returns-desk/mca/references", json={"financial_year": "2025-26", "text": "x"}).status_code == 200


@pytest.mark.parametrize("path,params,resource", [("gst", {"form": "gstr1", "period": JUNE}, "gst"), ("tds", {"financial_year": "2026-27", "quarter": "Q1"}, "tds"),
                                                  ("mca", {"financial_year": "2025-26"}, "mca")])
def test_each_page_asks_its_own_modules_permission(api, path, params, resource):
    http, state = api
    state["user"] = {**PARTNER, "role": "Executive", "permission_overrides": {f"{resource}:read": False}}
    assert http.get(f"/api/returns-desk/{path}", params=params).status_code == 403
    state["user"] = {**PARTNER, "role": "Executive"}
    assert http.get(f"/api/returns-desk/{path}", params=params).status_code == 200


def test_no_door_and_no_line_of_the_page_changes_a_return():
    """Approving and recording are each one request to one return's own door. A write here would be the way several are done at once."""
    root = Path(__file__).resolve().parents[1]
    for rel in ("routers/returns_desk.py", "services/returns_desk_service.py", "domain/compliance/returns_desk.py"):
        text = (root / rel).read_text(encoding="utf-8")
        assert not re.search(r"\.(insert|update|upsert|delete|rpc)\(", text), rel
    import routers.returns_desk as door
    assert {(m, r.path) for r in door.router.routes for m in r.methods if m not in ("GET", "HEAD")} == {
        ("POST", f"/api/returns-desk/{p}/references") for p in ("gst", "tds", "mca")}
