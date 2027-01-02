"""Assam, Gujarat, Mizoram, Nagaland and Manipur, and Kerala by the half-year: professional tax is worked out from each State's own text (POST-A-1005).

WHAT WAS WRONG
    A payroll with staff in any of the six deducted nothing and named the gap on every run. Three more (Jammu and Kashmir, Chandigarh, Rajasthan) were on a
    list of States that charge none, and that list rested on no text: an Act that charges it is still in force in two of them and still listed in the third.

WHAT IS HELD
    * each amount is the text's own (`_text` reads the stored file), and nobody is charged in the one band Nagaland's own print gives wrongly;
    * Manipur's year and Kerala's half-year leave out the allowances their Acts name, off a payslip's own columns;
    * Kerala's is taken in August and in February from somebody with sixty days of the half-year, and the run says what it was worked out from;
    * a State that charges none says why, and one that is not settled says what was read;
    * the calendar carries the dates a text gives, and Gujarat is asked which of its two kinds of payer a client is.
"""
from __future__ import annotations

import calendar
from datetime import date
from pathlib import Path

import pytest

from domain import compliance_engine as ce
from domain.payroll import half_yearly_professional_tax as half
from domain.payroll import handoff
from domain.payroll import professional_tax as pt
from domain.payroll import salary_for_professional_tax as counted
from domain.payroll import work_state
from domain.payroll import yearly_professional_tax as yearly
from services import compliance_obligation_service as ob
from services import pt_payment_closes_obligation as closes
from services import yearly_professional_tax_service as svc
from services.payroll import run_builder, slip_engine
from tests.e2e_harness import FakeDB, wire_e2e

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "state-professional-tax"
FIRM, CLIENT, FY = "firm-1", "client-1", "2026-27"
MONTHS = [f"{2026 if m >= 4 else 2027}-{m:02d}" for m in (4, 5, 6, 7, 8, 9, 10, 11, 12, 1, 2, 3)]


def _text(name: str) -> str:
    return " ".join((SOURCES / name).read_text(encoding="utf-8").split())


def _last(month: str) -> date:
    year, mon = int(month[:4]), int(month[5:7])
    return date(year, mon, calendar.monthrange(year, mon)[1])


# ── the texts ────────────────────────────────────────────────────────────────

def test_each_figure_is_the_texts_own():
    gujarat = _text("gujarat-surat-municipal-corporation-faq-2027-01-02.txt")
    assert "If the monthly salary is more than Rs.12000/- then professional" in gujarat and "tax of Rs.200/- per month has to be paid" in gujarat
    assert "Any type of bonus and gratuity not to be included in it" in gujarat and "01/04/2022" in gujarat
    assam = _text("assam-gazette-139-2025-04-02.txt")
    assert "Up to Rs. 15,000.00 Nil" in assam and "less than Rs.25,000.00 Rs. 180.00 per month" in assam and "Rs. 25,000.00 and more Rs. 208.00 per month" in assam
    before = _text("assam-pt-schedule-2014-10-15.txt")
    assert "More than Rs.10,000/- but less than Rs.15,000/- Rs.150/- per month" in before and "With Effect From 15-10-2014" in before
    mizoram = _text("mizoram-pt-schedule-2024-07-11.txt")
    assert "total gross monthly income" in mizoram and all(f"₹ {r}.00 per month" in mizoram for r in (75, 120, 150, 180, 195, 208))
    nagaland = _text("nagaland-pt-fifth-amendment-act-2021.txt")
    assert "less than Rs. 12000/- 1870 per mensem" in nagaland and "Rs. 12000/- or more 208 per mensem" in nagaland and "Entry 7" in nagaland
    manipur = _text("manipur-pt-ninth-amendment-act-2020.txt")
    assert "total gross annual income (i) up to Rs. 1,00,000/- Nil" in manipur and "upto Rs. 2,00,000/- Rs.1,800/- per annum" in manipur
    act = _text("manipur-pt-act-1981-to-the-eighth-amendment.txt")
    assert "equal monthly instalments" in act and "shall not include overtime wages, pensions, local allowances" in act
    kerala = _text("kerala-municipality-and-panchayat-raj-acts-1994-profession-tax.txt")
    assert "not less than sixty days in the aggregate" in kerala and "shall not include local allowance or allowances for house rent" in kerala
    assert "Before the end of August and February every year each head of office and employer shall" in kerala


