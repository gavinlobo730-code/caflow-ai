"""A joint option for provident fund may stop at an agreed wage, and EPFO may have accepted pension on higher wages (POST-B-161, migration 993).

WHAT WAS WRONG
    The option was the whole wage or nothing, and every member's pension share was worked on the wage ceiling. An employer whose option states a figure below the whole wage could not
    say so, and for a member with pension on higher wages the return, the books and the payslip put too much in provident fund and too little in the pension fund.

Figures by hand, October 2026 (ceiling Rs 25,000), basic pay Rs 90,000:
    agreed Rs 40,000   employee 12% 4,800; pension 8.33% of 25,000 = 2,082.50 -> 2,083; employer's PF 2,717; charges 0.5% of 40,000 = 200; insurance 0.5% of 25,000 = 125
    higher pension     employee 10,800; pension 8.33% of 15,000 + 9.49% of 75,000 = 1,249.50 + 7,117.50 = 8,367; employer's PF 2,433; charges 450; insurance 125
"""
from __future__ import annotations

import pathlib
import re

import pytest
from fastapi import HTTPException

from domain.payroll import ecr, pf_terms as T
from domain.payroll.statutory import pf_rates_for_month
from services.payroll import contributions, pay_revisions, slip_engine
from routers import payroll_pf_terms as doors
from services import pf_terms_service as service
from tests.e2e_harness import FakeDB, wire_e2e

SOURCES = pathlib.Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "labour-codes"
FIRM, CLIENT, EMP = "F1", "C1", "e1"
USER = {"id": "u1", "firm_id": FIRM, "auth_user_id": "au1", "role": "Partner", "email": "p@f1.test"}
FY = "2026-27"


def _squeezed(name: str) -> str:
    return re.sub(r"\s+", " ", (SOURCES / name).read_text(encoding="utf-8"))


def test_the_schemes_say_what_the_module_says_they_say():
    eps = _squeezed("eps-scheme-2026-gsr-527e-2026-06-29.txt")
    assert "who have exercised joint option for contributing under the provisions of paragraph 11 of the erstwhile Employees’ Pension Scheme, 1995 and are found eligible" in eps
    assert "the employer shall be nine and forty-nine hundredths per cent. of the wages of each member by increasing it by one and sixteen hundredths per cent." in eps
    assert "such increased contribution shall be applicable to wages exceeding fifteen thousand rupees per month" in eps
    assert "From and out of the contributions payable by the employer" in eps
    pf = _squeezed("epf-scheme-2026-gazette-473-2026-06-29.txt")
    assert "any employee and his employer may jointly opt in writing, to enrol such employee as a member or allow him to contribute on such wages exceeding wage ceiling limit" in pf


def _emp(terms=T.NONE, **over):
    return {"id": EMP, "name": "Asha", "uan": "100200300400", "basic_paise": 90_000_00, "da_percent": 0, "hra_percent": 0, "pf_applicable": True, "eps_eligible": True, "esi_applicable": False,
            "pt_applicable": False, "pf_on_actual_wages": True, "pf_on_actual_wages_from": None, T.ON_THE_ROW: terms, **over}


def _slip(emp, month=10):
    return slip_engine._compute_slip(emp, None, fy=FY, pt_month=month)


