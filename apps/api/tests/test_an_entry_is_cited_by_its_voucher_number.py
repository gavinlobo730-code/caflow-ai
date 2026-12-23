"""An entry is cited by the running number it took when posted, everywhere a person reads it (POST-B-178). The number is migration 863's,
proven on real Postgres in `test_863_a_voucher_takes_its_number_when_it_is_posted_pg.py`; this is what is done with it."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from domain.accounting import journal_source as JS
from domain.accounting.voucher_numbers import MADE_UP_REFERENCE, cited_as
from domain.reporting import Account, InMemoryLedgerSource, JournalEntry, JournalLine, ReportingService
from domain.reporting.export_builders import day_book_document, ledger_document

API = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("voucher, reference, said", [
    ("RV/26-27/0004", "RCPT-0007", "RV/26-27/0004 · RCPT-0007"),
    ("JV/26-27/0001", "MJ-0A1B2C3D", "JV/26-27/0001"),
    ("CV/26-27/0002", "BANK-0a1b2c3d-0000-4000-8000-00000000abcd", "CV/26-27/0002"),
    ("JV/26-27/0001", "MJ-RENT", "JV/26-27/0001 · MJ-RENT"),
    ("JV/26-27/0001", None, "JV/26-27/0001"),
    (None, "INV-0042", "INV-0042"),
    (None, "MJ-0A1B2C3D", "MJ-0A1B2C3D"),
    (None, None, ""),
])
def test_how_an_entry_is_cited(voucher, reference, said):
    assert cited_as(voucher, reference) == said


def test_the_screen_leaves_out_the_same_made_up_references():
    ts = (API.parent / "web" / "lib" / "accounting" / "entryNumber.ts").read_text()
    assert re.search(r"MADE_UP_REFERENCE = /(.+)/;", ts).group(1) == MADE_UP_REFERENCE.pattern


def test_the_products_own_keys_are_the_ones_left_out():
    """The two shapes are the ones the writers still make, or the pattern has outlived them."""
    manual = (API / "services" / "manual_journal_service.py").read_text()
    assert 'f"MJ-{uuid.uuid4().hex[:8].upper()}"' in manual
    assert re.search(r'f"BANK-\{', (API / "services" / "bank_posting_service.py").read_text())


def test_the_day_book_the_ledger_and_their_files_carry_it():
    accounts = [Account("cash", "1000", "Cash", "Asset", "Cash"), Account("rent", "5000", "Rent", "Expense", "Rent")]
    entries = [JournalEntry(id="e1", entry_date="2026-06-15", client_id="C", firm_id="F", entry_type="Journal", reference_no="MJ-0A1B2C3D",
                            voucher_no="JV/26-27/0001", narration="Rent", created_at="1", source_type=JS.MANUAL,
                            lines=(JournalLine("rent", 100, 0), JournalLine("cash", 0, 100))),
               JournalEntry(id="e2", entry_date="2026-06-16", client_id="C", firm_id="F", entry_type="Journal", reference_no="INV-9",
                            narration="Sale", created_at="2", source_type=JS.SALES_INVOICE,
                            lines=(JournalLine("rent", 100, 0), JournalLine("cash", 0, 100)))]
    svc = ReportingService(InMemoryLedgerSource(accounts=accounts, entries=entries))
    book = svc.day_book("F", "C", "2026-04-01", "2027-03-31")
    assert [e["voucher_no"] for e in book["entries"]] == ["JV/26-27/0001", None]
    led = svc.ledger("F", "C", "rent", "2026-04-01", "2027-03-31")
    assert [ln["voucher_no"] for ln in led["lines"]] == ["JV/26-27/0001", None]
    for doc in (day_book_document(book), ledger_document(led)):
        at = [c.key for c in doc.tables[0].columns].index("ref")
        cells = [r.cells[at] for r in doc.tables[0].rows]
        assert "JV/26-27/0001" in cells and "INV-9" in cells and not any("MJ-" in str(c) for c in cells)
