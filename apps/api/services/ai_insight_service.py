"""
Insight generation — RULE-BASED, and labelled as such (ai-10).
Generates contextual insights from compliance records, tasks, documents, and risks.
Insight categories: compliance, accounting, document, risk, performance

NO MODEL READS ANY OF THIS. Every insight is a sentence assembled from a record
(an overdue filing, a deadline inside seven days, a low health score, an old open
document risk) with the figure interpolated — the screens say "rule-based" for
that reason, and they do not carry the AI label. If a model is ever asked to word
an insight, it goes through `domain/ai/narration` so it can add no figure of its
own.

Serves from /api/ai-insights (new router) — does not conflict with /api/insights.
"""
from datetime import datetime
from typing import Optional
from core.ist_clock import ist_today
from domain.practice.compliance_overdue import is_overdue, is_settled
from core.observability import capture_soft_failure

# The day is asked inside each function and never kept at module level: a module-level `today` is the day the server STARTED, for as long as it runs.


def generate_insights_for_client(client_id: str, firm_id: Optional[str] = None) -> list[dict]:
    """Analyze client records and generate insights, persisting via repo."""
    from repositories.ai_insights_repository import ai_insights_repo
    from services.compliance_record_service import compliance_record_service
    from repositories.client_repository import client_repo

    clients = client_repo.find_all(firm_id=firm_id)
    client_map = {c["id"]: c["client_name"] for c in clients}
    client_name = client_map.get(client_id, "Unknown Client")

    new_insights: list[dict] = []
    records = compliance_record_service.list_records(client_id=client_id, firm_id=firm_id)
    today = ist_today()

    # PRESSING GENERATE TWICE RAISES NOTHING THE SECOND TIME. Every insight below is written, and nothing used to ask whether the
    # client already had it, so each press added the same rows again. That was a nuisance while the overdue branch could not fire
    # (nothing writes the status it asked for); now that "overdue" is read from the date a client with thirty late obligations
    # would get thirty critical rows per press. An insight that is still OPEN or ACKNOWLEDGED for this client is already in front of
    # somebody; a DISMISSED one was put away on purpose and is raised again only if it is still true when somebody asks again.
    # THE TITLE ALONE IS NOT THE IDENTITY: the GSTR-1 and the TDS return of one month share a period label and so a title. What
    # tells two obligations apart is the start of the description (the kind, and for an overdue filing the whole sentence), and what
    # must NOT tell two presses apart is the part that changes by the day ("due in 3 day(s)"), so each caller passes the `stem` of
    # its description that identifies it.
    raised = [(i.get("title"), i.get("description") or "")
              for i in ai_insights_repo.find_all(firm_id=firm_id, client_id=client_id)
              if i.get("status") in ("open", "acknowledged")]

    def raise_once(row: dict, stem: str = "") -> None:
        if any(title == row["title"] and description.startswith(stem) for title, description in raised):
            return
        raised.append((row["title"], row["description"]))
        new_insights.append(ai_insights_repo.create({**row, "firm_id": firm_id}))

    for record in records:
        # Derived by date: nothing writes the stored word "Overdue" when a due date passes (domain/practice/compliance_overdue).
        if is_overdue(record, today):
            description = f"{record['compliance_type']} for {record['period_label']} is overdue. Penalties may apply."
            raise_once({
                "client_id": client_id,
                "client_name": client_name,
                "category": "compliance",
                "severity": "critical",
                "title": f"Overdue Filing: {record['period_label']}",
                "description": description,
                "recommendation": "File immediately to avoid further penalties.",
                "status": "open",
            }, stem=description)

        try:
            due = datetime.fromisoformat(record["due_date"]).date()
            # `today` is ist_today() read at CALL time (above), never the module-level constant. This
            # arithmetic decides both the `0 <= days_left <= 7` gate and the
            # figure written into the insight's own description, and the row is
            # PERSISTED by `ai_insights_repo.create` below — so against a date
            # frozen at deploy a record genuinely due in three days reported
            # "due in 13 day(s)" and fell outside the gate entirely, while one
            # due in a fortnight generated an "approaching" insight that was
            # not.
            days_left = (due - today).days
            if 0 <= days_left <= 7 and not is_settled(record["status"]):
                raise_once({
                    "client_id": client_id,
                    "client_name": client_name,
                    "category": "compliance",
                    "severity": "high",
                    "title": f"Deadline Approaching: {record['period_label']}",
                    "description": f"{record['compliance_type']} due in {days_left} day(s). Current status: {record['status']}.",
                    "recommendation": "Expedite filing process to avoid late fees.",
                    "status": "open",
                }, stem=f"{record['compliance_type']} due in ")
        except Exception as swallowed:
            capture_soft_failure(swallowed, operation="ai_insight.deadline_insight", firm_id=firm_id, client_id=client_id)

    health = compliance_record_service.get_client_health_score(client_id, firm_id=firm_id)
    if health["health_score"] < 50:
        raise_once({
            "client_id": client_id,
            "client_name": client_name,
            "category": "performance",
            "severity": "high",
            "title": "Low Health Score — Compliance Intervention Needed",
            "description": f"Health score {health['health_score']}/100. Multiple overdue items reducing score.",
            "recommendation": "Review and resolve overdue compliance records and pending tasks.",
            "status": "open",
        })

    return new_insights


def get_all_insights(
    firm_id: Optional[str] = None,
    client_id: Optional[str] = None,
    status: Optional[str] = None,
    category: Optional[str] = None,
) -> list[dict]:
    from repositories.ai_insights_repository import ai_insights_repo
    return ai_insights_repo.find_all(firm_id=firm_id, client_id=client_id, status=status, category=category)


def acknowledge_insight(insight_id: str, firm_id: Optional[str] = None) -> dict | None:
    from repositories.ai_insights_repository import ai_insights_repo
    return ai_insights_repo.update_status(insight_id, "acknowledged", firm_id=firm_id)


def dismiss_insight(insight_id: str, firm_id: Optional[str] = None) -> dict | None:
    from repositories.ai_insights_repository import ai_insights_repo
    return ai_insights_repo.update_status(insight_id, "dismissed", firm_id=firm_id)


