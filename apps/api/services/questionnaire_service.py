"""A list of questions sent to a client, what they answered, and what the answers ask to be done (POST-A-207). `domain/practice/questionnaires` holds the rules.

THE CLIENT'S ANSWERS CHANGE NOTHING IN THEIR BOOKS OR RETURNS. They are read by whoever prepares the return, beside the tax or GST screen, and each piece of work an
answer makes is a line they tick. Sending again is a new version: what was sent before is kept, and a line whose answer changed says what it was.

WHO WRITES. Staff through `routers/questionnaires`, which has asked their permission and the client; the client's own contact through `routers/portal_questions`, on
their portal sign-in. Every statement names the firm and the client. A client may answer until the practice closes the list.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import HTTPException

from core.db_errors import error_code
from core.db_paging import fetch_all, fetch_all_in
from core.db_provider import privileged_for
from domain.practice import questionnaire_lists, questionnaires as rule
from services import portal_notice_service, portal_upload_service
from services.audit_service import log_event


#: How often a tick is put on the row again where somebody else changed it in between.
TRIES = 4


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ── the lists ─────────────────────────────────────────────────────────────────

def question_lists(db, firm_id: str) -> list[dict]:
    """The two the product comes with, then the firm's own that are not archived."""
    built_in = [{"key": key, "id": None, "name": name, "purpose": purpose, "about": about, "questions": questions, "own": False}
                for key, (name, purpose, about, questions) in questionnaire_lists.BUILT_IN.items()]
    rows = fetch_all(lambda: privileged_for(db).table("questionnaire_lists").select("id, name, purpose, about, questions, archived_at").eq("firm_id", firm_id)
                     .is_("archived_at", "null"), label="questionnaire_lists")
    own = [{"key": None, "id": r["id"], "name": r["name"], "purpose": r["purpose"], "about": r["about"], "questions": r["questions"], "own": True}
           for r in sorted(rows, key=lambda r: str(r["name"]).lower())]
    return built_in + own


def _checked(questions: Any) -> list[dict]:
    problem = rule.problem_with(questions)
    if problem:
        raise HTTPException(422, problem)
    return rule.as_kept(questions)


def _own_list(db, firm_id: str, list_id: str) -> dict:
    rows = privileged_for(db).table("questionnaire_lists").select("*").eq("id", list_id).eq("firm_id", firm_id).limit(1).execute().data or []
    if not rows:
        raise HTTPException(404, "That list of questions was not found.")
    return rows[0]


def keep_list(db, user: dict, body: dict, list_id: Optional[str] = None) -> dict:
    """Write the firm's own list, new or changed. A client who was already sent it keeps the questions they were sent."""
    firm_id = user["firm_id"]
    was = _own_list(db, firm_id, list_id) if list_id else None
    name, about, questions = body["name"].strip(), (body.get("about") or "").strip() or None, _checked(body["questions"])
    if not name:
        raise HTTPException(422, "Give the list a name.")
    if was:
        kept_id = str(was["id"])
        (privileged_for(db).table("questionnaire_lists")
         .update({"name": name, "purpose": body["purpose"], "about": about, "questions": questions, "updated_by": user.get("id"), "updated_at": _now()})
         .eq("id", kept_id).eq("firm_id", firm_id).execute())
    else:
        kept_id = str(uuid.uuid4())
        privileged_for(db).table("questionnaire_lists").insert({
            "id": kept_id, "firm_id": firm_id, "name": name, "purpose": body["purpose"], "about": about, "questions": questions, "created_by": user.get("id"),
            "updated_by": user.get("id"), "updated_at": _now()}).execute()
    log_event(firm_id, "questionnaire_list", kept_id, "update" if was else "create", actor_id=user.get("auth_user_id"), actor_email=user.get("email"),
              old_data=was, new_data={"name": name, "purpose": body["purpose"], "about": about, "questions": questions})
    return {"id": kept_id, "name": name}


def archive_list(db, user: dict, list_id: str) -> None:
    was = _own_list(db, user["firm_id"], list_id)
    (privileged_for(db).table("questionnaire_lists").update({"archived_at": _now(), "updated_by": user.get("id"), "updated_at": _now()})
     .eq("id", list_id).eq("firm_id", user["firm_id"]).execute())
    log_event(user["firm_id"], "questionnaire_list", list_id, "archive", actor_id=user.get("auth_user_id"), actor_email=user.get("email"), old_data={"name": was["name"]})


