"""What a client collected from its buyers: the month's deposit, the quarter's statement (Form 143) and its file, and the calendar (POST-A-590).

Every figure starts from an invoice issued through the API and posted by the real kernel. Tax collected and tax deducted are two debts with two sets of challans, and a
challan of one is never counted as paying the other.
"""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import routers.tds_workspace as tw
from domain.tcs import challans as tcs_challans
from domain.tds import statement_pack
from domain.tds.statement_file import collected, formats, writer
from domain.tds.statement_file.writer import Filing, Party
from models.invoices import TcsIn
from repositories.compliance_records_repository import compliance_records_repo
from services import (
    compliance_obligation_service as calendar, form_3cd_service, tcs_service, tds_challan_ledger_service, tds_challan_retraction_service, tds_deposit_closes_obligation as closer,
    tds_deposit_worksheet_service, tds_month_books, tds_statement_file_service,
)
from tests import stores
from tests._tcs_books import CALLER, CLIENT, FIRM, WHO, a_client_that_collects, challan, issued
from tests.e2e_harness import coa_id
from tests.test_tax_collected_at_source_is_the_acts_own_table import FORM_143
from tests.test_the_tds_statement_file_follows_the_published_format import _held_to, _published

ITS_CLIENTS = {FIRM: [CLIENT]}
DECLARED = TcsIn(kind="scrap", reason="B")
CERTIFIED = TcsIn(kind="scrap", reason="A", rate_bps=50, certificate_no="AB12CD34EF")


@pytest.fixture
def db(monkeypatch):
    stores.COMPLIANCE_RECORDS_ROWS.clear()
    yield a_client_that_collects(monkeypatch)
    stores.COMPLIANCE_RECORDS_ROWS.clear()


def _statement(db, quarter="Q3"):
    return tcs_service.statement(db, FIRM, CLIENT, "2026-27", quarter, WHO)


def _by_buyer(said):
    return {d["deductee_name"]: d for d in said["deductees"]}


# ── the statement ──────────────────────────────────────────────────────────────

def test_the_quarters_statement_is_the_issued_invoices_tied_to_the_ledger(db):
    issued(db, "SC-1")
    issued(db, "SC-2", to="NOPAN", on="2026-11-02")
    issued(db, "SC-3", to="LIMITED", on="2026-11-20", tcs=DECLARED)
    issued(db, "SC-4", on="2026-12-01", tcs=CERTIFIED)
    issued(db, "SC-5", on="2026-12-02", tcs=None)
    issued(db, "SC-0", on="2026-09-30")
    challan(db, 2_360)
    said = _statement(db)
    assert (said["form"], said["period"]["due_date"], said["deductee_count"]) == ("143", "2027-01-31", 4)
    assert said["total_tds_deducted_paise"] == 2_360_00 + 5_900_00 + 590_00 and said["total_tds_deposited_paise"] == 2_360_00
    assert said["reconciliation"] == {"books_paise": 8_850_00, "ledger_paise": 8_850_00, "difference_paise": 0, "matched": True, "account_found": True}
    rows = {d["nature_of_payment"].split()[-1]: d for d in said["deductees"]}
    assert {k: (d["payment_code"], d["tds_rate_pct"], d["remark_flag"], d["reason_code"]) for k, d in rows.items()} == {
        "SC-1": ("1073", 2.0, None, None), "SC-2": ("1073", 5.0, None, "C"), "SC-3": ("1073", 0.0, "B", None), "SC-4": ("1073", 0.5, None, "A")}
    assert rows["SC-2"]["deductee_pan"] == "PANNOTAVBL" and rows["SC-4"]["lower_deduction_cert"] == "AB12CD34EF" and rows["SC-1"]["challan_no"] == "00091"
    assert said["validation_errors"] == ["₹6,490.00 of the tax collected is not covered by a recorded TCS challan."]
    nil = [c for c in said["keying_sheet"]["challan_details"] if c.get("nil_challan")] if "challan_details" in said["keying_sheet"] else None
    assert nil is None or [d["deductee_name"] for d in nil[0]["deductees"]] == ["Apex Alloys Limited"]


def test_a_draft_or_a_cancelled_invoice_is_not_on_it(db):
    sold = issued(db, "SC-1")
    sold["status"] = "cancelled"
    assert _statement(db)["deductees"] == []
    sold["status"] = "draft"
    assert _statement(db)["deductees"] == []


