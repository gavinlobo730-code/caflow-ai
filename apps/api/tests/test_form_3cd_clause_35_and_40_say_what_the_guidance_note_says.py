"""Form 3CD clause 35's percentage of yield and clause 40's material-to-production ratio say what the ICAI Guidance Note says (POST-A-659).

Read 18-12-2026 from the Guidance Note on Tax Audit under section 44AB (Revised 2023), the file recorded in
docs/compliance/sources/icai/README.md: paragraph 72.2 asks for the percentage of yield and gives no method, so it stays the CA's;
paragraph 78.2 takes every clause 40 ratio "in terms of value only", 78.5 counts stores, spare parts and loose tools in material
consumed, 78.6 gives the value of finished goods produced, and 78.1 excuses a trading concern from the ratio. The ledger does not mark
which wages and expenses are manufacturing ones, so the clause 40 ratio is not computed either, and neither sentence says any longer
that the method is unknown where the Guidance Note gives it.
"""
from __future__ import annotations

from domain.income_tax import form_3cd_clause_35 as c35
from services import form_3cd_service as svc


def test_the_yield_note_cites_paragraph_72_2_and_computes_nothing():
    assert "paragraph 72.2" in c35.YIELD_NOTE and "not computed" in c35.YIELD_NOTE
    assert "for the CA's own figure" in c35.YIELD_NOTE


def test_the_clause_40_ratio_says_by_value_with_the_guidance_notes_paragraphs():
    said = svc._NO_PRODUCTION_RECORD
    for words in ("by value (paragraph 78.2)", "stores, spare parts and loose tools", "(78.5)", "(78.6)",
                  "a trading concern need not give it (78.1)", "not computed", "the CA computes it"):
        assert words in said, words
    assert "by quantity or" not in said, "the Guidance Note settles that the ratio is taken by value"
