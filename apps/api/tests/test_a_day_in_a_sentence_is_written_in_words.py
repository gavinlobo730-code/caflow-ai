"""A day inside a sentence the server composes is `07 May 2025`, as every screen writes one, and never `2025-05-07` (POST-A-797, 24-12-2026).

About a hundred and ninety sentences in seventy modules put a day the way it is stored: the interest on a late deposit, the regime option's due date, why a voucher was
refused, a mail about an overdue task. `domain.day_text.day_text` writes it, as `domain.money_sentence.rupee_text` writes an amount, and this holds every sentence to it.

WHAT IS READ. Every f-string with three words or more, in the modules that compose what a person reads. A hole in it that is a `.isoformat()`, is cut at ten characters,
or whose last name says it is a day (`due_date`, `as_of`, `sold_on`, `year_end`), has to go through `day_text`. A filter, a file's name, a key or a path runs straight on
into its value (`due_date.lt.{…}`, `cash-flow-{…}`) and is not a sentence, and a sentence that asks for the format itself (`YYYY-MM-DD`) echoes what was typed: both are
left alone. A day under a name that does not say so is not seen here: the walk with real rows reads what was drawn (`apps/web/scripts/plainWords.mjs`).

The numeric spellings a person might read either way round, `07-05-2025` and `07/05/2025`, are asked for nowhere in these modules.
"""
from __future__ import annotations

import ast
import re
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from domain.day_text import day_text

API = Path(__file__).resolve().parents[1]
FOLDERS = ("domain", "core", "middleware", "services", "routers", "jobs")
A_DAY = re.compile(r"(^|_)(date|as_of|as_at|due|on|start|end|from|to|until|deadline|closes|upto|filed|earlier|COMMENCEMENT)$")
#: What stands straight before a value that is not being said: a filter's operator, or a joint in a file's name.
RUNS_ON = re.compile(r"[-._/=:]$")
#: A piece of a sentence is a sentence where the word before the hole says when: `f" on {filed_on}"`, `f"Year to {fy_end}"`.
SAYS_WHEN = re.compile(r"(?:^|[ (])(?:on|dated|from|to|until|since|by|at|due|before|after|till|through) $")

#: (file, hole): why it is not a day in a sentence a person reads. It only shrinks.
LEFT: dict[tuple[str, str], str] = {
    ("core/ist_clock.py", "start"): "the first half of a financial year's label",
    ("domain/account_recent.py", "used_on"): "the document an account was used on",
    ("domain/gst/delivery_challan.py", "on"): "the numbers of the lots, worded",
    ("domain/income_tax/regime_election.py", "filed"): "a whole sentence about the withdrawal's form",
    ("services/memory_pipeline.py", "days_until_due"): "a count of days",
    ("domain/payroll/ecr_sequence.py", "months_known_from"): "a wage month, worded",
    ("domain/reporting/report_schedule.py", "due"): "a whole sentence: Due 5 Oct 2026.",
    ("domain/reporting/report_schedule.py", "on"): "a day of the month, worded: on the 5th",
    ("domain/tds/lower_deduction.py", "fy_from"): "a financial year's label",
    ("domain/tds/lower_deduction.py", "fy_to"): "a financial year's label",
    ("routers/mca_workspace.py", "counted_from"): "what the days are counted from, in words",
    ("services/access_request_service.py", "payload.get('asked_from')"): "the screen a person asked from",
    ("services/client_document_types.py", "filed"): "how many documents are filed under a type",
    ("services/vendor_tds.py", "earlier"): "the deductions already made, worded",
}


def _ends_in(node: ast.expr) -> str:
    """The name at the end of what is put in the sentence, or `isoformat()`."""
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        if node.func.attr == "isoformat":
            return "isoformat()"
        if node.func.attr == "get" and node.args and isinstance(node.args[0], ast.Constant):
            return str(node.args[0].value)
        return ""
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("max", "min") and node.args:
        return _ends_in(node.args[0])
    if isinstance(node, ast.IfExp):
        return _ends_in(node.body)
    if isinstance(node, ast.BoolOp):
        return _ends_in(node.values[0])
    if isinstance(node, ast.Subscript) and ast.unparse(node.slice) == ":10":
        return "[:10]"
    if isinstance(node, ast.Subscript):
        return str(node.slice.value) if isinstance(node.slice, ast.Constant) else _ends_in(node.value)
    return node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else ""


