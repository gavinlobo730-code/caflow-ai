"""
AI Copilot Router — Enhanced AI assistant with firm context.
Different from /api/assistant (simple Q&A). Serves /api/ai-copilot.
"""
from core.brand import AI_NAME
import os
import logging
from fastapi import HTTPException, APIRouter, Depends
from pydantic import BaseModel, Field, field_validator
from typing import Optional
from fastapi import Request
from models.common import api_response
from models.ai_chat import ChatTurn, MAX_QUESTION_CHARS, most_recent
from core.permissions import rbac
from core.authz import assert_client_access, effective_client_ids, filter_by_client  # noqa: F401  (a test patches ai_copilot.assert_client_access)
from middleware.rate_limit import check_rate_limit
from domain.ai import groq_text

_logger = logging.getLogger("caflow.ai_copilot")

router = APIRouter(prefix="/api/ai-copilot", tags=["ai-copilot"])

#: What the model is told for a figure that could not be read: the read failed, or its answer did not carry the figure. It is never a 0.
#: A zero says "nothing is overdue", and a model asked what is due repeats it with confidence (POST-A-281 found the filed count read from
#: a key the summary never returns, so it was always 0 whatever the books said).
NOT_AVAILABLE = "not available"


def _figure(source: Optional[dict], key: str):
    """The figure a read gave, or None when the read failed (`source` is None) or its answer did not carry `key`."""
    if source is None:
        return None
    return source.get(key)


def _said(value) -> str:
    return NOT_AVAILABLE if value is None else str(value)

# No HTTP client, no URL and no model name here (ai-04). This route used to build
# its own httpx request to Groq; it asks the ONE door now (`groq_text.chat`), which
# redacts a PAN or GSTIN from what is sent, applies the timeout, the bounded retry
# and the configured fallback model, classifies a refusal into the sentence a CA
# is told, and writes the usage row — so there is one place any of that can drift.

COPILOT_SYSTEM_PROMPT = f"""You are {AI_NAME} Copilot — an intelligent assistant for Indian Chartered Accountants.

You have access to the following firm context:
{{firm_context}}

You can help with:
- Searching and summarizing client information
- Explaining compliance status and risks
- Recommending actions for overdue filings
- Interpreting document risks
- Summarizing client health scores
- Explaining GST/ITR/TDS rules with section references (CGST Act 2017, IT Act 1961)

Be specific about numbers and deadlines. The context deliberately contains NO
client names or identifiers — do not ask for them, invent them, or claim to know
which client a figure belongs to. Answer with counts and general guidance, and
tell the user to open the relevant screen for per-client detail.

A figure shown as "not available" could not be read. Say that it could not be read; never treat it as zero.

"Be specific" is not a licence to guess. If you are uncertain of a rule, a rate
or a date, say so and recommend the CA verify it — a wrong figure stated
confidently is worse to a CA than no answer. Rates and thresholds change with
each Finance Act, so name the year any rate you quote applies to.

Never advise submitting anything to a government portal on the user's behalf.
End tax law answers with: Source: [Act name], Section [number]
"""


#: `role` is `user` or `assistant` and nothing else (models/ai_chat, ai-16): this
#: was `role: str`, so a posted `system` turn reached the model as the product's own.
ChatMessage = ChatTurn


class CopilotRequest(BaseModel):
    message: str = Field(max_length=MAX_QUESTION_CHARS)
    conversation_history: list[ChatMessage] = []
    context: Optional[str] = "general"

    @field_validator("conversation_history")
    @classmethod
    def _keep_the_recent_turns(cls, v):
        return most_recent(v) if v else v


