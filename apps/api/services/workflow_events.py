"""Events in the product that start a firm's workflows (POST-A-204).

`services/workflow_engine_v2.fire_trigger` evaluates the firm's active workflows for a trigger type and starts the ones that match. This module is where an event that
already happens elsewhere in the product calls it, so each caller is one line and a failure in a workflow can never undo the thing that happened: it is
reported (`capture_soft_failure`) and swallowed. The document was uploaded, the letter was signed and the client was added whatever the workflow did, and
answering any of them with an error would invite a second one.

EACH EVENT NAMES THE ONE THING THAT HAPPENED (a document, a letter, a client, a day's score), and the engine keys a run on it, so it starts each matching workflow
once however often it is told.
"""
from __future__ import annotations

from typing import Optional

from core.ist_clock import ist_today
from core.observability import capture_soft_failure
from repositories.workflow_repository import workflow_repo
from services import workflow_actions, workflow_ai_steps  # noqa: F401 — registers the steps and checks a run may reach

#: The two bands a client's health falls to that a workflow is started by, the lower one last.
FALLEN = ("At Risk", "Critical")


def document_uploaded(firm_id: str, client_id: Optional[str], document: dict, document_type: str) -> list[dict]:
    """A document is stored. The type is handed over, so a workflow can be limited to one ("when a bank statement arrives")."""
    if not document or not document.get("id"):
        return []
    try:
        from services.workflow_engine_v2 import workflow_engine as engine
        return engine.fire_trigger(firm_id, "document_uploaded",
                                   {"document_id": document.get("id"), "doc_type": document_type, "client_id": client_id},
                                   client_id=client_id)
    except Exception as exc:  # noqa: BLE001 — a workflow never undoes the upload that started it
        capture_soft_failure(exc, operation="workflow_events.document_uploaded", firm_id=firm_id, document_id=document.get("id"))
        return []


def client_sent_document(firm_id: str, client_id: str, request: dict, document: dict) -> list[dict]:
    """A client answers a document request on the portal."""
    try:
        from services.workflow_engine_v2 import workflow_engine as engine
        return engine.fire_trigger(firm_id, "client_sent_document",
                                   {"document_id": document.get("id"), "document_request_id": request.get("id"), "asked_for": request.get("title"), "client_id": client_id},
                                   client_id=client_id)
    except Exception as exc:  # noqa: BLE001 — the document is stored whatever the workflow does
        capture_soft_failure(exc, operation="workflow_events.client_sent_document", firm_id=firm_id, document_id=document.get("id"))
        return []


def client_created(firm_id: str, client_id: Optional[str]) -> list[dict]:
    """A client is added, by hand or by converting a lead."""
    if not client_id:
        return []
    try:
        from services.workflow_engine_v2 import workflow_engine as engine
        return engine.fire_trigger(firm_id, "client_created", {"client_id": client_id}, client_id=client_id)
    except Exception as exc:  # noqa: BLE001 — the client is added whatever the workflow does
        capture_soft_failure(exc, operation="workflow_events.client_created", firm_id=firm_id, client_id=client_id)
        return []


def engagement_signed(firm_id: str, letter: dict) -> list[dict]:
    """An engagement letter is signed. A lead's letter names no client yet, so it starts nothing: adding the client does."""
    if not letter.get("client_id"):
        return []
    try:
        from services.workflow_engine_v2 import workflow_engine as engine
        return engine.fire_trigger(firm_id, "engagement_signed", {"engagement_letter_id": letter.get("id"), "client_id": letter["client_id"]},
                                   client_id=letter["client_id"])
    except Exception as exc:  # noqa: BLE001 — the letter is signed whatever the workflow does
        capture_soft_failure(exc, operation="workflow_events.engagement_signed", firm_id=firm_id, engagement_id=letter.get("id"))
        return []


def grades_before(db, firm_id: str) -> dict[str, str]:
    """{client: the health band stored now}, read before a recalculation, and only where a workflow of the firm waits for a fall."""
    try:
        if not workflow_repo.list_templates(firm_id=firm_id, trigger_type="client_health_fell", is_active=True, limit=1):
            return {}
        rows = db.table("health_scores").select("client_id, health_grade").eq("firm_id", firm_id).execute().data or []
        return {str(r["client_id"]): str(r.get("health_grade") or "") for r in rows}
    except Exception as exc:  # noqa: BLE001 — the scores are recalculated whatever the workflow does
        capture_soft_failure(exc, operation="workflow_events.grades_before", firm_id=firm_id)
        return {}


def client_health_fell(firm_id: str, client_id: str, before: Optional[str], after: str) -> list[dict]:
    """A client's health falls to At Risk or Critical from a better band. A first score is not a fall: there was nothing to fall from."""
    if not before or after not in FALLEN or before in FALLEN[FALLEN.index(after):]:
        return []
    try:
        from services.workflow_engine_v2 import workflow_engine as engine
        return engine.fire_trigger(firm_id, "client_health_fell",
                                   {"client_id": client_id, "health_before": before, "health": after, "on": ist_today().isoformat()}, client_id=client_id)
    except Exception as exc:  # noqa: BLE001 — the score is stored whatever the workflow does
        capture_soft_failure(exc, operation="workflow_events.client_health_fell", firm_id=firm_id, client_id=client_id)
        return []
