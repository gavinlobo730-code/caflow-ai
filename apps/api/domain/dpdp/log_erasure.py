"""Which logs are erased a year on, and which are kept, and why (POST-A-769).

THE TEXT, read from the stored Rules (docs/compliance/sources/dpdp/dpdp-rules-2025-gsr-846e-2025-11-13.txt)
    Rule 8(3) of the Digital Personal Data Protection Rules, 2025: a Data Fiduciary shall retain "in respect of any processing of
    personal data undertaken by it or on its behalf by a Data Processor, such personal data, associated traffic data and other logs of
    the processing for a minimum period of one year from the date of such processing ... after which the Data Fiduciary shall cause such
    personal data and logs to be erased, unless further retention is required for compliance with any other law for the time being in
    force". Rule 1(4) brings rule 8 into force eighteen months after publication, on 13-05-2027.

WHAT THIS DECIDES
    `TABLES` is the list and the reason for each; the erasure itself is one database function (migration 862,
    `erase_expired_access_logs`) and a test holds the two to one list. A row is held for its whole year and goes by the INDIAN day.
    Nothing is erased before `IN_FORCE_FROM`: until then keeping a log is not a breach, and the owner's own floor of twelve months
    (1-12-2026) is met either way.

WHAT IS KEPT, AND BY WHAT
    `KEPT` names the edit log. It is the one table of its kind and holds the change log of the books together with every other change, in
    rows nobody may alter, so it is kept whole for as long as the books are. The hosting services' own request logs (the server's, the
    websites' and the sign-in service's) are kept for the period each service sets and are not reached from here.
"""
from __future__ import annotations

from datetime import date

RULE = "Rule 8(3), DPDP Rules 2025 (G.S.R. 846(E) of 13-11-2025)"
IN_FORCE_FROM = date(2027, 5, 13)

#: table -> what it records and what happens to a row whose year is over.
TABLES: dict[str, str] = {
    "personal_data_access_log": "who opened a person's payroll, bank or document record: the row is deleted",
    "login_events": "each sign-in and sign-out, with its address and browser: the row is deleted",
    "login_sessions": "the devices a login is signed in on, from when each was last heard from: the row is deleted",
    "client_portal_sessions": "when a client's contact used the portal: the row is deleted",
    "practice_email_log": "which address a notice was sent to: the row is deleted",
    "ai_usage_events": "each model call and its size: the member's id is removed and the count is kept",
}

#: table -> the other law that keeps it past the year.
KEPT: dict[str, str] = {
    "audit_log": ("the edit log rule 3(1) of the Companies (Accounts) Rules 2014 has accounting software keep, held with the books for "
                  "eight financial years (Companies Act 2013, section 128(5))"),
}