def _pf(slip):
    return tuple(slip[k] // 100 for k in ("pf_wages_paise", "pf_employee_paise", "pf_employer_paise", "pf_employer_eps_paise", "pf_employer_epf_paise", "pf_admin_paise", "edli_paise"))


AGREED = T.Terms(agreed_wage_paise=40_000_00)
HIGHER = T.Terms(higher_pension_from="2026-10", higher_pension_reference="PRN/1")


@pytest.mark.parametrize("terms,figures", [
    (T.NONE, (90_000, 10_800, 10_800, 2_083, 8_717, 450, 125)),
    (AGREED, (40_000, 4_800, 4_800, 2_083, 2_717, 200, 125)),
    (HIGHER, (90_000, 10_800, 10_800, 8_367, 2_433, 450, 125)),
    (T.Terms(40_000_00, "2026-10", "PRN/1"), (40_000, 4_800, 4_800, 3_622, 1_178, 200, 125)),
])
def test_the_contributions_follow_the_option(terms, figures):
    assert _pf(_slip(_emp(terms))) == figures


def test_nothing_happens_without_the_option_or_before_its_month():
    assert _pf(_slip(_emp(T.Terms(40_000_00, "2026-10", "PRN/1"), pf_on_actual_wages=None))) == (90_000, 3_000, 3_000, 2_083, 917, 125, 125)
    assert _pf(_slip(_emp(T.Terms(None, "2026-11", "PRN/1"))))[3] == 2_083
    assert _pf(_slip(_emp(HIGHER, eps_eligible=False)))[3] == 0
    assert _pf(_slip(_emp(AGREED, basic_paise=30_000_00)))[0] == 30_000, "a month below the agreed wage is paid on what was earned"


def _file(emp):
    rates = pf_rates_for_month(FY, 10)
    return ecr.build_ecr(slips=[{**_slip(emp), "employee_id": EMP}], employees_by_id={EMP: emp}, days_in_month=31, wage_ceiling_for=rates.ceiling_for, employee_rate_bps=rates.employee_rate_bps,
                         eps_rate_bps=rates.eps_rate_bps)


@pytest.mark.parametrize("terms,line", [
    (T.NONE, "90000#~#90000#~#25000#~#25000#~#10800#~#2083#~#8717"),
    (AGREED, "90000#~#40000#~#25000#~#25000#~#4800#~#2083#~#2717"),
    (HIGHER, "90000#~#90000#~#90000#~#25000#~#10800#~#8367#~#2433"),
])
def test_the_return_declares_what_was_paid(terms, line):
    made = _file(_emp(terms))
    assert made.problems == [] and f"#~#{line}#~#" in made.to_text()


def test_an_ordinary_share_is_never_read_as_higher_pension():
    for rupees in range(15_000, 26_000, 37):
        share = contributions._to_nearest_rupee(rupees * 100 * 833 // 10_000) // 100
        assert not T.is_on_higher_wages(share, rupees, eps_rate_bps=833), rupees


# ── the record ───────────────────────────────────────────────────────────────

@pytest.fixture
def world(monkeypatch):
    db = FakeDB()
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "client_name": "A", "is_internal": False})
    db.seed("client_payroll_settings", {"id": "s1", "firm_id": FIRM, "client_id": CLIENT, "payroll_enabled": True})
    db.seed("payroll_employees", {**{k: v for k, v in _emp().items() if k != T.ON_THE_ROW}, "firm_id": FIRM, "client_id": CLIENT, "status": "active"})
    wire_e2e(monkeypatch, db, [doors])
    monkeypatch.setattr(doors, "_db", lambda: db)
    monkeypatch.setattr(doors.personal_data_access, "record", lambda *a, **k: None)
    monkeypatch.setattr(service.db_provider, "privileged_for", lambda d: d)
    monkeypatch.setattr(service.db_provider, "service_db_or_503", lambda what: db)
    db.logged = []
    monkeypatch.setattr(service, "log_event", lambda *a, **k: db.logged.append(k))
    return db


def _keep(**over):
    return doors.keep_pf_terms(doors.PfTermsIn(client_id=CLIENT, employee_id=EMP, **over), current_user=USER)["data"]


def test_the_terms_are_kept_read_put_on_the_row_and_taken_away(world):
    kept = _keep(agreed_wage_paise=40_000_00, higher_pension_from="2026-10", higher_pension_reference="  PRN  1 ")
    assert (kept["agreed_wage_paise"], kept["higher_pension_from"], kept["higher_pension_reference"], kept["has_the_option"]) == (40_000_00, "2026-10", "PRN 1", True)
    assert "does not say whether the option may stop" in kept["notes"]["agreed"] and doors.read_pf_terms(CLIENT, EMP, current_user=USER)["data"] == kept
    (row,) = service.put_pf_terms_on_all(world, FIRM, CLIENT, world.rows("payroll_employees"))
    assert T.held_by(row) == T.Terms(40_000_00, "2026-10", "PRN 1")
    assert _keep()["agreed_wage_paise"] is None and len(world.rows("payroll_pf_terms")) == 1
    assert world.logged[1]["old_data"]["agreed_wage_paise"] == 40_000_00


@pytest.mark.parametrize("over,employee,said", [
    ({"agreed_wage_paise": 40_000_00}, {"pf_on_actual_wages": None}, "Record the joint option"),
    ({"agreed_wage_paise": 10_000_00}, {}, "changes nothing"),
    ({"higher_pension_from": "2026-10"}, {}, "Give both"),
    ({"higher_pension_from": "2014-08", "higher_pension_reference": "x"}, {}, "from September 2014"),
    ({"higher_pension_from": "2026-10", "higher_pension_reference": "x"}, {"eps_eligible": False}, "not a member of the pension scheme"),
])
def test_what_cannot_be_is_refused_in_words(world, over, employee, said):
    world.rows("payroll_employees")[0].update(employee)
    with pytest.raises(HTTPException) as e:
        _keep(**over)
    assert e.value.status_code == 422 and said in e.value.detail and not world.rows("payroll_pf_terms")


def test_every_reader_of_the_months_own_items_gets_the_terms(world):
    _keep(agreed_wage_paise=40_000_00)
    import inspect
    assert "put_pf_terms_on_all" in inspect.getsource(pay_revisions._with_the_months_own_items)
