"""A company credit card's balance on the balance sheet is said to be a reading, not the text's words (POST-A-726 point (11)).

Schedule III, Division I, names no credit card: note F lists "Loans repayable on demand ... from banks" under Short-term borrowings
and note G "Other payables" under Other current liabilities (the stored Schedule III, read 17-12-2026). The placement under
Short-term borrowings is an inference from the ICAI Guidance Note on Division I (Revised January 2022), para 8.6.1.2, cited and not
reproduced. The statement says so where the card is placed by the classifier, and not where the CA mapped the account.
"""
from __future__ import annotations

import pathlib
import re

from domain.reporting import builders
from domain.reporting.export_builders import balance_sheet_document
from domain.reporting.model import Account, ProjectedLine
from domain.reporting.schedule_iii import CREDIT_CARD_READING, presentation_readings

SCHEDULE_III = pathlib.Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "companies-act"


def test_schedule_iii_names_no_credit_card_and_lists_loans_repayable_on_demand():
    text = " ".join(p.read_text(encoding="utf-8") for p in SCHEDULE_III.glob("*schedule-iii*.txt"))
    assert text, "the stored Schedule III is missing, so the assertion below would pass vacuously"
    flat = re.sub(r"\s+", " ", text).lower()
    assert "loans repayable on demand" in flat
    assert "credit card" not in flat


def test_the_sentence_cites_the_paragraph_and_names_the_alternative():
    assert "para 8.6.1.2" in CREDIT_CARD_READING and "Revised January 2022" in CREDIT_CARD_READING
    assert "Other current liabilities is a defensible alternative" in CREDIT_CARD_READING
    assert "map the account on the Schedule III screen" in CREDIT_CARD_READING


def _line(subtype, basis="subtype", caption="Short-term borrowings", name="HDFC Corporate Card"):
    return {"account_name": name, "account_subtype": subtype, "schedule_iii_caption": caption, "schedule_iii_basis": basis}


def test_a_card_placed_by_the_classifier_is_a_reading_once_with_its_accounts():
    got = presentation_readings([_line("Credit Card"), _line("credit-card", name="ICICI Card"), _line("Overdraft", name="OD")])
    assert got == [{"caption": "Short-term borrowings", "accounts": ["HDFC Corporate Card", "ICICI Card"],
                    "sentence": CREDIT_CARD_READING}]


def test_a_card_the_ca_mapped_and_any_other_borrowing_are_not_readings():
    assert presentation_readings([_line("Credit Card", basis="mapping")]) == []
    assert presentation_readings([_line("Credit Card", caption="Other current liabilities", basis="mapping")]) == []
    assert presentation_readings([_line("Short Term Loan"), _line("Overdraft")]) == []


ACCOUNTS = {
    "bank": Account(id="bank", code="1100", name="HDFC Bank", type="Asset", subtype="Bank"),
    "card": Account(id="card", code="2300", name="HDFC Corporate Card", type="Liability", subtype="Credit Card"),
    "cap": Account(id="cap", code="3000", name="Share Capital", type="Equity", subtype="Share Capital"),
}


def _sheet(card_mapping=None):
    accounts = dict(ACCOUNTS)
    if card_mapping:
        a = accounts["card"]
        accounts["card"] = Account(id=a.id, code=a.code, name=a.name, type=a.type, subtype=a.subtype, schedule_iii_mapping=card_mapping)
    lines = [ProjectedLine("bank", 150_000_00, 0), ProjectedLine("card", 0, 50_000_00), ProjectedLine("cap", 0, 100_000_00)]
    return builders.balance_sheet(lines, accounts, "2027-03-31", "accrual")


def test_the_balance_sheet_carries_the_reading_and_its_export_prints_it():
    bs = _sheet()
    assert bs["is_balanced"]
    assert bs["readings"] == [{"caption": "Short-term borrowings", "accounts": ["HDFC Corporate Card"], "sentence": CREDIT_CARD_READING}]
    notes = balance_sheet_document(bs).notes
    assert any(n.startswith(CREDIT_CARD_READING) and n.endswith("Accounts: HDFC Corporate Card.") for n in notes), notes


def test_a_card_mapped_by_the_ca_carries_no_reading():
    bs = _sheet(card_mapping="Other current liabilities")
    assert bs["readings"] == []
    assert not any("credit card" in n for n in balance_sheet_document(bs).notes)
