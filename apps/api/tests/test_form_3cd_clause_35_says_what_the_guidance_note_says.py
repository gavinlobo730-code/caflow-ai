"""Form 3CD clause 35's percentage of yield says what the ICAI Guidance Note says (POST-A-659).

Read 18-12-2026 from the Guidance Note on Tax Audit under section 44AB (Revised 2023), the file recorded in
docs/compliance/sources/icai/README.md: paragraph 72.2 asks for the percentage of yield and gives no method, so it stays the CA's.
"""
from __future__ import annotations

from domain.income_tax import form_3cd_clause_35 as c35


def test_the_yield_note_cites_paragraph_72_2_and_computes_nothing():
    assert "paragraph 72.2" in c35.YIELD_NOTE and "not computed" in c35.YIELD_NOTE
    assert "for the CA's own figure" in c35.YIELD_NOTE
