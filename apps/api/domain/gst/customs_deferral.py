"""CUSTOMS DUTY PAID LATER THAN THE GOODS ARE CLEARED (POST-B-198): the proviso to section 47(1) of the Customs Act 1962.

An importer the Government has permitted clears the goods first and pays the duty by a due date. The duty is then owed to Customs from the day the goods are
cleared, and it leaves the bank on another day.

WHO. Notification 135/2016-Customs (N.T.): importers certified AEO Tier Two or Tier Three; and, until 31 March 2028, an Eligible Manufacturer Importer
(Notification 12/2026-Customs (N.T.)).

BY WHEN. The Deferred Payment of Import Duty Rules 2016 as Notification 13/2026-Customs (N.T.) changed them from 1 March 2026: a Bill of Entry returned for
payment in any month but March is paid by the 1st of the next month, and one returned in March by 31 March. Before 1 March 2026 the month was in two halves; the
rules were changed more than once in those years and not every change has been read, so for those the person types the due date and nothing is worked out.

IF IT IS LATE. Interest under section 47(2), at a rate notified between ten and thirty-six per cent. The notified rate has not been read, so what Customs
charged is typed and never computed. Rule 7 of the 2016 rules, as made, stops deferral after more than one failure in three consecutive months until the duty and
the interest are paid.

WHEN THE TAX IS CREDIT. CGST Act s.16(2)(c) gives credit only where the tax "has been actually paid to the Government". On a deferred Bill of Entry that is the
day the duty is paid, so the credit joins the books and the return of that day. The provision opens "subject to the provisions of section 41"; the words quoted
are shown to the CA with the figure.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Optional

from core.ist_clock import ist_today
from domain.day_text import day_text
from domain.money_sentence import rupee_text

#: The day the due dates held here began.
DUE_DATES_FROM = date(2026, 3, 1)
#: The last day an Eligible Manufacturer Importer may defer.
MANUFACTURER_UNTIL = date(2028, 3, 31)

CLASSES: dict[str, str] = {
    "aeo_tier_two": "Authorised Economic Operator, Tier Two",
    "aeo_tier_three": "Authorised Economic Operator, Tier Three",
    "manufacturer_importer": "Eligible Manufacturer Importer (until 31 March 2028)",
}

CREDIT_WAITS = (
    "The credit waits for the duty to be paid: CGST Act s.16(2)(c) gives it where the tax \"has been actually paid to the Government\". It joins the books and "
    "the GSTR-3B of the day the duty is paid."
)
INTEREST_IS_TYPED = (
    "Duty paid after its due date carries interest under Customs Act s.47(2), at a notified rate between ten and thirty-six per cent. a year. The notified rate "
    "has not been read here, so enter what Customs charged."
)


def due_on(returned_on: Optional[date]) -> Optional[date]:
    """The last day to pay, for a Bill of Entry returned for payment on this day; None where the rules of that day are not held."""
    if returned_on is None or returned_on < DUE_DATES_FROM:
        return None
    if returned_on.month == 3:
        return date(returned_on.year, 3, 31)
    return date(returned_on.year + (returned_on.month == 12), returned_on.month % 12 + 1, 1)


def _day(value: Any) -> Optional[date]:
    if isinstance(value, date):
        return value
    text = str(value or "")[:10]
    return date.fromisoformat(text) if text else None


def is_deferred(row: dict[str, Any]) -> bool:
    return bool(row.get("is_deferred"))


def due_date_of(row: dict[str, Any]) -> Optional[date]:
    """The rule's date where the rule is held, else the one the person typed."""
    return due_on(_day(row.get("returned_for_payment_on"))) or _day(row.get("duty_due_on"))


def credit_day(row: dict[str, Any]) -> Optional[date]:
    """The day this document's tax became credit: its own date, or the day a deferred duty was paid. None while it is still owed."""
    return _day(row.get("duty_paid_on")) if is_deferred(row) else _day(row.get("be_date"))


