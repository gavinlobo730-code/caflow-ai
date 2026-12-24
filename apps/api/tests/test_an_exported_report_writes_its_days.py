"""A day in a file made from a report: words on a page, and a real date in a spreadsheet (POST-A-797, 24-12-2026).

The PDF printed `2026-04-05` where the screen beside it said `05 Apr 2026`, and Excel got the same letters as text, which sorts but filters by nothing. A `DATE` column
holds the day as it is stored; each file writes it its own way."""
from __future__ import annotations

import datetime as dt
import io

import pytest
from openpyxl import load_workbook

from domain.reporting import export_builders as B
from domain.reporting.export_document import DATE, EMPHASIS, TEXT, Column, ReportDocument, Row, Table, cell_text
from services.report_xlsx_service import DAY_FORMAT, build_report_xlsx


def _doc(*rows) -> ReportDocument:
    return ReportDocument(report_id="x", title="X", subject="", period="", file_stem="x", sheet_name="X",
                          tables=(Table((Column("date", "Date", DATE), Column("what", "What", TEXT)), tuple(rows)),))


def test_a_page_prints_the_day_in_words_and_a_total_row_its_own():
    assert cell_text(DATE, "2026-04-05") == "05 Apr 2026"
    assert cell_text(DATE, "") == "" and cell_text(DATE, None) == "", "a day that is not there prints nothing, as it did"
    assert cell_text(DATE, "Total") == "Total"


def test_a_spreadsheet_gets_a_date_it_can_sort_and_filter():
    out = build_report_xlsx(_doc(Row(("2026-04-05", "a")), Row(("", "b")), Row(("Total", "")), Row((None, "c"), EMPHASIS)), holder={"legal_name": "A"}, firm={"name": "F"})
    ws = load_workbook(io.BytesIO(out)).worksheets[0]
    assert ws["A2"].value == dt.datetime(2026, 4, 5) and ws["A2"].number_format == DAY_FORMAT
    assert ws["A3"].value in (None, "") and ws["A4"].value == "Total" and ws["A5"].value is None


@pytest.mark.parametrize("start, end, said", [
    ("2026-04-01", "2027-03-31", "01 Apr 2026 to 31 Mar 2027"), ("2026-04-01", "", "From 01 Apr 2026"), ("", "2027-03-31", "To 31 Mar 2027"), ("", "", ""),
])
def test_the_period_at_the_head_is_in_words(start, end, said):
    assert B._span(start, end) == said


def test_every_column_that_holds_a_day_is_a_date_column():
    """By what the header says, so a new report's `Date` column cannot arrive as text."""
    import inspect
    import re
    named = re.findall(r'Column\("[^"]+", "([^"]*)", (\w+)', inspect.getsource(B))
    days = [(label, kind) for label, kind in named if re.search(r"\bdate\b|^From$|^To$|^Due by$", label, re.I)]
    assert len(days) >= 8 and {kind for _, kind in days} == {"DATE"}, days