def _build_firm_context(firm_id: str, current_user: dict) -> str:
    """Build context string from live service layer data scoped to firm.

    R2.8/F19 tenancy fix: every call below must be scoped to firm_id — these
    three previously defaulted to firm_id=None, which returns platform-wide
    counts (active_clients, overdue_tasks, compliance_overdue, high_risk
    counts across every firm) into the Groq system prompt instead of the
    caller's own firm's numbers.

    M2: the CLIENT NAMES below are the sharp part — they go verbatim into the
    Groq system prompt, so an unassigned Executive could simply ask the copilot
    to list them. They are narrowed to the caller's assigned book.
    All three tallies (the task dashboard, the compliance summary and the risk
    counts) take `allowed_client_ids` (the F2 convention), so a scoped Executive
    or Manager is told counts of their own book and not the firm's. They used to
    be left firm-wide because two of them had no scoping parameter (POST-A-054).
    """
    allowed = effective_client_ids(current_user)

    try:
        from domain.task_service import TaskDomainService
        task_svc = TaskDomainService()
        dashboard = task_svc.get_dashboard_summary(firm_id=firm_id, allowed_client_ids=allowed)
    except Exception:
        _logger.warning("caflow.ai_copilot.firm_context_read_failed which=dashboard", exc_info=True)
        dashboard = None

    try:
        from domain.compliance_record_service import compliance_record_service
        firm_summary = compliance_record_service.get_firm_summary(
            firm_id=firm_id, allowed_client_ids=allowed)
    except Exception:
        _logger.warning("caflow.ai_copilot.firm_context_read_failed which=compliance_summary", exc_info=True)
        firm_summary = None

    try:
        from domain.risk_engine import get_risk_dashboard_stats
        risk_stats = get_risk_dashboard_stats(firm_id=firm_id, allowed_client_ids=allowed)
    except Exception:
        _logger.warning("caflow.ai_copilot.firm_context_read_failed which=risks", exc_info=True)
        risk_stats = None

    try:
        from repositories.client_repository import client_repo
        # Pass firm_id to prevent cross-firm data leak
        clients = client_repo.find_all(firm_id=firm_id)
        # `clients` rows key their own id as "id", not "client_id".
        # CLIENT CONFIDENTIALITY: client names are deliberately NOT collected here.
        # Only the COUNT reaches the prompt. See the note above the return below.
        client_count = len(filter_by_client(current_user, clients, key="id"))
    except Exception:
        _logger.warning("caflow.ai_copilot.firm_context_read_failed which=clients", exc_info=True)
        client_count = None

    lines = [
        f"Active Clients: {_said(_figure(dashboard, 'active_clients'))}",
        # Count only — never the names. Groq is a third-party processor and a
        # client list is exactly the sort of thing an Indian CA practice must not
        # hand to one (ICAI client-confidentiality obligations). Aggregates keep
        # "what is my workload?" answerable while identifying nobody.
        f"Clients: {_said(client_count)}",
        f"Overdue Tasks: {_said(_figure(dashboard, 'overdue_tasks'))}",
        f"Tasks Due Today: {_said(_figure(dashboard, 'tasks_due_today'))}",
        f"Compliance Overdue: {_said(_figure(dashboard, 'compliance_overdue'))}",
        f"High-Risk Clients: {_said(_figure(dashboard, 'high_risk_clients'))}",
        f"Compliance Due This Week: {_said(_figure(dashboard, 'compliance_due_week'))}",
        f"Overdue Compliance Records: {_said(_figure(firm_summary, 'overdue'))}",
        f"Ready to File: {_said(_figure(firm_summary, 'ready_to_file'))}",
        f"Filed This Month: {_said(_figure(firm_summary, 'filed_this_month'))}",
        f"Open Risks — Critical: {_said(_figure(risk_stats, 'critical'))}, High: {_said(_figure(risk_stats, 'high'))}, Medium: {_said(_figure(risk_stats, 'medium'))}",
        f"Total Open Risks: {_said(_figure(risk_stats, 'total_open'))}",
    ]
    return "\n".join(lines)


@router.get("/firm-context")
def get_firm_context(current_user: dict = Depends(rbac("ai", "copilot"))):
    """Return structured firm-level context for the AI Copilot panel.

    M2: `clients` below is a NAMED list of every client in the firm — the same
    leak _build_firm_context has, in structured form. Narrowed identically, and
    so are the task, compliance and risk tallies (POST-A-054)."""
    firm_id = current_user.get("firm_id")
    allowed = effective_client_ids(current_user)

    try:
        from domain.task_service import TaskDomainService
        # R2.8/F19 tenancy fix: must be scoped to firm_id — omitting it returns
        # platform-wide active_clients/overdue_tasks/due_today/due_this_week
        # counts instead of the caller's own firm's numbers.
        dashboard = TaskDomainService().get_dashboard_summary(firm_id=firm_id, allowed_client_ids=allowed)
    except Exception:
        _logger.warning("caflow.ai_copilot.firm_context_read_failed which=dashboard", exc_info=True)
        dashboard = None

    try:
        from domain.compliance_record_service import compliance_record_service
        firm_summary = compliance_record_service.get_firm_summary(
            firm_id=firm_id, allowed_client_ids=allowed)
    except Exception:
        _logger.warning("caflow.ai_copilot.firm_context_read_failed which=compliance_summary", exc_info=True)
        firm_summary = None

    try:
        from domain.risk_engine import get_risk_dashboard_stats
        risk_stats = get_risk_dashboard_stats(firm_id=firm_id, allowed_client_ids=allowed)
    except Exception:
        _logger.warning("caflow.ai_copilot.firm_context_read_failed which=risks", exc_info=True)
        risk_stats = None

    try:
        from repositories.client_repository import client_repo
        clients = filter_by_client(current_user, client_repo.find_all(firm_id=firm_id), key="id")
        client_list = [{"id": c["id"], "name": c["client_name"], "status": c.get("status")} for c in clients]
    except Exception:
        _logger.warning("caflow.ai_copilot.firm_context_read_failed which=clients", exc_info=True)
        client_list = None

    # None is "could not be read", and is sent as null: a panel that is handed a 0 tells the CA nothing is overdue.
    active_clients = _figure(dashboard, "active_clients")
    if active_clients is None and client_list is not None:
        active_clients = len(client_list)
    return api_response(True, {
        "active_clients": active_clients,
        "clients": client_list,
        "tasks": {
            "overdue": _figure(dashboard, "overdue_tasks"),
            "due_today": _figure(dashboard, "tasks_due_today"),
            "due_this_week": _figure(dashboard, "tasks_due_week"),
        },
        "compliance": {
            "overdue": _figure(firm_summary, "overdue"),
            "due_this_week": _figure(dashboard, "compliance_due_week"),
            "ready_to_file": _figure(firm_summary, "ready_to_file"),
            "filed_this_month": _figure(firm_summary, "filed_this_month"),
        },
        "risks": {
            "critical": _figure(risk_stats, "critical"),
            "high": _figure(risk_stats, "high"),
            "medium": _figure(risk_stats, "medium"),
            "total_open": _figure(risk_stats, "total_open"),
        },
    })


