"""The papers kept behind a record (POST-A-736): read, add one, take one off.

One set of three routes for each kind in `kept_documents_service.KINDS`, made in a loop with that kind's OWN permission pair, so `rbac()` is asked for the
record a person is looking at and never for "documents" at large. The path names the kind: /api/kept-documents/receipt/{record_id}.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from core import db_provider
from core.permissions import rbac
from models.common import api_response
from services import kept_documents_service as service

router = APIRouter(prefix="/api/kept-documents", tags=["kept_documents"])


def _reader():
    return db_provider.request_db_or_503("The papers kept with a record are read from the database, and this server is not connected to one.")


class KeepIn(BaseModel):
    """One paper: a link, or a document of the record's own client by its id. Judged by `domain/attachments`, which says what is wrong in words."""
    name: str
    url: Optional[str] = None
    document_id: Optional[str] = None


class TakeOffIn(BaseModel):
    url: Optional[str] = None
    document_id: Optional[str] = None


def _routes_for(path: str, kind: service.Kind) -> None:
    def read_documents(record_id: str, current_user: dict = Depends(rbac(*kind.read_pair))):
        return api_response(True, service.documents_of(_reader(), kind, current_user, record_id))

    def keep_document(record_id: str, data: KeepIn, current_user: dict = Depends(rbac(*kind.write_pair))):
        return api_response(True, service.keep(_reader(), kind, current_user, record_id,
                                               name=data.name, url=data.url, document_id=data.document_id))

    # POST and not DELETE: what is taken off is named in a body, as on a bank line's attachments.
    def take_document_off(record_id: str, data: TakeOffIn, current_user: dict = Depends(rbac(*kind.write_pair))):
        return api_response(True, service.take_off(_reader(), kind, current_user, record_id,
                                                   url=data.url, document_id=data.document_id))

    slug = path.replace("-", "_")
    router.add_api_route(f"/{path}/{{record_id}}", read_documents, methods=["GET"], name=f"read_{slug}_documents")
    router.add_api_route(f"/{path}/{{record_id}}", keep_document, methods=["POST"], name=f"keep_{slug}_document")
    router.add_api_route(f"/{path}/{{record_id}}/remove", take_document_off, methods=["POST"], name=f"take_{slug}_document_off")


for _path, _kind in service.KINDS.items():
    _routes_for(_path, _kind)