def refusals(row: dict[str, Any], *, creditable_paise: int) -> list[str]:
    """What stops a deferred Bill of Entry being posted, beyond what stops any other."""
    if not is_deferred(row):
        return []
    out: list[str] = []
    who, returned, assessed = row.get("deferral_class"), _day(row.get("returned_for_payment_on")), _day(row.get("be_date"))
    if who not in CLASSES:
        out.append("Say which permission this importer defers duty under. Only an importer the Government has permitted may (proviso to Customs Act s.47(1)).")
    if returned is None:
        out.append("Say the day the Bill of Entry was returned for payment. The due date runs from it.")
    else:
        if assessed and returned < assessed:
            out.append("The Bill of Entry cannot have been returned for payment before its own date.")
        if who == "manufacturer_importer" and returned > MANUFACTURER_UNTIL:
            out.append(f"An Eligible Manufacturer Importer may defer duty up to {day_text(MANUFACTURER_UNTIL)} (Notification 12/2026-Customs (N.T.)).")
        if due_date_of(row) is None:
            out.append(f"Enter the due date. The dates held here begin on {day_text(DUE_DATES_FROM)} (Notification 13/2026-Customs (N.T.)).")
    if creditable_paise and not row.get("tax_waiting_account_id"):
        out.append("Say which account holds the tax until the duty is paid. It is not credit before then (CGST Act s.16(2)(c)).")
    return out


def state(row: dict[str, Any], *, today: Optional[date] = None) -> Optional[dict]:
    """Where a deferred duty stands, in one sentence; None on a document whose duty was paid before clearance."""
    if not is_deferred(row):
        return None
    now, due, paid = today or ist_today(), due_date_of(row), _day(row.get("duty_paid_on"))
    late = max(0, ((paid or now) - due).days) if due else 0
    if paid:
        sentence = f"The duty was paid on {day_text(paid)}" + (f", {late} day{'s' if late != 1 else ''} after it was due on {day_text(due)}." if late else ".")
    elif due is None:
        sentence = "The duty is owed to Customs and its due date is not known."
    elif late:
        sentence = f"The duty was due on {day_text(due)} and is not recorded as paid. {INTEREST_IS_TYPED}"
    else:
        sentence = f"The duty is owed to Customs and is due by {day_text(due)}."
    return {"due_on": due.isoformat() if due else None, "paid_on": paid.isoformat() if paid else None, "is_paid": paid is not None, "days_late": late, "sentence": sentence}


def pay_problems(row: dict[str, Any], *, paid_on: date, interest_paise: int, paid_from_account_id: Optional[str], interest_account_id: Optional[str],
                 today: Optional[date] = None) -> list[str]:
    """What stops the payment of a deferred duty being recorded."""
    out: list[str] = []
    if not is_deferred(row):
        return ["The duty on this Bill of Entry was paid when it was posted. Only a deferred duty is paid afterwards."]
    if row.get("status") != "posted":
        return ["Post the Bill of Entry first. The duty is owed from then."]
    if row.get("duty_paid_on"):
        return [f"The duty on this Bill of Entry is already recorded as paid on {day_text(row['duty_paid_on'])}."]
    if paid_on > (today or ist_today()):
        out.append("The day the duty was paid cannot be in the future.")
    if (assessed := _day(row.get("be_date"))) and paid_on < assessed:
        out.append("The duty cannot have been paid before the Bill of Entry's own date.")
    if not paid_from_account_id:
        out.append("Say which account the duty was paid from.")
    if interest_paise and not interest_account_id:
        out.append("Say which expense account the interest belongs to. It is a cost of paying late and not of the goods.")
    return out


def repeated_failures(rows: list[dict[str, Any]], *, today: Optional[date] = None) -> Optional[str]:
    """Rule 7 as made: more than one failure to pay in full by the due date in three consecutive months ends the facility until the arrears are paid."""
    late = [due_date_of(r) for r in rows if (state(r, today=today) or {}).get("days_late")]
    months = sorted(d.year * 12 + d.month for d in late if d)
    if not any(b - a <= 2 for a, b in zip(months, months[1:], strict=False)):
        return None
    return ("Duty was paid late, or is late, more than once within three consecutive months. Rule 7 of the Deferred Payment of Import Duty Rules 2016, as made, stops "
            "deferred payment then until the duty and its interest are paid in full. An amendment of 3 August 2023 added to that rule and has not been read here: "
            "check it before the next Bill of Entry is deferred.")


def waiting_sentence(paise: int) -> str:
    return f"{rupee_text(paise)} of tax is not credit yet. {CREDIT_WAITS}"
