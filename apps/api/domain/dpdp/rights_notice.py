"""What a firm publishes about a person's data rights, and the one period the Rules set (POST-B-261).

THE TEXT, read 18-12-2026 from the stored Rules (docs/compliance/sources/dpdp/dpdp-rules-2025-gsr-846e-2025-11-13.txt)
    The Digital Personal Data Protection Rules, 2025 (G.S.R. 846(E) of 13-11-2025). Rule 1(4): rules 3, 5 to 16, 22 and 23 "shall come
    into force eighteen months after the date of publication", so rules 9 and 14 apply from 13-05-2027.
    * Rule 14(1): the Data Fiduciary "shall prominently publish on its website or app, or both, as the case may be, — (a) the details
      of the means using which a Data Principal may make a request for the exercise of such rights; and (b) the particulars, if any,
      such as the username or other identifier of such a Data Principal, which may be required to identify her under its terms of
      service."
    * Rule 14(3): it shall publish "within a reasonable period not exceeding ninety days under its grievance redressal system for
      responding to the grievances of Data Principals". The Act's section 13(2) has the Data Fiduciary "respond to any grievances ...
      within such period as may be prescribed from the date of its receipt", so ninety days run from the day the grievance is
      received, and the last day is the ninetieth day after it.
    * Rule 9: it shall "prominently publish on its website or app, and mention in every response to a communication for the exercise
      of the rights of a Data Principal under the Act, the business contact information of the Data Protection Officer, if applicable,
      or a person who is able to answer on behalf of the Data Fiduciary the questions of the Data Principal about the processing of her
      personal data" (the Act's section 8(9)).
    * Rule 14(4) and the Act's section 14: a person may nominate another individual to exercise her rights on her death or incapacity,
      "using the means and furnishing the particulars required by such Data Fiduciary".

WHAT IS NOT SET BY THE TEXT, AND SO IS NOT SET HERE
    The Rules prescribe a period for a GRIEVANCE only. Access (section 11), correction and erasure (section 12) and nomination (section
    14) carry no period in the Act or the Rules read, so their answer-by day stays the firm's own. Every word a firm publishes is the
    firm's: the product supplies no means, no contact and no period.

WHO IS THE DATA FIDUCIARY FOR AN EMPLOYEE'S DATA IS NOT SETTLED BY THE TEXT
    A firm is the Data Fiduciary for its own clients' personal data (docs/compliance/06 §3). For the personal data of a client's
    employees, which the firm processes to run the client's payroll, the Act's definitions (section 2(i), who "determines the purpose
    and means") decide on the facts of each engagement, and nothing read settles it. The employee portal shows the firm's notice and
    takes a request with the client portal's own form (the owner's decision of 19-12-2026, POST-A-760). It is recorded in the firm's
    register against the employer, for the firm to answer or to pass on, and both sides are told so.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Optional
from domain.day_text import day_text

RULES = "DPDP Rules 2025 (G.S.R. 846(E) of 13-11-2025)"
IN_FORCE_FROM = date(2027, 5, 13)
#: Rule 14(3): "within a reasonable period not exceeding ninety days".
MAX_GRIEVANCE_DAYS = 90

MEANS_MAX, PARTICULARS_MAX, CONTACT_MAX = 2000, 1000, 500

IN_FORCE_NOTE = (
    "Rules 9 and 14 of the DPDP Rules 2025 apply from 13 May 2027 (rule 1(4)). From that day the firm must publish on its website or "
    "app how a person asks to exercise their rights and the details that identify them (rule 14(1)), the contact who answers questions "
    "about the processing of their data (rule 9), and the period in which it answers a grievance, at most ninety days (rule 14(3)). "
    "What is saved here is shown on the client portal and on the employee portal, and each of them also takes a request.")
ONLY_A_GRIEVANCE_HAS_A_PERIOD = (
    "The Rules set a period for a grievance only (rule 14(3), at most ninety days from the day it is received). A request for access, "
    "correction, erasure or a nomination has no period in the Act or the Rules, so its answer-by day is the firm's own.")
EMPLOYEE_FIDUCIARY_OPEN = (
    "Whether the firm or the employer is the Data Fiduciary for an employee's data depends on who decides why and how it is processed "
    "(the Act's section 2(i)), and the Act and the Rules do not settle it for payroll run by a firm. A request an employee "
    "sends from the employee portal is recorded here against their employer, for you to answer or to pass on to the employer.")
#: What the employee is told beside the form, because the person reading may think they are writing to their employer.
EMPLOYEE_REQUEST_GOES_TO = (
    "Your request goes to the firm that runs your employer's payroll. It answers you at the email address you sign in with, or passes "
    "the request on to your employer where the employer is the one to answer it.")
RULE_9_IN_EVERY_RESPONSE = (
    "Rule 9 asks that every response to a rights request mention the contact who answers questions about the processing of the "
    "person's data.")


def notice_problem(*, means: str, particulars: Optional[str], contact: str, grievance_days: int) -> Optional[str]:
    """The first thing wrong with a notice the firm is saving, in words, or None."""
    if not (means or "").strip():
        return "Say how a person makes a request about their data: an address, a form or a person to write to."
    if len(means.strip()) > MEANS_MAX:
        return f"The means of making a request must be at most {MEANS_MAX} characters."
    if particulars is not None and len(particulars.strip()) > PARTICULARS_MAX:
        return f"The details that identify a person must be at most {PARTICULARS_MAX} characters."
    if not (contact or "").strip():
        return "Give the person who answers questions about the processing of a person's data, with how to reach them (rule 9)."
    if len(contact.strip()) > CONTACT_MAX:
        return f"The contact must be at most {CONTACT_MAX} characters."
    if not isinstance(grievance_days, int) or isinstance(grievance_days, bool) or not 1 <= grievance_days <= MAX_GRIEVANCE_DAYS:
        return (f"The period for answering a grievance is a number of days from 1 to {MAX_GRIEVANCE_DAYS}: rule 14(3) of the DPDP Rules "
                "2025 says it may not exceed ninety days.")
    return None


def grievance_rule_applies(kind: Optional[str], received_on: Optional[date]) -> bool:
    """Whether rule 14(3)'s ninety days bind this request: a grievance received on or after 13-05-2027."""
    return kind == "grievance" and received_on is not None and received_on >= IN_FORCE_FROM