def test_a_quarter_before_the_act_is_refused_in_words(db):
    with pytest.raises(ValueError, match="before 1 April 2026 is not worked out here"):
        tcs_service.statement(db, FIRM, CLIENT, "2025-26", "Q4", WHO)
    assert "old Form 27EQ is not built here" in str(statement_pack.no_file_because("27EQ", "2025-26", "Q4"))
    assert statement_pack.no_file_because("27EQ", "2026-27", "Q4") is None


def test_what_a_ca_should_look_at_is_named_with_its_invoices(db):
    sold = issued(db, "SC-1")
    issued(db, "SC-2", to="NOPAN", on="2026-11-02")
    receipt = db.seed("receipts", {"firm_id": FIRM, "client_id": CLIENT, "customer_id": "FOUNDRY", "receipt_date": "2026-09-28", "amount_paise": 50_000_00, "is_reversed": False})
    db.seed("receipt_allocations", {"receipt_id": receipt["id"], "sales_invoice_id": sold["id"], "allocated_paise": 50_000_00, "is_voided": False})
    next(c for c in db.rows("customers") if c["id"] == "NOPAN")["pan"] = "AAAPL1234C"
    sold["credited_paise"] = 10_000_00
    said = " ".join(_statement(db)["statutory_gaps"])
    assert "Money came in before the invoice was raised: SC-1." in said and "394(1)(c)" in said
    assert "the customer has one now: SC-2." in said and "Credited after the tax was collected: SC-1." in said
    db.rows("receipts")[0]["is_reversed"] = True
    assert "Money came in before" not in " ".join(_statement(db)["statutory_gaps"])


def test_a_buyers_tour_packages_take_the_second_code_once_they_pass_ten_lakh_in_the_year(db):
    tour = TcsIn(kind="overseas_tour")
    issued(db, "T-1", to="ASHA", on="2026-05-10", rupees=5_00_000, tcs=tour)
    issued(db, "T-2", to="ASHA", on="2026-10-05", rupees=3_00_000, tcs=tour)
    issued(db, "T-3", to="ASHA", on="2026-11-05", rupees=2_00_000, tcs=tour)
    issued(db, "T-4", to="FOUNDRY", on="2026-11-06", rupees=2_00_000, tcs=tour)
    said = _statement(db)
    assert {d["nature_of_payment"].split()[-1]: d["payment_code"] for d in said["deductees"]} == {"T-2": "1088", "T-3": "1089", "T-4": "1088"}
    assert "T-3" in " ".join(said["statutory_gaps"])


# ── the file ───────────────────────────────────────────────────────────────────

CLIENT_PARTY = Party(name="Shree Scrap Traders", pan="AAPFU0939F", address=("12 Station Road",), city="Pune", state="Maharashtra", pincode="411001",
                     email="accounts@example.com", phone="9820011111")
SIGNS = Party(name="Ravi Kulkarni", pan="ABCPK1234L", address=("4 Lake View",), city="Pune", state="Maharashtra", pincode="411004", email="ravi@example.com",
              phone="9820022222", designation="Partner")


def _file(db, **over):
    statement = tds_statement_file_service._with_the_buyers_records(db, FIRM, CLIENT, _statement(db))
    return writer.build(statement, **{"deductor": CLIENT_PARTY, "person": SIGNS, "filing": Filing(filed_before=False), "entity_type": "Partnership", "today": date(2027, 1, 5), **over})


