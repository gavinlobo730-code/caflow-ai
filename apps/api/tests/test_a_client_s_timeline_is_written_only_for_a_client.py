"""A client's timeline holds that client's events and nothing else.

`client_timeline_events.client_id` is required and must name a client of the firm. Until 24-12-2026 a lead, a proposal made to a lead and a related party sent their OWN
id in its place: the database refused every one (a foreign key), the writer logged the refusal at WARNING and carried on, and an event for a client's proposal was lost
with them whenever the proposal also named the lead it came from. Found by writing the demo firm into a full local copy of the product and reading its log.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from services import timeline_service as ts

API = Path(__file__).resolve().parents[1]
#: What a call may not send as the client: the id of a lead, a related party, or the record just made.
NOT_A_CLIENT = re.compile(r"lead|entity|proposal_id|(?:row|created|result)\[['\"]id['\"]\]")


def _writes(tree: ast.AST):
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("log", "log_timeline_event") \
                and ast.unparse(n.func.value) in ("timeline_service", "timeline"):
            sent = [k.value for k in n.keywords if k.arg == "client_id"] or list(n.args[:1])
            yield n.lineno, ast.unparse(sent[0]) if sent else ""


def test_no_event_is_sent_with_something_else_in_the_clients_place():
    found, wrong = 0, []
    for folder in ("routers", "services", "domain", "jobs", "repositories"):
        for f in sorted((API / folder).rglob("*.py")):
            for line, sent in _writes(ast.parse(f.read_text(encoding="utf-8"))):
                found += 1
                if NOT_A_CLIENT.search(sent):
                    wrong.append(f"{f.relative_to(API)}:{line} sends {sent}")
    assert found > 100, "the scan no longer finds the timeline's writers"
    assert not wrong, "the timeline is a client's, and the database refuses any other id there:\n  " + "\n  ".join(wrong)


@pytest.mark.parametrize("sent", ["data.lead_id or data.client_id or row['id']", "created['id']", "data.from_entity_id", "lead_id"])
def test_the_scan_sees_what_it_is_for(sent):
    assert NOT_A_CLIENT.search(sent)


def test_an_event_with_no_client_is_not_written_and_one_with_a_client_is(monkeypatch):
    kept: list[dict] = []
    monkeypatch.setattr(ts, "MOCK_TIMELINE_EVENTS", kept)
    ts.timeline_service.log("", "lifecycle", "Proposal Created", firm_id="f1")
    assert kept == []
    ts.timeline_service.log("c1", "lifecycle", "Proposal Created", firm_id="f1")
    assert [e["client_id"] for e in kept] == ["c1"]


def test_a_proposal_to_a_client_that_came_from_a_lead_is_on_the_clients_timeline(monkeypatch):
    from routers import proposal_public
    kept: list[dict] = []
    monkeypatch.setattr(ts, "MOCK_TIMELINE_EVENTS", kept)
    proposal_public._timeline({"id": "p1", "firm_id": "f1", "client_id": "c1", "lead_id": "l1"}, "Proposal Accepted", "Accepted on its link", "success")
    proposal_public._timeline({"id": "p2", "firm_id": "f1", "client_id": None, "lead_id": "l1"}, "Proposal Accepted", "Accepted on its link", "success")
    assert [(e["client_id"], e["entity_id"]) for e in kept] == [("c1", "p1")]