def latest_answer_day(received_on: date) -> date:
    """The last day a grievance received on `received_on` may be answered on: the ninetieth day after it (section 13(2), rule 14(3))."""
    return received_on + timedelta(days=MAX_GRIEVANCE_DAYS)


def respond_by_problem(kind: Optional[str], received_on: Optional[date], respond_by: Optional[date]) -> Optional[str]:
    """A grievance's answer-by day later than rule 14(3) allows, said in words; None for anything else."""
    if received_on is None or respond_by is None or not grievance_rule_applies(kind, received_on):
        return None
    latest = latest_answer_day(received_on)
    if respond_by > latest:
        return (f"A grievance must be answered within ninety days of the day it was received (rule 14(3) of the DPDP Rules 2025): "
                f"answer by {day_text(latest)} at the latest.")
    return None


def default_respond_by(kind: Optional[str], received_on: Optional[date],
                       grievance_days: Optional[int]) -> tuple[Optional[date], Optional[str]]:
    """The answer-by day a grievance takes when none is given, and the sentence that says where it came from.

    The firm's own published period when it has one; otherwise the Rules' outer limit, said so, because a grievance with no day at all
    is the one a firm misses. Nothing for any other kind, or for a grievance received before the rule applies."""
    if received_on is None or not grievance_rule_applies(kind, received_on):
        return None, None
    if grievance_days and 1 <= int(grievance_days) <= MAX_GRIEVANCE_DAYS:
        return (received_on + timedelta(days=int(grievance_days)),
                f"Set from the firm's published period of {int(grievance_days)} days for answering a grievance.")
    return (latest_answer_day(received_on),
            "Set to the ninetieth day, the most rule 14(3) allows, because the firm has published no period for answering a grievance.")


def portal_view(notice: Optional[dict], today: date, *, goes_to: Optional[str] = None) -> dict:
    """What a portal shows a person: the firm's own words, or that the firm has published nothing yet. `goes_to` says who receives a
    request sent from this portal, where that is not plain from the portal itself (an employee's: `EMPLOYEE_REQUEST_GOES_TO`)."""
    return {**_notice_view(notice, today), "goes_to": goes_to}


def _notice_view(notice: Optional[dict], today: date) -> dict:
    in_force = today >= IN_FORCE_FROM
    if not notice:
        return {"published": False, "in_force": in_force, "in_force_from": IN_FORCE_FROM.isoformat(),
                "sentence": "Your firm has not yet published how to ask about your data. You can still send a request below, and it "
                            "reaches the firm's register."}
    return {"published": True, "in_force": in_force, "in_force_from": IN_FORCE_FROM.isoformat(),
            "request_means": notice.get("request_means"), "identifying_particulars": notice.get("identifying_particulars"),
            "questions_contact": notice.get("questions_contact"), "grievance_days": notice.get("grievance_days"),
            "sentence": f"Your firm answers a grievance within {notice.get('grievance_days')} days of receiving it."}
