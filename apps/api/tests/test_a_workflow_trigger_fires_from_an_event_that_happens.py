"""POST-A-204 (slice 3): two of the triggers a workflow can name now fire from events that happen.

`compliance_deadline` fires from the nightly sweep for each open obligation inside the widest window the firm's deadline templates
ask for, and a template starts ONCE per obligation however many nights the obligation stays open, because the data handed to the
engine names the obligation and nothing that changes from night to night (`days_remaining` is added by the engine after it has
taken its key). `document_uploaded` fires after a document is stored, and a workflow that cannot start never undoes the upload.
"""
from __future__ import annotations

from datetime import date

import pytest

from jobs import workflow_deadline_job as job


def test_the_window_is_the_widest_days_before_and_seven_when_none_says():
    assert job.window_days([{"trigger_config": {"days_before": 3}}, {"trigger_config": {"days_before": 10}}]) == 10
    assert job.window_days([{"trigger_config": {}}, {"trigger_config": {"days_before": "x"}}]) == job.DEFAULT_WINDOW_DAYS
    assert job.window_days([{"trigger_config": {"days_before": 900}}]) == job.MAX_WINDOW_DAYS
    assert job.window_days([{"trigger_config": {"days_before": -2}}]) == job.DEFAULT_WINDOW_DAYS


def test_what_the_engine_is_handed_names_the_obligation_and_nothing_that_changes_nightly():
    data = job.trigger_data_for({"id": "ob-1", "compliance_type": "GST", "obligation_type": "GSTR3B",
                                 "period_label": "Nov 2026", "due_date": "2026-12-20", "status": "Not Started"})
    assert data == {"obligation_id": "ob-1", "compliance_type": "GST", "obligation_type": "GSTR3B",
                    "period_label": "Nov 2026", "due_date": "2026-12-20"}
    assert "days_remaining" not in data and "status" not in data


@pytest.fixture()
def engine_world(monkeypatch):
    """The real engine over an in-memory repository: one deadline template that makes a task, and a ledger of runs keyed as the
    database keys them (firm, template, idempotency key)."""
    from domain import workflow_engine_v2 as wf
    runs: dict[tuple, dict] = {}
    tasks: list[dict] = []
    template = {"id": "tpl-1", "firm_id": "f-1", "name": "Prepare the return", "trigger_type": "compliance_deadline",
                "trigger_config": {"days_before": 5}, "is_active": True, "conditions": None,
                "steps": [{"id": "s1", "step_type": "action", "config": {"action_type": "create_task", "params": {"title": "Prepare"}}}]}

    class _Repo:
        def list_templates(self, firm_id, **k):
            return [template] if k.get("trigger_type") in (None, "compliance_deadline") else []

        def get_template(self, firm_id, tid):
            return template if tid == template["id"] else None

        def check_idempotency(self, firm_id, template_id, trigger_event, key):
            return runs.get((firm_id, template_id, key))

        def create_instance(self, **k):
            row = {"id": f"run-{len(runs) + 1}", **k}
            runs[(k["firm_id"], k["template_id"], k["idempotency_key"])] = row
            return row

        def __getattr__(self, _name):
            return lambda *a, **k: {}

    eng = wf.WorkflowEngineV2()
    eng._repo = _Repo()
    monkeypatch.setattr(eng, "_execute_steps", lambda template, instance, context, firm_id: (tasks.append(instance["id"]) or
                                                                                         {"instance_id": instance["id"], "status": "completed"}))
    monkeypatch.setattr(wf, "workflow_engine", eng)
    import repositories.workflow_repository as wr
    monkeypatch.setattr(wr, "workflow_repo", _Repo())
    return runs, tasks


