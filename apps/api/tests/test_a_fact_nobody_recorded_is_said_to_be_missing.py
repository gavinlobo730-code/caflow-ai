"""What nobody recorded is said to be missing, and no column default or stand-in answers for it (POST-A-998, migration 1023).

A client with a GSTIN and no registration type was stored as a regular one; a client with no task was "50% engaged", "100% reliable" and "75% compliant"; and a CA was
told a client "typically takes 5 days to respond" when nothing had been measured."""
from __future__ import annotations

import pytest

from domain.gst import registrations as reg
from domain.gst import supply_document
from tests import production_types as production
from tests.e2e_harness import FakeDB

GSTIN = "27AAAAA0000A1Z5"


# ── a registration ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("kind, often, says", [
    (None, None, ("what type of GST registration it is or whether it files monthly or quarterly", "for a regular registration for one month")),
    (None, "quarterly", ("what type of GST registration it is", "for a regular registration")),
    ("regular", None, ("whether it files monthly or quarterly", "for one month")),
])
def test_a_main_registration_that_does_not_say_what_it_is_says_so_on_its_return(kind, often, says):
    sentence = reg.not_recorded(reg.primary_of({"gstin": GSTIN, "gst_registration_type": kind, "gst_filing_frequency": often}))
    missing, worked = says
    assert sentence and f"does not say {missing}." in sentence and f"worked {worked}." in sentence, sentence


@pytest.mark.parametrize("kind, often", [("regular", "monthly"), ("regular", "quarterly"), ("composition", None)])
def test_one_that_says_is_not_questioned(kind, often):
    assert reg.not_recorded(reg.primary_of({"gstin": GSTIN, "gst_registration_type": kind, "gst_filing_frequency": often})) is None


# ── the printed document ─────────────────────────────────────────────────────

def _document(kind, *, tax=0, supply_type="taxable"):
    invoice = {"invoice_type": "Regular", "supply_type": supply_type, "cgst_paise": tax, "sgst_paise": tax, "igst_paise": 0, "cess_paise": 0}
    return supply_document.document_for(invoice, [], registration_type=kind, supplier_registered=True, buyer_registered=False)


def test_a_document_bearing_no_tax_names_the_type_it_needs_and_one_that_bears_tax_does_not():
    assert supply_document.TYPE_NOT_RECORDED in _document(None).not_held
    assert supply_document.TYPE_NOT_RECORDED in _document(None, supply_type="exempt").not_held
    assert supply_document.TYPE_NOT_RECORDED not in _document(None, tax=900).not_held, "tax is charged, so it is a tax invoice whoever issues it"
    for said in ("regular", "composition"):
        assert supply_document.TYPE_NOT_RECORDED not in _document(said).not_held


# ── a client's profile ───────────────────────────────────────────────────────

class _Rows:
    def __init__(self, rows):
        self.rows = rows

    def find_all(self, firm_id=None, client_id=None, **_):
        return [r for r in self.rows if client_id in (None, r.get("client_id"))]

    def find_by_id(self, client_id, firm_id=None):
        return {"id": client_id}


class _Memory:
    def __init__(self, profile=None):
        self.profile, self.triggers = profile, []

    def upsert_profile(self, firm_id, client_id, data):
        return data

    def get_current_profile(self, firm_id, client_id):
        return self.profile

    def get_recent_triggers(self, *_a, **_k):
        return []

    def create_trigger(self, **said):
        self.triggers.append(said)
        return said


def _pipeline(monkeypatch, *, tasks=(), records=(), memory=None):
    import services.memory_pipeline as mp
    for name, answer in (("_get_client_repo", _Rows([])), ("_get_task_repo", _Rows(list(tasks))), ("_get_compliance_records_repo", _Rows(list(records))),
                         ("_get_memory_repo", memory or _Memory())):
        monkeypatch.setattr(mp, name, lambda answer=answer: answer)
    return mp.MemoryPipeline()


def test_a_client_with_nothing_to_measure_has_no_figure(monkeypatch):
    profile = _pipeline(monkeypatch).compute_client_profile("f", "c")
    assert {profile[k] for k in ("avg_response_time_days", "portal_engagement", "doc_upload_reliability", "compliance_score")} == {None}, profile


def test_a_late_task_is_counted_from_its_day_because_no_task_is_ever_stored_as_overdue(monkeypatch):
    tasks = [{"client_id": "c", "status": "todo", "due_date": "2020-01-01"}, {"client_id": "c", "status": "completed", "due_date": "2020-01-01"}]
    profile = _pipeline(monkeypatch, tasks=tasks).compute_client_profile("f", "c")
    assert (profile["portal_engagement"], profile["doc_upload_reliability"]) == (50.0, 50.0)


def _due_tomorrow():
    from datetime import timedelta
    from core.ist_clock import ist_today
    return [{"client_id": "c", "status": "Not Started", "due_date": (ist_today() + timedelta(days=1)).isoformat(), "compliance_type": "GST"}]


def test_no_deadline_is_called_at_risk_on_a_pace_nobody_measured(monkeypatch):
    memory = _Memory({"avg_response_time_days": None})
    assert _pipeline(monkeypatch, records=_due_tomorrow(), memory=memory).detect_deadline_at_risk("f", "c") == [] == memory.triggers


def test_a_measured_pace_is_said_to_be_the_practices_own_tasks_and_not_the_clients_answers(monkeypatch):
    memory = _Memory({"avg_response_time_days": 4.0})
    [said] = _pipeline(monkeypatch, records=_due_tomorrow(), memory=memory).detect_deadline_at_risk("f", "c")
    assert "Tasks for this client take 4.0 days on average" in said["what_detected"]
    assert "respond" not in " ".join([said["what_detected"], said["why_it_matters"], *said["evidence"]])


# ── no column default answers for a writer ───────────────────────────────────

def test_an_insert_that_leaves_a_fact_to_the_database_is_refused_by_the_double():
    db = FakeDB()
    with pytest.raises(production.FactNotStated, match="payment_mode"):
        db.table("receipts").insert({"firm_id": "f", "client_id": "c", "receipt_date": "2026-04-01", "amount_paise": 1}).execute()


def test_every_fact_the_double_insists_on_is_a_column_with_a_default():
    """One whose default a migration drops is refused by the column itself, and comes off this list."""
    for table, columns in production.STATED_BY_EVERY_WRITER.items():
        for column in columns:
            assert production._SCHEMA[table][column]["default"], f"{table}.{column}"
