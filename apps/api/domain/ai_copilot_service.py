"""
Phase 11 AI Copilot Service.

Provides intelligent answers, client intelligence, compliance analysis,
workflow intelligence, relationship intelligence, and executive dashboard
insights.

Context enrichment pattern:
  Before every Groq call the service fetches real data from the relevant
  repositories and injects it into the system-prompt context.  This ensures
  that questions like "which clients are at risk?" are answered from actual
  DB state rather than hallucinated figures.

Uses Groq's text model (GROQ_TEXT_MODEL, through domain/ai/groq_text) with
firm-isolated context injection.
"""
from __future__ import annotations
from core.brand import AI_NAME, PRODUCT_NAME

import asyncio
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Optional
from core.ist_clock import ist_now, ist_today
from core.observability import capture_soft_failure
from domain.ai import gateway, groq_text, untrusted
from domain.health import scoring
from domain.law import quotation
from domain.practice import compliance_overdue

_logger = logging.getLogger("caflow.ai_copilot")

_GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "")
# No model constant: it was a hardcoded "llama-3.3-70b-versatile" while
# GROQ_TEXT_MODEL existed for exactly this, and it was also what every
# summary recorded as `model_used` — including summaries whose text was
# the canned mock below. groq_text.text_model() is the one answer.
_USE_MOCK = not os.environ.get("SUPABASE_URL")

# ── Repository accessors (lazy to avoid circular imports) ──────────────────────


def _get_client_repo():
    from repositories.client_repository import client_repo
    return client_repo


def _get_task_repo():
    from repositories.task_repository import task_repo
    return task_repo


def _get_health_repo():
    from repositories.health_scores_repository import health_scores_repo
    return health_scores_repo


def _with_health(firm_id, clients):
    """`clients` carrying the health engine's stored score as `health_score`, or None for a client not yet scored.

    `clients.health_score` is a column nothing writes (it defaults to 100), so reading it called every client healthy. A read that
    fails leaves every client unscored and says so in the log: an unknown is never shown as a value. One client is read by its key,
    and no client is no read."""
    from domain.health.client_scores import attach
    if not clients:
        return []
    only = clients[0].get("id") if len(clients) == 1 else None
    try:
        rows = _get_health_repo().find_all(firm_id=firm_id, client_id=only)
    except Exception:
        _logger.warning("health scores could not be read; the clients are shown as not yet scored", exc_info=True)
        # Marked, so that a figure built from the clients can say the scores could not be READ and not that nobody has been scored.
        return [{**c, "health_unreadable": True} for c in attach(clients, [])]
    return attach(clients, rows)


def _health_words(score):
    """How a prompt states a client's health: the number out of 100, or that it has not been calculated."""
    return "not yet scored" if score is None else f"{score}/100"


def _flagged(client, *verdicts):
    """Whether the health engine called the client any of `verdicts` (`"health_critical"`, `"health_at_risk"`). A client not yet scored
    has no verdict and is neither: the absence of a score is not a finding."""
    return any(client.get(v) is True for v in verdicts)


def _get_compliance_records_repo():
    """The canonical compliance_records repo (compliance_tasks/System B is
    being retired, R3.13d). Unlike System B's repo, this one has no
    find_overdue()/find_due_within_days() helpers — filtered in Python here,
    matching the pattern services/compliance_obligation_service.py already uses."""
    from repositories.compliance_records_repository import compliance_records_repo
    return compliance_records_repo


#: The two contexts the copilot page used to offer that attach no data (ai-10): conversations stored under
#: them still exist. The only values `_build_context` will repeat back to the model from a stored context.
_RETIRED_CONTEXTS = ("executive", "relationship")

#: The kinds of compliance record there are: the CHECK on `compliance_records.compliance_type`
#: (migration 003, read from production on 17-10-2026). A prompt names a kind from this list or
#: calls it "Other", so the safety of the text a prompt carries does not rest on a database
#: constraint staying as it is. `tests/test_a_prompt_that_names_what_a_firm_typed_delimits_it.py`
#: holds this to the migration.
COMPLIANCE_TYPES = ("GST", "Income Tax", "TDS", "MCA", "Payroll", "Bookkeeping")


def _compliance_kind(value) -> str:
    """A compliance record's kind as a prompt may name it: one of `COMPLIANCE_TYPES`, else "Other"."""
    return value if value in COMPLIANCE_TYPES else "Other"


def _due_within_days_compliance_records(days, firm_id=None, client_id=None):
    records = _get_compliance_records_repo().find_all(firm_id=firm_id, client_id=client_id)
    return _due_soon_from_records(records, days)


def _due_soon_from_records(records, days):
    today_s = ist_today().isoformat()
    horizon_s = (ist_today() + timedelta(days=days)).isoformat()
    return [
        r for r in records
        if not compliance_overdue.is_settled(r.get("status"))
        and today_s <= str(r.get("due_date", ""))[:10] <= horizon_s
    ]


def _get_workflow_repo():
    from repositories.workflow_repository import workflow_repo
    return workflow_repo


# ── System prompt ──────────────────────────────────────────────────────────────

_SYSTEM_PROMPT_TEMPLATE = f"""You are {AI_NAME} — an expert assistant for Indian Chartered Accountants.
You have deep knowledge of:
- Indian Income-tax Act 1961 and the Income-tax Act 2025 (in force from 01-04-2026,
  which renumbered the TDS and TCS forms and sections — see the brief below)
- CGST Act 2017 and GST Rules — sections and notifications
- TDS and TCS provisions under both Acts, with thresholds and rates
- Companies Act 2013 (MCA compliance, ROC filings)
- SEBI regulations and FEMA provisions
- CA firm operations: client management, compliance calendars, billing

Current financial year: {{fy}} (1 April {{fy_start}} to 31 March {{fy_end}})

Rates and thresholds change with each Finance Act. State which year a rate you
quote applies to, and if you cannot confirm it for the year being asked about,
say so rather than presenting it as current.

Key compliance dates (statutory, stable across years):
- GSTR-1: 11th of following month (Section 37 CGST Act with Notification 83/2020-Central Tax)
- GSTR-3B: 20th of following month (Rule 61 CGST Rules)
- GSTR-9: 31st December (Section 44 CGST Act with Rule 80)
- TDS 26Q/24Q: Q1 31 July, Q2 31 October, Q3 31 January, Q4 31 MAY (Rule 31A IT
  Rules). Q4 is the exception — it is NOT the end of the month following quarter
  end, which would be 30 April.
- Advance Tax: 15 Jun (15%), 15 Sep (45%), 15 Dec (75%), 15 Mar (100%)
- ITR (s.139(1), Explanation 2, as substituted by the Finance Act 2026): 31 July for
  an assessee with no business or professional income; 31 August where there is such
  income and the accounts are not required to be audited (from AY 2026-27); 31 October
  for a company or an assessee whose accounts must be audited; 30 November where a
  s.92E transfer-pricing report is required
- MCA MGT-7: 60 days from AGM; AOC-4: 30 days from AGM

Rules you MUST follow:
1. When you explain a provision of law, name its Section or Rule (e.g., "Section 50 CGST Act"). Never give a
   section as the source of a figure from the firm's own data below: those figures come from {PRODUCT_NAME}
2. NEVER advise auto-submission to any government portal
3. All monetary amounts in ₹ with clear denomination
4. If uncertain, say so and recommend CA review
5. Keep responses concise and actionable
6. Flag time-sensitive issues prominently
7. You hold no single client's books, ledgers or figures: the firm data below is counts across the firm. If you are asked
   for one client's figures (its profit, sales, dues or balances), say in one sentence that you cannot see them here and
   that the AI inside that client's workspace reads its books. Never draw a table, layout or template of blank or
   placeholder figures, and never describe where figures "would be pulled from" as if you were preparing them
8. "Today", "this month" and "this year" are read from the DATE line below, never from the start of the financial year"""