# ── sending one ───────────────────────────────────────────────────────────────

def send_questions(db, user: dict, body: dict) -> dict:
    """Send a list to a client. The questions are copied onto it, so changing the firm's list later never changes what this client was asked."""
    firm_id, client_id = user["firm_id"], body["client_id"]
    list_key, list_id = body.get("list_key"), body.get("list_id")
    if list_key in questionnaire_lists.BUILT_IN:
        name, purpose, about, questions = questionnaire_lists.BUILT_IN[list_key]
    elif list_id:
        own = _own_list(db, firm_id, list_id)
        if own.get("archived_at"):
            raise HTTPException(409, "That list has been put away. Choose another.")
        name, purpose, about, questions = own["name"], own["purpose"], own.get("about"), own["questions"]
    else:
        raise HTTPException(422, "Choose which list of questions to send.")
    sent_id, title, said = str(uuid.uuid4()), (body.get("title") or "").strip() or name, (body.get("about") or about or "").strip() or None
    period, due, preparer = body.get("period"), body.get("due_date"), body.get("assigned_to")
    privileged_for(db).table("client_questionnaires").insert({
        "id": sent_id, "firm_id": firm_id, "client_id": client_id, "list_key": list_key, "list_id": None if list_key else list_id, "title": title, "purpose": purpose, "period": period,
        "about": said, "questions": _checked(questions), "due_date": due, "assigned_to": preparer, "work_done": {}, "sent_by": user.get("id"), "created_at": _now(), "updated_at": _now()}).execute()
    log_event(firm_id, "client_questionnaire", sent_id, "create", actor_id=user.get("auth_user_id"), actor_email=user.get("email"),
              new_data={"client_id": client_id, "title": title, "purpose": purpose, "period": period, "due_date": due, "assigned_to": preparer})
    return {"id": sent_id, "client_notice": portal_notice_service.questions_sent(firm_id, client_id, {"id": sent_id, "title": title, "period": period, "due_date": due})}


def the_one(db, firm_id: str, questionnaire_id: str, client_id: Optional[str] = None) -> dict:
    query = privileged_for(db).table("client_questionnaires").select("*").eq("id", questionnaire_id).eq("firm_id", firm_id)
    rows = (query.eq("client_id", client_id) if client_id else query).limit(1).execute().data or []
    if not rows:
        raise HTTPException(404, "That list of questions was not found.")
    return rows[0]


def ask_again(db, user: dict, row: dict, words: Optional[str]) -> dict:
    """Ask the client for the answers, or for better ones, in the practice's words. It opens a list that was closed."""
    (privileged_for(db).table("client_questionnaires").update({"asked_again": (words or "").strip() or None, "closed_at": None, "closed_by": None, "updated_at": _now()})
     .eq("id", row["id"]).eq("firm_id", row["firm_id"]).eq("client_id", row["client_id"]).execute())
    log_event(row["firm_id"], "client_questionnaire", row["id"], "ask_again", actor_id=user.get("auth_user_id"), actor_email=user.get("email"), new_data={"words": words})
    return {"client_notice": portal_notice_service.questions_sent(row["firm_id"], row["client_id"], {**row, "asked_again": words}, again=True)}


def close_questions(db, user: dict, row: dict) -> None:
    (privileged_for(db).table("client_questionnaires").update({"closed_at": _now(), "closed_by": user.get("id"), "draft": None, "updated_at": _now()})
     .eq("id", row["id"]).eq("firm_id", row["firm_id"]).eq("client_id", row["client_id"]).execute())
    log_event(row["firm_id"], "client_questionnaire", row["id"], "close", actor_id=user.get("auth_user_id"), actor_email=user.get("email"))


def tick(db, user: dict, row: dict, key: str, done: bool) -> None:
    """Tick, or untick, one piece of work against the answer it was done for: an answer the client changes later opens it again."""
    versions = _versions(db, row["firm_id"], [str(row["id"])])
    latest = versions[-1]["answers"] if versions else {}
    if key not in {w["key"] for w in rule.work(row["questions"], latest, {})}:
        raise HTTPException(404, "That piece of work is no longer asked for by the answers.")
    for _ in range(TRIES):
        ticks = {k: v for k, v in (row.get("work_done") or {}).items() if k != key}
        if done:
            ticks[key] = {"answer": latest.get(key), "by": user.get("full_name") or user.get("email"), "at": _now()}
        written = (privileged_for(db).table("client_questionnaires").update({"work_done": ticks, "updated_at": _now()})
                   .eq("id", row["id"]).eq("firm_id", row["firm_id"]).eq("client_id", row["client_id"]).eq("updated_at", row["updated_at"]).execute())
        if written.data:
            break
        row = the_one(db, row["firm_id"], str(row["id"]))   # somebody else ticked, or the client saved, in between: their change is kept and this one put on it
    else:
        raise HTTPException(409, "Somebody else was changing this at the same moment. Please try again.")
    log_event(row["firm_id"], "client_questionnaire", row["id"], "work_done" if done else "work_opened", actor_id=user.get("auth_user_id"), actor_email=user.get("email"), new_data={"question": key})


