"""
Phase 1.3 Intelligence Layer.

Deterministic scoring engines built directly on the existing repositories —
no separate AI architecture. All numbers here are computed, not
hallucinated, so they are safe to surface in dashboards.

Engines:
  - Predictive compliance: per-client filing risk scores + missed-deadline
    prediction from overdue history and upcoming due dates
  - Relationship intelligence: client relationship / engagement health scoring
  - Recurring journals: how many monthly entries are missing in the current
    month, from what the nightly books check stored for each client
  - Proactive recommendations: rule-based compliance / client / operational
    recommendations

All monetary figures are integer paise.
"""
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Optional
from core import db_provider
from core.db_paging import fetch_all
from core.ist_clock import ist_now, ist_today
from core.observability import capture_soft_failure
from domain.money_sentence import rupee_whole_text
from domain.practice import nightly_results
from domain.practice.compliance_overdue import is_overdue, is_settled
from domain.practice.month_summary import month_words

logger = logging.getLogger("caflow.services")


# ── Predictive compliance ────────────────────────────────────────────────────

def compute_compliance_risk(
    firm_id: str, allowed_client_ids: Optional[set[str]] = None
) -> dict:
    """
    Per-client compliance risk scoring (0-100, higher = riskier).

    Score components:
      +25 per currently overdue compliance record (capped at 50)
      +10 per record due within 7 days (capped at 30)
      +20 if the client has any history of late filing
    """
    from repositories.client_repository import client_repo
    from repositories.compliance_records_repository import compliance_records_repo

    clients = client_repo.find_all(firm_id=firm_id)
    # M2: every row below NAMES its client (client_name + per-client risk
    # score), so a firm-wide read here hands an unassigned Executive the whole
    # client list. None = firm-wide role, nothing to narrow (the F2 convention).
    if allowed_client_ids is not None:
        clients = [c for c in clients if str(c.get("id")) in allowed_client_ids]
    records = compliance_records_repo.find_all(firm_id=firm_id)

    today = ist_today()
    week_ahead = today + timedelta(days=7)

    by_client: dict[str, list[dict]] = {}
    for r in records:
        cid = r.get("client_id")
        if cid:
            by_client.setdefault(cid, []).append(r)

    results = []
    for client in clients:
        cid = client["id"]
        crecords = by_client.get(cid, [])

        overdue = []
        due_soon = []
        late_history = 0
        for r in crecords:
            # The one rule (`domain/practice/compliance_overdue`): this reader used to carry its own settled words, "filed" and
            # "not_applicable", which is not a status of this table, so a Completed obligation with a past date counted as late
            # here and as settled everywhere else.
            settled = is_settled(r.get("status"))
            due_raw = r.get("due_date")
            due = None
            if due_raw:
                try:
                    due = date.fromisoformat(str(due_raw)[:10])
                except ValueError:
                    # due_date is a DATE column; unreadable text is no due date, so the row is not counted as due soon (overdue is asked of the row
                    # itself).
                    due = None
            if is_overdue(r, today):
                overdue.append(r)
            elif due and today <= due <= week_ahead and not settled:
                due_soon.append(r)
            # Late history: filed after the due date. The evidence is `filed_date`, the DATE the CA recorded the filing
            # on (`compliance_records` has no `filed_at`; this read used the wrong name for as long as the rule existed, so
            # the +20 below never applied to anyone, POST-A-261). It is a calendar date and not a stamp, so there is no
            # Indian-day conversion to make. A filed record with no `filed_date` is not counted: absent evidence is not
            # evidence of lateness.
            if settled and due and r.get("filed_date"):
                try:
                    filed = date.fromisoformat(str(r["filed_date"])[:10])
                    if filed > due:
                        late_history += 1
                except ValueError as unreadable:
                    # A filed date that does not read is not counted as late (absent evidence is not evidence), and is reported (POST-A-021).
                    capture_soft_failure(unreadable, operation="intelligence.filed_date_unreadable", record_id=r.get("id"))

        score = min(50, len(overdue) * 25) + min(30, len(due_soon) * 10)
        if late_history > 0:
            score += 20
        score = min(100, score)

        level = "low"
        if score >= 70:
            level = "critical"
        elif score >= 40:
            level = "high"
        elif score >= 20:
            level = "medium"

        predicted_misses = [
            {
                "record_id": r.get("id"),
                "compliance_type": r.get("compliance_type") or r.get("type"),
                "due_date": r.get("due_date"),
                "reason": "Client has overdue items and/or a history of late filing",
            }
            for r in due_soon
        ] if (overdue or late_history) else []

        results.append({
            "client_id": cid,
            "client_name": client.get("client_name"),
            "risk_score": score,
            "risk_level": level,
            "overdue_count": len(overdue),
            "due_soon_count": len(due_soon),
            "late_filing_history": late_history,
            "predicted_misses": predicted_misses,
        })

    results.sort(key=lambda r: r["risk_score"], reverse=True)
    return {
        "clients": results,
        "high_risk_count": sum(1 for r in results if r["risk_level"] in ("high", "critical")),
        "computed_at": ist_now().isoformat(),
    }


