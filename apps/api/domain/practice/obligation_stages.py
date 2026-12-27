"""The stages an obligation is worked in, as checklist items on its linked task (POST-A-206, second slice).

A preparer works an obligation (a client's GSTR-3B for a month, a TDS statement for a quarter) as ONE task that names it
(`tasks.compliance_record_id`), whose checklist (POST-A-199, `domain/task_checklist`) holds the stages below. Ticking the last stage
moves the obligation to Ready For Review through the one door that moves an obligation (`compliance_obligation_service.transition`),
so a reviewer finds it where they always have. There is no second store: the stages are checklist events on the task's own timeline.

THE STAGES ARE WORK STEPS, NOT STATUTORY CLAIMS. Each list names what a practice does, in order, with no figure, date, section or form
detail that would need a primary text; filing is always "on the portal" and "recorded here", because PracticeSync prepares and the CA
files. No hours are attached: how long a stage takes is the firm's own figure (POST-A-212's estimates), never a seeded one.

A FIRM'S OWN WORDS COME FIRST (POST-A-206, third slice, migration 927). A firm may write its own stages for a kind of obligation, or for
every kind that has no list (`GENERAL_KEY`), and may have the task made by itself some days before the due date. The order a kind's stages
are looked for in: the firm's own for that kind, the product's for that kind, the firm's general list, the product's general one. The days
are the firm's for that kind where it has said anything about the kind, and its general choice where it has not. A task already made keeps
the checklist it was made with.
"""
from __future__ import annotations

from typing import Mapping, Optional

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


#: The firm's list for every kind of obligation with none of its own.
GENERAL_KEY = "GENERAL"
MAX_STAGES, MAX_STAGE_CHARS, MAX_DAYS_BEFORE = 20, 120, 90


def _key(obligation_type: object) -> str:
    return str(obligation_type or "").upper()


def stages_for(obligation_type: object, own: Optional[Mapping[str, Mapping]] = None) -> tuple[str, ...]:
    """The stages for an obligation type, or the general ones. `own` is the firm's lists by kind (`obligation_stage_lists_service.read`)."""
    key, own = _key(obligation_type), own or {}
    mine = (own.get(key) or {}).get("stages")
    if mine:
        return tuple(mine)
    if key in STAGES:
        return STAGES[key]
    general = (own.get(GENERAL_KEY) or {}).get("stages")
    return tuple(general) if general else GENERAL


def days_before(obligation_type: object, own: Mapping[str, Mapping]) -> Optional[int]:
    """How many days before the due date this kind's task is made by itself, or None where it is not."""
    row = own.get(_key(obligation_type))
    if row is None:
        row = own.get(GENERAL_KEY) or {}
    return row.get("make_task_days_before")


def clean_stages(stages: Optional[list]) -> tuple[Optional[list[str]], Optional[str]]:
    """(the stages as they are kept, why they cannot be): one line each, no blank, none twice, at most MAX_STAGES. None stays None."""
    if stages is None:
        return None, None
    kept = [" ".join(str(s or "").split()) for s in stages]
    if not kept or any(not s for s in kept):
        return None, "Each stage needs some words. Take out an empty one."
    if len(kept) > MAX_STAGES:
        return None, f"Keep it to {MAX_STAGES} stages."
    if any(len(s) > MAX_STAGE_CHARS for s in kept):
        return None, f"Keep each stage to {MAX_STAGE_CHARS} characters."
    seen = {s.casefold() for s in kept}
    if len(seen) != len(kept):
        return None, "Two stages say the same thing. Take one out."
    return kept, None


def days_problem(days: Optional[int]) -> Optional[str]:
    if days is not None and not 1 <= days <= MAX_DAYS_BEFORE:
        return f"The task can be made from 1 to {MAX_DAYS_BEFORE} days before the due date."
    return None


def task_title(record: dict) -> str:
    """The linked task's title: the obligation's own name (its period label already names the return)."""
    label = str(record.get("period_label") or "").strip()
    kind = str(record.get("obligation_type") or record.get("compliance_type") or "").strip()
    return (label or kind or "Compliance obligation")[:200]


def all_done(checklist: dict) -> bool:
    """Whether every stage on the task's checklist is ticked (a checklist with no items is not done)."""
    return int(checklist.get("total") or 0) > 0 and int(checklist.get("done") or 0) == int(checklist.get("total") or 0)
