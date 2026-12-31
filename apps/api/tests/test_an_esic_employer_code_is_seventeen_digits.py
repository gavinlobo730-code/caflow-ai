"""An ESIC employer code is 17 digits, and the door says so (POST-A-911).

Form 8B of the Employees' State Insurance (General) Regulations, 2026 (stored) prints "Employer Code No.(17 digit)". Before it was read
nothing said how long the code is, so the product stored whatever was typed. A code recorded earlier is named and never changed.
"""
from __future__ import annotations

import pathlib

import pytest
from fastapi import HTTPException

from domain.payroll import identity as ident
from models.payroll import StatutoryIdentityIn
from routers import payroll as pr
from tests import seams
from tests._split_screens import read_screen
from tests import stores

_FORM = (pathlib.Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "labour-codes"
         / "esi-general-regulations-2026-gazette-690-2026-11-21.txt")
CLIENT = "11111111-1111-1111-1111-111111111111"
USER = {"id": "u1", "firm_id": "f1", "auth_user_id": "a1", "role": "Partner"}
GOOD = "31000123450001099"


@pytest.fixture()
def mock_mode(monkeypatch):
    seams.put(monkeypatch, "payroll", "assert_client_access", lambda *a, **k: None)
    seams.put(monkeypatch, "payroll", "assert_payroll_enabled", lambda *a, **k: None)
    stores.CLIENT_STATUTORY_IDENTITY.clear()
    yield
    stores.CLIENT_STATUTORY_IDENTITY.clear()


def test_the_length_is_the_one_the_regulations_form_prints():
    assert "Employer Code No.(17 digit)" in _FORM.read_text(encoding="utf-8")
    assert ident.ESIC_EMPLOYER_CODE_DIGITS == 17


@pytest.mark.parametrize("typed", [GOOD, " 31-00-012345-000-1099 ", "31/00/012345/000/1099", "31 00 012345 000 1099"])
def test_the_code_is_stored_as_its_digits_however_it_is_punctuated(typed):
    assert ident.normalise_esic_employer_code(typed) == GOOD


@pytest.mark.parametrize("typed, words", [
    ("3100012345", "has 10 digits"), (GOOD + "1", "has 18 digits"), ("SEED-ESIC-AAACD1234E", "holds something other than digits"),
    ("३१०००१२३४५०००१०९९", "holds something other than digits")])
def test_anything_else_is_refused_in_words(mock_mode, typed, words):
    with pytest.raises(HTTPException) as refused:
        pr.put_statutory_identity(StatutoryIdentityIn(client_id=CLIENT, esic_employer_code=typed), USER)
    assert refused.value.status_code == 422 and words in refused.value.detail and "17 digits" in refused.value.detail
    assert ("f1", CLIENT) not in stores.CLIENT_STATUTORY_IDENTITY


def test_a_blank_clears_it_and_another_number_is_not_held_to_it(mock_mode):
    pr.put_statutory_identity(StatutoryIdentityIn(client_id=CLIENT, esic_employer_code=GOOD), USER)
    pr.put_statutory_identity(StatutoryIdentityIn(client_id=CLIENT, lin="1-2345-6789-0"), USER)
    kept = stores.CLIENT_STATUTORY_IDENTITY[("f1", CLIENT)]
    assert (kept["esic_employer_code"], kept["lin"]) == (GOOD, "1-2345-6789-0")
    got = pr.put_statutory_identity(StatutoryIdentityIn(client_id=CLIENT, esic_employer_code=""), USER)
    assert got["data"]["identity"]["esic_employer_code"] is None and got["data"]["identity_problems"] == {}


def test_a_code_recorded_before_the_check_is_named_and_not_changed(mock_mode):
    stores.CLIENT_STATUTORY_IDENTITY[("f1", CLIENT)] = {"esic_employer_code": "3100012345"}
    got = pr.get_statutory_identity(client_id=CLIENT, current_user=USER)["data"]
    assert got["identity"]["esic_employer_code"] == "3100012345"
    assert "has 10 digits" in got["identity_problems"]["esic_employer_code"]
    # Another box on the same screen is still saved, and the monthly return's panel names the code to look at.
    pr.put_statutory_identity(StatutoryIdentityIn(client_id=CLIENT, lin="123"), USER)
    assert stores.CLIENT_STATUTORY_IDENTITY[("f1", CLIENT)]["esic_employer_code"] == "3100012345"
    gaps = ident.esic_gaps({"esic_employer_code": "3100012345"})
    assert [g.field for g in gaps] == ["esic_employer_code"] and "Correct it under Payroll -> Statutory identity." in gaps[0].note
    assert ident.esic_gaps({"esic_employer_code": GOOD}) == []


def test_the_screen_shows_the_servers_sentence_beside_the_box():
    web = pathlib.Path(__file__).resolve().parents[2] / "web" / "components" / "payroll"
    row, screen = (web / "IdentityRow.tsx").read_text(encoding="utf-8"), read_screen(web / "PayrollWorkspace.tsx")
    assert "{problem && <p" in row and "problem={recorded.identity_problems?.[f.name]}" in screen
    assert screen.count("setRecorded(res.data);") == 2, "a read and a save both bring it up to date"