# ── Relationship intelligence ────────────────────────────────────────────────

def _relationship_rows(firm_id: str, allowed_client_ids: Optional[set[str]] = None) -> list[dict]:
    """
    Client relationship / engagement health scoring (0-100, higher = healthier), every figure included.

    Components:
      Task delivery (40): on-time vs overdue open tasks
      Payment behaviour (40): paid vs overdue invoices
      Engagement activity (20): recent task or invoice activity

    Private on purpose: what a caller is allowed to SEE of the fee figures is decided by the two public callers
    (`compute_relationship_health`, `compute_recommendations`), never here.
    """
    from repositories.client_repository import client_repo
    from repositories.task_repository import task_repo
    from repositories.invoice_repository import invoice_repo

    clients = client_repo.find_all(firm_id=firm_id)
    # M2: same shape as compute_compliance_risk — each row names its client.
    if allowed_client_ids is not None:
        clients = [c for c in clients if str(c.get("id")) in allowed_client_ids]
    tasks = task_repo.find_all(firm_id=firm_id)
    invoices = invoice_repo.find_for_health(firm_id)

    today = ist_today().isoformat()
    ninety_days_ago = (ist_today() - timedelta(days=90)).isoformat()

    tasks_by_client: dict[str, list[dict]] = {}
    for t in tasks:
        cid = t.get("client_id")
        if cid:
            tasks_by_client.setdefault(cid, []).append(t)

    invoices_by_client: dict[str, list[dict]] = {}
    for i in invoices:
        cid = i.get("client_id")
        if cid:
            invoices_by_client.setdefault(cid, []).append(i)

    results = []
    for client in clients:
        cid = client["id"]
        ctasks = tasks_by_client.get(cid, [])
        cinvoices = invoices_by_client.get(cid, [])

        open_tasks = [t for t in ctasks if t.get("status") != "completed"]
        overdue_tasks = [t for t in open_tasks if t.get("due_date") and t["due_date"] < today]
        task_score = 40
        if open_tasks:
            task_score = round(40 * (1 - len(overdue_tasks) / len(open_tasks)))

        relevant_invoices = [i for i in cinvoices if i.get("status") in ("Issued", "Paid", "Overdue")]
        overdue_invoices = [i for i in relevant_invoices if i.get("status") == "Overdue"]
        payment_score = 40
        if relevant_invoices:
            payment_score = round(40 * (1 - len(overdue_invoices) / len(relevant_invoices)))

        recent_activity = any(
            (t.get("updated_at") or t.get("created_at") or "") >= ninety_days_ago for t in ctasks
        ) or any((i.get("invoice_date") or "") >= ninety_days_ago for i in cinvoices)
        activity_score = 20 if recent_activity else 0

        score = task_score + payment_score + activity_score
        level = "healthy" if score >= 70 else ("at_risk" if score >= 40 else "critical")

        outstanding_paise = sum(
            i.get("total_paise", 0) for i in relevant_invoices if i.get("status") in ("Issued", "Overdue")
        )

        results.append({
            "client_id": cid,
            "client_name": client.get("client_name"),
            "health_score": score,
            "health_level": level,
            "open_tasks": len(open_tasks),
            "overdue_tasks": len(overdue_tasks),
            "overdue_invoices": len(overdue_invoices),
            "outstanding_paise": outstanding_paise,
            "recent_activity": recent_activity,
        })

    results.sort(key=lambda r: r["health_score"])
    return results