# ── what staff read ───────────────────────────────────────────────────────────

def _versions(db, firm_id: str, ids: list[str]) -> list[dict]:
    if not ids:
        return []
    rows = fetch_all_in(lambda: privileged_for(db).table("client_questionnaire_answers").select("id, questionnaire_id, version, answers, sent_by_name, sent_by_email, created_at")
                        .eq("firm_id", firm_id), "questionnaire_id", ids, label="client_questionnaire_answers")
    return sorted(rows, key=lambda r: (str(r["questionnaire_id"]), int(r["version"])))


def of_client(db, firm_id: str, client_id: str, purpose: Optional[str] = None) -> list[dict]:
    """Every list sent to this client, newest first, with what they last sent in words and the work it makes."""
    def query():
        q = privileged_for(db).table("client_questionnaires").select("*").eq("firm_id", firm_id).eq("client_id", client_id)
        return q.eq("purpose", purpose) if purpose else q
    rows = sorted(fetch_all(query, label="client_questionnaires"), key=lambda r: str(r["created_at"]), reverse=True)
    versions: dict[str, list[dict]] = {}
    for v in _versions(db, firm_id, [str(r["id"]) for r in rows]):
        versions.setdefault(str(v["questionnaire_id"]), []).append(v)
    names = _file_names(db, firm_id, client_id, [r for r in rows if versions.get(str(r["id"]))], versions)
    return [_for_staff(r, versions.get(str(r["id"]), []), names) for r in rows]


def _file_names(db, firm_id: str, client_id: str, rows: list[dict], versions: dict[str, list[dict]]) -> dict[str, str]:
    ids: set[str] = set()
    for r in rows:
        files = [q["key"] for q in r["questions"] if q["kind"] == "files"]
        ids |= {str(f) for v in versions[str(r["id"])] for k in files for f in (v["answers"].get(k) or [])}
    if not ids:
        return {}
    kept = fetch_all_in(lambda: privileged_for(db).table("client_documents").select("id, file_name").eq("firm_id", firm_id).eq("client_id", client_id).is_("deleted_at", "null"),
                        "id", sorted(ids), label="client_questionnaires.files")
    return {str(d["id"]): str(d["file_name"]) for d in kept}


def _for_staff(row: dict, versions: list[dict], names: dict[str, str]) -> dict:
    latest = versions[-1] if versions else None
    before = versions[-2]["answers"] if len(versions) > 1 else None
    return {**{k: row.get(k) for k in ("id", "client_id", "title", "purpose", "period", "about", "due_date", "assigned_to", "asked_again", "closed_at", "created_at", "draft_saved_at", "task_id")},
            "state": _state(row, versions),
            "lines": rule.lines(row["questions"], latest["answers"], names, before) if latest else [],
            "work": rule.work(row["questions"], latest["answers"], row.get("work_done") or {}) if latest else [],
            "versions": [{"version": v["version"], "sent_at": v["created_at"], "sent_by": v.get("sent_by_name") or v.get("sent_by_email")} for v in reversed(versions)]}


def _state(row: dict, versions: list[dict]) -> str:
    """One word for where it stands. The words a screen shows are the screen's."""
    if row.get("closed_at"):
        return "closed"
    if row.get("draft"):
        return "answering_again" if versions else "started"
    return "answered" if versions else "sent"


def a_version(db, row: dict, version: int) -> dict:
    """What the client sent in one version, in words, and what it changed from the one before."""
    versions = _versions(db, row["firm_id"], [str(row["id"])])
    at = next((i for i, v in enumerate(versions) if v["version"] == version), None)
    if at is None:
        raise HTTPException(404, "That version was not found.")
    names = _file_names(db, row["firm_id"], row["client_id"], [row], {str(row["id"]): versions})
    v = versions[at]
    return {"version": version, "sent_at": v["created_at"], "sent_by": v.get("sent_by_name") or v.get("sent_by_email"),
            "lines": rule.lines(row["questions"], v["answers"], names, versions[at - 1]["answers"] if at else None)}


