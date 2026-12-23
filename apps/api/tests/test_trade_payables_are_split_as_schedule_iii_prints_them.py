"""Trade payables on the face, in the two parts Schedule III prints, and the three captions added with them (POST-A-595).

The sums are `public.trade_payables_by_supplier_class` (migration 867), which the real-Postgres module beside this one tests. This holds what
is done with them: the parts add up to the ledger's caption, nothing is shown while a supplier's class is not recorded, a difference between
the bills and the ledger is said, a failed read is said and logged, and the report, its files, the year-end statements, their PDF and a
snapshot all carry the same two figures.
"""
from __future__ import annotations

import io
import logging
import re
from pathlib import Path

import pytest

from domain.reporting import export_builders as B
from domain.reporting import trade_payables_split as split
from services import trade_payables_split_service as svc

SCHEDULE_III = (Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "companies-act"
                / "companies-act-2013-schedule-iii.txt")
DAY = "31 March 2026"


def _owed(msme=0, others=0, unclassified=0, suppliers=0):
    return {"msme_paise": msme, "others_paise": others, "unclassified_paise": unclassified, "unclassified_suppliers": suppliers}


def test_the_labels_are_the_schedules_own_words():
    text = re.sub(r"\s+", " ", SCHEDULE_III.read_text(encoding="utf-8"))
    for label in (split.LABEL_MSME, split.LABEL_OTHERS):
        assert label.split(") ", 1)[1] in text, label


def test_the_two_parts_add_up_to_the_caption():
    assert split.parts(10_00_000, _owed(msme=3_00_000, others=7_00_000), DAY) == (3_00_000, 7_00_000, [])


def test_neither_part_is_shown_while_a_supplier_has_no_class():
    msme, others, notes = split.parts(10_00_000, _owed(msme=3_00_000, others=6_00_000, unclassified=1_00_000, suppliers=2), DAY)
    assert (msme, others) == (None, None)
    assert "₹1,000.00" in notes[0] and "2 suppliers whose MSME class is not recorded" in notes[0] and DAY in notes[0]
    one = split.parts(10_00_000, _owed(unclassified=1_00_000, suppliers=1), DAY)[2][0]
    assert "1 supplier whose MSME class is not recorded" in one


def test_what_the_ledger_holds_beyond_the_bills_is_in_b_and_is_said():
    msme, others, notes = split.parts(12_00_000, _owed(msme=3_00_000, others=7_00_000), DAY)
    assert (msme, others) == (3_00_000, 9_00_000)
    assert "₹2,000.00 with no bill behind it is in (B)" in notes[0]


def test_bills_beyond_the_ledger_are_said_and_a_part_larger_than_the_caption_is_not_shown():
    msme, others, notes = split.parts(9_00_000, _owed(msme=3_00_000, others=7_00_000), DAY)
    assert (msme, others) == (3_00_000, 6_00_000) and "₹1,000.00 less than its bills" in notes[0]
    msme, others, notes = split.parts(2_00_000, _owed(msme=3_00_000, others=7_00_000), DAY)
    assert (msme, others) == (None, None) and "the split is not shown" in notes[0]


def test_a_read_that_failed_is_not_a_nil():
    assert split.parts(9_00_000, None, DAY) == (None, None, [split.UNREAD])


@pytest.mark.parametrize("caption", [0, 1, 99, 10_00_000])
@pytest.mark.parametrize("msme", [0, 1, 50])
def test_the_parts_always_add_up_or_are_both_unknown(caption, msme):
    a, b, _ = split.parts(caption, _owed(msme=msme, others=5), DAY)
    assert (a is None and b is None) or a + b == caption


# ── the service: one call for the days a statement covers, on the privileged client ──────────────────────────────────────────
class _Rpc:
    def __init__(self, answer):
        self.answer, self.calls = answer, []

    def rpc(self, name, params):
        self.calls.append((name, params))
        return self

    def execute(self):
        if isinstance(self.answer, Exception):
            raise self.answer
        return type("R", (), {"data": self.answer})()


@pytest.fixture
def database(monkeypatch):
    def use(answer):
        db = _Rpc(answer)
        monkeypatch.setattr(svc.db_provider, "service_db_or_none", lambda: db)
        return db
    return use