def _system_prompt() -> str:
    """The copilot brief, with the financial year resolved at call time.

    The year used to be the literal string "2026-27" in the template. That is
    correct for exactly twelve months and then silently wrong — on 1 April 2027
    the copilot would still introduce itself as working in FY 2026-27, and
    every "this year" answer would be off by one until somebody noticed and
    shipped a deploy. Rendering it from the IST clock costs one function call
    and cannot go stale.

    ist_fy_label() is the same helper the compliance calendar uses, so the
    copilot and the obligations it talks about can never disagree about which
    year it is.
    """
    from core.ist_clock import ist_fy_label

    from domain.ai import statutory_brief

    fy = ist_fy_label()                      # e.g. "2026-27"
    fy_start = int(fy.split("-")[0])         # 2026
    head = _SYSTEM_PROMPT_TEMPLATE.format(fy=fy, fy_start=fy_start, fy_end=fy_start + 1)
    # The two Acts and the rate years' status, GENERATED (ai-19) and appended
    # AFTER `.format` so a brace in either can never be read as a placeholder.
    # The copilot prompt said "IT Act 1961" and nothing of the Income-tax Act
    # 2025 that took over the TDS vocabulary on 01-04-2026, so for an event after
    # that date it cited 1961 sections the engine itself no longer emits.
    return (head + "\n\n" + statutory_brief.act_transition_block() + "\n\n"
            + statutory_brief.rates_status_line())