def compute_relationship_health(
    firm_id: str, allowed_client_ids: Optional[set[str]] = None, *, include_fee_figures: bool = True
) -> dict:
    """The relationship-health scores, with the practice's fee figures only for a caller who may read fees.

    THE SCORE IS THE CLIENT'S, THE FIGURES ARE THE PRACTICE'S. The payment third is computed from every invoice of the
    client (`invoice_repo.find_for_health`, which does not depend on the caller's row security), so a score is the same
    for every role. What a role that may not read fees (`billing:read`, a Partner's) is shown in place of the
    practice's fee economics is NOTHING AT ALL, not a zero: `overdue_invoices` and `outstanding_paise` come back None
    and the payload says `fees_withheld`, because a count printed as 0 and an amount printed as Rs 0 tell a Manager that
    a client who owes the practice money owes none.
    """
    rows = _relationship_rows(firm_id, allowed_client_ids)
    if not include_fee_figures:
        rows = [{**r, "overdue_invoices": None, "outstanding_paise": None} for r in rows]
    return {
        "clients": rows,
        "at_risk_count": sum(1 for r in rows if r["health_level"] != "healthy"),
        "fees_withheld": not include_fee_figures,
        "computed_at": ist_now().isoformat(),
    }


# ── Recurring journals not yet posted ────────────────────────────────────────

#: A stored result older than this is not told as today's: the nightly check has not looked since.
_NIGHTLY_RESULT_DAYS = 3


def recurring_journals_due(firm_id: str, allowed_client_ids: Optional[set[str]] = None) -> dict:
    """How many monthly journals of the firm's clients are not on the books yet this month, from what the nightly check stored.

    The nightly books check reads each client's posted ledger and keeps one row per client (`services/nightly_exception_results_service`,
    the rule itself is `domain/accounting/recurring_suggestions`), so this reads a row per client and never the ledger. Until POST-A-043 it
    asked an in-memory list of ten made-up entries, whose firm is no firm, so the recommendation below could never appear for anybody.
    `allowed_client_ids` None is the whole firm; an empty set is no client. A row of an earlier month says nothing about this one."""
    month = ist_today().strftime("%Y-%m")
    since = (datetime.now(timezone.utc) - timedelta(days=_NIGHTLY_RESULT_DAYS)).isoformat()

    def page():
        return (db_provider.service_db().table("nightly_exception_results").select("id, client_id, count, details")
                .eq("firm_id", firm_id).eq("engine", nightly_results.RECURRING_JOURNALS).eq("status", nightly_results.COMPUTED)
                .gte("computed_at", since))

    rows = [r for r in fetch_all(page, label="intelligence.recurring_journals")
            if (r.get("details") or {}).get("month") == month
            and (allowed_client_ids is None or str(r.get("client_id")) in allowed_client_ids)]
    return {"count": sum(int(r.get("count") or 0) for r in rows), "clients": sum(1 for r in rows if r.get("count")), "month": month}


# ── Proactive recommendations ────────────────────────────────────────────────

