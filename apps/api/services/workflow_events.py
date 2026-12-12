"""Events in the product that start a firm's workflows (POST-A-204).

`domain/workflow_engine_v2.fire_trigger` evaluates the firm's active templates for a trigger type and starts the ones that match;
until now only the clock and a person pressing Run called it. This module is where an event that already happens elsewhere in the
product calls it, so each caller is one line and a failure in a workflow can never undo the thing that happened.

A workflow that fails to start is reported (`capture_soft_failure`) and swallowed: the document was uploaded whatever the
workflow did, and answering the upload with an error would invite a second upload.
"""
from __future__ import annotations

from typing import Optional

from core.observability import capture_soft_failure


def document_uploaded(firm_id: str, client_id: Optional[str], document: dict, document_type: str) -> list[dict]:
    """Start the firm's active `document_uploaded` workflows for one stored document. The trigger's data names the document and
    its type, so a template's conditions can ask for one type ("when a bank statement arrives"), and the run is keyed on the
    document, so one upload starts each matching workflow once."""
    if not document or not document.get("id"):
        return []
    try:
        from domain.workflow_engine_v2 import workflow_engine as engine
        return engine.fire_trigger(firm_id, "document_uploaded",
                                   {"document_id": document.get("id"), "doc_type": document_type, "client_id": client_id},
                                   client_id=client_id)
    except Exception as exc:  # noqa: BLE001 — a workflow never undoes the upload that started it
        capture_soft_failure(exc, operation="workflow_events.document_uploaded", firm_id=firm_id, document_id=document.get("id"))
        return []
