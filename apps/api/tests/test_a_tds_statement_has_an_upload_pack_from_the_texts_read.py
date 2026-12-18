"""A quarterly TDS statement has an upload pack, and every sentence in it is from a text read or says it is not (POST-A-476).

The texts, read 18-12-2026 (IST) under docs/compliance/sources/income-tax/: s.234E of the 1961 Act and s.427 of the 2025 Act (Rs 200 a
day, not more than the tax, paid before the statement); s.397(3)(b) and (f) of the 2025 Act (the statement, and a correction statement
within two years from the end of the tax year in which it was due, reaching s.200 statements too); Rule 31A(3) of the 1962 Rules (paper,
or electronically under a digital signature, or with Form 27A or electronic verification; who must go electronic).
"""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.auth import get_current_user
from domain.compliance import dates_in_force
from domain.tds import statement_pack as sp


def test_a_2025_act_quarter_cites_its_own_act_form_fee_and_due_date():
    p = sp.statement_pack(financial_year="2026-27", quarter="Q3", routing_key="26Q")
    assert p["form"] == "140"
    assert "section 397(3)(b) of the Income-tax Act 2025" in p["statute"] and "rule 219" in p["statute"]
    assert "section 427" in p["fee"] and "Rs 200 for every day" in p["fee"]
    assert "not more than the tax deductible or collectible" in p["fee"] and "paid before the statement is delivered" in p["fee"]
    assert p["due_date"] == dates_in_force.tds_return("Q3", 2027, "TDS26Q").isoformat() == "2027-01-31"


def test_a_1961_act_quarter_cites_section_200_and_234e_and_its_own_form():
    p = sp.statement_pack(financial_year="2025-26", quarter="Q4", routing_key="24Q")
    assert p["form"] == "24Q"
    assert "section 200(3) of the Income-tax Act 1961" in p["statute"] and "Rule 31A" in p["statute"]
    assert "section 234E" in p["fee"]
    assert p["due_date"] == "2026-05-31"          # Q4 is 31 May, not the end of the month after the quarter


def test_the_steps_are_the_utilities_and_the_modes_read_and_end_in_recording_it_here():
    p = sp.statement_pack(financial_year="2026-27", quarter="Q1", routing_key="24Q")
    texts = [s["text"] for s in p["steps"]]
    assert "Return Preparation Utility (RPU)" in texts[0] and "does not build the statement file" in texts[0]
    assert "File Validation Utility (FVU)" in texts[1] and "Form 27A" in texts[1]
    assert "digital signature" in texts[2] and "TIN Facilitation Centre" in texts[2]
    assert texts[-1].startswith("Record the statement here as filed")
    assert all(s["source"] for s in p["steps"])
    assert p["file_built"] is False and p["ca_review_required"] is True


def test_who_must_go_electronic_is_rule_31a_and_a_2025_act_quarter_says_its_own_rule_is_not_read():
    old = sp.statement_pack(financial_year="2025-26", quarter="Q1", routing_key="26Q")["who_must_go_electronic"]
    new = sp.statement_pack(financial_year="2026-27", quarter="Q1", routing_key="26Q")["who_must_go_electronic"]
    for w in ("government office", "company", "section 44AB", "twenty or more deductee records", "Rule 31A(3)(ii) and (iii)"):
        assert w in old and w in new
    assert "not in the pages read" not in old
    assert "2026 Rules' counterpart" in new and "not in the pages read" in new


def test_the_correction_route_and_what_no_source_confirms():
    p = sp.statement_pack(financial_year="2026-27", quarter="Q2", routing_key="27Q")
    assert "two years from the end of the tax year in which it was due" in p["correction"]
    assert "section 397(3)(f)" in p["correction"] and "section 200 of the 1961 Act" in p["correction"]
    assert "TAN login" in p["not_confirmed"] and "CSI" in p["not_confirmed"] and "No source read here confirms" in p["not_confirmed"]
    assert not any("TAN login" in s["text"] for s in p["steps"])


@pytest.mark.parametrize("kw", [{"routing_key": "26QB"}, {"quarter": "Q5"}])
def test_a_kind_or_quarter_that_is_not_one_is_refused(kw):
    args = {"financial_year": "2026-27", "quarter": "Q1", "routing_key": "26Q", **kw}
    with pytest.raises(ValueError):
        sp.statement_pack(**args)


def test_the_route_serves_the_pack_and_refuses_a_kind_that_is_not_one():
    import routers.tds_workspace as tw
    app = FastAPI()
    app.include_router(tw.router)
    app.dependency_overrides[get_current_user] = lambda: {"id": "u1", "firm_id": "f1", "role": "Partner", "auth_user_id": "a1"}
    c = TestClient(app)
    r = c.get("/api/tds-workspace/statement-pack", params={"financial_year": "2026-27", "quarter": "Q1", "routing_key": "26Q"})
    assert r.status_code == 200 and r.json()["data"]["form"] == "140"
    bad = c.get("/api/tds-workspace/statement-pack", params={"financial_year": "2026-27", "quarter": "Q1", "routing_key": "26QB"})
    assert bad.status_code == 422
