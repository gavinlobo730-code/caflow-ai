"""The basis a client's statements open on is kept per client, and a cash view says what the law says of that client (POST-B-187).

The Trial Balance, Profit and Loss and Balance Sheet always opened on accrual, and the only words beside the cash view were one fixed line
for every client. The owner's decision (1-12-2026): a default per client, overridable per report, with a warning for a company or a client
under audit. The texts: Companies Act 2013 s.128(1); Income-tax Act 1961 s.145(1); Income-tax Act 2025 s.276(1); Form 3CD clause 13.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi import HTTPException

from services import compliance_obligation_service as obligations
from services import report_basis_service as svc
from tests.e2e_harness import FakeDB

API = Path(__file__).resolve().parents[1]
SOURCES = API.parents[1] / "docs" / "compliance" / "sources"
FIRM, CLIENT = "f1", "c1"


@pytest.fixture()
def books(monkeypatch):
    def make(entity="Proprietorship", engagements=(), basis=None):
        db = FakeDB()
        db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "entity_type": entity, "report_basis": basis})
        monkeypatch.setattr(obligations.engagement_repo, "find_scope", lambda firm, client: list(engagements))
        return db
    return make


AUDIT = {"status": next(iter(sorted(obligations._ACTIVE_ENGAGEMENT_STATUSES))), "service_type": "Tax Audit"}


def test_a_client_whose_ca_has_chosen_nothing_opens_on_accrual(books):
    got = svc.read(books(), firm_id=FIRM, client_id=CLIENT)
    assert (got["default_basis"], got["is_chosen"], got["cash_notes"]) == ("accrual", False, [])


def test_choosing_is_kept_and_says_what_it_was(books):
    db = books()
    assert svc.choose(db, firm_id=FIRM, client_id=CLIENT, basis="cash") == {
        "client_id": CLIENT, "default_basis": "cash", "is_chosen": True, "cash_notes": [], "was": None}
    assert svc.choose(db, firm_id=FIRM, client_id=CLIENT, basis="accrual")["was"] == "cash"
    assert svc.read(db, firm_id=FIRM, client_id=CLIENT)["is_chosen"], "accrual chosen is a choice too"


@pytest.mark.parametrize("entity, engagements, said", [
    ("Private Limited", (), [svc.COMPANY_NOTE]),
    ("Public Limited", (AUDIT,), [svc.COMPANY_NOTE, svc.AUDIT_NOTE]),
    ("Proprietorship", (AUDIT,), [svc.AUDIT_NOTE]),
    ("Proprietorship", ({**AUDIT, "status": "completed"},), []),
    ("LLP", ({**AUDIT, "service_type": "GST"},), []),
])
def test_a_company_and_a_client_under_audit_are_told_what_the_law_says(books, entity, engagements, said):
    assert svc.read(books(entity, engagements), firm_id=FIRM, client_id=CLIENT)["cash_notes"] == said


def test_engagements_that_cannot_be_read_are_an_error_and_never_no_audit(books, monkeypatch):
    db = books()

    def unreadable(*_a):
        raise RuntimeError("down")
    monkeypatch.setattr(obligations.engagement_repo, "find_scope", unreadable)
    with pytest.raises(RuntimeError):
        svc.read(db, firm_id=FIRM, client_id=CLIENT)
    # The calendar's own reader still carries on, as it always has.
    assert obligations.itr_profile_for(CLIENT, FIRM)[1] is False


def test_another_firms_client_is_not_found_and_not_changed(books):
    db = books()
    for call in (svc.read, lambda *a, **k: svc.choose(*a, **k, basis="cash")):
        with pytest.raises(HTTPException) as e:
            call(db, firm_id="f2", client_id=CLIENT)
        assert e.value.status_code == 404
    assert db.rows("clients")[0]["report_basis"] is None


def test_the_words_are_the_stored_texts():
    def text(*names):
        return " ".join(re.sub(r"\s+", " ", (SOURCES / n).read_text()) for n in names)
    assert "such books shall be kept on accrual basis" in text("companies-act/companies-act-2013-s128.txt")
    assert "computed in accordance with either cash or mercantile system of accounting regularly employed by the assessee" in text(
        "income-tax/ita-1961-pages-0601-0700.txt")
    assert "be computed as per either cash or mercantile system of accounting regularly employed by the assessee" in text(
        "income-tax/income-tax-act-2025.txt")
    assert "13. (a) Method of accounting employed in the previous year" in text("income-tax/form-3cd.txt")
    assert re.search(r"15\. \(a\) Method of accounting employed in the tax year", text("income-tax/income-tax-rules-2026-form-26.txt"))


def test_no_statutory_working_reads_the_default():
    """It is what a report shows first. A return, an ageing or a year end that followed it would change a figure when a CA changed a view."""
    readers = sorted(str(f.relative_to(API)) for d in ("services", "routers", "domain", "jobs", "repositories") for f in (API / d).rglob("*.py")
                     if "report_basis" in f.read_text())
    assert readers == ["domain/dpdp/person_record.py", "routers/accounting.py", "services/report_basis_service.py"]