def test_the_file_has_the_formats_own_records_for_a_sale_a_declaration_and_a_sale_with_no_pan(db):
    issued(db, "SC-1")
    issued(db, "SC-2", to="NOPAN", on="2026-11-02")
    issued(db, "SC-3", to="LIMITED", on="2026-11-20", tcs=DECLARED)
    issued(db, "SC-4", on="2026-12-01", tcs=CERTIFIED)
    challan(db, 2_360)
    challan(db, 5_900, on="2026-12-06", no="00092")
    challan(db, 590, on="2027-01-04", no="00093")
    asked = _file(db)
    assert asked.text is None and [(a["name"], a["asks"]) for a in asked.asks] == [("Roadside Dealer", ["status", "opts_out"])], asked.stops
    assert tds_statement_file_service.save_customer_answers(db, CALLER, CLIENT, "NOPAN", {"status": 2, "opts_out": True}) is True
    assert tds_statement_file_service.save_customer_answers(db, CALLER, CLIENT, "NOBODY", {"status": 2, "opts_out": True}) is False
    made = _file(db)
    assert made.stops == [] and made.filename == "143Q3.txt" and (made.challans, made.rows) == (4, 4)
    records = [line.split("^") for line in made.text.split("\r\n")[:-1]]
    _held_to(_published(FORM_143), records)
    assert records[0][2] == "TC1" and records[1][4] == "143" and records[1][15:18] == ["202728", "202627", "Q3"]
    field = lambda r, *numbers: tuple(r[n - 1] for n in numbers)  # noqa: E731
    sale, no_pan, certified, declared = [r for r in records if r[1] == "DD"]
    assert field(sale, 8, 9, 11, 12, 13, 14, 15, 18) == ("AAPFU0939F", "Kaveri Foundry", "N", "7", "", "N", "1073", "Y")
    assert field(sale, 19, 20, 24, 25, 27, 28, 32) == ("12102026", "118000.00", "2360.00", "2360.00", "12102026", "2.0000", "")
    assert field(no_pan, 8, 12, 14, 28, 32) == ("PANNOTAVBL", "2", "Y", "5.0000", "C")
    assert field(certified, 28, 32, 33) == ("0.5000", "A", "AB12CD34EF")
    assert field(declared, 12, 14, 18, 24, 27, 28, 32) == ("1", "N", "N", "0.00", "", "0.0000", "B")
    assert [r for r in records if r[1] == "CD"][-1][5] == "Y", "the declaration sits under the nil challan"


def test_what_stops_or_notes_the_file_is_said_of_tax_collected_from_buyers(db):
    issued(db, "SC-1")
    issued(db, "SC-2", to="NOPAN", on="2026-11-02")
    stopped = _file(db, person=Party(), filing=Filing())
    said = " ".join(stopped.stops)
    assert "₹8,260.00 of tax collected has no challan recorded" in said and "person responsible for collecting tax" in said and "Form 143" in said
    challan(db, 8_260)
    tds_statement_file_service.save_customer_answers(db, CALLER, CLIENT, "NOPAN", {"status": 2, "opts_out": False})
    made = _file(db)
    assert made.text is not None, made.stops
    for sentence in [*stopped.stops, *made.notes]:
        assert "deduct" not in sentence.lower() and "supplier" not in sentence and "payee" not in sentence, sentence
    assert collected.is_one("143") and formats.ACT_2025.fields["DD"] == 45


# ── the month's deposit ────────────────────────────────────────────────────────

def _deposit(db, year, mon):
    return tcs_service.deposit_of_month(db, FIRM, CLIENT, tds_deposit_worksheet_service.month_window(year, mon), year, mon)


def test_a_months_deposit_is_what_was_collected_less_what_its_own_challans_paid(db):
    issued(db, "SC-1")
    challan(db, 1_000, on="2026-11-05")
    challan(db, 9_999, section="194C", no="00777")
    said = _deposit(db, 2026, 10)
    assert said["due_date"] == "2026-11-07" and said["totals"]["tax_paise"] == 2_360_00 and said["totals"]["outstanding_paise"] == 1_360_00
    # 1.5% for each month or part: October, November and December on ₹1,300 (the multiple of ₹100 below ₹1,360), section 398(3)(a)(ii).
    assert said["totals"]["interest_paise"] == 1_300_00 * 150 * 3 // 10_000 and "394(1), Sl. No. 4" in said["covers"] and "1 TCS challan recorded" in said["deposits_read_from"]
    assert _deposit(db, 2026, 9) is None


def test_a_challan_of_tax_collected_never_pays_a_deduction_and_a_tds_one_never_pays_a_collection(db):
    issued(db, "SC-1")
    db.seed("tds_deductions", {"firm_id": FIRM, "client_id": CLIENT, "section": "194C", "transaction_date": "2026-10-10", "payment_amount_paise": 1_00_000_00,
                               "tds_paise": 2_360_00, "surcharge_paise": 0, "cess_paise": 0, "deductee_name": "A Contractor", "return_type": "26Q"})
    challan(db, 2_360)
    window = tds_deposit_worksheet_service.month_window(2026, 10)
    rows, paid = tds_deposit_worksheet_service.read_register(db, FIRM, CLIENT, window)
    sheet, _, _ = tds_deposit_worksheet_service.build_sheet(2026, 10, window, rows, paid)
    assert paid == [] and sheet.totals["outstanding_paise"] == 2_360_00
    assert _deposit(db, 2026, 10)["totals"]["outstanding_paise"] == 0
    value, _note = form_3cd_service._clause_34(db, FIRM, CLIENT, "2026-27")
    summary = {r["section"]: (r["total_tds_deducted_paise"], r["total_tds_deposited_paise"]) for r in value["by_section"]}
    assert summary == {"194C": (2_360_00, 0), "206C": (2_360_00, 2_360_00)}


