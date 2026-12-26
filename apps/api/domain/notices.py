"""What a government notice is called when a person reads it, and which statuses still want an answer.

`government_notices` is the ONE register of notices (POST-B-123): what the AI read from a pasted notice and what a CA typed on the income-tax notices
screen are rows of it. The types are `extraction_schemas.NOTICE_TYPES`; a type is a code and never a word on a screen, in a task or in a mail, and
this module is the one place it is turned into words. A test holds the two lists to each other.
"""
from __future__ import annotations

from typing import Mapping, Optional

LABELS: dict[str, str] = {
    "gst_scrutiny": "GST scrutiny notice",
    "income_tax_demand": "Income tax demand",
    "income_tax_notice": "Income tax notice",
    "mca_show_cause": "MCA show-cause notice",
    "tds_default": "TDS default notice",
    "customs": "Customs notice",
    "other": "Government notice",
}

#: The types that belong to the income-tax notices screen and to the `income_tax` permission.
INCOME_TAX_TYPES: tuple[str, ...] = ("income_tax_notice", "income_tax_demand")

#: The authority written on a notice a CA types on the income-tax screen, which has no box for one.
INCOME_TAX_AUTHORITY = "Income Tax Department"

#: Every status, in the order a notice moves through them (migration 921's CHECK).
STATUSES: tuple[str, ...] = ("open", "in_progress", "responded", "closed", "appeal")

#: The statuses that still want an answer. The health score, the risk register and the response task all mean these two.
STILL_OPEN: tuple[str, ...] = ("open", "in_progress")


def label(notice: Mapping, *, inside_a_sentence: bool = False) -> str:
    """"Income tax notice under s.143(1)": the type in words, and its section where one was recorded.

    `inside_a_sentence` writes "income tax notice" and leaves a name (GST, MCA, TDS) as it is."""
    words = LABELS.get(str(notice.get("notice_type") or "other"), LABELS["other"])
    if inside_a_sentence and not words[:2].isupper():
        words = words[0].lower() + words[1:]
    section = str(notice.get("section") or "").strip()
    return f"{words} under s.{section}" if section else words


def wants_an_answer(status: Optional[str]) -> bool:
    return (status or "open") in STILL_OPEN
