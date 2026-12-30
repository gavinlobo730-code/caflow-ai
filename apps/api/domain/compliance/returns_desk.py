"""One return for every client of the practice, on one page (POST-B-328): what state each is in, what comes next, and whose reference number is whose. Pure.

WHAT IT IS FOR. On the 9th of a month a practice prepares forty GSTR-1s, one client at a time, and on the 12th it types forty acknowledgement numbers, one client at a time. The
desk lists the return once for every registration, statement or company that owes it, and each row says where it stands and what the next step is.

WHAT IT NEVER DOES (the owner, 30-11-2026: "a per-return explicit confirmation click"). Preparing is the only thing done for several at once, because a prepared return is a draft
nobody has relied on. Approving one and recording one as filed are each a click of their own, with that return's figures or reference in sight; nothing here takes a list for
either, and nothing is filed with anybody.  # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT

A LIST OF REFERENCE NUMBERS RECORDS NOTHING BY BEING READ. `read_references` matches lines pasted from a spreadsheet to rows (by GSTIN, TAN or CIN, or by the client's name) and
says what each would record. A line that names no row, or two, or whose reference or day cannot be told, is said and never guessed at.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable, Optional, Sequence

from domain.practice.compliance_overdue import FILED as CALENDAR_FILED, NOT_REQUIRED as CALENDAR_NOT_REQUIRED
from domain.spreadsheet_cells import fold_name, parse_cell_date, why_not_a_date

NOT_PREPARED, DRAFT, READY, APPROVED, FILED, NOT_OWED = "not_prepared", "draft", "ready", "approved", "filed", "not_owed"
#: The states in the order work moves through them, each with the words a screen shows.
STATES: tuple[tuple[str, str], ...] = (
    (NOT_PREPARED, "Not prepared"), (DRAFT, "To look at"), (READY, "Ready to approve"), (APPROVED, "Approved, not filed"), (FILED, "Filed"), (NOT_OWED, "Not required"))
STATE_WORDS = dict(STATES)

#: A saved return's own status, as each of the three stores writes it. A draft with nothing to look at is ready (`standing_of`).
_SAVED = {
    "draft": DRAFT, "validated": READY, "ca_approved": APPROVED, "submitted": FILED,            # gstr1_returns, gstr3b_returns
    "pending": DRAFT, "prepared": READY, "filed": FILED, "revised": FILED,                      # tds_returns
    "not_started": DRAFT, "in_progress": DRAFT, "overdue": DRAFT,                               # mca_filings
}


@dataclass(frozen=True)
class Standing:
    """Where one return stands. `only_on_the_calendar` is a return the calendar says was filed and no saved return here stands behind."""
    state: str
    only_on_the_calendar: bool = False


def standing_of(saved_status: Optional[str], calendar_status: Optional[str], *, to_look_at: int = 0) -> Standing:
    """A saved return says where it stands. With none saved the calendar is asked: filed there (recorded from Compliance, with no return kept here), or recorded as not owed. A saved
    return that is not filed while the calendar says the return was is shown as filed, because the period is closed whatever is kept here."""
    saved = _SAVED.get(str(saved_status or ""))
    if saved == FILED:
        return Standing(FILED)
    if calendar_status in CALENDAR_FILED:
        return Standing(FILED, only_on_the_calendar=True)
    if calendar_status == CALENDAR_NOT_REQUIRED and saved is None:
        return Standing(NOT_OWED)
    if saved in (DRAFT, READY):
        return Standing(DRAFT if to_look_at else READY)
    return Standing(saved or NOT_PREPARED)


def steps_open(state: str, *, prepares: bool, approves: bool) -> list[str]:
    """What may be done next with a row: `prepare` (again, while nobody has approved it), `approve`, `record`. `prepares` is whether this return is built here at all and `approves`
    whether it has an approval step (a company form has neither: its filing is recorded and that is all). A return with something to look at is approved from the client's own
    screen, where each point is shown with its own words, and not from a list."""
    out = []
    if prepares and state in (NOT_PREPARED, DRAFT, READY):
        out.append("prepare")
    if approves and state == READY:
        out.append("approve")
    if state == APPROVED or (not approves and state in (NOT_PREPARED, DRAFT, READY)):
        out.append("record")
    return out


def count_by_state(rows: Iterable[dict]) -> dict[str, int]:
    counts = {s: 0 for s, _ in STATES}
    for r in rows:
        counts[r["state"]] += 1
    return counts


# ── the pasted list of reference numbers ──────────────────────────────────────────────────────────────────────────────────────────────

#: The most lines read at once: a practice's returns for one period, not a file.
MOST_LINES = 500
#: A reference is one run of capitals and digits with a digit in it. No text read gives one shape for a GST acknowledgement, a TDS token number and an MCA request number, so none is
#: claimed: only what is too short to be any of them, or is a month, is left out.
_REFERENCE = re.compile(r"^(?=.*[0-9])[A-Z0-9]{9,30}$")
_A_MONTH = re.compile(r"^(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)[A-Z]*[-/ ]?[0-9]{2,4}$")
_LOOKS_LIKE_A_DAY = re.compile(r"\d{1,4}[-/. ][A-Za-z0-9]{1,9}[-/., ]+\d{1,4}")


def _cells(line: str) -> list[str]:
    """The cells of one line: by tab where there is one (a paste from a spreadsheet), else by semicolon or comma, else by two or more spaces, else by single ones."""
    for sep in ("\t", ";", ","):
        if sep in line:
            return [c for c in (" ".join(p.strip().strip('"').split()) for p in line.split(sep)) if c]
    wide = [" ".join(c.split()) for c in re.split(r"\s{2,}", line.strip()) if c.strip()]
    return wide if len(wide) > 1 else line.split()


def _day_and_rest(cells: Sequence[str]) -> tuple[Optional[str], Optional[str], list[str]]:
    """(the day in ISO, why the one written is not a day, the other cells). The first cell that reads as a date is the day."""
    for i, c in enumerate(cells):
        day = parse_cell_date(c)
        if day:
            return day.isoformat(), None, [*cells[:i], *cells[i + 1:]]
    looks = next((c for c in cells if _LOOKS_LIKE_A_DAY.fullmatch(c)), None)
    return None, (f"{looks} is not read as a day: {why_not_a_date(looks)}" if looks else None), [c for c in cells if c != looks]


def _plain(cell: str) -> str:
    return cell.upper().replace(" ", "")


def _form(cell: str) -> str:
    """A form's name with what people put round it taken off: "Form 26Q", "26-Q" and "26Q" are one."""
    return re.sub(r"[^A-Z0-9]", "", cell.upper().replace("FORM", ""))