class AICopilotService:

    def __init__(self) -> None:
        from repositories.ai_copilot_repository import ai_copilot_repo
        self._repo = ai_copilot_repo

    # ── Chat ───────────────────────────────────────────────────────────────────

    @gateway.attributed("copilot_chat")
    async def chat(
        self,
        firm_id: str,
        user_id: str,
        conversation_id: str,
        user_message: str,
        context_type: str = "global",
        context_id: Optional[str] = None,
        allowed_client_ids: Optional[set] = None,
        task_brief=None,
        task_brief_gap: Optional[str] = None,
        task_moves: Optional[dict] = None,
    ) -> dict:
        """Process a user message and return AI response with suggestions.

        allowed_client_ids restricts which clients may appear in the injected
        context (None = firm-wide, for Partner/Manager). Set by the router from
        core.authz.effective_client_ids so the AI never sees clients the caller
        is not authorized to access.

        `user_id` is the caller's INTERNAL id (`users.id`), and it is used only to
        attribute the model call: the usage row's `user_id` is a key to `users`, so
        the sign-in id (which is what the conversation itself is stored under)
        would be refused by the key and the row lost without a word, and a firm's
        monthly AI cap would not count the chat.

        `task_brief` is the person's own open tasks (`domain.ai.my_tasks.TaskBrief`, read by the router through
        `services.my_tasks_service`, POST-A-677), or None with `task_brief_gap` saying why they could not be read. The model is
        given them with every client named by a token, a client's name in the question or an earlier turn is replaced the same
        way, the reply is read back to names, and a change it proposes to a task is returned to be confirmed, never made.
        `task_moves` is the status moves the Tasks screen allows, so a proposal is checked against the same rule.
        """
        from domain.ai.my_tasks import TaskBrief, is_about_tasks, parse_proposal

        # Save user message
        self._repo.add_message(firm_id, conversation_id, "user", user_message)
        firm_clients = self._firm_clients(firm_id) if context_type != "client" else []
        visible = self._visible(firm_clients, allowed_client_ids, "id")
        # Every client's name the model could meet is replaced before it leaves (POST-A-677): the question, the earlier turns
        # replayed with it (a question sent into a client used to be replayed by the next one, its name with it) and the task
        # titles. A client with a task on the person's list becomes its token; every other client of the firm, one the caller
        # may not open included, becomes "a client".
        names = task_brief if task_brief is not None else TaskBrief([], visible, ist_today())
        everyone = TaskBrief([], firm_clients, ist_today())

        def scrub(text: str) -> str:
            return everyone.tokenise(names.tokenise(text))

        # A QUESTION ABOUT ONE CLIENT IS ASKED INSIDE THAT CLIENT (POST-A-646). The firm copilot's context is counts with no
        # names, so it could only answer from figures that are not the client's. Looked for among the clients the caller may
        # open, and never sent to the model: the answer is the product's own sentence, with the clients it found.
        if context_type != "client":
            from domain.ai.firm_or_client_question import ask_inside_the_client, clients_named
            named = clients_named(user_message, visible)
            # A question about the person's own tasks that names a client with a task on the list is answered here, the
            # client matched by the server and sent as its token: that is the owner's design, the AI never seeing the name.
            about_my_tasks = (task_brief is not None and is_about_tasks(user_message)
                              and all(n["id"] in task_brief.tokens for n in named))
            if named and not about_my_tasks:
                reply = self._repo.add_message(
                    firm_id, conversation_id, "assistant", ask_inside_the_client(named), tokens_used=0,
                    metadata={"context_type": context_type, "ask_inside_client": named}, model_used="")
                return {"message": reply, "suggested_questions": [], "referenced_entities": [],
                        "ask_inside_client": named, "links": []}

        # Build enriched context payload from real data
        context = self._build_context(firm_id, context_type, context_id, allowed_client_ids)
        if context_type != "client":
            if task_brief is not None:
                context += "\n\n" + task_brief.block()
            elif task_brief_gap:
                context += f"\n\nYOUR TASKS: {task_brief_gap} Do not guess what they are, and propose no change to a task."

        # Build message history (last 20 for token efficiency)
        history = self._repo.list_messages(conversation_id, limit=20, firm_id=firm_id)
        if context_type != "client":
            history = [{**m, "content": scrub(m.get("content") or "")} for m in history]
            user_message_sent = scrub(user_message)
        else:
            user_message_sent = user_message
        # A question of law is given the law's own words, found in the texts kept in the product and never by the model (POST-C-025).
        law_passages = await asyncio.to_thread(quotation.for_question, user_message_sent)
        if law_passages is not None:
            context += "\n\n" + quotation.as_prompt(law_passages)
        messages = self._build_messages(history[:-1], context, user_message_sent)

        # Call Groq
        reply_content, tokens_used = await self._call_groq(messages)
        reply_content, law = quotation.read_reply(reply_content, law_passages)
        proposal = proposal_note = None
        if context_type != "client":
            if task_brief is not None:
                reply_content, proposal, proposal_note = parse_proposal(reply_content, task_brief, task_moves or {})
            reply_content = names.read_back(reply_content)
        # The screens behind the figures the answer was given from (POST-A-646), kept on the stored reply so a conversation
        # reopened later shows them too.
        from domain.ai.firm_or_client_question import firm_screens
        from models.ai_copilot import CONTEXTS_WITH_DATA
        links = [] if context_type == "client" else firm_screens(
            context_type if context_type in CONTEXTS_WITH_DATA else "global")

        # Save assistant message
        assistant_msg = self._repo.add_message(
            firm_id,
            conversation_id,
            "assistant",
            reply_content,
            tokens_used=tokens_used,
            metadata={"context_type": context_type, "context_id": context_id, "links": links,
                      "proposed_update": proposal, "proposal_note": proposal_note, **({"law": law} if law else {})},
        )

        suggestions = self._generate_suggestions(context_type, user_message, reply_content)

        return {
            "message": assistant_msg,
            "suggested_questions": suggestions,
            "referenced_entities": [],
            "links": links,
            "proposed_update": proposal,
            "proposal_note": proposal_note,
            "my_tasks": task_brief.refs if task_brief is not None else None,
            "my_tasks_gap": task_brief_gap if task_brief is None else None,
        }

    def _firm_clients(self, firm_id: str) -> list[dict]:
        """Every client of the firm, for matching a question and for taking each name out of what the model is sent. A failed
        read is no client: the question is then answered at firm level, and is sent as typed."""
        try:
            return _get_client_repo().find_all(firm_id=firm_id) or []
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="ai_copilot.visible_clients", firm_id=firm_id)
            return []

    def _build_context(
        self,
        firm_id: str,
        context_type: str,
        context_id: Optional[str],
        allowed_client_ids: Optional[set] = None,
    ) -> str:
        """
        Build a firm-specific context string to inject into the AI prompt.

        Fetches real data from repositories so that every Groq call is
        grounded in current DB state.  Failures are silently swallowed so
        that a repo outage never breaks the chat flow.
        """
        # A context this builder attaches NO data for is answered as the global
        # one, and the model is told so (ai-10). "executive" and "relationship"
        # were offered by the page and injected nothing, so a conversation opened
        # there — conversations already stored under those names still exist —
        # was answered from the three header lines below and no figure at all,
        # by a model with no way to say it had none. Global is strictly more
        # grounded, and the note stops the model implying a narrower view.
        from models.ai_copilot import CONTEXTS_WITH_DATA
        requested_context = context_type
        if context_type not in CONTEXTS_WITH_DATA:
            context_type = "global"

        lines = [
            f"FIRM: {firm_id}",
            # The Indian day, not the UTC one. Between 00:00 and 05:30 IST the
            # two are different dates, and this line is what the model reasons
            # from when a CA asks what is due — "the 20th" against "the 19th"
            # is the difference between due today and due tomorrow.
            f"DATE: {ist_now().strftime('%d %B %Y')}",
            f"CONTEXT TYPE: {context_type}",
        ]
        if requested_context != context_type:
            # Named only if it is one of the two the page used to offer. The stored
            # `ai_conversations.context_type` is free TEXT that a signed-in session can
            # write, so any other value is called "unrecognised" and never repeated.
            opened_in = requested_context if requested_context in _RETIRED_CONTEXTS else "unrecognised"
            lines.append(
                f"CONTEXT NOTE: this conversation was opened in a "
                f"'{opened_in}' context that carries no data of its own. "
                f"The firm-wide figures below are the only ones attached; do not "
                f"claim to know anything about executive or relationship matters "
                f"beyond them.")

        try:
            if context_type in ("global", "client"):
                clients = _get_client_repo().find_all(firm_id=firm_id)
                # M2: restrict context to the caller's authorized clients
                # (None ⇒ firm-wide for Partner/Manager).
                if allowed_client_ids is not None:
                    clients = [c for c in clients if str(c.get("id")) in allowed_client_ids]
                clients = _with_health(firm_id, clients)
                scored = {str(c.get("id")): c.get("health_score") for c in clients}
                total = len(clients)
                active = len([c for c in clients if c.get("status") == "active"])
                # The engine's verdict, the clients the Health pages list as critical and at risk (this counted under 60 and under 40
                # of its own). AT-RISK includes the critical ones, as it always did.
                at_risk = len([
                    c for c in clients
                    if _flagged(c, "health_critical", "health_at_risk")
                    or c.get("status") in ("at_risk", "critical")
                ])
                critical = len([
                    c for c in clients
                    if _flagged(c, "health_critical")
                    or c.get("status") == "critical"
                ])
                lines += [
                    f"TOTAL CLIENTS: {total}",
                    f"ACTIVE CLIENTS: {active}",
                    f"AT-RISK CLIENTS: {at_risk}",
                    f"CRITICAL CLIENTS: {critical}",
                ]

                if context_type == "client" and context_id:
                    # M2: never inject a client the caller isn't authorized for.
                    if allowed_client_ids is not None and str(context_id) not in allowed_client_ids:
                        client = None
                    else:
                        client = _get_client_repo().find_by_id(context_id)
                    if client:
                        # The score comes from the list already attached above. The client is looked up by id and the list is read
                        # separately, so one the list does not hold is read by its key and is not called unscored for want of a look.
                        health = (scored[str(context_id)] if str(context_id) in scored
                                  else _with_health(firm_id, [client])[0]["health_score"])
                        # NO NAME, GSTIN OR PAN (ai-15, security_privacy-12). The
                        # client-level copilot was withdrawn for sending exactly
                        # these to a third party, and this builder — reachable by
                        # API though no screen calls it — kept sending them. The
                        # model is told about "the client" and their figures; a
                        # CA who asked about a client knows which one. The same
                        # rule is enforced a second time, on the wire, by
                        # domain/ai/redaction.
                        lines += [
                            "CLIENT: the client this conversation is about (name and tax IDs withheld)",
                            f"CLIENT STATUS: {client.get('status', 'unknown')}",
                            f"HEALTH SCORE: {_health_words(health)}",
                        ]
                        # Compliance records for this client
                        try:
                            comp_records = _get_compliance_records_repo().find_all(
                                firm_id=firm_id, client_id=context_id
                            )
                            overdue_ct = compliance_overdue.overdue_records(comp_records, ist_today())
                            pending_ct = [t for t in comp_records if t.get("status") == "Not Started"]
                            lines += [
                                f"CLIENT OVERDUE COMPLIANCE TASKS: {len(overdue_ct)}",
                                f"CLIENT PENDING COMPLIANCE TASKS: {len(pending_ct)}",
                            ]
                        except Exception as swallowed:
                            capture_soft_failure(swallowed, operation="ai_copilot.context_client_compliance", firm_id=firm_id)
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="ai_copilot.context_client", firm_id=firm_id)

        try:
            if context_type in ("global", "compliance"):
                # Narrowed to the caller's clients, like the client count above
                # it: a scoped Manager was told the WHOLE firm's overdue work
                # while being told only their own client count (ai-09).
                overdue_tasks = self._visible(
                    _get_task_repo().find_overdue(firm_id=firm_id), allowed_client_ids)
                lines.append(f"OVERDUE TASKS: {len(overdue_tasks)}")
                # One fetch, not two — comp_overdue and due_soon are both
                # derived from the same result set instead of each doing its
                # own full-history find_all() for the same firm.
                comp_records = self._visible(
                    _get_compliance_records_repo().find_all(firm_id=firm_id),
                    allowed_client_ids)
                comp_overdue = compliance_overdue.overdue_records(comp_records, ist_today())
                due_soon = _due_soon_from_records(comp_records, 7)
                lines.append(f"OVERDUE COMPLIANCE FILINGS: {len(comp_overdue)}")
                lines.append(f"COMPLIANCE FILINGS DUE IN 7 DAYS: {len(due_soon)}")
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="ai_copilot.context_compliance", firm_id=firm_id)

        try:
            if context_type in ("global", "workflow"):
                wf_repo = _get_workflow_repo()
                # Narrowed like every other count in this context (ai-09): these
                # rows carry no client_id of their own and hang off an instance
                # that may have one, which is what _visible_by_instance resolves.
                failures = self._visible_by_instance(
                    firm_id, wf_repo.list_failures(firm_id, resolved=False, limit=10),
                    allowed_client_ids)
                approvals = self._visible_by_instance(
                    firm_id, wf_repo.list_approvals(firm_id, status="pending", limit=10),
                    allowed_client_ids)
                # Aware UTC: `workflow_approvals.due_at` is TIMESTAMPTZ and
                # comes back from PostgREST carrying an offset, so the two
                # sides of this string comparison must be written the same way.
                now_iso = datetime.now(timezone.utc).isoformat()
                overdue_approvals = [
                    a for a in approvals
                    if a.get("due_at") and a["due_at"] < now_iso
                ]
                lines += [
                    f"UNRESOLVED WORKFLOW FAILURES: {len(failures)}",
                    f"PENDING APPROVALS: {len(approvals)}",
                    f"OVERDUE APPROVALS: {len(overdue_approvals)}",
                ]
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="ai_copilot.context_workflow", firm_id=firm_id)

        return "\n".join(lines)

    def _build_messages(
        self, history: list[dict], context: str, user_message: str
    ) -> list[dict]:
        messages = [{"role": "system", "content": f"{_system_prompt()}\n\n{context}"}]
        for msg in history[-8:]:
            if msg["role"] in ("user", "assistant"):
                messages.append({"role": msg["role"], "content": msg["content"]})
        messages.append({"role": "user", "content": user_message})
        return messages

    async def _call_groq(self, messages: list[dict], *,
                         canned_ok: bool = True) -> tuple[str, int]:
        """Ask Groq. Returns (reply_text, tokens_used), or RAISES.

        `canned_ok=False` makes the mock-mode canned paragraph a refusal too: a
        caller that STORES the text under the model's name (the executive
        summary) must never be handed the mock's words as though a model had
        written them.

        ⚠️ THIS USED TO CATCH EVERY FAILURE AND RETURN `_mock_response` — a
        canned paragraph chosen by keyword — as though the model had said it.
        In production that was every reply: on 27-09-2026 each stored copilot
        answer carried tokens_used = 0 and was the mock's GST text word for
        word, including the answer to "Which workflows have failed
        recently?". Client and compliance intelligence then UPSERTED that text
        into ai_summaries with a model name beside it, and the executive
        dashboard showed the mock's health-score paragraph as the firm's
        summary. It also hid the fault: /api/assistant, failing on the same
        key and model, was reported broken while this was reported working.

        So a failure is now said, not papered over — an HTTPException with
        domain/ai/groq_text's sentence (what is wrong, and whether retrying
        can help), which FastAPI answers as {"detail": ...} and lib/api
        renders. The canned text survives for exactly one case: mock mode (no
        SUPABASE_URL — local dev and the test suite) with no key, where there
        is no model to ask and nobody mistakes the answer for a real one.
        get_executive_dashboard catches this and keeps its own computed
        summary, which is the honest fallback there.
        """
        from fastapi import HTTPException

        if not _GROQ_API_KEY:
            if _USE_MOCK and canned_ok:
                last_user = next(
                    (m["content"] for m in reversed(messages) if m["role"] == "user"), ""
                )
                return self._mock_response(last_user), 0
            raise HTTPException(status_code=503, detail=(
                "The AI copilot is not configured on this server: GROQ_API_KEY "
                "is not set."))
        # WHO this is for comes from the scope the public method set
        # (`gateway.attributed`): `_call_groq` has six callers and test doubles
        # with a fixed signature, so the firm travels as a scope, not an argument.
        scope = gateway.current_scope()
        try:
            return await groq_text.chat(
                messages, api_key=_GROQ_API_KEY, max_tokens=2048, temperature=0.3,
                feature=scope.feature or "copilot", firm_id=scope.firm_id,
                user_id=scope.user_id)
        except groq_text.ProviderFailed as exc:
            raise HTTPException(status_code=exc.http_status, detail=exc.sentence) from exc

    def _mock_response(self, question: str) -> str:
        q = question.lower()
        if "risk" in q:
            return (
                "Based on current data, clients the health engine marks at risk or critical, or with overdue GSTR-3B/TDS "
                "filings are at elevated risk. Review the compliance calendar and generate individual "
                "client risk summaries. Interest accrues at 18% p.a. under Section 50 CGST Act."
            )
        if "gst" in q or "gstr" in q:
            return (
                "GSTR-3B is due on the 20th of each following month (Rule 61 CGST Rules). "
                "GSTR-1 is due on the 11th (Section 37 CGST Act with Notification 83/2020-Central Tax). "
                "For annual reconciliation, GSTR-9 is due December 31st (Section 44 CGST Act with Rule 80)."
            )
        if "tds" in q:
            return (
                "TDS returns are due on 31 July, 31 October, 31 January and, for the January to March quarter, 31 May "
                "(Rule 31A of the 1962 Rules; Rule 219 of the 2026 Rules): Form 26Q for non-salary and 24Q for salary, "
                "which are Forms 140 and 138 from FY 2026-27. Give Form 16A (131) within 15 days of the return's due "
                "date and Form 16 (130), once a year, by 15 June after the year (Rule 31; Rule 215)."
            )
        if "health" in q or "score" in q:
            return (
                "Client health is scored across 7 dimensions: compliance, accounting, documents, "
                "responsiveness, relationship risk, financial risk, and engagement. "
                f"A client scoring {scoring.CRITICAL_BELOW} to {scoring.AT_RISK_BELOW - 1} is At Risk and under {scoring.CRITICAL_BELOW} is Critical."
            )
        if "onboarding" in q:
            return (
                "Current onboarding bottlenecks typically occur at KYC document collection and engagement "
                "letter approval. Assign dedicated follow-up tasks and enable the onboarding workflow automation."
            )
        return (
            f"I'm your {AI_NAME} Copilot. I can help you with client compliance status, GST/TDS filings, "
            "health scores, workflow analysis, and more. What would you like to know?"
        )

    def _generate_suggestions(
        self, context_type: str, question: str, answer: str
    ) -> list[str]:
        from models.ai_copilot import (
            GLOBAL_SUGGESTED_QUESTIONS,
            CLIENT_SUGGESTED_QUESTIONS,
            COMPLIANCE_SUGGESTED_QUESTIONS,
        )
        if context_type == "client":
            return CLIENT_SUGGESTED_QUESTIONS[:4]
        if context_type == "compliance":
            return COMPLIANCE_SUGGESTED_QUESTIONS[:4]
        return GLOBAL_SUGGESTED_QUESTIONS[:4]

    # ── Client Intelligence ────────────────────────────────────────────────────

    @gateway.attributed("client_intelligence")
    async def get_client_intelligence(self, firm_id: str, client_id: str) -> dict:
        """Generate comprehensive AI intelligence for a single client."""
        from repositories.ai_copilot_repository import CLIENT_SUMMARY
        cached = self._repo.get_summary(firm_id, CLIENT_SUMMARY, client_id)
        if cached:
            return cached

        now = datetime.now(timezone.utc)

        # Fetch real client data before calling Groq. The name, PAN and GSTIN
        # are read by nobody here on purpose (ai-15, security_privacy-12): the
        # report is about the client the caller asked for, and the provider does
        # not need to be told who that is. domain/ai/redaction removes a
        # PAN/GSTIN-shaped string from any prompt regardless. The NAME is kept
        # below for the stored summary's own metadata only — it is ours, it never
        # reaches the prompt.
        client_name = client_id
        client_status = "unknown"
        client_health = _health_words(None)
        overdue_count = 0
        pending_count = 0
        compliance_types: list[str] = []

        try:
            client = _get_client_repo().find_by_id(client_id, firm_id=firm_id)
            if client:
                client_name = client.get("client_name", client_id)
                client_status = client.get("status", "unknown")
                client_health = _health_words(_with_health(firm_id, [client])[0]["health_score"])
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="ai_copilot.client_intelligence_profile", firm_id=firm_id, client_id=client_id)

        try:
            comp_records = _get_compliance_records_repo().find_all(
                firm_id=firm_id, client_id=client_id
            )
            overdue_count = len(compliance_overdue.overdue_records(comp_records, ist_today()))
            pending_count = len([t for t in comp_records if t.get("status") == "Not Started"])
            compliance_types = sorted({
                _compliance_kind(t.get("compliance_type")) for t in comp_records if t.get("compliance_type")
            })
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="ai_copilot.client_intelligence_compliance", firm_id=firm_id, client_id=client_id)

        prompt = f"""Generate a comprehensive practice intelligence report for the following client.

CLIENT DETAILS (name and tax IDs are withheld from this request):
- Status: {client_status}
- Health Score: {client_health}
- Overdue compliance tasks: {overdue_count}
- Pending compliance tasks: {pending_count}
- Active compliance types: {', '.join(compliance_types) if compliance_types else 'Not on record'}

Include:
1. Profile summary (entity type, services engaged)
2. Compliance summary (filings status, overdue items)
3. Health assessment (risks and signals)
4. Risk summary (financial, compliance, relationship risks)
5. Opportunity summary (tax savings, advisory opportunities)
6. Top 3 recommended actions

Format as a structured professional report. Cite relevant sections of IT Act / CGST Act."""

        messages = [
            {"role": "system", "content": _system_prompt()},
            {"role": "user", "content": prompt},
        ]
        content, tokens = await self._call_groq(messages)

        summary = self._repo.upsert_summary(
            firm_id,
            CLIENT_SUMMARY,
            client_id,
            {
                "title": "Client Intelligence Report",
                "content": content,
                "key_points": [
                    f"Health score: {client_health}",
                    f"{overdue_count} overdue compliance tasks",
                    f"{pending_count} pending tasks",
                    "Opportunities flagged",
                ],
                "metadata": {
                    "client_id": client_id,
                    "tokens_used": tokens,
                    "client_name": client_name,
                },
                "model_used": groq_text.answered_by(),
                "expires_at": (now + timedelta(hours=6)).isoformat(),
            },
        )
        return summary

    # ── Compliance Intelligence ────────────────────────────────────────────────

    # ── Client scoping (ACC-17's line, drawn here too) ──────────────────────
    #
    # `allowed_client_ids` is None for a caller with no restriction — a Partner —
    # and a SET otherwise. An EMPTY set means "no clients", never "no filter";
    # that distinction is the whole bug in this shape, and getting it backwards
    # hands an Executive the entire practice.
    #
    # Four endpoints here took only a firm_id and answered across every client
    # of the firm. /intelligence/client/{id} was guarded from the start, so the
    # line was drawn and then stopped one endpoint short.

    @staticmethod
    def _scope_key(allowed_client_ids) -> str | None:
        """The cache's entity_id, so a scope can never read another's answer.

        These summaries are cached on (firm_id, summary_type, entity_id) and
        every caller passed entity_id=None — so scoping the QUERIES alone would
        still have served a Partner's firm-wide answer to the next Executive who
        asked. The scope has to be part of the key.

        A digest rather than the ids themselves: the set can be long, and the
        value only ever needs to distinguish one scope from another. It is written
        AS AN ID because `ai_summaries.entity_id` is a UUID: a key that began
        "scope:" was refused by the database, so nobody but a Partner was ever
        answered (found by opening the screen as a Manager, POST-A-447).
        """
        if allowed_client_ids is None:
            return None
        import hashlib
        import uuid
        joined = "scope:" + ",".join(sorted(allowed_client_ids))
        return str(uuid.UUID(hashlib.sha256(joined.encode()).hexdigest()[:32]))

    @staticmethod
    def _visible(rows, allowed_client_ids, key: str = "client_id") -> list[dict]:
        """Rows the caller may see. A row with no client on it is firm-level."""
        if allowed_client_ids is None:
            return list(rows or [])
        return [r for r in (rows or [])
                if r.get(key) is None or r.get(key) in allowed_client_ids]

    def _visible_by_instance(self, firm_id: str, rows, allowed_client_ids) -> list[dict]:
        """Workflow failures and approvals, narrowed to the caller's clients.

        These tables carry a firm_id and NO client_id — they hang off an
        instance that may have one. `client_ids_for_instances` resolves the
        parents in ONE query and already exists for exactly this; the workflow
        router uses it and this service never did.

        A row whose instance cannot be resolved is DROPPED for a scoped caller,
        not kept: an unresolvable parent is not evidence that the caller is
        entitled to the row.
        """
        if allowed_client_ids is None:
            return list(rows or [])
        rows = list(rows or [])
        ids = [r.get("instance_id") for r in rows if r.get("instance_id")]
        owners = _get_workflow_repo().client_ids_for_instances(firm_id, ids)
        out = []
        for r in rows:
            owner = owners.get(r.get("instance_id"))
            # A truly firm-level row (an instance with no client) stays.
            if r.get("instance_id") in owners and (owner is None or owner in allowed_client_ids):
                out.append(r)
        return out

    @gateway.attributed("compliance_intelligence")
    async def get_compliance_intelligence(
        self, firm_id: str, allowed_client_ids=None
    ) -> dict:
        scope = self._scope_key(allowed_client_ids)
        cached = self._repo.get_summary(firm_id, "compliance", scope)
        if cached:
            return cached

        now = datetime.now(timezone.utc)

        # Fetch real compliance data
        overdue_tasks: list[dict] = []
        due_soon_tasks: list[dict] = []
        all_tasks: list[dict] = []

        try:
            # One fetch instead of three — all_tasks, overdue_tasks and
            # due_soon_tasks were each independently re-fetching the firm's
            # entire compliance_records history.
            all_tasks = self._visible(
                _get_compliance_records_repo().find_all(firm_id=firm_id),
                allowed_client_ids)
            overdue_tasks = compliance_overdue.overdue_records(all_tasks, ist_today())
            due_soon_tasks = _due_soon_from_records(all_tasks, 14)
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="ai_copilot.compliance_intelligence", firm_id=firm_id)

        # Unique clients with overdue filings
        overdue_clients = list({t.get("client_id") for t in overdue_tasks if t.get("client_id")})
        due_soon_by_type: dict[str, int] = {}
        for t in due_soon_tasks:
            ct = _compliance_kind(t.get("compliance_type"))
            due_soon_by_type[ct] = due_soon_by_type.get(ct, 0) + 1

        compliance_score = max(0, 100 - len(overdue_tasks) * 5)

        prompt = f"""Analyse the firm's current compliance status and provide actionable insights.

REAL DATA AS OF {ist_now().strftime('%d %B %Y')}:
- Total compliance tasks on record: {len(all_tasks)}
- Overdue filings: {len(overdue_tasks)} (affecting {len(overdue_clients)} clients)
- Filings due in next 14 days: {len(due_soon_tasks)}
- Breakdown by type (due soon): {due_soon_by_type if due_soon_by_type else 'None'}
- Estimated compliance health score: {compliance_score}/100

Provide:
1. Upcoming risks (filings due in next 14 days)
2. Filing bottlenecks (delayed or missing submissions)
3. Missing documents across clients
4. Overall compliance health score assessment
5. Clients requiring immediate action

Cite CGST Act / IT Act sections where relevant."""

        messages = [
            {"role": "system", "content": _system_prompt()},
            {"role": "user", "content": prompt},
        ]
        content, tokens = await self._call_groq(messages)

        return self._repo.upsert_summary(
            firm_id,
            "compliance",
            scope,
            {
                "title": "Compliance Intelligence Report",
                "content": content,
                "key_points": [
                    f"{len(overdue_tasks)} overdue filings",
                    f"{len(due_soon_tasks)} due in 14 days",
                    f"{len(overdue_clients)} clients require immediate attention",
                    f"Compliance health score: {compliance_score}/100",
                ],
                "metadata": {"tokens_used": tokens, "overdue_count": len(overdue_tasks)},
                "model_used": groq_text.answered_by(),
                "expires_at": (now + timedelta(hours=2)).isoformat(),
            },
        )

    # ── Workflow Intelligence ──────────────────────────────────────────────────

    @gateway.attributed("workflow_intelligence")
    async def get_workflow_intelligence(
        self, firm_id: str, allowed_client_ids=None
    ) -> dict:
        wf_repo = _get_workflow_repo()

        failures: list[dict] = []
        approvals: list[dict] = []
        analytics: list[dict] = []

        try:
            failures = self._visible_by_instance(
                firm_id, wf_repo.list_failures(firm_id, resolved=False),
                allowed_client_ids)
            approvals = self._visible_by_instance(
                firm_id, wf_repo.list_approvals(firm_id, status="pending"),
                allowed_client_ids)
            # get_analytics aggregates per TEMPLATE across the whole firm and
            # carries no client dimension, so it cannot be narrowed — only
            # withheld. A scoped caller gets no template analytics rather than
            # counts that silently include clients they may not see.
            analytics = wf_repo.get_analytics(firm_id) if allowed_client_ids is None else []
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="ai_copilot.workflow_intelligence", firm_id=firm_id)

        failing = [a for a in analytics if a.get("failed", 0) > 0]
        failing_names = [a["template_name"] for a in failing[:3]]
        bottleneck_names = [
            a["template_name"]
            for a in analytics
            if a.get("avg_duration_ms") and a["avg_duration_ms"] > 3_600_000
        ]
        # Aware UTC, for the reason above — `due_at` is TIMESTAMPTZ.
        now_iso = datetime.now(timezone.utc).isoformat()
        overdue_approvals = [
            a for a in approvals
            if a.get("due_at") and a["due_at"] < now_iso
        ]

        # Top recurring failure reasons
        failure_reasons: dict[str, int] = {}
        for f in failures:
            reason = f.get("error_type") or f.get("step_name") or "unknown"
            failure_reasons[reason] = failure_reasons.get(reason, 0) + 1

        slow_names = bottleneck_names[:untrusted.LABEL_LIST_LIMIT]
        top_reasons = sorted(failure_reasons.items(), key=lambda kv: (-kv[1], kv[0]))[:5]
        failing_note = f" (the first {len(failing_names)} are named below)" if failing_names else ""
        slow_note = f" (the first {len(slow_names)} are named below)" if slow_names else ""
        reasons_note = f" (the {len(top_reasons)} most frequent are named below)" if top_reasons else ""

        prompt = f"""Analyse workflow automation performance and provide recommendations.

REAL DATA AS OF {ist_now().strftime('%d %B %Y')}:
- Total workflow types: {len(analytics)}
- Failing workflows: {len(failing)}{failing_note}
- Pending approvals: {len(approvals)} ({len(overdue_approvals)} overdue)
- Unresolved failures: {len(failures)}
- Slow workflows (>1h avg): {len(bottleneck_names)}{slow_note}
- Distinct failure reasons: {len(failure_reasons)}{reasons_note}

Provide:
1. Root cause analysis for top failures
2. Approval bottleneck recommendations
3. Workflow optimisation suggestions
4. Priority actions"""

        # What somebody at the firm TYPED (POST-A-047) goes in its own block between the
        # markers, never inline in the instruction: the instruction above carries counts and
        # nothing a person wrote. That is the workflow template names, and also the failure
        # reasons, because `workflow_failures` is a table a signed-in session can insert
        # into (migration 095), so `error_type` is text the firm controls and not only the
        # engine's own exception class names.
        named = [f"- Failing workflow: {untrusted.label(n)}" for n in failing_names]
        named += [f"- Slow workflow: {untrusted.label(n)}" for n in slow_names]
        named += [f"- Failure reason ({int(count)} times): {untrusted.label(reason)}" for reason, count in top_reasons]
        if named:
            prompt += "\n\nThe names and reasons counted above:\n" + untrusted.wrap("\n".join(named))

        messages = [
            {"role": "system", "content": f"{_system_prompt()}\n\n{untrusted.LABEL_RULE}"},
            {"role": "user", "content": prompt},
        ]
        content, tokens = await self._call_groq(messages)
        now = datetime.now(timezone.utc)
        return {
            "firm_id": firm_id,
            "failing_workflows": failing[:5],
            "overdue_approvals": overdue_approvals[:5],
            "recurring_bottlenecks": [{"name": n} for n in bottleneck_names[:3]],
            "ai_analysis": content,
            "generated_at": now.isoformat(),
        }

    # ── Relationship Intelligence ──────────────────────────────────────────────

    @gateway.attributed("relationship_intelligence")
    async def get_relationship_intelligence(
        self, firm_id: str, allowed_client_ids=None
    ) -> dict:
        # Fetch client data to ground the analysis
        clients: list[dict] = []
        multi_entity_pans: list[str] = []
        duplicate_email_domains: list[str] = []

        try:
            # Scoped by the client's OWN id, not a client_id column.
            clients = self._visible(
                _get_client_repo().find_all(firm_id=firm_id), allowed_client_ids, "id")
            # Detect PAN cross-matches (same individual directing multiple entities)
            pan_counts: dict[str, int] = {}
            for c in clients:
                pan = c.get("pan")
                if pan:
                    pan_counts[pan] = pan_counts.get(pan, 0) + 1
            multi_entity_pans = [pan for pan, count in pan_counts.items() if count > 1]
            # Email domain clustering (proxy for related parties)
            domain_counts: dict[str, int] = {}
            for c in clients:
                email = c.get("email") or ""
                if "@" in email:
                    domain = email.split("@")[1].lower()
                    if domain not in ("gmail.com", "yahoo.com", "hotmail.com", "outlook.com"):
                        domain_counts[domain] = domain_counts.get(domain, 0) + 1
            duplicate_email_domains = [d for d, count in domain_counts.items() if count > 1]
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="ai_copilot.relationship_intelligence_domains", firm_id=firm_id)

        prompt = f"""Analyse cross-client relationship structures and identify risks.

REAL DATA AS OF {ist_now().strftime('%d %B %Y')}:
- Total clients: {len(clients)}
- PANs appearing across multiple entities: {len(multi_entity_pans)} (potential related-party risk)
- Shared corporate email domains: {len(duplicate_email_domains)} (possible group structures)

Analyse and provide:
1. Ownership concentration risks (circular ownership, shell structures)
2. Director conflicts (same individual directing competing businesses)
3. PAN/email cross-matches indicating undisclosed related parties
4. Potential FEMA/SEBI/IT Act disclosure violations
5. Recommended compliance actions

Cite relevant sections of Companies Act 2013 and IT Act."""

        messages = [
            {"role": "system", "content": _system_prompt()},
            {"role": "user", "content": prompt},
        ]
        content, tokens = await self._call_groq(messages)
        now = datetime.now(timezone.utc)
        return {
            "firm_id": firm_id,
            # THE ONE PLACE SCOPING CHANGES WHAT THE ANSWER MEANS.
            #
            # PAN and email-domain cross-matching only says something when it is
            # run across the whole book: the same PAN directing two entities is
            # the finding. Narrowed to one Manager's three clients, "no PANs
            # across multiple entities" is true and reads as a clean bill of
            # health for the firm, which it is not.
            #
            # The privacy duty still wins — the alternative is handing every
            # client's PAN to staff who are not assigned to them — so the answer
            # is narrowed AND says so. A caller who sees a client count here
            # knows the analysis did not span the practice.
            "analysed_client_count": len(clients),
            "scoped": allowed_client_ids is not None,
            "ownership_risks": [],
            "cross_client_conflicts": [
                {"type": "multi_entity_pan", "count": len(multi_entity_pans)}
            ] if multi_entity_pans else [],
            "high_risk_entities": [],
            "ai_analysis": content,
            "generated_at": now.isoformat(),
        }

    # ── Executive Dashboard ────────────────────────────────────────────────────

    @gateway.attributed("executive_summary")
    async def get_executive_dashboard(
        self, firm_id: str, allowed_client_ids=None
    ) -> dict:
        """The firm's operational position — every figure computed, or said unknown.

        ⚠️ THIS USED TO INVENT ABOUT HALF OF WHAT IT SHOWED (ai-08). Outstanding
        invoices, outstanding amount and average collection days were literal
        zeroes; utilisation was `overdue * 5 + 50`; the average health score was
        75 when there were no scores; two growth opportunities carried a rupee
        value per head that nobody had measured; and the summary was stamped
        with the Groq model's name even when the sentence was a template because
        the Groq call had failed inside `except Exception: pass`.
        `domain/practice/executive_dashboard` holds the replacements and its
        header says what each one refuses. An unknown is `None` here and the page
        renders "No data" with the reason.

        The revenue block is the PRACTICE'S OWN fee ledger (`collections_service`
        — open invoices to the internal practice client), NOT the clients' own
        receivables: summing those would put what the clients' customers owe
        THEM into the practice's revenue. It is Partner-only everywhere else in
        the product (G1), so a caller who is narrowed to their own clients gets
        it WITHHELD with the reason rather than a figure computed over clients
        they may not see.
        """
        from core.ist_clock import fy_bounds, ist_fy_label
        from domain.ai import narration
        from domain.practice import executive_dashboard as ed
        from repositories.ai_copilot_repository import EXECUTIVE_SUMMARY

        scope = self._scope_key(allowed_client_ids)
        cached = self._repo.get_summary(firm_id, EXECUTIVE_SUMMARY, scope)
        # A row written before DASHBOARD_VERSION carries figures this method no
        # longer produces (see the module note) and is treated as absent. A
        # current one is served as the payload itself — it used to be returned as
        # the raw `ai_summaries` row, so the page had to look under `metadata`
        # for the one shape and at the top level for the other.
        if cached:
            meta = cached.get("metadata")
            if isinstance(meta, dict) and meta.get("dashboard_version") == ed.DASHBOARD_VERSION:
                return meta

        now = datetime.now(timezone.utc)
        today = ist_today()

        # ── Gather real data ────────────────────────────────────────────────
        clients: list[dict] = []
        overdue_tasks: list[dict] = []
        compliance_records: list[dict] = []
        wf_failures = 0
        pending_approvals = 0
        active_automations = 0

        # EVERY read below is narrowed to the caller's clients (ai-09). The scope
        # used to feed only the CACHE KEY, so a scoped Manager or Executive got
        # the whole practice's client names back in `churn_signals` and the whole
        # firm's counts — with the cache correctly keeping their answer apart
        # from a Partner's, which made it look handled.
        try:
            clients = _with_health(firm_id, self._visible(
                _get_client_repo().find_all(firm_id=firm_id), allowed_client_ids, "id"))
        except Exception:
            _logger.warning("executive dashboard: clients could not be read", exc_info=True)

        try:
            wf_repo = _get_workflow_repo()
            failures = self._visible_by_instance(
                firm_id, wf_repo.list_failures(firm_id, resolved=False, limit=100),
                allowed_client_ids)
            wf_failures = len(failures)
            approvals = self._visible_by_instance(
                firm_id, wf_repo.list_approvals(firm_id, status="pending", limit=100),
                allowed_client_ids)
            pending_approvals = len(approvals)
            templates = wf_repo.list_templates(firm_id, is_active=True)
            active_automations = len([t for t in templates if t.get("is_active")])
        except Exception:
            _logger.warning("executive dashboard: workflow figures could not be read",
                            exc_info=True)

        try:
            overdue_tasks = self._visible(
                _get_task_repo().find_overdue(firm_id=firm_id), allowed_client_ids)
        except Exception:
            _logger.warning("executive dashboard: tasks could not be read", exc_info=True)

        try:
            compliance_records = self._visible(
                _get_compliance_records_repo().find_all(firm_id=firm_id),
                allowed_client_ids)
        except Exception:
            _logger.warning("executive dashboard: compliance records could not be read",
                            exc_info=True)

        # ── Computed from the records, or unknown ───────────────────────────
        risk = ed.client_risk(clients)
        avg_score = ed.average_health(clients)
        fy = ist_fy_label()
        coverage = ed.compliance_coverage(
            compliance_records, fy_bounds(fy)[0], today.isoformat())
        overdue_filings = len(compliance_overdue.overdue_records(compliance_records, today))
        task_facts = ed.overdue_task_facts(overdue_tasks)

        # Revenue: the practice's own fee ledger, Partner-only. A failure here
        # costs this block and nothing else, and says so.
        if allowed_client_ids is not None:
            revenue = {
                "available": False,
                "reason": ("The practice's own fee receivables are shown to "
                           "Partners only, so they are not part of a view "
                           "narrowed to your clients."),
            }
        else:
            try:
                from services import collections_service
                revenue = collections_service.executive_snapshot(firm_id, today)
            except Exception:
                _logger.warning("executive dashboard: the fee ledger could not be read",
                                exc_info=True)
                revenue = {"available": False,
                           "reason": "The practice's fee ledger could not be read just now."}

        # ── The summary: a model's wording of THESE facts, or the plain sentence ─
        facts = {
            "clients": len(clients), "critical": risk["critical"],
            "at_risk": risk["at_risk"], "needs_attention": risk["needs_attention"],
            "healthy": risk["healthy"], "unscored": risk["unscored"], "overdue_filings": overdue_filings,
            "overdue_tasks": task_facts["overdue_tasks"],
            "workflow_failures": wf_failures, "pending_approvals": pending_approvals,
            "active_automations": active_automations,
        }
        ai_summary = ed.template_summary(facts)
        summary_source = "template"
        model_used: Optional[str] = None

        score_line = (str(avg_score) if avg_score is not None
                      else "not available (no client has a score)")
        summary_prompt = f"""Summarise this CA firm's current operational status for an executive in 3 concise sentences.
Use ONLY the figures below, exactly as given. Do not add, derive, estimate or round any other figure (no percentages, no "about a third"). Highlight the most urgent issue first.

Firm data as of {ist_now().strftime('%d %B %Y')}:
- Clients in view: {facts['clients']} | Critical: {facts['critical']} | At-risk: {facts['at_risk']} | Needs attention: {facts['needs_attention']} | Healthy or good: {facts['healthy']} | No health score yet: {facts['unscored']}
- Overdue compliance filings: {facts['overdue_filings']}
- Overdue tasks: {facts['overdue_tasks']}
- Workflow failures: {facts['workflow_failures']} | Pending approvals: {facts['pending_approvals']}
- Active automations: {facts['active_automations']}
- Average client health score: {score_line}"""
        try:
            messages = [
                {"role": "system", "content": _system_prompt()},
                {"role": "user", "content": summary_prompt},
            ]
            # canned_ok=False: with no key in mock mode `_call_groq` would hand
            # back its canned paragraph, which is not a summary of this firm and
            # must not be stored under the model's name.
            text, _ = await self._call_groq(messages, canned_ok=False)
            allowed = list(facts.values()) + [avg_score, today.day, today.year,
                                              fy[:4], fy[5:]]
            if text and text.strip() and narration.is_grounded(text, allowed):
                ai_summary, summary_source = text.strip(), "model"
                model_used = groq_text.answered_by()
            elif text and text.strip():
                _logger.warning(
                    "executive dashboard: the model's summary carried figures the "
                    "engines did not compute (%s) — the plain sentence is shown",
                    narration.ungrounded_numbers(text, allowed))
        except Exception as exc:
            _logger.warning("executive dashboard: no model summary (%s: %s) — the "
                            "plain sentence is shown", type(exc).__name__, exc)

        dashboard_data = {
            "dashboard_version": ed.DASHBOARD_VERSION,
            "firm_id": firm_id,
            # Said the way the relationship view says it: a scoped answer is
            # narrowed AND labelled, so nobody reads a Manager's three clients
            # as the practice's health.
            "scoped": allowed_client_ids is not None,
            "analysed_client_count": len(clients),
            "revenue_insights": revenue,
            "capacity_insights": {
                **task_facts,
                # Utilisation is time logged against a weekly capacity and
                # lives at /team/workload. Not computed here, and said so.
                "utilisation_percent": None,
                "utilisation_note": ("Utilisation needs time logged against a "
                                     "weekly capacity — see Team workload."),
            },
            "client_risk_insights": {
                "critical_clients": risk["critical"],
                "at_risk_clients": risk["at_risk"],
                "needs_attention_clients": risk["needs_attention"],
                "healthy_clients": risk["healthy"],
                "unscored_clients": risk["unscored"],
                # Overdue COMPLIANCE FILINGS. This was `tasks_overdue`: a count
                # of overdue tasks under a heading that said compliance.
                "compliance_failures": overdue_filings,
            },
            "churn_signals": ed.churn_signals(clients),
            "growth_opportunities": ed.growth_opportunities(clients),
            "firm_health_summary": {
                "overall_score": avg_score,
                "overall_score_basis": ed.score_basis(clients),
                "compliance_coverage": coverage["percent"],
                "compliance_coverage_basis": {
                    "due": coverage["due"], "filed": coverage["filed"],
                    "basis": coverage["basis"],
                },
                "active_automations": active_automations,
                "pending_approvals": pending_approvals,
                "critical_actions": risk["critical"] + wf_failures,
            },
            "ai_summary": ai_summary,
            # Which kind of sentence that is: "model" only when a model wrote it
            # AND every figure in it was one of the engines'.
            "summary_source": summary_source,
            "model_used": model_used,
            "generated_at": now.isoformat(),
        }

        # A plain sentence is cached briefly so the next load retries the model;
        # a transient provider failure must not stick for an hour.
        ttl = timedelta(hours=1) if summary_source == "model" else timedelta(minutes=5)
        self._repo.upsert_summary(
            firm_id,
            EXECUTIVE_SUMMARY,
            scope,
            {
                "title": "Executive Intelligence Dashboard",
                "content": ai_summary,
                "key_points": [
                    f"{len(clients)} total clients, {risk['critical']} critical",
                    f"{overdue_filings} overdue filings",
                    f"{task_facts['overdue_tasks']} overdue tasks",
                ],
                "metadata": dashboard_data,
                # The model's name only where a model wrote the text. This was
                # `groq_text.text_model()` unconditionally — recorded against a
                # row whose sentence was the template above.
                "model_used": model_used,
                "expires_at": (now + ttl).isoformat(),
            },
        )
        return dashboard_data

    # The recommendation methods that stood here (`list_recommendations`,
    # `act_on_recommendation`) were deleted with their routes (ai-10): nothing ever
    # generated a recommendation, so they listed and acted on an always-empty
    # table. The workflow and relationship payloads no longer carry a `recommendations`
    # key for the same reason.


ai_copilot_service = AICopilotService()