def _build_client_context(firm_id: str, client_id: str) -> str:
    """REMOVED — deliberately a stub that returns nothing.

    This used to assemble a single client's name, entity type, GSTIN, PAN,
    status, open task titles with due dates and compliance records into a Groq
    prompt. Its only caller (the client-level copilot) is now a 410, so the
    body is gone rather than left as dead code: an unreachable function that
    still knows how to serialise a PAN is one refactor away from being reachable
    again. Kept as a stub only because a test monkeypatches this name.
    """
    return ""

@router.post("/client/{client_id}/chat")
def client_copilot_chat(
    body: CopilotRequest,
    current_user: dict = Depends(rbac("ai", "copilot")),
):
    """DISABLED — this endpoint sent a single client's identifying data to Groq.

    It built its prompt from client_name, entity_type, GSTIN, PAN, status,
    individual task titles with due dates, and compliance records, and posted
    that to a third-party AI provider. Unlike the firm-level copilot there was
    no reduced version worth keeping: the endpoint's entire purpose was to feed
    one client's data to the model.

    Kept as an explicit 410 rather than deleted so callers get a clear reason
    instead of a bare 404, and so the removal is visible to anyone reading the
    router. If this comes back it needs a provider that does not retain
    submitted data, or a locally-hosted model — not a smaller prompt.
    """
    raise HTTPException(
        status_code=410,
        detail="The client-level copilot has been withdrawn: it sent client "
               "identifiers (GSTIN, PAN) to a third-party AI provider. Use the "
               "firm-level copilot, which carries no client-identifying data.",
    )


@router.post("/chat")
async def copilot_chat(request: Request, body: CopilotRequest, current_user: dict = Depends(rbac("ai", "copilot"))):
    check_rate_limit(request, current_user["firm_id"])
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        raise HTTPException(status_code=503, detail="AI Copilot is not configured on the server")

    try:
        firm_context = _build_firm_context(current_user["firm_id"], current_user)
        # The two Acts and the rate years' status are GENERATED from the
        # registries and appended after `.format` (ai-19): this prompt said
        # "IT Act 1961" and nothing of the Income-tax Act 2025 in force from
        # 01-04-2026.
        from domain.ai import statutory_brief
        system_prompt = (COPILOT_SYSTEM_PROMPT.format(firm_context=firm_context)
                         + "\n\n" + statutory_brief.act_transition_block()
                         + "\n\n" + statutory_brief.rates_status_line())

        messages = [{"role": "system", "content": system_prompt}]
        messages += [{"role": msg.role, "content": msg.content} for msg in body.conversation_history]
        messages.append({"role": "user", "content": body.message})

        try:
            answer, _tokens = await groq_text.chat(
                messages, api_key=api_key, max_tokens=groq_text.ASSISTANT_MAX_TOKENS,
                feature="firm_copilot", firm_id=current_user["firm_id"],
                user_id=current_user.get("id"))
        except groq_text.ProviderFailed as exc:
            # ⚠️ THIS USED TO DISCARD Groq's OWN STATUS AND BODY and answer
            # "AI service error: {status_code}" — indistinguishable whether the
            # key was revoked, the model was retired, or the account was
            # rate-limited (sweep-misc-tools-02). The door has logged Groq's own
            # words (never the key) and the CA gets its classified sentence, the
            # same one the assistant and the copilot's domain layer give, so all
            # three name the same cause the same way. The status and code are
            # logged here too, under this route's own name.
            _logger.error("AI Copilot (firm) Groq refused: HTTP %s code=%s kind=%s",
                          exc.provider_status, exc.provider_code, exc.kind)
            raise HTTPException(status_code=exc.http_status, detail=exc.sentence) from exc

        # `suggested_actions` WAS REMOVED (ai-10). It was a handful of labels —
        # "View overdue compliance", "Open Risk Dashboard" — chosen by whether the
        # words "overdue", "risk", "document", "task" or "client" appeared
        # ANYWHERE in the model's answer, with no link behind any of them, so a
        # reply that said "no clients are overdue" offered "View overdue
        # compliance". Nothing in apps/web reads this route at all (it is the
        # older of the two copilots; /copilot uses /api/copilot), so no screen
        # ever showed them — but a keyword match dressed as the model's own
        # suggestion is not something an API should serve.
        return api_response(True, {
            "answer": answer,
            "context_used": body.context,
        })

    except HTTPException:
        raise
    except Exception as e:
        _logger.error("AI Copilot (firm) error: %s", e)
        raise HTTPException(status_code=500, detail="AI Copilot is temporarily unavailable. Please try again.") from e