def _report(prior=True):
    line = {"label": "Trade payables", "paise": 10_00_000, "prior_paise": 4_00_000 if prior else None}
    other = {"label": "Other current liabilities", "paise": 2_00_000, "prior_paise": 0 if prior else None}
    money = {"label": "Share application money pending allotment", "paise": 5_00_000, "prior_paise": 0 if prior else None}
    return {"balance_sheet": {"equity_and_liabilities": [
                {"heading": "II. Share Application Money Pending Allotment", "lines": [money], "total_label": "Total share money",
                 "total_paise": 5_00_000, "prior_total_paise": 0},
                {"heading": "IV. Current Liabilities", "lines": [line, other], "total_label": "Total current liabilities",
                 "total_paise": 12_00_000, "prior_total_paise": 4_00_000}],
                "assets": [], "total_assets_paise": 17_00_000, "total_equity_liabilities_paise": 17_00_000, "is_balanced": True},
            "profit_and_loss": {"revenue": [], "expenses": []},
            "period": {"fy_start": "2025-04-01", "fy_end": "2026-03-31"},
            "comparatives": {"present": prior, "period": {"fy_start": "2024-04-01", "fy_end": "2025-03-31"}} if prior else None}


BOTH = {"2026-03-31": _owed(msme=3_00_000, others=7_00_000), "2025-03-31": _owed(msme=1_00_000, others=3_00_000)}


def test_the_report_carries_both_years_from_one_read(database):
    db = database(BOTH)
    out = svc.on_schedule_iii(_report(), "f1", "c1")
    line = out["balance_sheet"]["equity_and_liabilities"][1]["lines"][0]
    assert line["parts"] == [{"label": split.LABEL_MSME, "paise": 3_00_000, "prior_paise": 1_00_000},
                             {"label": split.LABEL_OTHERS, "paise": 7_00_000, "prior_paise": 3_00_000}]
    assert line["parts_notes"] == [split.CLASS_IS_TODAYS]
    assert db.calls == [("trade_payables_by_supplier_class", {"p_firm": "f1", "p_client": "c1", "p_dates": ["2026-03-31", "2025-03-31"]})]


def test_all_clients_together_has_no_split_and_asks_nothing(database):
    db = database(BOTH)
    out = svc.on_schedule_iii(_report(), "f1", None)
    assert "parts" not in out["balance_sheet"]["equity_and_liabilities"][1]["lines"][0] and db.calls == []


def test_with_no_service_database_the_report_claims_nothing(monkeypatch):
    monkeypatch.setattr(svc.db_provider, "service_db_or_none", lambda: None)
    assert "parts" not in svc.on_schedule_iii(_report(), "f1", "c1")["balance_sheet"]["equity_and_liabilities"][1]["lines"][0]


@pytest.mark.parametrize("answer", [RuntimeError("down"), None, {"2026-03-31": _owed()}])
def test_a_failed_read_is_said_and_logged_and_the_report_stands(database, caplog, answer):
    database(answer)
    with caplog.at_level(logging.ERROR, logger="caflow.reporting.trade_payables_split"):
        line = svc.on_schedule_iii(_report(), "f1", "c1")["balance_sheet"]["equity_and_liabilities"][1]["lines"][0]
    assert [p["paise"] for p in line["parts"]] == [None, None] and line["parts_notes"] == [split.UNREAD]
    assert line["paise"] == 10_00_000 and "trade_payables_split.read_failed" in caplog.text


# ── the files ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_the_file_prints_the_parts_under_the_figure_and_in_no_total(database):
    database(BOTH)
    doc = B.schedule_iii_document(svc.on_schedule_iii(_report(), "f1", "c1"))
    rows = [r.cells for t in doc.tables for r in t.rows]
    at = next(i for i, c in enumerate(rows) if c[0].strip() == "Trade payables")
    assert rows[at][1:] == (10_00_000, 4_00_000)
    assert [c[0].strip() for c in rows[at + 1:at + 3]] == [split.LABEL_MSME, split.LABEL_OTHERS]
    assert rows[at + 1][1:] == (3_00_000, 1_00_000) and rows[at + 2][1:] == (7_00_000, 3_00_000)
    assert ("Total current liabilities", 12_00_000, 4_00_000) in [tuple(c) for c in rows]
    assert split.CLASS_IS_TODAYS in " ".join(doc.notes)
    # One line under a heading is not printed again as its total.
    assert "Total share money" not in [c[0] for c in rows]


