"""The stages an obligation is worked in, as checklist items on its linked task (POST-A-206, second slice).

A preparer works an obligation (a client's GSTR-3B for a month, a TDS statement for a quarter) as ONE task that names it
(`tasks.compliance_record_id`), whose checklist (POST-A-199, `domain/task_checklist`) holds the stages below. Ticking the last stage
moves the obligation to Ready For Review through the one door that moves an obligation (`compliance_obligation_service.transition`),
so a reviewer finds it where they always have. There is no second store: the stages are checklist events on the task's own timeline.

THE STAGES ARE WORK STEPS, NOT STATUTORY CLAIMS. Each list names what a practice does, in order, with no figure, date, section or form
detail that would need a primary text; filing is always "on the portal" and "recorded here", because PracticeSync prepares and the CA
files. No hours are attached: how long a stage takes is the firm's own figure (POST-A-212's estimates), never a seeded one.
"""
from __future__ import annotations

#: The obligation's stages by its type (the calendar's `obligation_type`). A type not listed works in the general stages.
STAGES: dict[str, tuple[str, ...]] = {
    "GSTR1": ("Collect the month's sales, credit and debit notes", "Match them to the books", "Prepare GSTR-1",
              "Review", "File on the GST portal and record the filing here"),
    "GSTR3B": ("Collect the month's purchases and expenses", "Reconcile the input tax credit with GSTR-2B",
               "Prepare GSTR-3B", "Review", "Pay the tax, file on the GST portal and record the filing here"),
    "GSTR9": ("Collect the year's returns and books", "Reconcile the returns with the books", "Prepare GSTR-9",
              "Review", "File on the GST portal and record the filing here"),
    "TDS24Q": ("Collect the quarter's salary deductions and challans", "Match the challans to the deductions",
               "Prepare the statement", "Review", "File on the portal and record the filing here"),
    "TDS26Q": ("Collect the quarter's deductions and challans", "Match the challans to the deductions",
               "Prepare the statement", "Review", "File on the portal and record the filing here"),
    "TDS27Q": ("Collect the quarter's deductions and challans", "Match the challans to the deductions",
               "Prepare the statement", "Review", "File on the portal and record the filing here"),
    "ITR": ("Collect the client's documents", "Reconcile the tax credits", "Compute the income and the tax",
            "Client approves the computation", "Review", "File on the income-tax portal and record the filing here"),
}

GENERAL: tuple[str, ...] = ("Collect what is needed", "Prepare", "Review", "File or complete it and record it here")

#: Where the last stage moves the obligation.
READY_FOR_REVIEW = "Ready For Review"


def stages_for(obligation_type: object) -> tuple[str, ...]:
    """The stages for an obligation type, or the general ones."""
    return STAGES.get(str(obligation_type or "").upper(), GENERAL)


def task_title(record: dict) -> str:
    """The linked task's title: the obligation's own name (its period label already names the return)."""
    label = str(record.get("period_label") or "").strip()
    kind = str(record.get("obligation_type") or record.get("compliance_type") or "").strip()
    return (label or kind or "Compliance obligation")[:200]


def all_done(checklist: dict) -> bool:
    """Whether every stage on the task's checklist is ticked (a checklist with no items is not done)."""
    return int(checklist.get("total") or 0) > 0 and int(checklist.get("done") or 0) == int(checklist.get("total") or 0)
