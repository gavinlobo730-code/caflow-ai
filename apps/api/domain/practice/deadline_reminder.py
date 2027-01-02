"""When a client is reminded of a coming filing deadline, by the firm's own rule (POST-B-322, the deadline half).

The owner's decision of 9-12-2026 (IST): nothing goes to a client by itself until a firm sets its own rule, which here is WHICH deadlines (`kinds`), HOW LONG before
each (`days_before`, up to three of them) and in what words. A firm that has chosen no kind reminds nobody of a deadline, whatever its rule on documents says.

THE ARITHMETIC, read by the daily run and by the screen that says when the next one goes:

  * each day chosen is one reminder: 7 and 1 are two, a week before and the day before;
  * a reminder is due from its day until the next one's, so a run that was missed sends it late and does not lose it, and never sends two at once;
  * a deadline that has passed is not reminded: what is owed then is for the firm to say, not for a rule.

Days are Indian days throughout.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Iterable, Optional, Sequence

from domain import compliance_engine as ce
from domain.compliance_names import OBLIGATION_NAMES

DEFAULT_DAYS_BEFORE = (7, 1)
MIN_BEFORE, MAX_BEFORE = 1, 30
MOST_REMINDERS = 3

#: What a firm chooses from, in the order a CA thinks of them. A kind the calendar can hold is in one group or in `NOT_OFFERED` (a test holds that).
KIND_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("GST", ("GSTR1", "GSTR3B", "PMT06", "CMP08", "GSTR4", "GSTR5", "GSTR6", "GSTR7", "GSTR8", "GSTR9", "GSTR9C")),
    ("TDS and TCS", ("TDS_NON_SALARY_DEPOSIT", "TCS_DEPOSIT", "TDS_SALARY_DEPOSIT", "TDS24Q", "TDS26Q", "TDS27Q", "TDS27EQ", "TDS_CHALLAN_STATEMENT")),
    ("Income tax", ("ADVANCE_TAX", "TAX_AUDIT", "ITR", "ITR_E_VERIFICATION")),
    ("Payroll", ("EPF_DEPOSIT", "ESI_DEPOSIT", "ESI_FORM_8B", "PT_MH_DEPOSIT", "PT_MH_YEARLY_DEPOSIT", "PT_KA_DEPOSIT", "PT_KA_RETURN", "PT_WB_DEPOSIT", "PT_WB_RETURN",
                 "PT_TN_CHENNAI_DEPOSIT", "PT_JH_DEPOSIT", "PT_MP_DEPOSIT", "PT_MP_RETURN", "PT_PB_RETURN", "PT_TR_DEPOSIT",
                 "PT_AS_DEPOSIT", "PT_GJ_DEPOSIT", "PT_GJ_QUARTERLY_DEPOSIT", "PT_KL_DEPOSIT", "PT_TG_DEPOSIT", "LWF_MH_DEPOSIT", "LWF_KA_DEPOSIT", "LABOUR_ANNUAL_RETURN")),
    ("Company and LLP", ("MCA_ADT1", "MCA_AOC4", "MCA_MGT7", "LLP_FORM_11", "LLP_FORM_8")),
)
NOT_OFFERED = {"TDS": "the calendar's old general row, which names no one deadline",
               **dict.fromkeys((t for t in ce.LWF_OBLIGATION_TYPES.values() if t not in ("LWF_MH_DEPOSIT", "LWF_KA_DEPOSIT")),
                               "a State's Labour Welfare Fund the firm recorded itself: on the calendar, and one line a State would bury the list")}
KINDS = frozenset(k for _, group in KIND_GROUPS for k in group)


@dataclass(frozen=True)
class DeadlineState:
    """Where one deadline stands against the firm's rule."""
    reminders_sent: int
    last_reminded_on: Optional[date]
    next_on: Optional[date]              # None once every reminder has gone, or the deadline has passed
    due_today: bool


def state(due_on: date, reminded_on: Iterable[date], today: date, days_before: Sequence[int]) -> DeadlineState:
    sent = sorted(set(reminded_on))
    last = sent[-1] if sent else None
    if today > due_on:
        return DeadlineState(len(sent), last, None, False)
    days = sorted(due_on - timedelta(days=n) for n in set(days_before))
    begun = [d for d in days if d <= today]
    if begun and not (last and last >= begun[-1]):
        return DeadlineState(len(sent), last, today, True)
    return DeadlineState(len(sent), last, next((d for d in days if d > today), None), False)


def check_rule(kinds: Iterable[str], days_before: Sequence[int]) -> Optional[str]:
    """The sentence that refuses a rule, or None. The database holds the same bounds on the days (migration 962)."""
    unknown = sorted(set(kinds) - KINDS)
    if unknown:
        return f"{unknown[0]} is not a deadline a client can be reminded of."
    if not 1 <= len(set(days_before)) <= MOST_REMINDERS or any(isinstance(n, bool) or not isinstance(n, int) or not MIN_BEFORE <= n <= MAX_BEFORE for n in days_before):
        return f"Choose one to {MOST_REMINDERS} days before the deadline, each from {MIN_BEFORE} to {MAX_BEFORE}."
    return None


def offered() -> list[dict]:
    """The groups with their names, for the screen."""
    return [{"group": name, "kinds": [{"kind": k, "name": OBLIGATION_NAMES[k]} for k in kinds]} for name, kinds in KIND_GROUPS]
