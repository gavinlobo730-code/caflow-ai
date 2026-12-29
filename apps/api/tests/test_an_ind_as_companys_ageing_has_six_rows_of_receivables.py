"""A company on Ind AS ages its trade receivables in the six rows of Schedule III Division II, note on trade receivables, item (iv) (G.S.R. 207(E) of
24-3-2021, stored at docs/compliance/sources/companies-act/companies-act-2013-schedule-iii.txt): POST-B-185, migration 982.

The two halves of the ageing are held equal, kinds included, by tests/test_schedule_iii_ageing_parity_pg.py. Here: the form, and what is recorded.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from fastapi import HTTPException

from domain.reporting import ageing
from services import ageing_schedule_service as svc
from services import ind_as_service
from tests.e2e_harness import FakeDB

ON = date(2026, 3, 31)
TEXT = (Path(__file__).resolve().parents[3] / "docs/compliance/sources/companies-act/companies-act-2013-schedule-iii.txt").read_text(encoding="utf-8")


def _due(paise: int, **marks) -> ageing.Receivable:
    return ageing.Receivable(outstanding_paise=paise, ref_date=date(2025, 12, 31), **marks)


def _schedule(*receivables: ageing.Receivable) -> dict:
    return ageing.build(receivables, [], ON, ON)


def test_the_six_rows_are_the_texts_own():
    rows = ageing.division_ii(_schedule())["receivables"]["rows"]
    assert [r["label"] for r in rows] == [
        "(i) Undisputed Trade Receivables – considered good", "(ii) Undisputed Trade Receivables – which have significant increase in credit risk",
        "(iii) Undisputed Trade Receivables – credit impaired", "(iv) Disputed Trade Receivables – considered good",
        "(v) Disputed Trade Receivables – which have significant increase in credit risk", "(vi) Disputed Trade Receivables – credit impaired"]
    form = " ".join(TEXT[TEXT.index("(iv) For trade receivable outstanding, following ageing schedule shall be given:"):].split())[:1500].replace("receivables", "Receivables")
    said = ["(i) Undisputed Trade Receivables- considered good", "(ii) Undisputed Trade Receivables -which have significant increase in credit risk",
            "(iii) Undisputed Trade Receivables-credit impaired", "(iv) Disputed Trade Receivables- considered good",
            "(v) Disputed Trade Receivables- which have significant increase in credit risk", "(iv) Disputed Trade Receivables - credit impaired"]   # the text numbers two rows (iv)
    assert [form.index(row) for row in said] == sorted(form.index(row) for row in said)


def test_each_doubtful_invoice_is_in_its_own_row_and_the_total_is_division_is():
    schedule = _schedule(_due(1), _due(20, doubtful=True, credit_risk="increased"), _due(300, doubtful=True, credit_risk="impaired"), _due(4_000, disputed=True),
                         _due(50_000, disputed=True, doubtful=True, credit_risk="increased"), _due(600_000, disputed=True, doubtful=True, credit_risk="impaired"))
    two = ageing.division_ii(schedule)
    assert [r["total_paise"] for r in two["receivables"]["rows"]] == [1, 20, 300, 4_000, 50_000, 600_000]
    assert two["receivables"]["total_paise"] == schedule["receivables"]["total_paise"] == 654_321 == two["receivables"]["column_totals"]["lt_6m"]
    assert (two["division"], two["receivables"]["unsaid_paise"]) == ("II", 0) and "Division II" in two["statute"]
    assert two["payables"] == schedule["payables"] and two["gaps"] == schedule["gaps"]
    assert len(schedule["receivables"]["rows"]) == 4, "Division I's own table is untouched"


def test_a_kind_nobody_has_said_is_in_no_row_and_is_named():
    two = ageing.division_ii(_schedule(_due(100), _due(7, doubtful=True), _due(9, disputed=True, doubtful=True)))
    table = two["receivables"]
    assert (table["total_paise"], table["unsaid_paise"]) == (100, 16)
    assert [g["code"] for g in two["gaps"]][-1] == "credit_risk_not_said"


@pytest.mark.parametrize("applies,division", [(True, "II"), (False, "I")])
def test_the_clients_own_framework_decides_the_form(monkeypatch, applies, division):
    monkeypatch.setattr(ind_as_service, "for_return", lambda *_a: {"applies": applies})
    assert ind_as_service.on_ageing(_schedule(_due(5, doubtful=True)), "f", "c", "2026-03-31")["division"] == division


# ── what is recorded ────────────────────────────────────────────────────────
FIRM, CLIENT = "f1", "c1"


def _db(**marks) -> FakeDB:
    db = FakeDB()
    db.seed("client_sales_invoices", {"id": "i1", "firm_id": FIRM, "client_id": CLIENT, "is_disputed": False, "considered_doubtful": False, "credit_risk": None, **marks})
    return db


def _now(db: FakeDB) -> tuple:
    row = db.rows("client_sales_invoices")[0]
    return row["is_disputed"], row["considered_doubtful"], row["credit_risk"]


def test_naming_a_kind_marks_the_invoice_doubtful_and_considering_it_good_takes_the_kind_away():
    db = _db()
    out = svc.classify(db, FIRM, CLIENT, "invoice", "i1", {"credit_risk": "impaired"})
    assert _now(db) == (False, True, "impaired")
    assert out["was"] == {"considered_doubtful": False, "credit_risk": None} and out["set"] == {"considered_doubtful": True, "credit_risk": "impaired"}
    svc.classify(db, FIRM, CLIENT, "invoice", "i1", {"is_disputed": True})
    assert _now(db) == (True, True, "impaired")
    svc.classify(db, FIRM, CLIENT, "invoice", "i1", {"credit_risk": None})
    assert _now(db) == (True, True, None), "the kind is un-said and the invoice stays doubtful"
    svc.classify(db, FIRM, CLIENT, "invoice", "i1", {"credit_risk": "increased"})
    svc.classify(db, FIRM, CLIENT, "invoice", "i1", {"considered_doubtful": False})
    assert _now(db) == (True, False, None)


def test_both_marks_taken_off_together_take_the_kind_with_them():
    db = _db(is_disputed=True, considered_doubtful=True, credit_risk="impaired")
    svc.classify(db, FIRM, CLIENT, "invoice", "i1", {"is_disputed": False, "considered_doubtful": False})
    assert _now(db) == (False, False, None)


@pytest.mark.parametrize("fields", [{"credit_risk": "doubtful"}, {"credit_risk": "impaired", "considered_doubtful": False}, {"credit_risk": None, "is_disputed": True}])
def test_what_does_not_hang_together_is_refused_and_nothing_is_written(fields):
    db = _db(considered_doubtful=True, credit_risk="increased")
    with pytest.raises(HTTPException) as refused:
        svc.classify(db, FIRM, CLIENT, "invoice", "i1", fields)
    assert refused.value.status_code == 422 and _now(db) == (False, True, "increased")


def test_a_bill_has_no_credit_risk():
    with pytest.raises(HTTPException) as refused:
        svc.classify(_db(), FIRM, CLIENT, "bill", "b1", {"credit_risk": "impaired"})
    assert refused.value.status_code == 422