def test_a_challan_of_tax_collected_clears_its_own_ledger(db):
    for section, ledger in (("206C", "tcs_payable"), ("194C", "tds_payable")):
        assert tds_challan_ledger_service.liability_account_id(db, firm_id=FIRM, client_id=CLIENT, section=section) == coa_id(db, FIRM, ledger)
    assert tds_challan_ledger_service.account_name_for("394(1)") == "TCS Payable"
    asked = tw.CreateChallanRequest(client_id=CLIENT, bsr_code="0510308", challan_date="2026-11-05", amount_paise=2_360_00, challan_no="1", section="394(1)",
                                    financial_year="2026-27", quarter="Q3")
    assert asked.section == tcs_challans.SECTION and asked.model_copy(update={"section": "194C"}).section == "194C"


# ── the calendar ───────────────────────────────────────────────────────────────

def _obligation(year, mon):
    spec = next(s for s in calendar._tds_obligations("2026-27", collects_tax_from=date(2026, 4, 1)) if s["obligation_type"] == "TCS_DEPOSIT"
                and str(s["period_start"])[:7] == f"{year}-{mon:02d}")
    return compliance_records_repo.create({"firm_id": FIRM, "client_id": CLIENT, "status": "Not Started", **{k: str(v) for k, v in spec.items()}})


def _closed_by(db, row, section="206C"):
    return closer.close_for_recorded_challan(db=db, firm_id=FIRM, client_id=CLIENT, financial_year="2026-27", quarter="Q3", challan_id=row["id"], section=section,
                                             actor=CALLER, may_write_compliance=True)


def test_the_calendar_carries_the_deposit_and_the_statement_from_the_month_the_client_first_collected(db):
    assert calendar.collects_tax_from(CLIENT, FIRM, "2026-27") is None
    issued(db, "SC-1", on="2026-11-12")
    assert calendar.collects_tax_from(CLIENT, FIRM, "2026-27") == date(2026, 11, 12) and calendar.collects_tax_from(CLIENT, FIRM, "2027-28") == date(2027, 4, 1)
    owed = [(s["obligation_type"], str(s["period_start"]), str(s["due_date"])) for s in calendar._tds_obligations("2026-27", collects_tax_from=date(2026, 11, 12))
            if s["obligation_type"] in ("TCS_DEPOSIT", "TDS27EQ")]
    assert owed == [("TDS27EQ", "2026-10-01", "2027-01-31"), ("TDS27EQ", "2027-01-01", "2027-05-31"), ("TCS_DEPOSIT", "2026-11-01", "2026-12-07"),
                    ("TCS_DEPOSIT", "2026-12-01", "2027-01-07"), ("TCS_DEPOSIT", "2027-01-01", "2027-02-07"), ("TCS_DEPOSIT", "2027-02-01", "2027-03-07"),
                    ("TCS_DEPOSIT", "2027-03-01", "2027-04-30")]


def test_a_challan_that_paid_the_month_closes_its_tcs_deposit_and_retracting_it_opens_it_again(db):
    issued(db, "SC-1")
    record = _obligation(2026, 10)
    part = challan(db, 1_000, on="2026-11-03", no="1")
    left = _closed_by(db, part)
    assert [a["state"] for a in left] == ["not_closed"] and "of the tax collected in October is not yet covered by a recorded TCS challan" in left[0]["message"]
    assert "TCS deposit October 2026 obligation" in left[0]["message"]
    rest = challan(db, 1_360, on="2026-11-05", no="2")
    done = _closed_by(db, rest)
    assert done[0]["closed"] is True and done[0]["filed_on"] == "2026-11-05" and compliance_records_repo.find_by_id(record["id"])["status"] == "Filed"
    effect = tds_challan_retraction_service.calendar_effect(firm_id=FIRM, client_id=CLIENT, challan=rest, reason="Typed twice", actor=CALLER)
    assert effect["reopened"] == ["October 2026"] and "The monthly TCS deposit on the compliance calendar for October 2026" in effect["note"], effect