def test_every_text_a_schedule_names_is_stored():
    held = [s for group in (pt.BUILT_IN_SCHEDULES, yearly.YEAR_SCHEDULES, half.HALF_SCHEDULES) for schedules in group.values() for s in schedules]
    assert len(held) >= 18 and all((SOURCES / s.text).is_file() for s in held)
    assert not (set(pt.BUILT_IN_SCHEDULES) & set(half.HALF_SCHEDULES)) and not (set(yearly.YEAR_SCHEDULES) & set(half.HALF_SCHEDULES)), "a State is worked out one way"


@pytest.mark.parametrize("state, rupees, tax", [
    ("GJ", 12_000, 0), ("GJ", 12_001, 200), ("AS", 15_000, 0), ("AS", 15_001, 180), ("AS", 24_999, 180), ("AS", 25_000, 208), ("MZ", 5_000, 0), ("MZ", 5_001, 75),
    ("MZ", 10_000, 120), ("MZ", 12_000, 150), ("MZ", 15_000, 180), ("MZ", 20_000, 195), ("MZ", 20_001, 208), ("NL", 3_999, 0), ("NL", 4_000, 35), ("NL", 5_000, 75),
    ("NL", 7_000, 110), ("NL", 9_000, 0), ("NL", 11_999, 0), ("NL", 12_000, 208)])
def test_the_four_that_go_by_the_month(state, rupees, tax):
    assert pt.monthly_tax(state, rupees * 100, month=8, on=date(2026, 8, 31)) == tax * 100
    assert not pt.classify_state(state).is_gap


def test_assams_older_rates_stand_until_the_gazette_of_2_april_2025():
    assert pt.monthly_tax("AS", 12_000_00, on=date(2025, 3, 31)) == 150_00 and pt.monthly_tax("AS", 12_000_00, on=date(2025, 4, 30)) == 0
    assert "before 01 Apr 2025 is not built in" in pt.held_rates_gap("MZ", date(2025, 3, 31)) and pt.held_rates_gap("MZ", date(2025, 4, 30)) == ""


def test_nobody_is_charged_what_nagaland_cannot_have_meant():
    said = pt.misprinted_band_gap("NL", 10_000_00, date(2026, 8, 31))
    assert "prints Rs 1,870 a month" in said and "NOTHING has been deducted" in said
    assert pt.misprinted_band_gap("NL", 12_000_00, date(2026, 8, 31)) == "" == pt.misprinted_band_gap("MH", 9_000_00, date(2026, 8, 31))


def test_no_band_takes_more_in_a_year_than_article_276_allows():
    for schedules in pt.BUILT_IN_SCHEDULES.values():
        for s in schedules:
            assert all(b.tax_paise * 11 + (b.february_paise or b.tax_paise) <= 2_500_00 for b in s.bands + (s.women or ()))
    assert all(2 * tax <= 2_500_00 for s in half.HALF_SCHEDULES["KL"] for _top, tax in s.bands)


# ── a year of payslips ───────────────────────────────────────────────────────

