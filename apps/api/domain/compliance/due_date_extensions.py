"""Every due-date extension the product applies, read from its notification and kept here, in the repository (POST-A-653).

THE OWNER'S DECISION (the night of 6 to 7 December 2026, IST). An extension notified by CBDT or CBIC moves a statutory date for
every firm at once, so it is recorded by Claude from the notification itself, read in full and stored under
`docs/compliance/sources/`, and it is held here, where every entry is reviewed with its source and tested. The platform pages
no longer keep a form for it: a date typed into a form is a date nobody can trace to the text it came from.

HOW IT REACHES THE CALENDAR. `services.due_date_extension_service.sync_from_repository` writes this table into
`public.due_date_extensions` (migration 803) when the API starts, withdraws a row this table no longer holds, and asks
`public.apply_due_date_extensions` to move every obligation each entry covers, in every firm. So the database stays the one place
the compliance calendar reads, and this file is the one place an entry is made.

HOW TO ADD ONE. Read the notification in full; store its text under `docs/compliance/sources/` with its provenance; add an
`Extension` below naming that file in `source`; run the tests (each entry is checked against the calendar's rules and its
source must exist and carry the notification's own number). Nothing is entered from a news item, a portal banner or memory.

IT IS EMPTY ON PURPOSE. No extension notification has been read for a period the product holds; the table ships with none.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional


@dataclass(frozen=True)
class Extension:
    """One extension: which obligation, the periods it covers (by the obligation's own period start), the states it reaches
    (None: everywhere), the new due date, and the notification it was read from."""
    obligation_type: str
    covers_from: date
    covers_to: date
    extended_due_date: date
    notification: str              # its number and the authority that issued it, as printed
    notification_date: date
    source: str                    # the stored text under docs/compliance/sources/, repository-relative
    read_on: date                  # the day it was read
    state_codes: Optional[tuple[str, ...]] = None


#: The extensions in force, oldest first. Shrinks only by withdrawal, which is a commit that says why.
EXTENSIONS: tuple[Extension, ...] = ()

#: What the database row records as who entered it, for every row this table writes.
RECORDED_BY = "repository"
