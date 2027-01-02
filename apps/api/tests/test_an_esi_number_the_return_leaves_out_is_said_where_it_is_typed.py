"""An ESI number the monthly return would leave out is said where it is typed, imported and listed, and stops nothing (POST-A-937).

`build_esic_return` leaves out a member whose number is not ten digits, and until 27-12-2026 that was the first anybody heard of it: on the day the return
is due. No text read states the length, so this is a notice in the return's own terms and never a refusal.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from domain.payroll import employee_import, esic, exceptions
from tests.staff_file import SAID_OF_SOMEBODY_NEW

WEB = Path(__file__).resolve().parents[2] / "web"
ROW = {**SAID_OF_SOMEBODY_NEW, "name": "Asha Rao", "employee_code": "E1", "joining_date": "2025-04-01", "basic": "20000", "esi_applicable": "yes"}


@pytest.mark.parametrize("number,said", [("3100123456", False), (" 3100123456 ", False), ("", False), (None, False), ("31001234560", True), ("310012345", True), ("31-00-1234", True)])
def test_the_notice_is_the_returns_own_test(number, said):
    assert (esic.number_notice(number) is not None) is said
    slip = {"employee_id": "1", "esi_employee_paise": 15000, "esi_employer_paise": 65000, "gross_paise": 20_000_00}
    out = esic.build_esic_return(slips=[slip], employees_by_id={"1": {"name": "Asha", "esi_number": number, "esi_applicable": True}}, days_in_month=30)
    assert any("not 10 digits" in p for p in out.problems) is said, "the notice and the return must agree about which numbers are left out"


def test_the_pre_run_list_names_it_and_a_blank_one_keeps_its_own_sentence():
    of = lambda n: [g["note"] for g in exceptions.for_employee({"id": "1", "name": "Asha", "esi_applicable": True, "esi_number": n}) if g["kind"] == "esic_ip"]
    assert of("12345") == [esic.NOT_TEN_DIGITS] and of("3100123456") == [] and "No ESIC insurance number" in of("")[0]


def test_an_import_takes_the_row_and_says_so():
    result = employee_import.validate([{**ROW, "esi_number": "12345"}, {**ROW, "employee_code": "E2", "esi_number": "3100123456"}], existing_by_code={})
    assert result.ok and [r["esi_number"] for r in result.to_create] == ["12345", "3100123456"], result.problems
    assert result.notices == [f"Row 1: {esic.NOT_TEN_DIGITS}"] and result.summary()["notices"] == result.notices


def test_the_browser_says_the_servers_words_by_the_servers_test():
    code = (WEB / "lib/payroll/esiNumber.ts").read_text(encoding="utf-8")
    assert esic.NOT_TEN_DIGITS in code and f"/{esic.IP_NUMBER_RE.pattern}/" in code
    for form in ("AddEmployeeModal", "EmployeeDrawer"):
        assert re.search(r"esiNumberNotice\(", (WEB / f"components/payroll/{form}.tsx").read_text(encoding="utf-8")), form