def _year(state, pay, start=0, **emp):
    """What the year's payslips take in rupees, each reading what the ones before it took. `pay` is a payslip's parts in rupees, or one for each month."""
    before, gross, out = yearly.PaidSoFar(), 0, []
    parts = pay if isinstance(pay, list) else [pay] * 12
    months = MONTHS[start:]
    for n, month in enumerate(months):
        on = _last(month)
        slip = slip_engine._compute_slip(
            {"id": "E1", "pt_applicable": True, "pt_state": state, **{k: v * 100 for k, v in parts[start + n].items()}, **emp}, fy=FY, pt_month=on.month, pt_on=on,
            months_already_paid=n, gross_already_paid_paise=gross, months_employed_in_fy=len(months), pt_so_far=before)
        out.append(slip["pt_paise"] // 100)
        gross += slip["gross_paise"]
        left = counted.left_out_paise(state, slip)
        was = before.half if half.half_of(on) == half.half_of(date(on.year, on.month, 1) if n == 0 else _last(months[n - 1])) else half.ThisHalf()
        before = yearly.PaidSoFar(before.months + 1, before.paid_paise + slip["pt_paise"], before.not_salary_paise + left,
                                  half=half.ThisHalf(was.months + 1, was.income_paise + slip["gross_paise"] - left, was.taken_paise + slip["pt_paise"]))
    return out


def test_manipurs_year_leaves_out_the_allowances_its_act_names():
    assert _year("MN", {"basic_paise": 8_333}) == [0] * 12 and _year("MN", {"basic_paise": 8_334}) == [150] * 12
    assert _year("MN", {"basic_paise": 16_667}) == [208] * 11 + [212]
    assert _year("MN", {"basic_paise": 16_000, "medical_paise": 5_000, "lta_paise": 4_000}) == [150] * 12, "medical and travel are not in the total gross income"
    assert _year("MN", {"basic_paise": 16_000, "special_allowance_paise": 1_000}) == [208] * 11 + [212], "a special allowance is"


def test_keralas_half_year_is_taken_in_august_and_february():
    taken = _year("KL", {"basic_paise": 20_834})
    assert taken == [0, 0, 0, 0, 1_250, 0, 0, 0, 0, 0, 1_250, 0]
    assert _year("KL", {"basic_paise": 20_833})[4] == 1_000 and _year("KL", {"basic_paise": 1_999})[4] == 0 and _year("KL", {"basic_paise": 2_000})[4] == 320
    assert _year("KL", {"basic_paise": 16_000, "lta_paise": 9_000, "medical_paise": 0})[4] == 750, "a travelling allowance is left out"
    assert _year("KL", {"basic_paise": 16_000, "medical_paise": 9_000})[4] == 1_250, "a medical one is not"


def test_a_raise_inside_the_half_year_is_counted_from_the_month_it_was_paid():
    pay = [{"basic_paise": 10_000}] * 4 + [{"basic_paise": 30_000}] * 8
    assert _year("KL", pay)[4] == 1_000, "four months of Rs 10,000 and two of Rs 30,000 are Rs 1,00,000"


def test_somebody_with_fewer_than_sixty_days_of_the_half_year_owes_nothing_for_it():
    half_year = date(2026, 4, 1)
    assert half.owes_it(date(2026, 8, 2), half_year) and not half.owes_it(date(2026, 8, 3), half_year) and half.owes_it(None, half_year)
    assert _year("KL", {"basic_paise": 25_000}, start=4, joining_date="2026-08-03")[0] == 0
    assert _year("KL", {"basic_paise": 25_000}, start=4, joining_date="2026-08-01")[0] == 750, "two months of Rs 25,000"


def test_the_deduction_from_salary_is_the_years_two_halves():
    def year(month, **kw):
        return half.still_to_take("KL", on=_last(month), each_month_paise=30_000_00, joined=kw.get("joined"))
    assert year("2026-06") == 2_500_00 and year("2026-08") == 1_250_00 == year("2027-01") and year("2027-02") == 0
    assert year("2026-06", joined=date(2026, 6, 1)) == 2_250_00, "four months of Rs 30,000 are Rs 1,20,000, and the next half is six"
    assert half.tax_on("KL", 5_00_000_00, date(2024, 4, 1)) == 0 and "before 01 Oct 2024" in pt.held_rates_gap("KL", date(2024, 8, 31))


# ── what the run reads and says ──────────────────────────────────────────────

def _emp(**kw):
    return {**dict(id="E1", name="Asha", firm_id=FIRM, client_id=CLIENT, status="active", is_active=True, basic_paise=30_000_00, da_percent=0, hra_percent=0,
                   pf_applicable=False, esi_applicable=False, pt_applicable=True, pt_state="KL", joining_date="2024-06-01"), **kw}


def _run(monkeypatch, staff, month, paid=()):
    db = FakeDB()
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "client_name": "Acme"})
    for e in staff:
        db.seed("payroll_employees", e)
    for m in paid:
        db.seed("payroll_runs", {"id": f"r-{m}", "firm_id": FIRM, "client_id": CLIENT, "month": m, "status": "paid"})
        for e in staff:
            db.seed("payroll_slips", {"id": f"s-{e['id']}-{m}", "run_id": f"r-{m}", "employee_id": e["id"], "gross_paise": 20_000_00, "hra_paise": 5_000_00, "pt_paise": 0})
    wire_e2e(monkeypatch, db, [])
    db.seed("payroll_runs", {"id": "RUN", "firm_id": FIRM, "client_id": CLIENT, "month": month, "status": "draft"})
    done = run_builder._compute_and_store_slips(db, FIRM, CLIENT, month, "RUN")
    return {s["employee_id"]: s["pt_paise"] // 100 for s in db.rows("payroll_slips") if s["run_id"] == "RUN"}, done["statutory_gaps"]


def test_the_run_takes_each_states_own_and_names_whoever_it_must(monkeypatch):
    staff = [_emp(), _emp(id="E2", name="Bhavesh", pt_state="GJ"), _emp(id="E3", name="Hiren", pt_state="AS", basic_paise=20_000_00),
             _emp(id="E4", name="Lalnun", pt_state="MZ"), _emp(id="E5", name="Neiphiu", pt_state="NL", basic_paise=10_000_00), _emp(id="E6", name="Thoibi", pt_state="MN")]
    taken, said = _run(monkeypatch, staff, "2026-08", paid=("2026-04", "2026-05", "2026-06", "2026-07"))
    assert taken == {"E1": 1_000, "E2": 200, "E3": 180, "E4": 208, "E5": 0, "E6": 208}, "Kerala's half is four months of Rs 15,000 and two of Rs 30,000"
    mine = [g for g in said if "rofessional tax" in g and "PTRC" not in g]
    assert len(mine) == 1 and mine[0].startswith("Neiphiu: Nagaland's own Schedule prints Rs 1,870 a month"), mine
    assert len([g for g in said if "PTRC" in g]) == 4 and not [g for g in said if "PTRC" in g and " KL," in g], "a Kerala council gives no certificate, and Nagaland took nothing"


def test_a_half_year_with_no_payslip_here_is_read_at_this_months_pay_and_said(monkeypatch):
    taken, said = _run(monkeypatch, [_emp()], "2026-08", paid=("2026-07",))
    assert taken == {"E1": 1_250} and any("3 months of April to September 2026 have no payslip here" in g for g in said)
    taken, said = _run(monkeypatch, [_emp(joining_date="2026-06-15")], "2026-08", paid=("2026-06", "2026-07"))
    assert any("Ask whether an earlier employer took Kerala's professional tax" in g for g in said) and not any("no payslip here" in g for g in said)
    taken, said = _run(monkeypatch, [_emp()], "2026-09", paid=("2026-08",))
    assert taken == {"E1": 0} and not [g for g in said if "professional tax" in g.lower()], "no other month asks"


def test_a_month_with_no_pay_and_a_year_that_cannot_be_read_are_said():
    def said(**kw):
        return half.gaps("KL", "Asha", on=date(2026, 8, 31), joined=None, **{"gross_paise": 30_000_00, "before": half.ThisHalf(months=4), **kw})
    assert said() == [] and "no pay was drawn in August" in said(gross_paise=0)[0] and "could not be read" in said(before=half.ThisHalf(unread=True))[0]


def test_an_unreadable_year_reaches_keralas_sentence(monkeypatch):
    monkeypatch.setattr(svc, "capture_soft_failure", lambda *_a, **_k: None)

    class Down:
        def table(self, name):
            raise RuntimeError("down")
    held = svc.so_far(Down(), firm_id=FIRM, client_id=CLIENT, month="2026-08", employees=[_emp()])
    [said] = svc.gaps(held, [_emp()], [{"employee_id": "E1", "gross_paise": 30_000_00, "pt_paise": 0}], FY, "2026-08")
    assert held["E1"].half.unread and "could not be read" in said


@pytest.mark.parametrize("state", sorted(pt.PERQUISITES_COUNT))
def test_a_perquisite_that_could_move_the_band_is_named_wherever_it_counts(state):
    top = {"AP": 20_000_00, "GJ": 12_000_00, "NL": 8_000_00, "TG": 20_000_00, "WB": 29_000_00}[state]
    assert pt.LEVYING_STATES[state] in pt.perquisite_gap(state, cash_paise=top, perquisites_of_the_year_paise=90_000_00, on=date(2026, 10, 31))
    assert pt.perquisite_gap("MH", cash_paise=9_000_00, perquisites_of_the_year_paise=90_000_00, on=date(2026, 10, 31)) == ""


# ── what charges none, and what is not settled ───────────────────────────────

def test_a_state_that_charges_none_says_why_and_one_not_settled_says_what_was_read():
    assert set(pt.WHY_NONE) == set(pt.NON_LEVYING_STATES) and set(pt.WHAT_IS_UNSETTLED) == set(pt.UNSETTLED_STATES)
    assert set(pt.WHAT_IS_HELD) == set(pt.levying_states()) - set(pt.MODELLED_STATES) - {"TN"}
    for code in ("JK", "CH", "RJ", "DN", "GA"):
        said = pt.classify_state(code)
        assert said.is_gap and "is not settled" in said.note and pt.WHAT_IS_UNSETTLED[code] in said.note
    for code in pt.NON_LEVYING_STATES:
        assert not pt.classify_state(code).is_gap and pt.WHY_NONE[code] in pt.classify_state(code).note


def test_what_is_said_of_each_is_in_a_stored_text():
    assert "shall not exceed two hundred and fifty rupees in a year" in _text("jammu-kashmir-pt-act-2005.txt") and "does not exceed rupees one lakh" in _text("jammu-kashmir-pt-act-2005.txt")
    assert "EMPLOYMENT TAX ACT, 2005" in _text("ladakh-adaptation-of-state-laws-order-2020-pt-repealed.txt")
    assert "is hereby repealed in respect of the liability to pay tax" in _text("uttar-pradesh-pt-repeal-act-36-of-1970.txt")
    assert "hereby repealed" in _text("himachal-pradesh-pt-repeal-act-1-of-2006.txt")
    assert "Rs.10,000/- or more but less than Rs.20,000/- 50/- per month" in _text("dadra-nagar-haveli-daman-diu-pt-act-2022-04-21.txt")
    assert "not exceeding rupees two thousand five hundred" in _text("rajasthan-pt-act-2000.txt")
    assert "Schedule appended to the Principal Act shall be omitted" in _text("meghalaya-pt-amendment-act-15-of-2022.txt")
    assert "Rs.20001 or more, but less than Rs.30001 Rs. 125 per month" in _text("sikkim-pt-act-2006.txt")
    councils = _text("local-bodies-that-may-charge-it-2027-01-01.txt")
    assert "a Council shall impose" in councils and councils.count("== ") == 13 and councils.count("[page ") >= 13


def test_the_form_says_who_to_leave_out():
    form = {s["code"]: s["professional_tax"] for s in work_state.for_the_form(recorded=(), acts={}, on=date(2027, 1, 2))}
    assert form["GJ"]["status"] == "worked_out" and "over 65" in form["GJ"]["note"] and "Lai, Mara and Chakma" in form["MZ"]["note"]
    assert form["KL"]["note"].startswith("By the half-year's pay without house rent and travelling allowances: nil below Rs 12,000, Rs 320 below Rs 18,000")
    assert "Rs 1,870 a month, which cannot be meant" in form["NL"]["note"] and "without overtime and the allowances" in form["MN"]["note"]
    assert form["JK"]["status"] == "not_built" and form["DL"]["status"] == "none" and "no resolution doing so was found" in form["DL"]["note"]


# ── the dates ────────────────────────────────────────────────────────────────

def _dates(state, how=None):
    return [r["due_date"] for r in ce.professional_tax_dates(state, 2027, how)]


def test_the_dates_are_the_texts_own():
    assert "on or before the last day of every month" in _text("assam-pt-rules-1947-department-copy.txt")
    assert _dates("AS")[0] == date(2026, 5, 31) and _dates("AS")[-1] == date(2027, 4, 30)
    assert "10th day of month succeeding the month for which the return to be filed" in _text("telangana-pt-help-page-2027-01-02.txt")
    assert _dates("TG")[0] == date(2026, 5, 10) and len(_dates("TG")) == 12
    gujarat = _text("gujarat-surat-municipal-corporation-faq-2027-01-02.txt")
    assert "If employer having 20 members of staff than after completing" in gujarat and "the month within 15 days" in gujarat and "than 20 than after completing three month within 15 day" in gujarat
    assert _dates("GJ", ce.PT_MONTHLY)[0] == date(2026, 5, 15) and _dates("GJ", ce.PT_QUARTERLY) == [date(2026, 7, 15), date(2026, 10, 15), date(2027, 1, 15), date(2027, 4, 15)]
    assert _dates("GJ") == [], "nobody said which"
    assert _dates("KL") == [date(2026, 8, 31), date(2027, 2, 28)]
    assert [r["due_date"] for r in ce.professional_tax_dates("KL", 2025)] == [date(2025, 2, 28)], "the rates begin on 1 October 2024"


def test_the_calendar_asks_gujarat_and_says_what_it_has_no_date_for():
    specs, said = ob._professional_tax_obligations(FY, [ob.PtState("GJ"), ob.PtState("KL"), ob.PtState("MN"), ob.PtState("NL"), ob.PtState("MZ")])
    assert [s["period_label"] for s in specs] == ["Professional tax Kerala, tax April 2026 to September 2026", "Professional tax Kerala, tax October 2026 to March 2027"]
    assert any("say under Payroll, Setup, whether this client files there monthly or quarterly" in g for g in said)
    assert all(ce.PT_NOTES[s] in said for s in ("MN", "NL", "MZ")) and not any("has been read" in g and "Manipur" in g for g in said)


def test_a_gujarat_client_said_to_pay_by_the_quarter_loses_the_months_it_does_not_owe():
    monthly, _ = ob._professional_tax_obligations(FY, [ob.PtState("GJ", ce.PT_MONTHLY, FY)])
    quarterly, _ = ob._professional_tax_obligations(FY, [ob.PtState("GJ", ce.PT_QUARTERLY, FY)])
    assert len(monthly) == 12 and len(quarterly) == 4
    drop, stay = ob._stale_professional_tax_rows(quarterly, [{**m, "status": "Filed" if n == 0 else None} for n, m in enumerate(monthly)])
    assert len(drop) == 11 and len(stay) == 1 and "the Gujarat professional tax filing changed between monthly and quarterly" in stay[0]


def _panel(state, month="2026-08", **registration):
    return handoff.professional_tax_obligations(wage_month=month, by_state={state: 200_00}, headcount_by_state={state: 1},
                                                registrations=[{"state": state, "ptrc_number": "1", **registration}])[0]


def test_the_hand_off_gives_each_states_own_day_or_says_why_not():
    kerala = _panel("KL", ptrc_number=None)
    assert kerala.blocking == [] and kerala.identity == [] and "grama panchayat" in kerala.authority and _panel("AS", ptrc_number=None).blocking
    assert _panel("AS").due_date == "2026-09-30" and _panel("TG").due_date == "2026-09-10" and _panel("KL").due_date == "2026-08-31"
    assert _panel("GJ", return_frequency="quarterly", return_frequency_fy=FY).due_date == "2026-10-15"
    assert _panel("GJ", return_frequency="monthly", return_frequency_fy=FY).due_date == "2026-09-15"
    assert _panel("GJ").due_date is None and "Gujarat monthly or quarterly" in _panel("GJ").due_note
    assert _panel("MN").due_date is None and "within thirty days" in _panel("MN").due_note


def _entry(state, month, **kw):
    return {"scheme": "professional_tax", "state": state, "wage_month": month, "status": "paid", "amount_paise": 1_250_00, "paid_on": "2026-08-30", **kw}


def test_keralas_august_payment_closes_its_half_year_and_no_other_month_does(monkeypatch):
    asked = []
    monkeypatch.setattr(closes.esi, "close_the_month", lambda **k: asked.append(k) or [])
    monkeypatch.setattr(closes, "pt_owed", lambda *_a: 1_250_00)
    monkeypatch.setattr(closes, "ist_today", lambda: date(2026, 9, 1))
    for month in ("2026-07", "2026-08"):
        closes.close_for_recorded_remittance(db=None, firm_id=FIRM, client_id=CLIENT, remittance=_entry("KL", month, challan_number="C1"), actor=None, may_write_compliance=True)
    [one] = asked
    assert (one["obligation_type"], one["month_start"], one["what"]) == ("PT_KL_DEPOSIT", date(2026, 4, 1), "Kerala professional tax obligation for April to September 2026")
    assert one["judge"]().filed_on == date(2026, 8, 30)


def test_one_months_payment_closes_nothing_for_a_client_that_pays_by_the_quarter(monkeypatch):
    monkeypatch.setattr(closes.compliance_records_repo, "find_all", lambda **_k: [
        {"obligation_type": "PT_GJ_QUARTERLY_DEPOSIT", "period_start": "2026-07-01", "period_end": "2026-09-30"}])
    [said] = closes.close_for_recorded_remittance(db=None, firm_id=FIRM, client_id=CLIENT, remittance=_entry("GJ", "2026-08"), actor=None, may_write_compliance=True)
    assert not said["closed"] and "files Gujarat professional tax quarterly" in said["message"] and "When the quarter is paid" in said["message"]