def test_a_tds_challan_closes_no_tcs_deposit(db):
    issued(db, "SC-1")
    record = _obligation(2026, 10)
    row = challan(db, 2_360, section="194C")
    _closed_by(db, row, section="194C")
    assert compliance_records_repo.find_by_id(record["id"])["status"] == "Not Started"


def test_the_books_say_whether_anything_was_collected_before_a_month_or_a_quarter_is_marked_as_owing_nothing(db):
    issued(db, "SC-1")
    read = lambda kind, start: tds_month_books.read(db, firm_id=FIRM, today=date(2027, 4, 5), record={"client_id": CLIENT, "obligation_type": kind, "period_start": start})  # noqa: E731
    assert (read("TCS_DEPOSIT", "2026-10-01").state, read("TCS_DEPOSIT", "2026-11-01").state) == ("tax", "no_tax")
    assert "₹2,360.00 of tax from buyers" in read("TCS_DEPOSIT", "2026-10-01").sentence
    assert read("TDS27EQ", "2026-10-01").state == "tax" and "397(3)(b)" in read("TDS27EQ", "2027-01-01").sentence
    waiting = tds_month_books.read(db, firm_id=FIRM, today=date(2026, 10, 20), record={"client_id": CLIENT, "obligation_type": "TCS_DEPOSIT", "period_start": "2026-10-01"})
    assert waiting.state == "wait" and "may still be collected" in waiting.sentence
    record = _obligation(2026, 10)
    assert tds_month_books.hints(db, firm_id=FIRM, client_id=CLIENT, records=[record], today=date(2027, 4, 5))[record["id"]]["state"] == "tax"


# ── the doors ──────────────────────────────────────────────────────────────────

def test_the_worksheets_answer_carries_the_tax_collected_beside_the_tds_and_in_none_of_its_totals(db):
    issued(db, "SC-1")
    said = tw.deposit_due(CLIENT, "2026-10", CALLER)["data"]
    assert said["totals"]["tax_paise"] == 0 and said["collected"]["totals"]["tax_paise"] == 2_360_00
    assert tw.deposit_due(CLIENT, "2026-05", CALLER)["data"]["collected"] is None


def test_the_statement_is_served_and_kept_by_the_same_doors_as_the_tds_ones(db, monkeypatch):
    import routers.tds as tds
    db.seed("client_statutory_identity", {"firm_id": FIRM, "client_id": CLIENT, "tan": "PNES12345B"})
    db.rows("clients")[0].update({"legal_name": "Shree Scrap Traders", "pan": "AAPFU0939F", "address_line1": "12 Station Road", "city": "Pune", "state": "Maharashtra", "pincode": "411001"})
    issued(db, "SC-1")
    asked = {"client_id": CLIENT, "financial_year": "2026-27", "quarter": "Q3"}
    served = tds.compute_27eq_from_books(tds.FromBooksRequest(**asked), CALLER)["data"]
    assert served["form"] == "143" and served["total_tds_deducted_paise"] == 2_360_00
    with pytest.raises(HTTPException) as refused:
        tds.compute_27eq_from_books(tds.FromBooksRequest(**{**asked, "financial_year": "2025-26"}), CALLER)
    assert refused.value.status_code == 422 and "Form" not in str(refused.value.detail) and "15 May 2026" in str(refused.value.detail)
    kept = tw.build_and_keep_return(tw.BuildReturnRequest(**asked, return_type="27EQ"), CALLER)["data"]
    assert kept["saved"]["id"] and [(r["return_type"], r["total_deductions_paise"]) for r in db.rows("tds_returns")] == [("27EQ", 2_360_00)]
    assert SimpleNamespace(**kept["reconciliation"]).matched is True


def test_the_certificate_register_takes_the_buyers_certificate_for_its_quarter(db):
    asked = {"client_id": CLIENT, "deductee_pan": "AAPFU0939F", "deductee_name": "Kaveri Foundry", "financial_year": "2026-27", "section": "394(1)", "tds_amount_paise": 2_360_00}
    with pytest.raises(ValueError, match="say which quarter"):
        tw.CreateCertificateRequest(**asked, certificate_type="Form 133")
    kept = tw.create_certificate(tw.CreateCertificateRequest(**asked, certificate_type="Form 133", quarter="Q3"), CALLER)["data"]
    assert (kept["certificate_type"], kept["certificate_form"], kept["section"]) == ("27D", "133", "206C") and "Sl. No. 4" in kept["certificate_note"]
    assert tw._certificate_display("27D", "2025-26") == {"certificate_form": "27D", "certificate_note": None}