# ── the client's side ─────────────────────────────────────────────────────────

def for_portal(db, firm_id: str, client_id: str) -> list[dict]:
    """The lists this client has been sent, open ones first, with their questions and what they have filled in: their draft, or what they last sent."""
    rows = fetch_all(lambda: privileged_for(db).table("client_questionnaires").select("*").eq("firm_id", firm_id).eq("client_id", client_id), label="client_questionnaires.portal")
    latest = {str(v["questionnaire_id"]): v for v in _versions(db, firm_id, [str(r["id"]) for r in rows])}
    files = _files_by_list(db, firm_id, client_id) if rows else {}
    out = []
    for r in sorted(rows, key=lambda r: (bool(r.get("closed_at")), str(r.get("due_date") or "9999"), str(r["created_at"]))):
        sent = latest.get(str(r["id"]))
        out.append({**{k: r.get(k) for k in ("id", "title", "period", "about", "due_date", "asked_again", "questions", "draft_saved_at")},
                    "closed": bool(r.get("closed_at")), "answers": r.get("draft") or (sent["answers"] if sent else {}), "unsent": bool(r.get("draft")),
                    "sent_at": sent["created_at"] if sent else None, "times_sent": int(sent["version"]) if sent else 0,
                    "files": files.get(str(r["id"]), [])})
    return out


def _files_by_list(db, firm_id: str, client_id: str) -> dict[str, list[dict]]:
    """The files this client has sent for questions, by the list they were sent for, each with the question it answers. The tags are written by `take_file`."""
    rows = fetch_all(lambda: privileged_for(db).table("client_documents").select("id, file_name, tags").eq("firm_id", firm_id).eq("client_id", client_id)
                     .contains("tags", ["portal"]).is_("deleted_at", "null"), label="client_questionnaires.sent_files")
    out: dict[str, list[dict]] = {}
    for r in rows:
        tags = [str(t) for t in (r.get("tags") or [])]
        sent_for = next((t[len("questions:"):] for t in tags if t.startswith("questions:")), None)
        question = next((t[len("question:"):] for t in tags if t.startswith("question:")), None)
        if sent_for and question:
            out.setdefault(sent_for, []).append({"id": str(r["id"]), "file_name": r["file_name"], "question": question})
    return out


def _must_be_open(row: dict) -> None:
    if row.get("closed_at"):
        raise HTTPException(409, "Your accountant has closed these questions. Write to them under Messages if something has changed.")


def _taken(db, portal: dict, row: dict, given: Any) -> dict:
    mine = [f["id"] for f in _files_by_list(db, str(portal["firm_id"]), str(portal["client_id"])).get(str(row["id"]), [])]
    try:
        return rule.taken(row["questions"], given, mine)
    except rule.CannotBeTaken as why:
        raise HTTPException(422, str(why)) from why


def keep_draft(db, portal: dict, row: dict, given: Any) -> dict:
    """Save what the client has filled in so far. Nobody is told: it is theirs until they send it."""
    _must_be_open(row)
    answers, now = _taken(db, portal, row, given), _now()
    (privileged_for(db).table("client_questionnaires").update({"draft": answers, "draft_saved_at": now, "updated_at": now})
     .eq("id", row["id"]).eq("firm_id", row["firm_id"]).eq("client_id", row["client_id"]).execute())
    return {"saved_at": now, "answers": answers}


