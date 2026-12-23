"""Who is told by email that a payslip is ready, and how a release's emails stand (POST-B-158).

WHAT THE OWNER DECIDED (1-12-2026)
    When a payroll run is released, each employee who uses the employee portal gets ONE email with a link and NO figure in it. Each may
    opt out. A failed send can be tried again without a second copy. It goes only through the practice's one mail door, so the firm-wide
    switch governs it.

THE RULE HERE
    * An employee is told when they can open what the link leads to: they have signed in to the portal, an address is held and they have
      not switched the email off. Nobody has chosen until they choose, and a person who has not chosen is told.
    * One email per payslip per RELEASE. A run reopened, corrected and released again is a new release, because the payslip the first
      email pointed at has changed. The release is known by the instant it was made (`payroll_runs.finalized_at`).
    * A release's emails can be sent, or sent again, for `SEND_WITHIN_DAYS` days after it. Later than that an email saying a payslip is
      ready would be about an old one.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Iterable, Mapping, Optional

EVENT = "payslip_ready"
REF_TYPE = "payroll_slip"
SEND_WITHIN_DAYS = 31

EMAILED, NOT_EMAILED, FAILED = "emailed", "not_emailed", "failed"
OPTED_OUT, NOT_ON_PORTAL, NO_ADDRESS, ADDRESS_REFUSED = "opted_out", "not_on_portal", "no_address", "address_refused"

#: state -> the sentence the screen shows for one employee.
SAID: dict[str, str] = {
    EMAILED: "Emailed.",
    NOT_EMAILED: "Not emailed yet.",
    FAILED: "The email did not go. It can be sent again.",
    OPTED_OUT: "Chose not to be emailed.",
    NOT_ON_PORTAL: "Not on the employee portal, so there is nothing for a link to open. Invite them from the employee's record.",
    NO_ADDRESS: "No email address is held.",
    ADDRESS_REFUSED: "The mail service has reported this address as not working, so nothing is sent to it.",
}
#: The states a press of Send acts on.
TO_SEND = (NOT_EMAILED, FAILED)
WHAT_EMAILED_MEANS = ("Emailed means the message was handed over for sending. One that cannot be delivered comes back here as not sent.")


def wants(choice: Optional[bool]) -> bool:
    """Whether an employee with this recorded choice is told. `None` is no choice made, and is told."""
    return choice is not False


def reach(employee: Mapping) -> Optional[str]:
    """Why this employee is not told, as a state, or None when they are."""
    if not employee.get("portal_enabled") or not employee.get("auth_user_id"):
        return NOT_ON_PORTAL
    if "@" not in str(employee.get("email") or ""):
        return NO_ADDRESS
    if not wants(employee.get("payslip_email_enabled")):
        return OPTED_OUT
    return None


def standing(slips: Iterable[Mapping], employees: Mapping[str, Mapping], log: Iterable[Mapping], *, release: str,
             refused: frozenset[str] = frozenset()) -> list[dict]:
    """Every payslip of a release with where its email stands. `log` is the practice mail log's rows about these slips; only those of
    THIS release (`tier`) count. What was sent is a fact and outranks everything decided since."""
    sent: set[str] = set()
    failed: set[str] = set()
    for row in log:
        if row.get("tier") == release:
            (sent if row.get("status") == "sent" else failed).add(str(row.get("ref_id")))
    out = []
    for slip in slips:
        slip_id, employee = str(slip["id"]), employees.get(str(slip.get("employee_id"))) or {}
        if slip_id in sent:
            state = EMAILED
        else:
            state = reach(employee) or (
                ADDRESS_REFUSED if str(employee.get("email")).strip().lower() in refused
                else FAILED if slip_id in failed else NOT_EMAILED)
        out.append({"slip_id": slip_id, "employee_id": str(slip.get("employee_id")), "name": employee.get("name"),
                    "employee_code": employee.get("employee_code"), "state": state, "said": SAID[state]})
    out.sort(key=lambda r: (str(r["name"] or "").lower(), r["slip_id"]))
    return out


def last_day_to_send(released_on: date) -> date:
    return released_on + timedelta(days=SEND_WITHIN_DAYS)
