"""The questions a client's accountant has sent them, on the client's own portal sign-in (POST-A-207). `services/questionnaire_service` holds the rules.

A list of another client answers as a missing one. Nothing here touches the client's books: an answer is read by whoever prepares the return.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from core import db_provider
from core.portal_auth import get_current_portal_client
from core.uploads import accept_upload
from domain.practice import questionnaires as rule
from models.common import api_response
from services import portal_upload_service, questionnaire_service as svc

router = APIRouter(prefix="/api/portal/self/questions", tags=["portal_questions"])


class AnswersIn(BaseModel):
    answers: dict[str, Any] = Field(..., max_length=rule.MAX_QUESTIONS)


def _db():
    db = db_provider.service_db_or_none()
    if db is None:
        raise HTTPException(503, "The questions need the database, which is not connected here.")
    return db


def _mine(portal: dict, questionnaire_id: str) -> tuple[Any, dict]:
    db = _db()
    return db, svc.the_one(db, str(portal["firm_id"]), questionnaire_id, str(portal["client_id"]))


@router.get("")
def my_questions(portal: dict = Depends(get_current_portal_client)):
    """The lists this client has been sent, with what they have filled in so far."""
    policy = portal_upload_service.policy()
    return api_response(True, {"questionnaires": svc.for_portal(_db(), str(portal["firm_id"]), str(portal["client_id"])),
                               "upload": {**policy, "sentence": f"A PDF, a photo or an Excel file, up to {policy['max_bytes'] // (1024 * 1024)} MB each and {rule.FILES_PER_QUESTION} for a question."}})


@router.put("/{questionnaire_id}/draft")
def save_my_answers(questionnaire_id: str, body: AnswersIn, portal: dict = Depends(get_current_portal_client)):
    """Save what is filled in so far. Nobody is told."""
    db, row = _mine(portal, questionnaire_id)
    return api_response(True, svc.keep_draft(db, portal, row, body.answers))


@router.post("/{questionnaire_id}/send")
def send_my_answers(questionnaire_id: str, body: AnswersIn, portal: dict = Depends(get_current_portal_client)):
    """Send the answers to the practice. Sending again later is a new version, and the earlier one is kept."""
    db, row = _mine(portal, questionnaire_id)
    return api_response(True, svc.send_answers(db, portal, row, body.answers))


@router.post("/{questionnaire_id}/files/{question}")
def send_a_file(questionnaire_id: str, question: str, file: UploadFile = File(...), portal: dict = Depends(get_current_portal_client)):
    """Send one file for a question that asks for files. It goes into the client's own folder and is added to the answers being filled in."""
    db, row = _mine(portal, questionnaire_id)
    asked = svc.room_for_a_file(db, portal, row, question)
    accepted = accept_upload(file, **portal_upload_service.ACCEPT)
    return api_response(True, svc.take_file(db, portal, row, asked, accepted))
