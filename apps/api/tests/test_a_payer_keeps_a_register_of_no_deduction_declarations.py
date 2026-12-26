"""A payer keeps a register of the no-deduction declarations it receives (POST-A-724; POST-A-726 point (1)).

Read 18-12-2026 (IST) in the stored texts: 1961 Act s.197A(1), (1A), (1B), (1C) and (2) with rule 29C of the 1962 Rules; 2025
Act s.393(6) with its Note and s.393(7) as the Finance Act 2026 s.84(d) substituted it (read 24-12-2026), with rule 211 of the 2026 Rules. Which regime's exemption limit the test uses is
settled by no source (the Kerala High Court reads it as the basic exemption limit), so the CA records it and nothing defaults.
"""
from __future__ import annotations

import pathlib
import re
from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.auth import get_current_user
from domain.tds import no_deduction_declaration as rules
from routers import tds_workspace as TW
from services import no_deduction_declaration_service as svc

SOURCES = pathlib.Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "income-tax"


def _flat(name: str) -> str:
    return re.sub(r"\s+", " ", (SOURCES / name).read_text(encoding="utf-8"))


def test_the_rules_the_register_rests_on_are_in_the_stored_texts():
    rules62 = _flat("income-tax-rules-1962-part-4.txt")
    assert "shall be in Form No. 15G and declaration under sub-section (1C) of section 197A shall be in Form No. 15H" in rules62
    assert "shall allot a unique identification number to each declaration received by him in Form No.15G and Form No.15H" in rules62
    assert "irrespective of the fact that no tax has been deducted in the said quarter" in rules62
    rules26 = _flat("income-tax-rules-2026-pages-201-300.txt")
    assert "211. (1) A declaration under section 393(6) shall be furnished in Form No. 121." in rules26
    assert "regardless of the fact that no tax has been deducted in the said quarter" in rules26
    act25 = _flat("income-tax-act-2025.txt")
    fa26 = _flat("finance-act-2026-part-1.txt")
    assert "(d) for sub-section (7), the following sub-section shall be substituted" in fa26
    assert ("on or before the seventh day of the month immediately following the end of each quarter in which declaration is "
            "furnished to him as per sub-section (6)") in fa26
    assert "sections 2 to 129, clause (b) of section 152 and section 156 shall come into force on the 1st day of April, 2026" in fa26
    assert "exceeds the maximum amount not chargeable to tax" in act25
    act61 = _flat("ita-1961-pages-0701-0800.txt")
    assert "on or before the seventh day of the month next following the month in which the" in act61


@pytest.mark.parametrize("fy, form, aged, ok", [
    ("2025-26", "15G", False, True), ("2025-26", "15H", True, True), ("2025-26", "121", None, False),
    ("2026-27", "121", None, True), ("2026-27", "15G", False, False), ("2025-26", "15H", False, False),
    ("2025-26", "15G", True, False),
])
def test_a_year_takes_its_own_form(fy, form, aged, ok):
    assert (rules.form_problem(form, fy, aged) is None) is ok


def test_the_quarter_and_the_copy_due_date():
    assert rules.quarter_of(date(2026, 6, 30)) == "Q1" and rules.quarter_of(date(2027, 3, 1)) == "Q4"
    # Tax year 2025-26: the month after the month of receipt (s.197A(2)).
    assert rules.copy_due_on(date(2025, 4, 1), "2025-26") == date(2025, 5, 7)
    assert rules.copy_due_on(date(2025, 12, 15), "2025-26") == date(2026, 1, 7)
    assert "Commissioner by the seventh of the month after the one" in rules.copy_rule("2025-26")


@pytest.mark.parametrize("received, due", [
    ((2026, 4, 1), (2026, 7, 7)), ((2026, 6, 30), (2026, 7, 7)), ((2026, 7, 1), (2026, 10, 7)), ((2026, 11, 20), (2027, 1, 7)),
    ((2026, 12, 31), (2027, 1, 7)), ((2027, 1, 1), (2027, 4, 7)), ((2027, 3, 31), (2027, 4, 7)),
])
def test_from_2026_27_the_declaration_goes_in_by_the_seventh_after_the_quarter_ends(received, due):
    """s.393(7) as substituted: "the month immediately following the end of each quarter". It was dated by the Act's first
    print, the month after the month of receipt, so a declaration of April 2026 read as overdue on 8 May."""
    assert rules.copy_due_on(date(*received), "2026-27") == date(*due)
    assert "after the quarter it was received in ends" in rules.copy_rule("2026-27")


