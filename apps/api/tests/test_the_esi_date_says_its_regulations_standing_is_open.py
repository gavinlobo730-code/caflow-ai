"""The ESI due date says that the standing of the regulation it comes from is open after 20 November 2026 (POST-A-747).

Section 164(2)(b) of the Code on Social Security 2020 keeps the ESI Act's regulations in force "for a period of one year from the date
of commencement of this Code"; section 164(2)(a) keeps what was made under a repealed enactment in force "till they are repealed".
Read 18-12-2026 (IST) from docs/compliance/sources/labour-codes/code-on-social-security-2020.txt. Nothing decides between them, so the
date is unchanged and the sentence is shown beside it.
"""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.auth import get_current_user
from domain import compliance_engine as ce
from domain.payroll import handoff

CODE = Path(__file__).resolve().parents[3] / "docs/compliance/sources/labour-codes/code-on-social-security-2020.txt"


def test_the_sentence_quotes_both_limbs_of_section_164_as_the_code_words_them():
    s = ce.ESI_REGULATIONS_STANDING
    assert "regulation 31 of the ESI (General) Regulations 1950" in s
    assert '"for a period of one year from the date of commencement"' in s and '"till they are repealed"' in s
    assert "21 November 2025" in s and "20 November 2026" in s and "not settled by the text" in s
    code = " ".join(CODE.read_text(encoding="utf-8").split())
    assert "for a period of one year from the date of commencement of this Code" in code
    assert "till they are repealed" in code


def test_the_esi_date_itself_is_unchanged():
    assert ce.esi_deposit_due_date(2026, 11).isoformat() == "2026-12-15"


def test_the_hand_offs_esi_panel_carries_it_beside_the_date():
    o = handoff.esic_obligation(wage_month="2026-11", contribution_period="2026-10", due_date="2026-12-15", employer_code=None,
                                identity_gaps=[], file_totals={}, employee_share_paise=0, employer_share_paise=0, problems=[],
                                filable=False, filename=None)
    assert o.due_note == ce.ESI_REGULATIONS_STANDING and o.to_dict()["due_note"] == ce.ESI_REGULATIONS_STANDING


def test_both_payroll_calendars_say_it():
    import routers.compliance as rc
    app = FastAPI()
    app.include_router(rc.router)
    app.dependency_overrides[get_current_user] = lambda: {"id": "u1", "firm_id": "f1", "role": "Partner", "auth_user_id": "a1"}
    c = TestClient(app)
    month = c.get("/api/compliance/payroll-deposit-due-dates", params={"year": 2026, "month": 11}).json()["data"]
    year = c.get("/api/compliance/payroll-deposit-due-dates/fy", params={"financial_year": "2026-27"}).json()["data"]
    assert ce.ESI_REGULATIONS_STANDING in month["gaps"] and ce.ESI_REGULATIONS_STANDING in year["gaps"]