def send_answers(db, portal: dict, row: dict, given: Any) -> dict:
    """The client sends their answers: a new version, a task for whoever prepares the work the first time, and a word to the staff on the client."""
    _must_be_open(row)
    try:
        answers = rule.to_send(row["questions"], _taken(db, portal, row, given))
    except rule.CannotBeTaken as why:
        raise HTTPException(422, str(why)) from why
    versions = _versions(db, row["firm_id"], [str(row["id"])])
    version = int(versions[-1]["version"]) + 1 if versions else 1
    if versions and versions[-1]["answers"] == answers:
        (privileged_for(db).table("client_questionnaires").update({"draft": None, "updated_at": _now()})
         .eq("id", row["id"]).eq("firm_id", row["firm_id"]).eq("client_id", row["client_id"]).execute())
        return {"version": version - 1, "sent_at": versions[-1]["created_at"], "unchanged": True}
    sent_at = _now()
    try:
        privileged_for(db).table("client_questionnaire_answers").insert({
            "id": str(uuid.uuid4()), "firm_id": row["firm_id"], "client_id": row["client_id"], "questionnaire_id": row["id"], "version": version, "answers": answers,
            "sent_by_name": portal.get("name"), "sent_by_email": portal.get("email"), "created_at": sent_at}).execute()
    except Exception as exc:
        if error_code(exc) == "23505":
            raise HTTPException(409, "These answers were just sent from another screen. Open the questions again to see them.") from exc
        raise
    task_id = row.get("task_id") or _task(row, answers)
    (privileged_for(db).table("client_questionnaires").update({"draft": None, "asked_again": None, "task_id": task_id, "updated_at": _now()})
     .eq("id", row["id"]).eq("firm_id", row["firm_id"]).eq("client_id", row["client_id"]).execute())
    log_event(str(row["firm_id"]), "client_questionnaire", str(row["id"]), "answered", actor_email=portal.get("email"), new_data={"version": version},
              metadata={"source": "client_portal", "portal_contact_id": portal.get("portal_contact_id")})
    portal_notice_service.client_answered(str(row["firm_id"]), str(row["client_id"]), row, version, portal.get("name"))
    return {"version": version, "sent_at": sent_at, "unchanged": False}


def _task(row: dict, answers: dict) -> Optional[str]:
    """The preparer's task, made once: going through what the client sent. The pieces of work themselves are ticked on the answers."""
    from repositories.task_repository import task_repo
    pieces = rule.work(row["questions"], answers, {})
    said = "; ".join(p["words"] for p in pieces[:10]) + ("; and more" if len(pieces) > 10 else "")
    task = task_repo.create({
        "firm_id": row["firm_id"], "client_id": row["client_id"], "title": f"Go through the client's answers: {row['title']}"[:300],
        "description": f"The client has answered. {f'To do: {said}. ' if said else ''}Tick each piece on the client's answers.", "status": "todo", "priority": "medium",
        "due_date": None, "completed_at": None, "assigned_to": row.get("assigned_to")})
    return str(task["id"]) if task and task.get("id") else None


def room_for_a_file(db, portal: dict, row: dict, question: str) -> dict:
    """The question a file is being sent for, or a refusal, asked before the file is read."""
    _must_be_open(row)
    q = next((q for q in row["questions"] if q["key"] == question and q["kind"] == "files"), None)
    if q is None:
        raise HTTPException(404, "That question does not ask for a file.")
    sent = [f for f in _files_by_list(db, str(portal["firm_id"]), str(portal["client_id"])).get(str(row["id"]), []) if f["question"] == question]
    if len(sent) >= rule.FILES_PER_QUESTION:
        raise HTTPException(409, f"This question already has {rule.FILES_PER_QUESTION} files, the most it takes. Send anything more under Messages.")
    return q


def take_file(db, portal: dict, row: dict, q: dict, accepted) -> dict:
    """Store one file in the client's own folder, as every file sent through the portal is, and add it to the answer being filled in."""
    doc = portal_upload_service.store_document(portal, accepted, description=f"Sent through the portal for: {row['title']}, {q['words']}"[:500],
                                               tags=["portal", f"questions:{row['id']}", f"question:{q['key']}"])
    # Read afresh: the client may have saved other answers while the file was on its way.
    row = the_one(db, str(portal["firm_id"]), str(row["id"]), str(portal["client_id"]))
    versions = _versions(db, row["firm_id"], [str(row["id"])])
    answers = dict(row.get("draft") or (versions[-1]["answers"] if versions else {}))
    answers[q["key"]] = [*(answers.get(q["key"]) or []), str(doc["id"])]
    (privileged_for(db).table("client_questionnaires").update({"draft": answers, "draft_saved_at": _now(), "updated_at": _now()})
     .eq("id", row["id"]).eq("firm_id", row["firm_id"]).eq("client_id", row["client_id"]).execute())
    log_event(str(row["firm_id"]), "client_document", str(doc["id"]), "portal_upload", actor_email=portal.get("email"),
              new_data={"file_name": doc.get("file_name"), "client_id": str(row["client_id"]), "client_questionnaire_id": str(row["id"]), "question": q["key"]},
              metadata={"source": "client_portal", "portal_contact_id": portal.get("portal_contact_id")})
    return {"id": str(doc["id"]), "file_name": doc.get("file_name"), "question": q["key"]}
