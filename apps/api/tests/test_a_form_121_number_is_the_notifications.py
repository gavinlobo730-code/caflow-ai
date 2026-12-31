"""The number given to a Form No. 121 declaration is checked, and the next one offered (POST-A-903).

Notification 01/CPC(TDS)/2026 of 28-03-2026 (stored) states it: the letter D and nine digits, the tax year in six digits, the payer's
TAN; one series for the TAN that starts again at 1 each year. Until it was read any text was kept, and the screen said the format was
not held.
"""
from __future__ import annotations

import pathlib

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.auth import get_current_user
from domain.tds import no_deduction_declaration as rules
from routers import tds_workspace as TW
from tests import stores

ITS_CLIENTS = {"F1": ["C1"]}

_TEXT = (pathlib.Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "income-tax")
TAN, FY = "MUMN12345A", "2026-27"
FIRST = "D000000001202627MUMN12345A"
BODY = dict(client_id="C1", declarant_name="Asha Rao", declarant_pan="ABCCE1234F", form="121", financial_year=FY,
            received_on="2026-06-10", manner="paper", identification_number=FIRST, declared_amount_paise=3_00_000_00,
            exemption_regime="new")


def _notification() -> str:
    found = list(_TEXT.rglob("cpc-tds-notification-01-2026-form-121-number.txt"))
    assert len(found) == 1
    return " ".join(found[0].read_text(encoding="utf-8").split())


@pytest.fixture()
def client():
    stores.NO_DEDUCTION_DECLARATIONS.clear()
    stores.CLIENT_STATUTORY_IDENTITY.clear()
    stores.CLIENT_STATUTORY_IDENTITY[("F1", "C1")] = {"tan": TAN}
    app = FastAPI()
    app.include_router(TW.router)
    app.dependency_overrides[get_current_user] = lambda: {"id": "u1", "firm_id": "F1", "role": "Partner", "email": "p@f1.test",
                                                          "auth_user_id": "a1"}
    yield TestClient(app)
    stores.CLIENT_STATUTORY_IDENTITY.clear()


def _listing(client, fy=FY):
    return client.get("/api/tds-workspace/declarations", params={"client_id": "C1", "financial_year": fy}).json()["data"]


def test_the_number_built_is_the_one_the_notification_prints():
    said = _notification()
    assert "a 26-character UIN" in said and 'beginning with the letter "D"' in said and "it shall be 202627" in said
    assert "in continuation to running sequence" in said and 'reset to "1" for each TAN of the payer at the beginning of every tax year' in said
    assert rules.form_121_number(1, FY, TAN) == FIRST and len(FIRST) == 26


@pytest.mark.parametrize("number, words", [
    ("0001", "is not the number of a Form No. 121"), ("D00000001202627MUMN12345A", "is not the number of a Form No. 121"),
    ("D000000001202728MUMN12345A", "says tax year 2027-28 and the declaration is for 2026-27"),
    ("D000000000202627MUMN12345A", "The sequence starts at 1"), ("D000000001202627DELA98765B", "this client's TAN is MUMN12345A")])
def test_a_number_that_is_not_this_payers_for_this_year_is_refused_in_words(client, number, words):
    r = client.post("/api/tds-workspace/declarations", json={**BODY, "identification_number": number})
    assert r.status_code == 422 and words in r.json()["detail"], r.text


def test_the_next_number_follows_the_highest_recorded_and_a_withdrawn_one_still_counts(client):
    assert _listing(client)["next_number"] == FIRST
    made = client.post("/api/tds-workspace/declarations", json={**BODY, "identification_number": " d000000007 202627 mumn12345a "}).json()
    assert made["success"] and made["data"]["identification_number"] == "D000000007202627MUMN12345A"
    assert _listing(client)["next_number"] == "D000000008202627MUMN12345A"
    client.post(f"/api/tds-workspace/declarations/{made['data']['id']}/withdraw", json={"client_id": "C1"})
    assert _listing(client)["next_number"] == "D000000008202627MUMN12345A", "an allotted number is not allotted again"


def test_no_number_is_offered_where_none_can_be(client):
    stores.CLIENT_STATUTORY_IDENTITY.clear()
    got = _listing(client)
    assert got["next_number"] is None and "No TAN is recorded for this client" in got["number_format_note"]
    earlier = _listing(client, "2025-26")
    assert earlier["next_number"] is None and "not held here for Forms 15G and 15H" in earlier["number_format_note"]
    assert rules.number_problem("anything", "2025-26", TAN) is None
    assert rules.next_number([rules.form_121_number(999_999_999, FY, TAN)], FY, TAN) is None


def test_a_failed_read_of_the_tan_is_not_no_tan_recorded():
    assert "could not be read just now" in rules.number_note(FY, None, True) and "No TAN" not in rules.number_note(FY, None, True)


def test_a_number_recorded_before_the_check_does_not_stop_a_correction_of_something_else(client):
    made = client.post("/api/tds-workspace/declarations", json=BODY).json()["data"]
    stores.NO_DEDUCTION_DECLARATIONS[0]["identification_number"] = "0001"
    kept = client.put(f"/api/tds-workspace/declarations/{made['id']}", json={**BODY, "identification_number": "0001", "notes": "x"})
    assert kept.status_code == 200 and kept.json()["data"]["identification_number"] == "0001"
    changed = client.put(f"/api/tds-workspace/declarations/{made['id']}", json={**BODY, "identification_number": "0002"})
    assert changed.status_code == 422
