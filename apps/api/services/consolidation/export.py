"""The group's statements as a file, with the practice's letterhead and the client's name, drawn the way every report is."""
from __future__ import annotations

from typing import Any

from fastapi import HTTPException

from domain.consolidation.document import group_document
from domain.reporting.export_document import ExportRefused
from services.report_export_service import XLSX, ExportedFile, export_built


def export_group(db: Any, answer: dict, fmt: str, *, firm_id: str, client_id: str) -> ExportedFile:
    """The spreadsheet carries the working with a column for each company; the page carries what a set of accounts shows."""
    try:
        return export_built(group_document(answer, with_working=fmt == XLSX), fmt, db=db, firm_id=firm_id, client_id=client_id)
    except ExportRefused as refused:
        raise HTTPException(status_code=422, detail=str(refused)) from None
