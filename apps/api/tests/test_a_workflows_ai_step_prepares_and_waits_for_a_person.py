"""A step the AI does ends with a person (POST-A-051).

WHAT WAS WRONG
    A workflow could make a task, send a fixed mail or wait. It could not read the document that started it, sum up what a client wrote or draft a message, and an
    approval that said "a Partner approves" could be given by anybody who may change a task.

WHAT IS HELD
    * the AI is asked in the background, never while a person or a client waits for their upload to finish;
    * what it made is put to the person the step names, and nothing is sent and no later step runs before they approve it;
    * the words that go are the words that were approved, changed or not, and they go once;
    * a figure or an address nobody gave the AI is named to the approver;
    * where the AI could not do it, the run stops with the reason; it is never skipped;
    * the steps that read a client's document or messages are offered, saved and run only where the AI may read clients' books for the firm.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from core.permissions import Role
from domain.ai import groq_text
from domain.workflow import ai_steps, outside, vocabulary
from services.workflow_engine_v2 import AI_STEPS_A_TICK, workflow_engine as engine
from core import rate_limit
from repositories import client_repository, workflow_repository as wr
from services import portal_notice_service, workflow_ai_steps as steps_of_ai
from tests import stores as tables
from tests import seams

FIRM = "firm-1"
ITS_CLIENTS = {FIRM: ["c-1"]}
ITS_MEMBERS = {FIRM: ["u-manager", "u-exec"]}
PARTNER = {"auth_user_id": "u-partner", "id": "u-partner", "firm_id": FIRM, "email": "p@test.example", "role": Role.PARTNER.value}
MANAGER = {**PARTNER, "auth_user_id": "u-manager", "id": "u-manager", "role": Role.MANAGER.value}
EXECUTIVE = {**PARTNER, "auth_user_id": "u-exec", "id": "u-exec", "role": Role.EXECUTIVE.value}
CLIENT = {"id": "c-1", "firm_id": FIRM, "client_name": "Asha Mills", "gstin": None}
DEADLINE = {"obligation_id": "o-1", "obligation_type": "GSTR3B", "period_label": "December 2026", "due_date": "2027-01-20"}
DRAFT = {"subject": "Your bank statement for May", "message": "Please send us your bank statement for May so that we can finish your accounts."}


def act(kind, **params):
    return {"step_type": "action", "name": kind, "config": {"action_type": kind, "params": params}}


def message(**over):
    return act("ai_client_message", **{"purpose": "other", "about": "Ask for the bank statement of May", "approver_role": "Manager", **over})


AFTER = act("create_task", title="Afterwards")


@pytest.fixture(autouse=True)
def world(monkeypatch):
    stores = (tables.WORKFLOW_TEMPLATES, tables.WORKFLOW_STEPS, tables.WORKFLOW_INSTANCES, tables.WORKFLOW_ACTION_LOGS, tables.WORKFLOW_EXECUTIONS, tables.WORKFLOW_FAILURES, tables.WORKFLOW_APPROVALS, tables.TASKS_ROWS,
              tables.DOCUMENT_REQUESTS, tables.PORTAL_MESSAGES, tables.CLIENT_DOCUMENTS)
    kept, index = [list(s) for s in stores], dict(tables.TASKS)
    for s in stores:
        s.clear()
    tables.TASKS.clear()
    rate_limit.reset()
    asked, mailed = [], []

    def answers(messages, **kwargs):
        asked.append({"messages": messages, **kwargs})
        reply = state.reply
        if isinstance(reply, Exception):
            raise reply
        return SimpleNamespace(text=json.dumps(reply))

    def mail(firm_id, client_id, run_id, subject, text):
        mailed.append((client_id, subject, text))
        return {"contacts": 1, "emailed": 1, "reason": None}

    state = SimpleNamespace(reply=DRAFT, asked=asked, mailed=mailed, tasks=tables.TASKS_ROWS)
    monkeypatch.setenv("GROQ_API_KEY", "k")
    monkeypatch.setenv("AI_BOOK_LOOKUP_FIRMS", FIRM)
    monkeypatch.setattr(groq_text, "chat_sync", answers)
    monkeypatch.setattr(portal_notice_service, "workflow_mail", mail)
    monkeypatch.setattr(portal_notice_service, "who_would_be_mailed", lambda _f, _c: {"emails": ["asha@example.invalid"], "why_nobody": None})
    monkeypatch.setattr(client_repository.client_repo, "find_by_id", lambda cid, firm_id=None: CLIENT if cid == "c-1" else None)
    monkeypatch.setattr("services.workflow_engine_v2.time.sleep", lambda _s: None)
    yield state
    for s, was in zip(stores, kept, strict=True):
        s[:] = was
    tables.TASKS.clear()
    tables.TASKS.update(index)
    rate_limit.reset()


@pytest.fixture
def http():
    from core.auth import get_current_user
    from main import app
    who = {"user": PARTNER}
    app.dependency_overrides[get_current_user] = lambda: who["user"]
    try:
        yield SimpleNamespace(api=TestClient(app), who=who)
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def begun(*steps, trigger="manual", data=None):
    """A run of a workflow with these steps, as it stands when whoever started it is answered."""
    made = wr.workflow_repo.create_template(FIRM, {"name": "W", "category": "general", "trigger_type": trigger, "trigger_config": {}, "conditions": {}, "is_active": True,
                                            "steps": list(steps)})
    return engine.fire_trigger(FIRM, trigger, data or {}, client_id="c-1", template_id=made["id"])[0]["instance_id"]


def tick():
    return engine.resume_due_delays(wr.workflow_repo.list_waiting_delays())


def run_of(instance_id):
    return wr.workflow_repo.get_instance(FIRM, instance_id)


def waiting():
    return [a for a in tables.WORKFLOW_APPROVALS if a["status"] == "pending"]


def answered(http, decision="approved", **said):
    return http.api.post(f"/api/workflows/approvals/{waiting()[0]['id']}/respond", json={"decision": decision, **said})


# ---- the order of things ----------------------------------------------------------------------------------------------------------------------

def test_the_ai_is_asked_in_the_background_and_nothing_goes_until_a_person_approves(world, http):
    run = begun(message(), AFTER)
    assert (run_of(run)["status"], world.asked) == ("waiting_delay", []), "whoever started the run waited for the AI"
    tick()
    assert run_of(run)["status"] == "waiting_approval" and len(world.asked) == 1
    assert world.mailed == [] and world.tasks == [], "something was done before anybody approved it"
    answer = answered(http)
    assert answer.status_code == 200 and answer.json()["data"]["outcome"] == "Sent to 1 contact."
    assert world.mailed == [("c-1", DRAFT["subject"], DRAFT["message"])]
    assert run_of(run)["status"] == "completed" and [t["title"] for t in world.tasks] == ["Afterwards"]


def test_what_goes_is_what_was_approved_and_the_ais_own_words_are_kept_beside_it(world, http):
    run = begun(message())
    tick()
    assert answered(http, message="Please send May's statement by Monday.").status_code == 200
    assert world.mailed == [("c-1", DRAFT["subject"], "Please send May's statement by Monday.")]
    held = tables.WORKFLOW_APPROVALS[0]["context_data"]["proposal"]
    assert held["changed"] is True and held["drafted"] == DRAFT
    assert run_of(run)["status"] == "completed"


def test_an_approval_is_given_once(world, http):
    begun(message())
    tick()
    first = waiting()[0]["id"]
    assert http.api.post(f"/api/workflows/approvals/{first}/respond", json={"decision": "approved"}).status_code == 200
    assert http.api.post(f"/api/workflows/approvals/{first}/respond", json={"decision": "approved"}).status_code == 404
    assert len(world.mailed) == 1


def test_a_rejection_sends_nothing_and_ends_the_run(world, http):
    run = begun(message(), AFTER)
    tick()
    assert answered(http, "rejected").status_code == 200
    assert (world.mailed, world.tasks, run_of(run)["status"]) == ([], [], "cancelled")
    # and a rejection cannot carry words
    begun(message(about="Again"))
    tick()
    assert answered(http, "rejected", message="Other words").status_code == 422


# ---- who answers ------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("role, who, code", [("Partner", MANAGER, 403), ("Partner", EXECUTIVE, 403), ("Manager", EXECUTIVE, 403), ("Manager", MANAGER, 200), ("Manager", PARTNER, 200)])
def test_the_person_the_step_names_answers_it(world, http, role, who, code):
    begun(message(approver_role=role))
    tick()
    http.who["user"] = who
    assert answered(http).status_code == code
    assert len(world.mailed) == (1 if code == 200 else 0)


def test_a_plain_approval_step_is_held_to_the_role_it_names_too(world, http):
    run = begun({"step_type": "approval", "name": "Partner looks", "config": {"approver_role": "Partner", "title": "Look"}}, AFTER)
    http.who["user"] = EXECUTIVE
    refused = answered(http)
    assert refused.status_code == 403 and "Partner" in refused.json()["detail"]
    assert run_of(run)["status"] == "waiting_approval" and world.tasks == []
    http.who["user"] = PARTNER
    assert answered(http).status_code == 200 and len(world.tasks) == 1


def test_the_list_says_what_was_prepared_whom_it_goes_to_and_who_cannot_answer(world, http):
    begun(message(approver_role="Partner"))
    tick()
    row = http.api.get("/api/workflows/approvals").json()["data"]["approvals"][0]
    assert row["prepared"]["message"] == DRAFT["message"] and row["goes_to"]["emails"] == ["asha@example.invalid"] and row["refused"] is None
    http.who["user"] = MANAGER
    assert "Partner" in http.api.get("/api/workflows/approvals").json()["data"]["approvals"][0]["refused"]


# ---- what the AI is given, and what is named to the approver ---------------------------------------------------------------------------------

def test_the_ai_is_given_the_firms_words_and_the_deadline_and_not_the_clients_name(world):
    begun(message(about="Tell {client} that {return} falls on {due date}"), trigger="compliance_deadline", data=DEADLINE)
    tick()
    sent = json.dumps(world.asked[0]["messages"])
    assert "Asha Mills" not in sent and "the client" in sent
    assert "GSTR-3B December 2026" in sent and "20 Jan 2027" in sent
    assert world.asked[0]["feature"] == "workflow_step" and world.asked[0]["firm_id"] == FIRM and world.asked[0].get("redact", True)


def test_a_figure_and_an_address_nobody_gave_are_named_to_the_approver(world):
    world.reply = {"subject": "Your fee", "message": "Please pay ₹5,000 by 31 January at https://pay.example.com. Our invoice 12 is unpaid."}
    begun(message(about="Remind them that invoice 12 is unpaid"))
    tick()
    assert waiting()[0]["context_data"]["proposal"]["check"] == ["https://pay.example.com", "5,000", "31"]


@pytest.mark.parametrize("draft, given, named", [
    ("Rs 1,25,000 is due", "Rs 125000", []), ("10% more", "10 per cent", []), ("Due on 20 January 2027", "due on 20 Jan 2027", []),
    ("Write to a@b.example", "write to us", ["a@b.example"]), ("In 3 days", "soon", ["3"])])
def test_what_was_not_given(draft, given, named):
    assert ai_steps.not_given(draft, given) == named


def test_a_document_request_is_the_same_request_a_person_makes(world, http, monkeypatch):
    monkeypatch.setattr(portal_notice_service, "document_requested", lambda *_a: {"contacts": 0, "emailed": 0, "reason": "The client has no active portal contact."})
    begun(message(purpose="document_request", title="Bank statement, May"))
    tick()
    assert tables.DOCUMENT_REQUESTS == []
    answer = answered(http)
    [asked] = tables.DOCUMENT_REQUESTS
    assert asked["title"] == "Bank statement, May" and asked["description"] == DRAFT["message"]
    assert answer.json()["data"]["outcome"] == "The client has no active portal contact."


# ---- where the AI could not ------------------------------------------------------------------------------------------------------------------

def _stopped(run, says):
    assert run_of(run)["status"] == "failed" and says in run_of(run)["error_message"], run_of(run).get("error_message")
    assert waiting() == []


def test_a_step_with_no_ai_stops_the_run_and_says_so(world, monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY")
    run = begun(message(), AFTER)
    tick()
    _stopped(run, "not set up")
    assert world.tasks == [] and [log["status"] for log in tables.WORKFLOW_ACTION_LOGS][-1] == "failed"


@pytest.mark.parametrize("reply, says", [
    (groq_text.ProviderFailed("The AI service took too long to answer.", http_status=504), "took too long"), ({"subject": "", "message": "x"}, "did not write a whole message")])
def test_an_answer_that_did_not_come_or_cannot_be_used_stops_the_run(world, reply, says):
    world.reply = reply
    run = begun(message())
    tick()
    _stopped(run, says)
    assert len(world.asked) == 1, "the gateway has tried again already; the engine asks once"


def test_too_many_at_once_waits_and_is_asked_again(world, monkeypatch):
    from fastapi import HTTPException

    def full(*_a):
        raise HTTPException(429, "Too many")
    monkeypatch.setattr(steps_of_ai, "enforce", full)
    run = begun(message())
    tick()
    assert run_of(run)["status"] == "waiting_delay" and world.asked == []
    monkeypatch.setattr(steps_of_ai, "enforce", lambda *_a: None)
    engine.resume_due_delays(wr.workflow_repo.list_waiting_delays(), now=datetime.now(timezone.utc) + timedelta(minutes=3))
    assert run_of(run)["status"] == "waiting_approval"


def test_one_tick_begins_only_so_many(world):
    for n in range(AI_STEPS_A_TICK + 2):
        begun(message(about=f"Number {n}"), data={"n": n})
    tick()
    assert len(waiting()) == AI_STEPS_A_TICK
    tick()
    assert len(waiting()) == len(tables.WORKFLOW_INSTANCES)


def test_a_mail_that_could_not_be_sent_after_an_approval_stops_the_run_in_words(world, http, monkeypatch):
    def broken(*_a):
        raise RuntimeError("secret detail")
    monkeypatch.setitem(outside.CARRIES, "ai_client_message", broken)
    run = begun(message(), AFTER)
    tick()
    said = answered(http).json()["data"]["outcome"]
    assert "could not be carried out" in said and "secret" not in said
    assert run_of(run)["status"] == "failed" and world.tasks == []


# ---- reading a document and the messages ------------------------------------------------------------------------------------------------------

DOC = {"id": "d-1", "firm_id": FIRM, "client_id": "c-1", "file_name": "notice.txt", "file_path": "x", "mime_type": "text/plain", "deleted_at": None}
UPLOAD = {"document_id": "d-1", "doc_type": "other", "client_id": "c-1"}


def holds(monkeypatch, text, **over):
    tables.CLIENT_DOCUMENTS.append({**DOC, **over})
    monkeypatch.setattr(steps_of_ai, "_content_of", lambda *_a: text if isinstance(text, bytes) else text.encode())


def test_a_summary_goes_to_the_task_after_it_once_approved(world, http, monkeypatch):
    holds(monkeypatch, "Please file the reply to notice 44 before 5 January.")
    world.reply = {"summary": "They want the reply to notice 44 filed before 5 January."}
    run = begun(act("ai_summary", of="document", approver_role="Manager"), act("create_task", title="Reply", description="From the client: {summary}"),
                trigger="document_uploaded", data=UPLOAD)
    tick()
    [held] = waiting()
    assert held["context_data"]["proposal"]["check"] == [] and world.tasks == []
    system, user = world.asked[0]["messages"]
    assert "DATA" in system["content"] and "notice 44" in user["content"], "the document goes as data, apart from the instruction"
    assert answered(http).status_code == 200
    assert [t["description"] for t in world.tasks] == ["From the client: They want the reply to notice 44 filed before 5 January."]
    assert run_of(run)["status"] == "completed" and world.mailed == []


def test_a_notice_is_read_by_the_notice_reader_and_its_words_go_on(world, http, monkeypatch):
    holds(monkeypatch, "x" * 7000)
    seams.put(monkeypatch, ["routers.document_intelligence_v2"], "_run_notice_extraction", lambda text, **_k: (
        {"authority": "CPC Bengaluru", "notice_type": "demand", "reference_no": "R-1", "issue_date": "2026-12-01", "response_due_date": "2026-12-31", "description": "A demand"}, None, 200))
    begun(act("ai_read_document", read_as="notice", approver_role="Partner"), act("send_notification", title="Notice", message="{reading}"), trigger="document_uploaded", data=UPLOAD)
    tick()
    shown = waiting()[0]["context_data"]["proposal"]
    assert ["Reply by", "31 Dec 2026"] in shown["fields"] and "only its first part was read" in shown["check"][0]
    assert answered(http).status_code == 200


def test_a_bill_is_read_by_the_bill_reader_and_an_absent_figure_is_not_a_zero(world, monkeypatch):
    holds(monkeypatch, b"%PDF", file_name="b.pdf", mime_type="application/pdf")
    seams.put(monkeypatch, ["routers.document_intelligence_v1"], "_run_extraction", lambda *_a, **_k: (
        {"vendor_name": "Gamma", "vendor_gstin": None, "invoice_no": "7", "invoice_date": None, "taxable_amount_paise": 0, "cgst_paise": 0, "sgst_paise": 0, "igst_paise": 0,
         "total_paise": 1180000}, None, 200))
    begun(act("ai_read_document", read_as="bill", approver_role="Partner"), trigger="document_uploaded", data=UPLOAD)
    tick()
    fields = dict(waiting()[0]["context_data"]["proposal"]["fields"])
    assert (fields["Total"], fields["GST"], fields["Bill date"]) == ("₹11,800.00", None, None)
    assert "None" not in waiting()[0]["context_data"]["proposal"]["text"]


@pytest.mark.parametrize("text, over, says", [
    ("", {}, "no readable text"), (b"junk", {"file_name": "a.pdf", "mime_type": "application/pdf"}, "not a PDF"), ("x" * (ai_steps.DOCUMENT_LIMIT + 1), {}, "too long"),
    ("hello", {"deleted_at": "2026-12-01"}, "no longer kept"), ("hello", {"client_id": "c-2"}, "no longer kept")])
def test_a_document_that_cannot_be_read_whole_stops_the_run(world, monkeypatch, text, over, says):
    holds(monkeypatch, text, **over)
    run = begun(act("ai_summary", of="document", approver_role="Partner"), trigger="document_uploaded", data=UPLOAD)
    tick()
    _stopped(run, says)
    assert world.asked == []


def test_the_clients_messages_are_summed_up_oldest_first_and_none_is_said(world):
    run = begun(act("ai_summary", of="messages", approver_role="Partner"))
    tick()
    _stopped(run, "sent no message")
    now = datetime.now(timezone.utc)
    for days, from_ca, text in ((1, False, "second"), (2, True, "first"), (90, False, "long ago")):
        tables.PORTAL_MESSAGES.append({"id": text, "firm_id": FIRM, "client_id": "c-1", "sender_type": "ca" if from_ca else "client", "body": text, "created_at": (now - timedelta(days=days)).isoformat()})
    world.reply = {"summary": "They wrote."}
    begun(act("ai_summary", of="messages", approver_role="Partner"), data={"again": 1})
    tick()
    sent = world.asked[-1]["messages"][1]["content"]
    assert sent.index("first") < sent.index("second") and "long ago" not in sent and "The practice" in sent


# ---- where the AI may not read a client's papers ---------------------------------------------------------------------------------------------

def test_a_firm_whose_clients_the_ai_does_not_read_is_not_offered_saved_or_run_the_reading_steps(world, http, monkeypatch):
    holds(monkeypatch, "hello")
    monkeypatch.setattr(steps_of_ai, "may_read_clients", lambda _f: False)
    offered = {k["key"] for k in http.api.get("/api/workflows/builder-options").json()["data"]["step_kinds"]}
    assert "ai_client_message" in offered and not offered & set(ai_steps.READS_THE_CLIENT)
    step = act("ai_summary", of="document", approver_role="Partner")
    refused = http.api.post("/api/workflows/templates", json={"name": "W", "trigger_type": "document_uploaded", "steps": [{**step, "step_order": 0}]})
    assert refused.status_code == 422 and "does not read" in refused.json()["detail"]
    run = begun(step, trigger="document_uploaded", data=UPLOAD)
    tick()
    _stopped(run, "does not read")
    assert world.asked == []


def test_who_may_set_an_ai_step_up_is_who_may_do_the_work_by_hand(http):
    from routers import workflow_builder
    assert {k: workflow_builder._STEP_ASKS[k] for k in ai_steps.ACTIONS} == {"ai_client_message": ("portal", "write"), "ai_read_document": ("document", "write"),
                                                                              "ai_summary": ("document", "write")}
    wanted = {"name": "W", "trigger_type": "manual", "steps": [{**message(), "step_order": 0}]}
    http.who["user"] = {**PARTNER, "permission_overrides": {"portal:write": False}}
    answer = http.api.post("/api/workflows/templates", json=wanted)
    assert answer.status_code == 403 and "do not have permission to do yourself" in answer.json()["detail"], answer.text
    http.who["user"] = {**PARTNER, "permission_overrides": {"portal:write": True}}
    assert http.api.post("/api/workflows/templates", json=wanted).status_code == 200


# ---- what a save takes -----------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("trigger, steps, says", [
    ("manual", [message(approver_role=None)], "a Partner or a Manager"),
    ("manual", [message(about=" ")], "in your own words"),
    ("manual", [message(about="x" * 1001)], "at most 1000"),
    ("manual", [message(purpose="spam")], "what the message is for"),
    ("manual", [message(purpose="document_request")], "which document"),
    ("manual", [message(about="It is due on {due date}")], "{due date} is not something"),
    ("manual", [act("ai_summary", of="document", approver_role="Partner")], "a document starts"),
    ("manual", [act("ai_summary", of="mood", approver_role="Partner")], "sum up"),
    ("document_uploaded", [act("ai_read_document", read_as="poem", approver_role="Partner")], "read the document as"),
    ("manual", [act("create_task", title="T", description="{summary}")], "no earlier step does that"),
    ("manual", [act("send_notification", title="{reading}"), act("ai_summary", of="messages", approver_role="Partner")], "no earlier step does that"),
])
def test_what_could_not_run_is_refused_in_words(trigger, steps, says):
    assert says in vocabulary.problem_with(trigger, {}, steps)


@pytest.mark.parametrize("trigger, steps", [
    ("manual", [message()]), ("compliance_deadline", [message(about="{return} is due on {due date}")]), ("manual", [act("ai_summary", of="messages", approver_role="Partner"), act("create_task", title="{summary}")]),
    ("client_sent_document", [act("ai_read_document", read_as="bill", approver_role="Manager")])])
def test_what_runs_is_saved(trigger, steps):
    assert vocabulary.problem_with(trigger, {}, steps) is None


def test_every_ai_step_is_prepared_and_carried_out_by_something():
    assert set(outside.PREPARES) == set(outside.CARRIES) == set(ai_steps.ACTIONS)


def test_nothing_that_prepares_sends_or_writes():
    """The preparing functions hold no write: the one that sends is reached from an approval alone."""
    import ast
    import inspect
    tree = ast.parse(inspect.getsource(steps_of_ai))
    writes = {"insert", "update", "upsert", "delete", "request_document", "email_client", "workflow_mail"}
    for fn in (n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name != "_carry_message"):
        called = {c.func.attr for c in ast.walk(fn) if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)}
        assert not (called & writes) or fn.name in ("shown",), (fn.name, called & writes)