@dataclass(frozen=True)
class _Line:
    """One pasted line, taken apart once."""
    day: Optional[str]
    not_a_day: Optional[str]
    rest: list[str]
    said_forms: frozenset


def _names(line: _Line, row: dict) -> bool:
    ids = {str(i).upper() for i in row.get("identifiers") or () if i}
    names = {fold_name(n) for n in row.get("known_as") or () if n}
    return any(_plain(c) in ids or fold_name(c) in names for c in line.rest)


def _rows_named(line: _Line, rows: Sequence[dict]) -> list[dict]:
    """The rows this line names: by an identifier or a name, and by the form where the line says one."""
    named = [r for r in rows if _names(line, r)]
    if not line.said_forms:
        return named
    return [r for r in named if not r.get("forms") or line.said_forms & {_form(f) for f in r["forms"]}]


def _reference_in(line: _Line, row: dict, forms: frozenset) -> Optional[str]:
    """The one cell that is a reference number, once the cells that name the row, a form or a month are set aside."""
    ids = {str(i).upper() for i in row.get("identifiers") or () if i}
    names = {fold_name(n) for n in row.get("known_as") or () if n}
    left = [_plain(c) for c in line.rest if fold_name(c) not in names]
    found = {c for c in left if c not in ids and _form(c) not in forms and _REFERENCE.match(c) and not _A_MONTH.match(c)}
    return found.pop() if len(found) == 1 else None


def _judged(line: _Line, rows: Sequence[dict], forms: frozenset, taken: dict) -> tuple[Optional[dict], Optional[str]]:
    """(what the line would record, or None; why it is not used, or None)."""
    mine = _rows_named(line, rows)
    if not mine:
        return None, "No return on this page is named on this line."
    if len(mine) > 1:
        return None, f"This line names {len(mine)} returns of this page, so it is not used. Add the registration number or the form to it."
    row = mine[0]
    who = row["client_name"] or "This client"
    if row["key"] in taken:
        return None, f"{who} is on an earlier line too, and that one is kept."
    if row["state"] == FILED:
        return None, f"{who}: already recorded as filed."
    if "record" not in row["steps"]:
        return None, f"{who}: the return is not approved yet ({STATE_WORDS[row['state']].lower()}), so it is not recorded as filed from a list."
    reference = _reference_in(line, row, forms)
    if reference is None:
        return None, f"{who}: no single reference number was found on this line."
    if line.day is None:
        return None, f"{who}: {line.not_a_day or 'no filing date was found on this line'}."
    choices = list(row.get("form_choices") or [row["form"]])
    if len(choices) > 1 and line.said_forms:
        choices = [f for f in choices if _form(f) in line.said_forms]
    if len(choices) != 1:
        return None, f"{who}: say which form it was filed on, {' or '.join(choices)}."
    return {"row": row, "reference": reference, "filed_on": line.day, "form": choices[0]}, None


def read_references(text: str, rows: Sequence[dict], known_forms: Iterable[str] = ()) -> dict[str, Any]:
    """`{"found": [{row, reference, filed_on, form}], "not_used": [{line, said}]}` for a list pasted from a spreadsheet, over the rows of one page. Nothing is recorded by reading it."""
    forms = frozenset(_form(f) for f in known_forms)
    found: dict[str, dict] = {}
    not_used: list[dict] = []
    lines = [ln.strip("\r\n") for ln in str(text or "").splitlines() if ln.strip()]
    for raw in lines[:MOST_LINES]:
        day, not_a_day, rest = _day_and_rest(_cells(raw))
        line = _Line(day, not_a_day, rest, frozenset(f for f in map(_form, rest) if f in forms))
        entry, said = _judged(line, rows, forms, found)
        if entry:
            found[entry["row"]["key"]] = entry
        else:
            not_used.append({"line": " ".join(raw.split())[:200], "said": said})
    if len(lines) > MOST_LINES:
        not_used.append({"line": f"{len(lines) - MOST_LINES} more lines", "said": f"At most {MOST_LINES} lines are read at once. Paste the rest again."})
    return {"found": list(found.values()), "not_used": not_used}