def test_the_file_says_a_part_is_not_known(database):
    database({d: _owed(unclassified=1_00_000, suppliers=1) for d in BOTH})
    doc = B.schedule_iii_document(svc.on_schedule_iii(_report(), "f1", "c1"))
    labels = [r.cells[0].strip() for t in doc.tables for r in t.rows]
    assert f"{split.LABEL_MSME}: not known yet" in labels
    assert "whose MSME class is not recorded" in " ".join(doc.notes)


# ── the year end ────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _statements(unit="thousands", trade=10_00_499_00, was=4_00_000_00):
    def year(paise):
        return {"balance_sheet": {"equity_and_liabilities": {"trade_payables": paise}, "assets": {}}}
    return {**year(trade), "fy_start": "2025-04-01", "fy_end": "2026-03-31",
            "comparatives": {**year(was), "fy_start": "2024-04-01", "fy_end": "2025-03-31"}, "rounding": {"unit": unit} if unit else None}


def test_the_year_end_parts_add_up_in_paise_and_in_the_printed_unit(database):
    database({"2026-03-31": _owed(msme=3_00_499_00, others=7_00_000_00), "2025-03-31": _owed(msme=1_00_000_00, others=3_00_000_00)})
    out = svc.on_year_end(_statements(), "f1", "c1")["trade_payables_split"]
    assert out["current"] == {"msme_paise": 3_00_499_00, "others_paise": 7_00_000_00}
    assert out["comparative"] == {"msme_paise": 1_00_000_00, "others_paise": 3_00_000_00}
    assert out["rounded"]["current"] == {"msme": 300, "others": 700}
    assert out["rounded"]["comparative"] == {"msme": 100, "others": 300}


def test_the_rounded_b_is_what_is_left_of_the_rounded_caption(database):
    # 1,500 and 1,500 are 3,000 together; each rounded on its own would be 2 and 2 against a printed 3.
    database({"2026-03-31": _owed(msme=1_500_00, others=1_500_00), "2025-03-31": _owed()})
    out = svc.on_year_end(_statements(trade=3_000_00, was=0), "f1", "c1")["trade_payables_split"]
    assert out["rounded"]["current"] == {"msme": 2, "others": 1}


def test_a_year_end_with_an_unclassified_supplier_shows_neither_part_in_either_form(database):
    database({d: _owed(unclassified=1_00_000, suppliers=1) for d in BOTH})
    out = svc.on_year_end(_statements(), "f1", "c1")["trade_payables_split"]
    assert out["current"] == {"msme_paise": None, "others_paise": None} and out["rounded"]["current"] == {"msme": None, "others": None}


def test_the_year_end_pdf_prints_the_parts_the_page_shows(database):
    from pypdf import PdfReader

    from services.year_end_financial_service import generate_financial_statements
    from services.year_end_pdf_service import generate_financial_statements_pdf
    from tests._books_statements import balanced_statements

    statements = {**balanced_statements(), "fy_end": "2026-03-31"}
    owed = statements["balance_sheet"]["equity_and_liabilities"]["trade_payables"]
    assert owed > 0 and callable(generate_financial_statements)
    database({"2026-03-31": _owed(msme=owed // 4, others=owed - owed // 4)})
    out = svc.on_year_end({**statements, "comparatives": None, "rounding": None}, "f1", "c1")
    pdf = generate_financial_statements_pdf({"client_name": "A Company", "financial_year": "2025-26", "status": "draft"}, out)
    text = " ".join(" ".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages).split())
    assert "total outstanding dues of micro enterprises and small enterprises" in text
    assert "creditors other than micro enterprises and small enterprises" in text


def test_a_snapshot_taken_before_the_split_still_prints():
    from services.year_end_pdf_service import _payables_parts

    assert _payables_parts({"balance_sheet": {}}) == ([], [])