def compute_recommendations(
    firm_id: str, allowed_client_ids: Optional[set[str]] = None, *, include_fee_figures: bool = True
) -> dict:
    """Rule-based compliance / client / operational recommendations.

    A caller who may not read fees still hears that a client's payment is late (it is the relationship, and the
    recommendation is the point of the screen); the counts and rupee amounts are the practice's fee economics and are
    left out of the sentence rather than printed as zero."""
    recommendations: list[dict] = []

    # Compliance recommendations from the risk engine above
    try:
        risk = compute_compliance_risk(firm_id, allowed_client_ids)
        for c in risk["clients"]:
            if c["risk_level"] in ("high", "critical"):
                recommendations.append({
                    "category": "compliance",
                    "priority": "high" if c["risk_level"] == "critical" else "medium",
                    "title": f"Review filings for {c['client_name']}",
                    "detail": (
                        f"{c['overdue_count']} overdue and {c['due_soon_count']} due within 7 days. "
                        f"Risk score {c['risk_score']}/100."
                    ),
                    "client_id": c["client_id"],
                    "action": "open_compliance",
                })
    except Exception as e:
        logger.warning(f"Compliance recommendations failed: {e}")

    # Client recommendations from relationship health
    try:
        for c in _relationship_rows(firm_id, allowed_client_ids):
            if c["health_level"] == "critical":
                recommendations.append({
                    "category": "client",
                    "priority": "high",
                    "title": f"Re-engage {c['client_name']}",
                    "detail": (
                        f"Health score {c['health_score']}/100 — "
                        f"{c['overdue_tasks']} overdue tasks, {c['overdue_invoices']} overdue invoices, "
                        f"{rupee_whole_text(c['outstanding_paise'])} outstanding."
                        if include_fee_figures else
                        f"Health score {c['health_score']}/100 — {c['overdue_tasks']} overdue tasks"
                        + (", and a fee payment is overdue." if c["outstanding_paise"] > 0 and c["overdue_invoices"] > 0
                           else ".")
                    ),
                    "client_id": c["client_id"],
                    "action": "open_client",
                })
            elif c["outstanding_paise"] > 0 and c["overdue_invoices"] > 0:
                recommendations.append({
                    "category": "client",
                    "priority": "medium",
                    "title": f"Follow up on payment — {c['client_name']}",
                    "detail": (
                        f"{rupee_whole_text(c['outstanding_paise'])} outstanding with {c['overdue_invoices']} overdue invoice(s)."
                        if include_fee_figures else "A fee payment from this client is overdue."
                    ),
                    "client_id": c["client_id"],
                    "action": "open_invoices",
                })
    except Exception as e:
        logger.warning(f"Client recommendations failed: {e}")

    # Operational recommendations from journal patterns
    try:
        due = recurring_journals_due(firm_id, allowed_client_ids)
        if due["count"]:
            entries = "1 monthly journal is" if due["count"] == 1 else f"{due['count']} monthly journals are"
            recommendations.append({
                "category": "operational",
                "priority": "low",
                "title": f"{entries} not posted yet for {month_words(ist_today())}",
                "detail": (f"Last night's check of the books found them in {due['clients']} client(s): each was posted in at least two of the last three "
                           "months and is not posted this month."),
                "action": "open_journal_suggestions",
            })
    except Exception as e:
        logger.warning(f"Journal recommendations failed: {e}")

    priority_order = {"high": 0, "medium": 1, "low": 2}
    recommendations.sort(key=lambda r: priority_order.get(r["priority"], 3))
    return {"recommendations": recommendations, "total": len(recommendations)}


# ── Workload insights ────────────────────────────────────────────────────────

def compute_workload_insights(firm_id: str) -> dict:
    """Team workload insights built on the capacity-aware workload engine."""
    from repositories.user_repository import user_repo
    from repositories.task_repository import task_repo
    from repositories.capacity_repository import capacity_repo

    users = user_repo.find_all(firm_id=firm_id)
    tasks = task_repo.find_all(firm_id=firm_id)
    open_tasks = [t for t in tasks if t.get("status") != "completed"]
    capacity_map = capacity_repo.capacity_map(firm_id)

    per_user: dict[str, int] = {}
    for t in open_tasks:
        uid = t.get("assignee_id") or t.get("assigned_to")
        if uid:
            per_user[uid] = per_user.get(uid, 0) + 1

    insights = []
    for u in users:
        uid = u["id"]
        active = per_user.get(uid, 0)
        cap = capacity_map.get(uid)             # a person with no row has no limit to be over (POST-A-998)
        max_tasks = int(cap["max_concurrent_tasks"]) if cap else None
        if max_tasks is not None and active > max_tasks:
            insights.append({
                "type": "overload",
                "user_id": uid,
                "user_name": u.get("full_name") or u.get("email"),
                "detail": f"{active} active tasks against a configured limit of {max_tasks}.",
            })
        elif active == 0:
            insights.append({
                "type": "idle",
                "user_id": uid,
                "user_name": u.get("full_name") or u.get("email"),
                "detail": "No active tasks assigned.",
            })

    unassigned = sum(1 for t in open_tasks if not (t.get("assignee_id") or t.get("assigned_to")))
    if unassigned:
        insights.append({
            "type": "unassigned_backlog",
            "detail": f"{unassigned} open tasks have no assignee.",
        })

    return {"insights": insights, "open_tasks": len(open_tasks), "team_size": len(users)}