def raw_days(source: str) -> list[tuple[int, str]]:
    found = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.JoinedStr):
            continue
        words = "".join(p.value for p in node.values if isinstance(p, ast.Constant))
        if "YYYY" in words:
            continue
        short = len(re.findall(r"[A-Za-z]{2,}", words)) < 3
        for before, hole in zip([None, *node.values], node.values, strict=False):
            said = before.value if isinstance(before, ast.Constant) else ""
            if RUNS_ON.search(said) or (short and not SAYS_WHEN.search(said)):
                continue
            if isinstance(hole, ast.FormattedValue) and hole.format_spec is None:
                end = _ends_in(hole.value)
                if end in ("isoformat()", "[:10]") or A_DAY.search(end):
                    found.append((node.lineno, ast.unparse(hole.value)))
    return found


def _everywhere() -> dict[tuple[str, str], int]:
    out: dict[tuple[str, str], int] = {}
    for folder in FOLDERS:
        for f in sorted((API / folder).rglob("*.py")):
            rel = f.relative_to(API).as_posix()
            for line, hole in raw_days(f.read_text(encoding="utf-8")):
                out.setdefault((rel, hole), line)
    return out


def test_no_sentence_puts_a_day_as_it_is_stored():
    wrong = {at: line for at, line in _everywhere().items() if at not in LEFT}
    assert not wrong, "write it with domain.day_text.day_text:\n  " + "\n  ".join(f"{f}:{line}  {{{hole}}}" for (f, hole), line in wrong.items())


def test_what_is_left_is_still_there():
    assert set(LEFT) <= set(_everywhere())


def test_the_reader_sees_the_shapes_that_were_there():
    assert raw_days('x = f"Furnished on {filed_on.isoformat()}, on or before the due date."') == [(1, "filed_on.isoformat()")]
    assert raw_days('x = f"No closing rate recorded for {code} at {period_end}."') == [(1, "period_end")]
    assert raw_days("""x = f"Client: {c}, was due on {task.get('due_date', 'Not set')}." """) == [(1, "task.get('due_date', 'Not set')")]
    assert raw_days("""x = f"This supplier already has bill {no} dated {str(row.get('bill_date') or '')[:10]}." """) == [(1, "str(row.get('bill_date') or '')[:10]")]
    assert raw_days("x = f' on {filed_on}'") == [(1, "filed_on")], "a piece of a sentence, joined to the rest elsewhere"
    assert raw_days('x = f"Year to {fy_end}"') == [(1, "fy_end")]
    assert raw_days('x = f"{client}:{entry_date}"') == [], "a key has no words round it"
    assert raw_days('x = f"status.eq.Overdue,due_date.lt.{today.isoformat()}"') == [], "a filter is read by the database"
    assert raw_days('x = f"cash-flow-statement-{start}-to-{end}"') == [], "a file's name sorts"
    assert raw_days('x = f"as_of must be YYYY-MM-DD, got {as_of}"') == []
    assert raw_days('x = f"Furnished on {day_text(filed_on)}, on or before the due date."') == []


def test_no_module_writes_a_day_in_figures_a_person_could_read_either_way_round():
    wrong = [f"{f.relative_to(API).as_posix()}:{n}" for folder in FOLDERS for f in sorted((API / folder).rglob("*.py"))
             for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1) if re.search(r"""strftime\(["']%d[-/]%m[-/]%Y""", line)]
    assert not wrong, "write it with domain.day_text.day_text: " + ", ".join(wrong)


@pytest.mark.parametrize("given, said", [
    (date(2025, 5, 7), "07 May 2025"), ("2025-05-07", "07 May 2025"), (date(26, 4, 1), "01 Apr 0026"),
    (datetime(2026, 3, 31, 20, 10, tzinfo=timezone.utc), "01 Apr 2026"), ("2026-03-31T20:10:00+00:00", "01 Apr 2026"),
    ("Not set", "Not set"), ("31-02-2026", "31-02-2026"), (None, "a day not recorded"), ("", "a day not recorded"),
])
def test_a_day_is_written_as_the_screens_write_one(given, said):
    assert day_text(given) == said