def test_no_regime_recorded_means_no_test_and_no_default():
    r = rules.exemption_reading(fy="2026-27", regime=None, aged_sixty_or_more=False, declared_amount_paise=9_00_000_00)
    assert r.applies is None and r.limit_paise is None and "no source says which regime" in r.sentence


def test_the_limit_is_the_recorded_regimes_for_the_year():
    above = rules.exemption_reading(fy="2026-27", regime="old", aged_sixty_or_more=False, declared_amount_paise=3_00_000_00)
    within = rules.exemption_reading(fy="2026-27", regime="new", aged_sixty_or_more=False, declared_amount_paise=3_00_000_00)
    assert above.applies is False and above.limit_paise == 2_50_000_00 and "does not apply" in above.sentence
    assert within.applies is True and within.limit_paise == 4_00_000_00


def test_a_year_the_registry_does_not_hold_is_not_compared():
    # FY 2022-23: FY 2023-24 and FY 2024-25 are held since POST-A-721, each from its own Finance Act.
    r = rules.exemption_reading(fy="2022-23", regime="new", aged_sixty_or_more=False, declared_amount_paise=1)
    assert r.applies is None and "No new-regime exemption limit is held for tax year 2022-23" in r.sentence


def test_sixty_or_more_is_outside_the_test():
    r = rules.exemption_reading(fy="2026-27", regime="old", aged_sixty_or_more=True, declared_amount_paise=9_00_000_00)
    assert r.applies is None and "outside the limit test" in r.sentence


@pytest.fixture()
def client():
    svc.MOCK.clear()
    app = FastAPI()
    app.include_router(TW.router)
    app.dependency_overrides[get_current_user] = lambda: {"id": "u1", "firm_id": "F1", "role": "Partner", "email": "p@f1.test",
                                                          "auth_user_id": "a1"}
    return TestClient(app)


BODY = dict(client_id="C1", declarant_name="Asha Rao", declarant_pan="abcce1234f", form="121", financial_year="2026-27",
            received_on="2026-06-10", manner="paper", identification_number="D000000001202627MUMN12345A", declared_amount_paise=3_00_000_00,
            exemption_regime="new")


def test_a_declaration_is_recorded_listed_corrected_and_withdrawn(client):
    made = client.post("/api/tds-workspace/declarations", json=BODY).json()
    assert made["success"], made
    d = made["data"]
    assert d["declarant_pan"] == "ABCCE1234F" and d["quarter"] == "Q1" and d["copy_due_on"] == "2026-07-07"
    assert d["limit_applies"] is True
    listed = client.get("/api/tds-workspace/declarations", params={"client_id": "C1", "financial_year": "2026-27"}).json()["data"]
    assert [x["id"] for x in listed["declarations"]] == [d["id"]] and listed["forms"] == ["121"]
    assert "26 characters" in listed["number_format_note"] and "No TAN is recorded for this client" in listed["number_format_note"]
    fixed = client.put(f"/api/tds-workspace/declarations/{d['id']}", json={**BODY, "exemption_regime": "old"}).json()["data"]
    assert fixed["limit_applies"] is False
    gone = client.post(f"/api/tds-workspace/declarations/{d['id']}/withdraw", json={"client_id": "C1"}).json()["data"]
    assert gone["withdrawn_at"]
    again = client.put(f"/api/tds-workspace/declarations/{d['id']}", json=BODY)
    assert again.status_code == 409


@pytest.mark.parametrize("patch, words", [
    (dict(form="15G"), "From tax year 2026-27 the declaration is made in Form No. 121"),
    (dict(declarant_pan="ABCDE1234"), "five letters, four digits and a letter"),
    (dict(received_on="2099-01-01"), "has not come yet"),
    (dict(copy_delivered_on="2026-06-01"), "before the declaration was received"),
])
def test_a_declaration_the_rules_cannot_hold_is_refused_in_words(client, patch, words):
    r = client.post("/api/tds-workspace/declarations", json={**BODY, **patch})
    assert r.status_code == 422 and words in r.json().get("detail", r.text), r.text


def test_a_number_names_one_declaration_of_a_clients_year(client):
    assert client.post("/api/tds-workspace/declarations", json=BODY).json()["success"]
    r = client.post("/api/tds-workspace/declarations", json={**BODY, "declarant_pan": "PQRCX6789K"})
    assert r.status_code == 409 and "already on another declaration" in r.json()["detail"]


def test_the_year_is_required(client):
    r = client.get("/api/tds-workspace/declarations", params={"client_id": "C1"})
    assert r.status_code == 422