def test_a_deadline_template_starts_once_per_obligation_across_nights(engine_world, monkeypatch):
    runs, tasks = engine_world
    obligations = [
        {"id": "ob-1", "client_id": "c-1", "compliance_type": "GST", "obligation_type": "GSTR3B", "period_label": "Nov 2026",
         "due_date": "2026-12-20", "status": "Not Started"},
        {"id": "ob-2", "client_id": "c-1", "compliance_type": "TDS", "obligation_type": "TDS26Q", "period_label": "Q3",
         "due_date": "2027-01-31", "status": "Not Started"},
    ]
    monkeypatch.setattr(job, "_open_obligations", lambda firm_id, start, end: [o for o in obligations
                                                                              if start.isoformat() <= o["due_date"] <= end.isoformat()])
    monkeypatch.setattr("domain.workflow_engine_v2.ist_today", lambda: date(2026, 12, 16))
    first = job.run_compliance_deadline_triggers_for_firm("f-1", today=date(2026, 12, 16))
    assert (first["obligations"], first["started"], first["already_run"]) == (1, 1, 0)
    for night in (17, 18, 19):
        monkeypatch.setattr("domain.workflow_engine_v2.ist_today", lambda n=night: date(2026, 12, n))
        out = job.run_compliance_deadline_triggers_for_firm("f-1", today=date(2026, 12, night))
        assert (out["started"], out["already_run"]) == (0, 1), night
    assert len(tasks) == 1 and len(runs) == 1


def test_a_firm_with_no_deadline_template_reads_nothing(monkeypatch):
    import repositories.workflow_repository as wr

    class _None:
        def list_templates(self, firm_id, **k):
            return []
    monkeypatch.setattr(wr, "workflow_repo", _None())
    monkeypatch.setattr(job, "_open_obligations", lambda *a: pytest.fail("read obligations with no template"))
    assert job.run_compliance_deadline_triggers_for_firm("f-1") == {"templates": 0, "obligations": 0, "started": 0, "already_run": 0}


def test_the_sweep_runs_the_deadline_triggers_after_the_obligations_are_made():
    from jobs import scheduler as sched
    assert "workflow_deadlines" in sched.KNOWN_JOBS
    assert sched.KNOWN_JOBS.index("compliance_generation") < sched.KNOWN_JOBS.index("workflow_deadlines")


def test_an_upload_starts_its_workflows_keyed_on_the_document(monkeypatch):
    from services import workflow_events
    seen = []
    import domain.workflow_engine_v2 as wf

    class _Eng:
        def fire_trigger(self, firm_id, trigger_type, data, client_id=None):
            seen.append((firm_id, trigger_type, data, client_id))
            return [{"instance_id": "run-1"}]
    monkeypatch.setattr(wf, "workflow_engine", _Eng())
    out = workflow_events.document_uploaded("f-1", "c-1", {"id": "doc-9"}, "bank_statement")
    assert out == [{"instance_id": "run-1"}]
    assert seen == [("f-1", "document_uploaded", {"document_id": "doc-9", "doc_type": "bank_statement", "client_id": "c-1"}, "c-1")]


def test_a_workflow_that_cannot_start_never_undoes_the_upload(monkeypatch):
    from services import workflow_events
    import domain.workflow_engine_v2 as wf
    reported = []

    class _Broken:
        def fire_trigger(self, *a, **k):
            raise RuntimeError("the workflow table is unreachable")
    monkeypatch.setattr(wf, "workflow_engine", _Broken())
    monkeypatch.setattr(workflow_events, "capture_soft_failure", lambda exc, **k: reported.append(k.get("operation")))
    assert workflow_events.document_uploaded("f-1", "c-1", {"id": "doc-9"}, "bank_statement") == []
    assert reported == ["workflow_events.document_uploaded"]


@pytest.mark.parametrize("module,function", [("routers/documents.py", "upload_document"),
                                             ("routers/client_documents.py", "upload_client_document")])
def test_both_upload_doors_start_the_document_workflows_before_every_successful_answer(module, function):
    """The firm's Documents screen and a client's Documents tab store a file through two different routes; each must fire the
    trigger on every path that answers success (the mock path and the database path), or a workflow starts for one upload and not
    the other."""
    import ast
    from pathlib import Path
    tree = ast.parse((Path(__file__).resolve().parents[1] / module).read_text())
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == function)
    src = ast.get_source_segment((Path(__file__).resolve().parents[1] / module).read_text(), fn)
    successes = src.count("return api_response(True")
    fired = src.count("workflow_events.document_uploaded(")
    assert successes >= 1 and fired == successes, (module, successes, fired)
