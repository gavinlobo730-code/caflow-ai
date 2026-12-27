"""The papers kept with an employee's record (POST-A-736): list them, add one, open one, take one off. The payroll tier's own pair on every route.

An employee's file is not a document of the client's store, so none of the document routes reaches it, and none of the kept-documents routes either
(`services/employee_papers_service`). Seeing the list and opening a paper are each recorded as a read of the employee's payroll record (POST-B-008).
"""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, UploadFile

from core import db_provider
from core.permissions import rbac
from core.uploads import accept_upload
from models.common import api_response
from services import employee_papers_service as service
from services import personal_data_access

router = APIRouter(prefix="/api/payroll/employee-papers", tags=["employee_papers"])

MAX_BYTES = 10 * 1024 * 1024
#: A letter, or a photograph or scan of a card. Nothing that can carry a program.
ALLOWED = ("pdf", "png", "jpg", "jpeg", "webp", "heic", "docx")


def _db():
    return db_provider.request_db_or_503("An employee's papers are read from the database, and this server is not connected to one.")


@router.get("/{employee_id}")
def list_employee_papers(employee_id: str, current_user: dict = Depends(rbac("payroll", "read"))):
    row = service.employee(_db(), current_user, employee_id)
    answer = service.listed(row)
    if answer["papers"]:
        personal_data_access.record(current_user, kind="payroll", what="the papers kept with an employee (list)",
                                    route="/api/payroll/employee-papers/{employee_id}", client_id=row["client_id"],
                                    record_type="payroll_employees", record_id=employee_id)
    return api_response(True, answer)


@router.post("/{employee_id}")
def keep_employee_paper(
    employee_id: str,
    file: Annotated[UploadFile, File()],
    kind: Annotated[str, Form()],
    name: Annotated[str, Form()] = "",
    current_user: dict = Depends(rbac("payroll", "write")),
):
    accepted = accept_upload(file, max_bytes=MAX_BYTES, allowed=ALLOWED, message="A paper can be at most 10 MB.")
    return api_response(True, service.keep(_db(), current_user, employee_id, kind=kind, name=name, file=accepted))


@router.get("/{employee_id}/{paper_id}/download-url")
def employee_paper_link(employee_id: str, paper_id: str, current_user: dict = Depends(rbac("payroll", "read"))):
    """A link that opens the paper for five minutes. Recorded before it leaves."""
    row, paper, url = service.link(_db(), current_user, employee_id, paper_id)
    personal_data_access.record(current_user, kind="payroll", what=f"a paper kept with an employee: {service.papers.shown(paper)['kind_words'].lower()}",
                                route="/api/payroll/employee-papers/{employee_id}/{paper_id}/download-url", client_id=row["client_id"],
                                record_type="payroll_employees", record_id=employee_id)
    return api_response(True, {"download_url": url})


@router.post("/{employee_id}/{paper_id}/remove")
def take_employee_paper_off(employee_id: str, paper_id: str, current_user: dict = Depends(rbac("payroll", "write"))):
    """Take a paper off the record. Its file is deleted: it is kept nowhere else."""
    return api_response(True, service.take_off(_db(), current_user, employee_id, paper_id))
