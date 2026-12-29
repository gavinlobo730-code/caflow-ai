"""Lists of questions a practice sends its clients, and what they answered (POST-A-207), for staff. The client's own side is `routers/portal_questions`.

Every route asks a permission of the portal's own pair (reading it, or writing to the client through it) and, where a client is named or a list is found by its id,
whether this person works on that client.
"""
from __future__ import annotations

from typing import Annotated, Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from core import db_provider
from core.authz import assert_client_access
from core.permissions import rbac
from domain.practice import questionnaires as rule
from models.common import api_response
from models.iso_date import OptionalIsoDate
from services import questionnaire_service as svc
from services.named_row_ownership import member_is_the_firms, member_reaches_client

router = APIRouter(prefix="/api/questionnaires", tags=["Questions for clients"])

Purpose = Literal["itr", "gst", "other"]


def _db():
    db = db_provider.request_db_or_none()
    if db is None:
        raise HTTPException(503, "Questions for clients need the database, which is not connected here.")
    return db


class QuestionListIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    purpose: Purpose = "other"
    about: Optional[str] = Field(None, max_length=500)
    questions: list[dict[str, Any]] = Field(..., max_length=rule.MAX_QUESTIONS)


class SendQuestionsIn(BaseModel):
    client_id: str = Field(..., min_length=1, max_length=64)
    #: One of the product's own lists by its key, or one of the firm's by its id.
    list_key: Optional[str] = Field(None, max_length=40)
    list_id: Optional[str] = Field(None, max_length=64)
    title: Optional[str] = Field(None, min_length=1, max_length=160)
    #: A financial year (2026-27) or a month (2026-11).
    period: Optional[str] = Field(None, pattern=r"^\d{4}-\d{2}$")
    about: Optional[str] = Field(None, max_length=500)
    due_date: OptionalIsoDate = None
    assigned_to: Optional[str] = Field(None, max_length=64)


class AskAgainIn(BaseModel):
    words: Optional[str] = Field(None, max_length=500)


class TickIn(BaseModel):
    done: bool


@router.get("/lists")
def question_lists(current_user: dict = Depends(rbac("portal", "read"))):
    """The lists that can be sent: the two the product comes with and the firm's own. With them, how a question may be answered and what a list may be for."""
    return api_response(True, {"lists": svc.question_lists(_db(), current_user["firm_id"]), "kinds": [{"key": k, "label": v} for k, v in rule.KINDS.items()],
                               "purposes": [{"key": k, "label": v} for k, v in rule.PURPOSES.items()], "max_questions": rule.MAX_QUESTIONS})


@router.post("/lists")
def write_list(body: QuestionListIn, current_user: dict = Depends(rbac("portal", "write"))):
    """Write a list of the firm's own."""
    return api_response(True, svc.keep_list(_db(), current_user, body.model_dump()))


@router.put("/lists/{list_id}")
def change_list(list_id: str, body: QuestionListIn, current_user: dict = Depends(rbac("portal", "write"))):
    """Change a list of the firm's own. A client who was already sent it keeps the questions they were sent."""
    return api_response(True, svc.keep_list(_db(), current_user, body.model_dump(), list_id))


@router.post("/lists/{list_id}/archive")
def archive_list(list_id: str, current_user: dict = Depends(rbac("portal", "write"))):
    """Put a list of the firm's own away: it is not offered again, and what was sent from it stays."""
    svc.archive_list(_db(), current_user, list_id)
    return api_response(True, {"archived": True})


@router.get("")
def questionnaires_of_a_client(client_id: str = Query(..., min_length=1), purpose: Annotated[Optional[Purpose], Query()] = None,
                               current_user: dict = Depends(rbac("portal", "read"))):
    """What this client was asked, newest first, with their last answers in words and the work they make."""
    assert_client_access(current_user, client_id)
    return api_response(True, {"questionnaires": svc.of_client(_db(), current_user["firm_id"], client_id, purpose)})


@router.post("")
def send_questions(body: SendQuestionsIn, current_user: dict = Depends(rbac("portal", "write"))):
    """Send a list to a client. They answer on the portal, and their portal contacts are told by mail."""
    assert_client_access(current_user, body.client_id)
    db = _db()
    member_is_the_firms(db, current_user["firm_id"], body.assigned_to)
    member_reaches_client(db, current_user["firm_id"], body.assigned_to, body.client_id)
    return api_response(True, svc.send_questions(db, current_user, body.model_dump(mode="json")))


def _row(current_user: dict, questionnaire_id: str) -> tuple[Any, dict]:
    db = _db()
    row = svc.the_one(db, current_user["firm_id"], questionnaire_id)
    assert_client_access(current_user, row["client_id"], detail="That list of questions was not found.")
    return db, row


@router.get("/{questionnaire_id}/versions/{version}")
def one_version(questionnaire_id: str, version: int, current_user: dict = Depends(rbac("portal", "read"))):
    """What the client sent in one version, and what it changed."""
    db, row = _row(current_user, questionnaire_id)
    return api_response(True, svc.a_version(db, row, version))


@router.post("/{questionnaire_id}/ask-again")
def ask_again(questionnaire_id: str, body: AskAgainIn, current_user: dict = Depends(rbac("portal", "write"))):
    """Remind the client, or ask for better answers in the practice's words. A closed list opens again."""
    db, row = _row(current_user, questionnaire_id)
    return api_response(True, svc.ask_again(db, current_user, row, body.words))


@router.post("/{questionnaire_id}/close")
def close_questions(questionnaire_id: str, current_user: dict = Depends(rbac("portal", "write"))):
    """Take no more answers. What was sent stays."""
    db, row = _row(current_user, questionnaire_id)
    svc.close_questions(db, current_user, row)
    return api_response(True, {"closed": True})


@router.post("/{questionnaire_id}/work/{key}")
def tick_work(questionnaire_id: str, key: str, body: TickIn, current_user: dict = Depends(rbac("task", "write"))):
    """Tick, or untick, one piece of work the answers ask for."""
    db, row = _row(current_user, questionnaire_id)
    svc.tick(db, current_user, row, key, body.done)
    return api_response(True, {"done": body.done})
