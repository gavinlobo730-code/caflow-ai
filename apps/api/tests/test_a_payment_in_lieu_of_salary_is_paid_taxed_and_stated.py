"""Compensation for leaving, a joining bonus due before joining, and money paid after somebody has left (POST-B-166, section 17(3)).

WHAT WAS WRONG: a settlement had a place for gratuity, leave and bonus alone, so severance, retrenchment and voluntary-retirement money could only be typed
as salary with no exemption; a month's pay had no kind for a joining bonus due before joining; nothing could be paid to somebody already settled; the year's
salary statement said the line was "not modelled"; and it left out a person whose settlement was the only thing the year paid them.

NEGATIVE CONTROLS: against the previous code every test here fails, most of them because the kind, the field or the route does not exist.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pytest
from fastapi import HTTPException

import routers.payroll as P
from models import payroll_requests
from services.payroll import attendance_sheet, run_builder, salary_statement, slip_inputs
from tests import seams
from domain.payroll import in_lieu, in_lieu_relief as relief, one_time_earnings as once, settlement as S
from domain.payroll.annexure2 import build_annexure_ii

FIRM, CLIENT, ASHA = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222", "33333333-3333-3333-3333-333333333333"
USER = {"id": "u1", "firm_id": FIRM, "auth_user_id": "a1", "role": "Partner"}
SOURCES = Path(__file__).resolve().parents[3] / "docs/compliance/sources/income-tax"


def _text(pattern: str) -> str:
    return " ".join(re.sub(r"\s+", " ", f.read_text(encoding="utf-8")) for f in sorted(SOURCES.glob(pattern)))


# ── the text ─────────────────────────────────────────────

def test_the_clauses_are_the_acts_own():
    old, new = _text("ita-1961-pages-*.txt"), _text("income-tax-act-2025.txt")
    assert ("(i) the amount of any compensation due to or received by an assessee from his employer or former employer at or in connection with the "
            "termination of his employment or the modification of the terms and conditions relating thereto") in old
    assert "(A) before his joining any employment with that person; or (B) after cessation of his employment with that person." in old
    assert "any sum received under a Keyman insurance policy including the sum allocated by way of bonus on such policy" in old
    assert "(i) termination of his employment; or (ii) modification of the terms and conditions relating thereto; (b) any amount due to, or received" in new
    assert "(i) before his joining any employment with that person; or (ii) after cessation of his employment with that person" in new
    assert "(iii) any sum received under a Keyman insurance policy" in new


def test_the_averaging_rule_is_the_rules_own():
    old, new = _text("income-tax-rules-1962-part-4.txt"), _text("income-tax-rules-2026-pages-001-100.txt")
    assert "not less than five years but less than fifteen years" in old and "equal to one-half of the amount of the gratuity" in old
    assert "after continuous service for not less than three years and where the unexpired portion of his term of employment is also not less than three years" in old
    assert "Relief = C × (R1–RAvg), if R1 exceeds R Avg" in new.replace("  ", " ")
    assert "Provided that no such relief shall be granted in respect of any amount received or receivable by an assessee on his voluntary retirement" in _text("ita-1961-pages-*.txt")


# ── the settlement ─────────────────────────────────────────

def _lines(*payments, on=date(2026, 9, 30), fy="2026-27", kinds=None):
    lines, workings, gaps, questions = in_lieu.components(list(payments), paid_on=on, fy=fy, kinds=kinds)
    assert not questions, questions
    return lines, workings, gaps


def _asked(payment) -> list:
    """What its exemption waits for (POST-A-998)."""
    lines, workings, gaps, questions = in_lieu.components([payment], paid_on=date(2026, 9, 30), fy="2026-27")
    assert lines[0].exempt_paise == 0 and not workings and not gaps
    return questions


def test_severance_is_a_profit_in_lieu_and_all_of_it_is_taxed():
    (line,), workings, gaps = _lines(in_lieu.Payment("termination", 6_00_000_00))
    assert (line.tax_head, line.exempt_paise, line.taxable_paise, line.exempt_section) == (S.HEAD_17_3, 0, 6_00_000_00, "")
    assert line.statute == "s.18(1)(a)(i) of the Income-tax Act 2025" and not workings and not gaps
    (line,), _, _ = _lines(in_lieu.Payment("termination", 6_00_000_00), on=date(2026, 3, 31), fy="2025-26")
    assert line.statute == "§17(3)(i)"


def test_voluntary_retirement_money_is_exempt_up_to_its_limit_and_only_once_its_conditions_are_said_to_be_met():
    (line,), workings, gaps = _lines(in_lieu.Payment("voluntary_retirement", 8_00_000_00, vrs_conditions_met=True))
    assert (line.exempt_paise, line.taxable_paise, line.exempt_section) == (5_00_000_00, 3_00_000_00, "10(10C)")
    assert workings and not gaps
    (line,), _, gaps = _lines(in_lieu.Payment("voluntary_retirement", 8_00_000_00, vrs_conditions_met=False))
    assert line.exempt_paise == 0 and line.exempt_section == "" and len(gaps) == 1
    (asked,) = _asked(in_lieu.Payment("voluntary_retirement", 8_00_000_00))
    assert "Rule 2BA" in asked


def test_retrenchment_money_is_exempt_up_to_the_least_of_the_three():
    (line,), _, _ = _lines(in_lieu.Payment("retrenchment", 9_00_000_00, section_25f_paise=3_20_000_00, approved_scheme=False))
    assert (line.exempt_paise, line.exempt_section) == (3_20_000_00, "10(10B)")
    assert ["scheme" in q for q in _asked(in_lieu.Payment("retrenchment", 9_00_000_00, section_25f_paise=3_20_000_00))] == [True]
    assert ["25F(b)" in q for q in _asked(in_lieu.Payment("retrenchment", 9_00_000_00, approved_scheme=False))] == [True]
    (line,), _, _ = _lines(in_lieu.Payment("retrenchment", 9_00_000_00, approved_scheme=True))
    assert line.exempt_paise == 9_00_000_00


def test_what_is_said_names_the_act_of_the_day_it_is_paid():
    _, workings, _ = _lines(in_lieu.Payment("voluntary_retirement", 8_00_000_00, vrs_conditions_met=True))
    assert "section 19(1) (Table: Sl. No. 12), 2025 Act" in workings[0] and "§10(10C)" not in workings[0]
    _, workings, _ = _lines(in_lieu.Payment("voluntary_retirement", 8_00_000_00, vrs_conditions_met=True), on=date(2026, 3, 1), fy="2025-26")
    assert "§10(10C)" in workings[0]
    assert S.exempt_words("10(10C)", "2026-09-30") == "s.19(1), Table Sl. No. 12, of the Income-tax Act 2025"
    assert S.exempt_words("10(10B)", "2025-09-30") == "§10(10B)"


@pytest.mark.parametrize("payments, words", [
    ([in_lieu.Payment("gift", 1_00)], "choose what the payment is for"),
    ([in_lieu.Payment("termination", 0)], "enter what is being paid"),
    ([in_lieu.Payment("retrenchment", 1_00, section_25f_paise=-1)], "cannot be negative"),
    ([in_lieu.Payment("retrenchment", 1_00), in_lieu.Payment("voluntary_retirement", 1_00)], "not both"),
    ([in_lieu.Payment("retrenchment", 1_00), in_lieu.Payment("retrenchment", 1_00)], "entered twice"),
])
def test_a_line_that_cannot_be_is_refused_in_words(payments, words):
    assert words in " ".join(in_lieu.problems(payments, in_lieu.AT_LEAVING))


# ── the whole way: recorded, taxed, stated ─────────────────────────

@pytest.fixture()
def world(monkeypatch):
    from tests.e2e_harness import FakeDB, wire_e2e
    db = FakeDB()
    wire_e2e(monkeypatch, db, [P])
    seams.put(monkeypatch, "payroll", "_db", lambda: db)
    monkeypatch.setenv("SUPABASE_URL", "test://db")
    seams.put(monkeypatch, "payroll", "income_tax_rate_gap", lambda fy: None)
    seams.put(monkeypatch, "payroll", "assert_practice_payroll_is_the_partners", lambda *a, **k: None)
    monkeypatch.setattr(attendance_sheet.personal_data_access, "record", lambda *a, **k: None)
    posted = []

    class Journals:
        def journal_for_settlement(self, settlement, **k):
            posted.append(settlement)
            return f"je-{len(posted)}"
    monkeypatch.setattr("services.phase2_journal_service.Phase2JournalService", Journals)
    db.posted = posted
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "financial_year_start": "2026-04-01"})
    db.seed("client_payroll_settings", {"id": "cps", "firm_id": FIRM, "client_id": CLIENT, "payroll_enabled": True})
    db.seed("payroll_employees", {"id": ASHA, "name": "Asha", "pan": "ABCPE1234F", "basic_paise": 60_000_00, "da_percent": 0, "hra_percent": 0, "pf_applicable": False,
                                  "esi_applicable": False, "pt_applicable": False, "firm_id": FIRM, "client_id": CLIENT, "status": "active", "is_active": True,
                                  "joining_date": "2024-04-01"})
    return db


def _settle(**over) -> dict:
    fields = {"client_id": CLIENT, "leaving_date": "2026-09-30", "on_retirement": False, "on_death_or_disablement": over.get("new_status") == "deceased", "salary_to_last_day_paise": 6_00_000_00, **over}
    return P.record_settlement(ASHA, payroll_requests.SettlementRecordIn(**fields), USER)["data"]


def _later(record=True, **over):
    fields = {"client_id": CLIENT, "paid_on": "2026-12-15", "payments": [{"kind": "after_leaving", "amount_paise": 10_00_000_00}], **over}
    return (P.record_payment_after_leaving if record else P.preview_payment_after_leaving)(ASHA, payroll_requests.AfterLeavingIn(**fields), USER)["data"]


def _statement() -> object:
    return salary_statement._assemble_annexure_ii(USER, CLIENT, "2026-27")


def test_severance_goes_on_its_own_line_of_the_years_statement(world):
    data = _settle(in_lieu=[{"kind": "termination", "amount_paise": 12_00_000_00}])
    assert data["totals"]["gross_17_1_paise"] == 6_00_000_00 and data["totals"]["gross_17_3_paise"] == 12_00_000_00
    # Rs 18,00,000 less Rs 75,000: 20,000 + 40,000 + 60,000 + 20% of 1,25,000, and cess, is Rs 1,50,800.
    assert data["tds_paise"] == 1_50_800_00
    (row,) = _statement().rows
    assert (row.salary_17_1_paise, row.profits_in_lieu_17_3_paise, row.tds_deducted_paise) == (6_00_000_00, 12_00_000_00, 1_50_800_00)


def test_a_person_whose_settlement_is_all_the_year_paid_them_is_on_the_statement(world):
    """No payslip in the year and no opening position. They were left out, with the tax deducted from them."""
    _settle(salary_to_last_day_paise=0, in_lieu=[{"kind": "termination", "amount_paise": 20_00_000_00}])
    ann = _statement()
    (row,) = ann.rows
    assert row.profits_in_lieu_17_3_paise == 20_00_000_00 and row.tds_deducted_paise > 0
    assert row.standard_deduction_16_ia_paise == 75_000_00, "compensation is salary for the standard deduction: section 17(1)(iv) with 17(3)"
    assert any("no month's pay in the year" in g for g in ann.gaps) and not any("not 12" in g for g in ann.gaps)


def test_the_standard_deduction_is_not_more_than_the_salary_left_after_what_is_exempt():
    settled = {"gross_17_1_paise": 0, "gross_17_3_paise": 5_40_000_00, "exempt_paise": 5_00_000_00, "tds_paise": 0}
    ann = build_annexure_ii(slips=[], employees_by_id={"e1": {"name": "Asha", "pan": "ABCPE1234F"}}, financial_year="2025-26",
                            standard_deduction_paise=75_000_00, settlements_by_employee={"e1": settled})
    assert ann.rows[0].standard_deduction_16_ia_paise == 40_000_00


@pytest.mark.parametrize("how", ["resigned", "retired", "terminated", "deceased"])
def test_every_way_of_leaving_the_screen_offers_is_taken(world, how):
    """The screen offered all four and the server refused two of them."""
    assert _settle(new_status=how)["employee_status"] == how
    assert world.rows("payroll_employees")[0]["status"] == how


def test_a_payment_after_leaving_is_taxed_on_the_whole_year_and_is_its_own_row(world):
    first = _settle(in_lieu=[{"kind": "termination", "amount_paise": 12_00_000_00}])
    seen = _later(record=False)
    assert [r for r in world.rows("payroll_settlements") if r.get("later_payment_on")] == [], "a preview writes nothing"
    done = _later()
    # The year is now Rs 28,00,000 less Rs 75,000: 3,00,000 up to Rs 24,00,000 and 30% of 3,25,000, with cess Rs 4,13,400; less the Rs 1,50,800 taken before.
    assert done["tds_paise"] == seen["tds_paise"] == 4_13_400_00 - first["tds_paise"] == 2_62_600_00
    assert done["net_paid_paise"] == 10_00_000_00 - 2_62_600_00 and done["posted"] is True
    rows = world.rows("payroll_settlements")
    assert [(r["leaving_date"], r.get("later_payment_on")) for r in rows] == [("2026-09-30", None), ("2026-09-30", "2026-12-15")]
    assert world.posted[-1]["payment_date"] == "2026-12-15" and world.posted[-1]["what"] == "Paid after leaving" and world.posted[0]["what"] == "Full and final settlement"
    (row,) = _statement().rows
    assert (row.salary_17_1_paise, row.profits_in_lieu_17_3_paise, row.tds_deducted_paise) == (6_00_000_00, 22_00_000_00, 4_13_400_00)


def test_salary_earned_before_leaving_and_paid_later_is_salary(world):
    _settle()
    _later(payments=[{"kind": "salary_paid_later", "amount_paise": 1_00_000_00}])
    (row,) = _statement().rows
    assert (row.salary_17_1_paise, row.profits_in_lieu_17_3_paise) == (7_00_000_00, 0)


def test_its_tax_is_in_the_statement_of_the_quarter_it_was_paid_in(world):
    _settle(in_lieu=[{"kind": "termination", "amount_paise": 12_00_000_00}])
    _later()
    def rows(quarter):
        source, *_ = salary_statement._assemble_24q_source(world, USER, CLIENT, "2026-27", quarter)
        return [d.tds_deducted_paise for d in source.deductees]
    assert rows("Q2") == [1_50_800_00] and rows("Q3") == [2_62_600_00]


@pytest.mark.parametrize("over, status, words", [
    ({"paid_on": "2026-09-30"}, 422, "belongs in their settlement"),
    ({"payments": []}, 422, "Enter what is being paid"),
    ({"payments": [{"kind": "retrenchment", "amount_paise": 1_00}]}, 422, "choose what the payment is for"),
])
def test_a_later_payment_that_cannot_be_is_refused_in_words(world, over, status, words):
    _settle()
    with pytest.raises(HTTPException) as e:
        _later(**over)
    assert e.value.status_code == status and words in e.value.detail


def test_the_same_day_twice_somebody_still_here_and_an_unknown_leaving_day_are_refused(world):
    with pytest.raises(HTTPException) as e:
        _later()
    assert e.value.status_code == 409 and "still on the payroll" in e.value.detail
    world.rows("payroll_employees")[0]["status"] = "resigned"
    with pytest.raises(HTTPException) as e:
        _later()
    assert e.value.status_code == 422 and "enter the day they left" in e.value.detail
    _later(leaving_date="2025-12-31")
    with pytest.raises(HTTPException) as e:
        _later(leaving_date="2025-12-31")
    assert e.value.status_code == 409 and "already recorded" in e.value.detail
    assert len(world.rows("payroll_settlements")) == 1


def test_a_later_payment_does_not_stop_the_settlement_of_that_departure_and_a_second_settlement_is_refused(world):
    world.rows("payroll_employees")[0]["status"] = "resigned"
    _later(leaving_date="2026-09-30")
    _settle()
    with pytest.raises(HTTPException) as e:
        _settle()
    assert e.value.status_code == 409


@pytest.mark.parametrize("act", [_settle, _later])
def test_a_failed_read_of_the_year_stops_it(world, monkeypatch, act):
    """Worked on this payment alone it would deduct too little, and no later month would put it right."""
    world.rows("payroll_employees")[0]["status"] = "resigned"
    monkeypatch.setattr(slip_inputs, "_tds_already_deducted_this_fy", lambda *a, **k: slip_inputs._UnreadYtd())
    with pytest.raises(HTTPException) as e:
        act(**({"leaving_date": "2026-09-30"}))
    assert e.value.status_code == 503 and world.rows("payroll_settlements") == []


# ── in a month's pay ─────────────────────────────────────────

def test_a_joining_bonus_due_before_joining_is_paid_once_and_stated_on_its_own_line(world):
    world.seed("payroll_one_time_earnings", {"id": "o1", "firm_id": FIRM, "client_id": CLIENT, "employee_id": ASHA, "month": "2026-04-01", "kind": "joining",
                                             "label": "Joining bonus", "amount_paise": 2_00_000_00, "pf_wages": True, "esi_wages": True, "taxable": True})
    world.seed("attendance", {"firm_id": FIRM, "employee_id": ASHA, "month": 4, "year": 2026, "working_days": 26, "days_present": 26, "casual_leaves": 0,
                              "sick_leaves": 0, "earned_leaves": 0, "lop_days": 0})
    run = P.create_run(run_builder.PayrollRunIn(client_id=CLIENT, month="2026-04"), USER)["data"]
    (slip,) = world.rows("payroll_slips")
    assert (slip["one_time_in_lieu_paise"], slip["one_time_taxable_paise"], slip["gross_paise"]) == (2_00_000_00, 2_00_000_00, 2_60_000_00)
    next(r for r in world.rows("payroll_runs") if r["id"] == run["id"])["status"] = "finalized"
    (row,) = _statement().rows
    assert (row.salary_17_1_paise, row.profits_in_lieu_17_3_paise) == (60_000_00, 2_00_000_00)


def test_a_row_marked_not_salary_is_not_a_profit_in_lieu():
    rows = [{"kind": "terms_changed", "amount_paise": 50_00, "taxable": True}, {"kind": "keyman", "amount_paise": 70_00, "taxable": False},
            {"kind": "bonus", "amount_paise": 90_00, "taxable": True}]
    b = once.bundle(rows)
    assert (b.in_lieu_paise, b.taxable_paise, b.total_paise) == (50_00, 140_00, 210_00)


@pytest.mark.parametrize("kind", sorted(once.IN_LIEU_CLAUSE))
def test_each_new_kind_says_why_it_is_what_it_is_in_the_act_of_its_month(kind):
    now = once.statutory_defaults(kind, code_governs=True, month="2026-10")
    assert now.taxable and now.pf_wages and now.esi_wages and "Income-tax Act 2025" in now.reason and "s.18(1)" in now.reason
    before = once.statutory_defaults(kind, code_governs=True, month="2026-01")
    assert "§17(3)" in before.reason and "2025" not in before.reason.replace("11-12-2025", "").replace("21-11-2025", "")
    old = once.statutory_defaults(kind, month="2025-10")
    assert not old.pf_wages and "§17(3)" in old.reason


# ── the relief ───────────────────────────────────────────

YEARS = [relief.EarlierYear("2024-25", 8_00_000_00, True), relief.EarlierYear("2023-24", 8_00_000_00, True), relief.EarlierYear("2022-23", 8_00_000_00, True)]


def _relief(**over):
    fields = {"kind": "compensation", "amount_in_income_paise": 12_00_000_00, "receipt_fy": "2025-26", "total_income_receipt_year_paise": 24_00_000_00,
              "use_new_regime": True, "earlier": YEARS, "service_years": 8, "unexpired_years": 4, "form_acknowledgement": "10E-1", **over}
    return relief.compute(**fields)


def test_compensation_is_relieved_by_the_average_of_three_years():
    """By hand. 2025-26 on Rs 24,00,000: Rs 3,00,000 and cess is Rs 3,12,000, 13%. Each earlier year has Rs 4,00,000 added, so Rs 12,00,000: 2024-25 is
    Rs 83,200 (6.93%), 2023-24 is Rs 93,600 (7.80%), 2022-23 is Rs 1,19,600 (9.97%). The average is Rs 2,96,400 over Rs 36,00,000, 8.23%. The relief is
    Rs 1,56,000 less Rs 98,800."""
    r = _relief()
    assert [y["tax_paise"] for y in r.per_year] == [83_200_00, 93_600_00, 1_19_600_00]
    assert (r.receipt_year_rate_percent, r.average_rate_percent) == ("13.00%", "8.23%")
    assert r.available and r.relief_paise == 57_200_00


def test_no_relief_is_worked_on_what_nobody_stated():
    """POST-A-998: the screen opened on the new regime and on "the exemption was not claimed", and sent a blank total income as nil."""
    for over, asks in ((dict(use_new_regime=None), "2025-26: say whether"), (dict(total_income_receipt_year_paise=None), "Enter the total income of 2025-26"),
                       (dict(voluntary_retirement_exemption_claimed=None), "Say whether this is money received on voluntary retirement")):
        r = _relief(**over)
        assert not r.available and not r.relief_paise and r.blocked_reason.startswith(asks), r
    r = _relief(earlier=[relief.EarlierYear("2024-25", 8_00_000_00), *YEARS[1:]])
    assert not r.available and r.gaps == ["2024-25: say whether the employee's tax of that year is on the new regime or the old one. The relief changes with it."]


def test_gratuity_looks_back_two_years_for_five_to_fifteen_and_three_from_fifteen():
    two = _relief(kind="gratuity", service_years=14, unexpired_years=None)
    assert two.years == ["2024-25", "2023-24"] and two.per_year[0]["income_with_its_part_paise"] == 14_00_000_00
    assert _relief(kind="gratuity", service_years=15).years == ["2024-25", "2023-24", "2022-23"]
    assert _relief(kind="gratuity", service_years=4).relief_paise == 0 and "at least 5 years" in _relief(kind="gratuity", service_years=4).blocked_reason
    assert _relief(kind="commuted_pension", service_years=None).relief_paise == 57_200_00


@pytest.mark.parametrize("over, words", [
    ({"unexpired_years": 2}, "at least 3 years"), ({"service_years": None}, "not entered"), ({"kind": "other"}, "Rule 21A(6)"),
    ({"kind": "other", "receipt_fy": "2026-27"}, "rule 73(2)"), ({"voluntary_retirement_exemption_claimed": True}, "proviso to section 89"),
    ({"voluntary_retirement_exemption_claimed": True, "receipt_fy": "2026-27"}, "Section 157(2)"),
    ({"total_income_receipt_year_paise": 1_00}, "cannot be less"), ({"form_acknowledgement": None}, "Form No. 10E"),
])
def test_what_stops_the_relief_is_said(over, words):
    r = _relief(**over)
    assert not r.available and words in r.blocked_reason


def test_a_year_nobody_entered_is_named_and_no_relief_is_guessed():
    r = _relief(earlier=YEARS[:2])
    assert not r.available and r.relief_paise == 0 and len(r.gaps) == 1 and r.gaps[0].startswith("2022-23")


def test_no_relief_where_the_year_was_not_taxed_higher():
    rich = [relief.EarlierYear(y.fy, 60_00_000_00, True) for y in YEARS]
    assert _relief(earlier=rich).relief_paise == 0
