"""A repository method keyed on an id names the firm in its own statement (POST-A-019).

Sixteen methods read, changed or deleted a row by its id alone and left the firm to whoever called them. Every caller did ask, and
nothing said the next one would: the service-role client passes row security, so one new call without the question was another firm's
invoice template, engagement or chat. Each takes `firm_id` now, required (the obligation's read keeps it optional for its many
no-database tests, so the guard judges each of ITS callers), and a row of another firm is a row that is not there.
"""
from __future__ import annotations

import inspect

import pytest

from repositories import ai_copilot_repository as chat
from repositories import branding_repository as branding
from repositories import engagement_repository as engagements
from repositories import invoice_repository as invoices
from repositories import task_extras_repository as extras
from repositories import task_repository as tasks

REQUIRED = [
    (chat.AICopilotRepository, "list_messages"),
    *[(branding.BrandingRepository, f"{verb}_{kind}_template") for verb in ("get", "update", "delete") for kind in ("invoice", "email")
      if (verb, kind) != ("update", "email")],          # an e-mail template is saved whole, by its type
    (engagements.EngagementRepository, "find_by_id"), (engagements.EngagementRepository, "update"),
    (invoices.InvoiceRepository, "find_by_id"), (invoices.InvoiceRepository, "find_by_id_or_raise"),
    (extras.TaskExtrasRepository, "get_tags"), (extras.TaskExtrasRepository, "get_timeline"), (extras.TaskExtrasRepository, "get_dependencies"),
    (tasks.TaskRepository, "update"), (tasks.TaskRepository, "delete"),
]


@pytest.mark.parametrize("cls, method", REQUIRED, ids=[f"{c.__name__}.{m}" for c, m in REQUIRED])
def test_the_firm_cannot_be_left_out(cls, method):
    firm = inspect.signature(getattr(cls, method)).parameters.get("firm_id")
    assert firm is not None and firm.default is inspect.Parameter.empty and firm.kind is inspect.Parameter.KEYWORD_ONLY


class _Answer:
    data: list = []


class _Statement:
    """Records what one statement was narrowed by; finds nothing."""

    def __init__(self, log: list, table: str):
        self.filters: dict = {}
        self.table = table
        log.append(self)

    def eq(self, column, value):
        self.filters[column] = value
        return self

    def execute(self):
        return _Answer()

    def __getattr__(self, _name):
        return lambda *a, **k: self


class _Database:
    def __init__(self):
        self.log: list[_Statement] = []

    def table(self, name):
        return _Statement(self.log, name)


@pytest.mark.parametrize("module, repo, method, args", [
    (chat, "ai_copilot_repo", "list_messages", ("c",)),
    (branding, "branding_repo", "get_invoice_template", ("t",)), (branding, "branding_repo", "update_invoice_template", ("t", {})),
    (branding, "branding_repo", "delete_invoice_template", ("t",)), (branding, "branding_repo", "get_email_template", ("t",)),
    (branding, "branding_repo", "delete_email_template", ("t",)),
    (engagements, "engagement_repo", "find_by_id", ("e",)), (engagements, "engagement_repo", "update", ("e", {})),
    (invoices, "invoice_repo", "find_by_id", ("i",)), (tasks, "task_repo", "update", ("t", {})),
    (extras, "task_extras_repo", "get_tags", ("t",)), (extras, "task_extras_repo", "get_timeline", ("t",)),
], ids=lambda x: x if isinstance(x, str) else "")
def test_the_statement_itself_names_the_firm(monkeypatch, module, repo, method, args):
    db = _Database()
    for name in ("_get_db", "_svc", "_write_db"):
        if hasattr(module, name):
            monkeypatch.setattr(module, name, lambda: db)
    if hasattr(module, "_USE_MOCK"):
        monkeypatch.setattr(module, "_USE_MOCK", False)
    getattr(getattr(module, repo), method)(*args, firm_id="mine")
    assert db.log and all(s.filters.get("firm_id") == "mine" for s in db.log), [(s.table, s.filters) for s in db.log]


def test_the_titles_of_the_tasks_a_task_waits_for_are_read_under_the_firm(monkeypatch):
    """A dependency row has no firm of its own, and a dependency written before the firm was asked of both ends could name another firm's task: its title and
    status were read by id alone."""
    class _Rows(_Database):
        def table(self, name):
            s = super().table(name)
            s.execute = lambda: type("A", (), {"data": [{"id": "d", "task_id": "t", "depends_on_task_id": "theirs", "created_at": ""}] if name == "task_dependencies" else []})()
            return s
    db = _Rows()
    monkeypatch.setattr(extras, "_get_db", lambda: db)
    (row,) = extras.task_extras_repo.get_dependencies("t", firm_id="mine")
    assert row["depends_on_task_title"] is None and db.log[-1].table == "tasks" and db.log[-1].filters == {"firm_id": "mine"}
