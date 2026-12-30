"""What a permission is called when a person is told they do not hold it (POST-A-447).

WHAT WAS WRONG
    Every refusal of `core.permissions.rbac` read "You cannot perform 'write' on 'accounting' (role: Reviewer)". Those are the names the code uses. A
    person who pressed a button their access does not take in was shown them on the screen, and had to guess what to ask a Partner for.

THE WORDS ARE THE TEAM SCREEN'S
    A Partner ticks "Add and change the books"; the refusal names the same thing, so the person can say to the Partner what the Partner then looks for.
    The browser's copy is `apps/web/lib/access/permissionGroups.ts`, and a test holds the two to one wording for every permission the server knows,
    because every one of them can be refused.
"""
from __future__ import annotations

RESOURCE_WORDS: dict[str, str] = {
    "client": "clients",
    "pipeline": "the pipeline of prospective clients",
    "portal": "the client portal",
    "document": "documents",
    "compliance": "the compliance calendar",
    "compliance_record": "compliance records",
    "gst": "the GST desk",
    "einvoice": "e-invoices",
    "eway_bill": "e-way bills",
    "income_tax": "the income tax desk",
    "tds": "the TDS desk",
    "mca": "the MCA desk",
    "xbrl": "XBRL packages",
    "task": "tasks and the work queue",
    "time_entry": "timesheets",
    "timeline": "the client timeline",
    "client_instruction": "client instructions",
    "workflow": "workflows",
    "automation": "automations",
    "team": "the team list",
    "assignment": "who is assigned to which client",
    "approval": "approvals",
    "workload": "workload",
    "ai": "the AI assistant and insights",
    "copilot": "the copilot and its memory",
    "risk": "the risk register",
    "report": "reports",
    "analytics": "analytics",
    "accounting": "the books",
    "banking": "the bank",
    "invoice": "invoices",
    "year_end": "the year end",
    "tally_migration": "the Tally import",
    "billing": "the practice's fee billing",
    "practice": "the firm's own practice",
    "payroll": "payroll",
    "knowledge": "the knowledge base",
    "engagement": "engagement letters",
    "settings": "the firm's settings",
    "branding": "branding, the invoice settings and the mail and invoice templates",
    "firm": "the firm's profile",
    "identity": "your own sign-in record",
    "notification": "notifications",
    "dsc": "digital signature certificates",
    "audit": "the audit log (who changed what, and the history of a record)",
}

ACTION_WORDS: dict[str, str] = {
    "read": "See",
    "write": "Add and change",
    "approve": "Approve",
    "compute": "Compute",
    "delete": "Delete",
    "export": "Export",
    "admin": "Administer",
}

#: A pair whose two halves joined would read wrongly, said in full.
PAIR_WORDS: dict[tuple[str, str], str] = {
    ("income_tax", "compute"): "Work out income tax (compute)",
    ("firm", "admin"): "Administer the firm (the AI status, automatic client reminders and the firm's data export)",
    ("workflow", "instantiate"): "Start a workflow",
    ("approval", "request"): "Ask for an approval",
    ("assignment", "delegate"): "Give clients to a team they lead",
    ("ai", "copilot"): "Ask the AI assistant",
    ("year_end", "final_approve"): "Give the year end its final approval",
    ("payroll", "enable"): "Switch payroll on for a client",
    ("payroll", "finalize"): "Finalise a payroll run",
    ("time_entry", "report"): "See the time reports",
    ("time_entry", "approve"): "Approve a week of time",
}

#: A Partner's by the ROLE, so no tick opens them (the owner's decision of 21-11-2026: My practice is a Partner's alone; guardrail G1).
#: The one list: the resolver, the Team screen's write door, the access-request door and the sentence below read it. Until POST-A-879 the
#: resolver did not, so a Partner could tick the practice's fee billing for a Manager and the server let them in while the database refused.
#: A BLOCK is still honoured, because it only narrows.
PARTNERS_ALONE = frozenset({"practice", "billing"})


def pair_words(resource: str, action: str) -> str:
    """A permission in a person's words: "See the GST desk"."""
    said = PAIR_WORDS.get((resource, action))
    if said:
        return said
    return f"{ACTION_WORDS[action]} {RESOURCE_WORDS[resource]}"


def refused_sentence(resource: str, action: str) -> str:
    """What a person is told when their access does not take in what they asked for.

    Says "your access" and not the role: the refusal may be a Partner's answer for this one person, and naming the role would send the reader to change
    something that is not what refused them. A pair with no words says the plain half and never the code's names.
    """
    if resource in PARTNERS_ALONE:
        return "The practice's own records and its fee billing are open to Partners only."
    try:
        what = f" It needs: {pair_words(resource, action)}."
    except KeyError:
        # A permission nobody has worded yet: the person is still refused, and told who can change it, without the code's name for it. The test that
        # holds a wording for every permission is what finds the gap.
        what = ""
    return f"Your access does not include this.{what} A Partner can change what you may do, on the Team screen."
