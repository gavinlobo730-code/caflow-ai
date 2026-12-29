"""Writing a file a person opens in a spreadsheet: what somebody typed stays text and never runs (POST-A-968).

WHY
    A spreadsheet takes a cell that begins with `=`, `+`, `-` or `@` for a formula; a tab or a carriage return in front is dropped before it decides. A formula can send
    the cell beside it to an address outside, or put a link where a CA expects words. And the words are strangers': anybody who pays a client one rupee writes the UPI
    remark that is in the bank's narration and from there in the books, a supplier's name comes from GSTR-2B, an employee writes what a claim was for. The file is
    opened by the CA, or by the bank or the auditor it was sent to.

ONE DOOR FOR A CSV
    `safe_writer(out)` is `csv.writer` with every text cell made safe: an apostrophe in front of one a spreadsheet would run. Six files made their own rule for it and
    five had none, which is why `tests/test_a_file_opened_in_a_spreadsheet_runs_nothing_somebody_typed.py` refuses a `csv.writer` anywhere else that is not named there
    with a reason (a file only a machine reads must keep its bytes). The browser's one writer (`apps/web/lib/export/csv.ts`) has the same rule, and
    `shared/spreadsheet-cell-vectors.json` holds the two to each other.

A NUMBER IS LEFT ALONE. "-1250.00" begins with a minus and has to stay a figure `=SUM()` can add, and so does "+919876543210".

A WORKBOOK NEEDS NO APOSTROPHE: its cells say what they are, so `keep_text_as_text` marks a text cell as text and the words stay exactly as they came.
"""
from __future__ import annotations

import csv
import re
from typing import Any, Iterable

_RUNS = ("=", "+", "-", "@", "\t", "\r")
#: A figure, grouped or not. `re.ASCII` with `fullmatch`: a digit of another script, or a line break after the figure, is not one.
A_NUMBER = re.compile(r"[-+]?[0-9][0-9,]*(\.[0-9]+)?", re.ASCII)


def would_run(text: str) -> bool:
    """Whether a spreadsheet would take this text for a formula. A dash alone is a dash."""
    return len(text) > 1 and text.startswith(_RUNS) and not A_NUMBER.fullmatch(text)


def safe_cell(value: Any) -> Any:
    """The value as a cell of a CSV: nothing for None, a number as it is, and text with an apostrophe in front where a spreadsheet would run it."""
    if value is None:
        return ""
    return "'" + value if isinstance(value, str) and would_run(value) else value


class SafeWriter:
    """`csv.writer`, each cell through `safe_cell`."""

    def __init__(self, out: Any, **how: Any):
        self._to = csv.writer(out, **how)

    def writerow(self, row: Iterable[Any]) -> None:
        self._to.writerow([safe_cell(cell) for cell in row])

    def writerows(self, rows: Iterable[Iterable[Any]]) -> None:
        for row in rows:
            self.writerow(row)


def safe_writer(out: Any, **how: Any) -> SafeWriter:
    return SafeWriter(out, **how)


def keep_text_as_text(workbook: Any) -> None:
    """Every string of an openpyxl workbook that could be read as a formula becomes a TEXT cell. Called once, just before the workbook is saved.

    Only strings are touched. A number is a `Decimal` or an `int`, so a negative balance stays a number `=SUM()` can add; and a string that does not begin with a trigger
    gains nothing at all, so ordinary narration is byte for byte what it was.
    """
    for sheet in workbook.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                if isinstance(cell.value, str) and cell.value.startswith(_RUNS):
                    # `data_type` first: assigning the value had already chosen "f" for a string beginning "=", and the writer goes by it. `quotePrefix` is Excel's own
                    # mark, so it also stays text when somebody presses F2 and Enter on it.
                    cell.data_type = "s"
                    cell.quotePrefix = True
