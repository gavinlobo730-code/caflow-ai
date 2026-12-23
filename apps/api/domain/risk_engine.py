"""
Reusable Risk Engine.
Derives risks from the compliance records. It read risks recorded against a document as well, until 24-12-2026: nothing recorded one (POST-B-303).
Severity: critical | high | medium | low | info
Risk score: 0–100 (critical=100, high=75, medium=50, low=25, info=10)
"""
import os
from datetime import timedelta
from typing import Optional
from core.ist_clock import ist_today
from core.authz import within_client_scope
from domain.practice.compliance_overdue import is_overdue

# THE DAY THE FIXTURES BELOW WERE BUILT, AND NOTHING ELSE. `ist_today()` at
# module level is evaluated ONCE, at import, so on the long-lived uvicorn
# process `apps/api` runs as it is the DEPLOY date for the life of that
# process. Reading it inside a function therefore reads a day that has stopped
# advancing. The fixtures underneath are built at import, which is the one
# moment the two agree; everything asked at CALL time asks `ist_today()`.
_FIXTURES_BUILT_ON = ist_today()

_SEVERITY_SCORE = {"critical": 100, "high": 75, "medium": 50, "low": 25, "info": 10}

# ---------------------------------------------------------------------------
# Base risks — mock mode's own
# ---------------------------------------------------------------------------

MOCK_RISKS: list[dict] = [
    # Critical
    {
        "id": "eng-risk-002",
        "source": "compliance",
        "client_id": "c-003",
        "client_name": "Mehta Consulting",
        "severity": "critical",
        "category": "OTHER",
        "title": "GSTR-3B Overdue — Penalty Accruing",
        "description": "GSTR-3B for previous month is 10 days overdue. Late fee accruing at ₹50/day under CGST Act Section 47.",
        "resolution_status": "open",
        "created_at": (_FIXTURES_BUILT_ON - timedelta(days=10)).isoformat(),
    },
    {
        "id": "eng-risk-003",
        "source": "compliance",
        "client_id": "c-003",
        "client_name": "Mehta Consulting",
        "severity": "critical",
        "category": "OTHER",
        "title": "GSTR-1 Overdue — Outward Supply Penalty",
        "description": "GSTR-1 for previous period overdue. Late filing blocks recipient's ITC claims under CGST Act Section 16.",
        "resolution_status": "open",
        "created_at": (_FIXTURES_BUILT_ON - timedelta(days=8)).isoformat(),
    },
    # High
    {
        "id": "eng-risk-007",
        "source": "compliance",
        "client_id": "c-004",
        "client_name": "Desai Traders",
        "severity": "high",
        "category": "OTHER",
        "title": "Advance Tax Deadline Approaching",
        "description": "15% advance tax instalment due 15 Jun 2025. Non-payment attracts interest under Section 234C of IT Act 1961.",
        "resolution_status": "open",
        "created_at": (_FIXTURES_BUILT_ON - timedelta(days=2)).isoformat(),
    },
]


def _derive_compliance_risks(firm_id: Optional[str], client_id: Optional[str]) -> list[dict]:
    """Derive risks from compliance_records — the canonical obligation entity
    (compliance_tasks/System B is being retired, R3.13d)."""
    if os.environ.get("SUPABASE_URL"):
        from repositories.compliance_records_repository import compliance_records_repo
        records = compliance_records_repo.find_all(firm_id=firm_id, client_id=client_id)
    else:
        from mock_data import MOCK_COMPLIANCE_RECORDS
        from repositories.compliance_records_repository import _the_practice
        records = MOCK_COMPLIANCE_RECORDS
        if client_id:
            records = [r for r in records if r.get("client_id") == client_id]
        # The repository's rule, kept here too because this branch reads the store itself: with no client named, the
        # practice's own rows are not a client's risk (POST-A-534).
        practice = _the_practice(firm_id, client_id, False)
        if practice:
            records = [r for r in records if str(r.get("client_id")) != practice]

    derived: list[dict] = []
    today = ist_today()
    for r in records:
        # Derived by date: nothing writes the stored word "Overdue" when a due date passes (domain/practice/compliance_overdue).
        if is_overdue(r, today):
            derived.append({
                "id": f"risk-rec-{r['id']}",
                "source": "compliance",
                "client_id": r["client_id"],
                "severity": "critical",
                "category": "OTHER",
                "title": f"{r.get('compliance_type', 'Compliance')} Record Overdue",
                "description": f"Compliance record overdue for period {r.get('period_label', '')}.",
                "resolution_status": "open",
                # ist_today() rather than the import-time constant: this is the fallback
                # for a record carrying no due date, and a risk stamped with the
                # deploy date ages by nothing however long it stays open.
                "created_at": r.get("due_date", ist_today().isoformat()),
            })

    return derived


def get_all_risks(
    firm_id: Optional[str] = None,
    client_id: Optional[str] = None,
    severity: Optional[str] = None,
    status: str = "open",
) -> list[dict]:
    """The open (or resolved) risks derived from the compliance records."""
    from repositories.client_repository import client_repo
    clients = client_repo.find_all(firm_id=firm_id)
    client_map = {c["id"]: c["client_name"] for c in clients}

    # Nothing records a risk against a document any more (POST-B-303), so what is on record is what the compliance records derive.
    combined: dict[str, dict] = {} if os.environ.get("SUPABASE_URL") else {r["id"]: r for r in MOCK_RISKS}
    for cr in _derive_compliance_risks(firm_id, client_id):
        combined.setdefault(cr["id"], cr)

    risks = list(combined.values())

    if client_id:
        risks = [r for r in risks if r["client_id"] == client_id]
    if severity:
        risks = [r for r in risks if r["severity"] == severity]
    if status:
        risks = [r for r in risks if r.get("resolution_status") == status]

    for r in risks:
        if "client_name" not in r:
            r["client_name"] = client_map.get(r["client_id"], "Unknown")

    return sorted(risks, key=lambda r: _SEVERITY_SCORE.get(r["severity"], 0), reverse=True)


def get_risk_dashboard_stats(firm_id: Optional[str] = None, allowed_client_ids: Optional[set] = None) -> dict:
    """Return counts by severity, for the caller's own clients when `allowed_client_ids` is given (None is no restriction)."""
    all_risks = within_client_scope(get_all_risks(firm_id=firm_id, status="open"), allowed_client_ids)
    # R2.8/F19: this previously scanned the raw global MOCK_RISKS list with no
    # firm_id filter at all — in production (SUPABASE_URL set) it always
    # returned demo-data counts instead of the real firm's own.
    # get_all_risks() already supports status="resolved" with the same
    # firm-scoped real-DB path used for "open" above.
    resolved = len(within_client_scope(get_all_risks(firm_id=firm_id, status="resolved"), allowed_client_ids))
    return {
        "critical": len([r for r in all_risks if r["severity"] == "critical"]),
        "high": len([r for r in all_risks if r["severity"] == "high"]),
        "medium": len([r for r in all_risks if r["severity"] == "medium"]),
        "low": len([r for r in all_risks if r["severity"] == "low"]),
        "info": len([r for r in all_risks if r["severity"] == "info"]),
        "resolved": resolved,
        "total_open": len(all_risks),
    }


# FOUR FUNCTIONS WERE HERE AND WENT WITH THE ROUTES THAT WERE THEIR ONLY CALLERS (POST-A-548, 22-11-2026): one client's
# summary, the firm's score, the lookup of one risk and the update that marked one resolved or dismissed. No screen reached
# the routes. What is above stays because the copilot's
# firm context reads `get_risk_dashboard_stats`.
