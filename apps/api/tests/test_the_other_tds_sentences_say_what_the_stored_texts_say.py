"""The TDS sentences outside the engine, the services and the screens are the stored texts' own (POST-A-732, the TDS pass, area 4, read 24-12-2026).

WHAT WAS WRONG, each against the text that settles it
    * EVERY 194-series row on a FY 2026-27 statement was labelled s.393(1). Section 393 has three Tables: (1) payments to a resident, (2)
      to a non-resident, (3) to any person, and winnings (194B), lottery commission (194G) and a partner's remuneration (194T) are in
      the third. The payment code beside the label was right, so the row disagreed with itself. Section 193, which IS in (1), had no
      label at all and was named as a gap.
    * The AI was told "Rates and thresholds did NOT change with the renumbering". The Finance Act 2026 s.85 changed the rates of tax
      collected at source from the same day: scrap, liquor, coal, lignite and iron ore 1% to 2%, tendu leaves 5% to 2%.
    * The copilot's stand-in answer put every TDS return on "the 31st of the month following each quarter end" (the fourth quarter's is
      31 May) and Form 16 within 15 days of it (it is once a year, by 15 June).
    * The capital-gains note said the 1% TDS on a virtual digital asset applies "on every transaction". Section 194S(3) excuses a year's
      consideration up to a limit.
    * A receipt's ledger line said the customer's TDS was under s.194J, a section nobody had recorded.
    * A salary quarter with no challan was told the tax "is held in trust", which neither Act says of tax deducted; s.200(3) puts the
      statement after the payment.
    * The salary working papers for FY 2026-27 were headed, named or refused as Form 24Q, and a person was sent to file them on TRACES.
"""
from __future__ import annotations

import pathlib
import re
from datetime import date

import pytest

from domain.ai import statutory_brief
from domain.ai_copilot_service import AICopilotService
from domain.compliance_engine import tds_return_due_dates_for_fy
from domain.income_tax.capital_gains_engine import compute_capital_gains
from domain.payroll import annexure2, exceptions, form24q, identity
from domain.tds import section_rates, vocabulary

_ROOT = pathlib.Path(__file__).resolve().parents[3]
_SOURCES = _ROOT / "docs/compliance/sources"


def _flat(path: str) -> str:
    return " ".join(" ".join(p.read_text(encoding="utf-8", errors="ignore").split()) for p in sorted(_SOURCES.glob(path)))


# ── the sub-section of s.393 ─────────────────────────────────────────────────

def _printed_section_by_code() -> dict[str, set[str]]:
    """Each payment code and the section the Protean specifications print beside it: "| 393(3) [Table: Sl. No.  7] | 1067"."""
    out: dict[str, set[str]] = {}
    for path in (_SOURCES / "protean").glob("form-number-1*.txt"):
        for section, code in re.findall(r"\|\s*(39\d\(\d\))\s*\[Table[^|]*\|\s*(\d{4})\b", path.read_text(encoding="utf-8", errors="ignore")):
            out.setdefault(code, set()).add(section)
    return out


def test_every_section_the_registry_holds_is_labelled_by_the_table_its_payment_code_is_in():
    """The label and the code sit side by side on one row, so the specification that prints them together judges both."""
    printed = _printed_section_by_code()
    assert printed["1067"] == {"393(3)"} and printed["1023"] == {"393(1)"}, "the reader reads the file"
    judged = 0
    for key, rule in section_rates.tds_rates_for("2026-27").sections.items():
        code, _gap = vocabulary.payment_code_for(key, rate_bps=rule.company_rate_bps)
        if not key.startswith("19") or key == "192" or code is None:
            continue
        assert printed[code] == {vocabulary.section_code(key, fy_label="2026-27")}, (key, code)
        judged += 1
    assert judged >= 14


@pytest.mark.parametrize("key,section", [
    ("193", "393(1)"), ("194J(BA)", "393(1)"), ("194-IA", "393(1)"), ("194B", "393(3)"), ("194G", "393(3)"), ("194N", "393(3)"),
    ("194T", "393(3)"), ("194E", "393(2)"), ("194LC", "393(2)"),
])
def test_which_table_a_1961_section_went_to(key, section):
    assert vocabulary.section_code(key, fy_label="2026-27") == section
    assert vocabulary.vocabulary_for("2026-27").section(key) == section
    assert vocabulary.section_code(key, fy_label="2025-26") == key


@pytest.mark.parametrize("key", ["194LBA", "194LBB", "194LBC", "194ZZ"])
def test_a_section_whose_table_the_payee_decides_or_that_nobody_read_is_refused(key):
    with pytest.raises(vocabulary.VocabularyError):
        vocabulary.section_code(key, fy_label="2026-27")


def test_393_3_has_no_reverse_either():
    with pytest.raises(vocabulary.VocabularyError, match="no single 1961-Act section"):
        vocabulary.section_1961_for("393(3)")


# ── what the AI is told ──────────────────────────────────────────────────────

def test_the_ai_is_told_the_collection_rates_moved_and_which_table_a_partner_is_in():
    fa = _flat("income-tax/finance-act-2026-part-1.txt")
    assert "against Sl. No. 4, in column D, for the figure and symbol “1%”, the figure and symbol “2%” shall be substituted" in fa
    assert "against Sl. No. 2, in column D, for the figure and symbol “5%”, the figure and symbol “2%” shall be substituted" in fa
    block = statutory_brief.act_transition_block()
    assert "did NOT change with" not in block
    assert "s.85 of the Finance Act 2026" in block and "scrap" in block and "collects 2%" in block
    assert "s.194T -> s.393(3)" in block and "remuneration s.393(3)" in block


def test_the_copilots_stand_in_answer_gives_the_engines_dates_and_the_rules_certificate_days():
    r62 = _flat("income-tax/income-tax-rules-1962-part-*.txt")
    assert "Within fifteen days from the due date for furnishing the statement of tax deducted at source under rule 31A" in r62
    said = AICopilotService()._mock_response("when is the TDS return due?")
    for row in tds_return_due_dates_for_fy(2027):
        assert f"{row['due_date'].day} {row['due_date']:%B}" in said, row
    assert "31st of the month" not in said
    assert "Form 16 (130), once a year, by 15 June" in said and "within 15 days of the return's due date" in said


# ── notes, narrations and refusals ───────────────────────────────────────────

def test_the_tax_on_a_virtual_digital_asset_says_its_tds_has_a_limit():
    act61 = _flat("income-tax/ita-1961-pages-*.txt")
    assert "does not exceed ten thousand rupees during the financial year" in act61
    note = compute_capital_gains(asset_type="vda", purchase_date=date(2025, 5, 1), sale_date=date(2025, 9, 1),
                                 purchase_cost_paise=100_000_00, sale_value_paise=150_000_00).note
    assert "every transaction" not in note and "passes its limit" in note and "credit against this tax" in note


def _source(path: str) -> str:
    return (_ROOT / "apps/api" / path).read_text(encoding="utf-8")


def test_a_ledger_line_names_no_section_nobody_recorded():
    kernel = _source("services/phase2_journal_service.py")
    assert '"TDS deducted by the customer — receivable"' in kernel
    assert "receivable (IT Act §194J)" not in kernel and "payable 24Q" not in kernel
    assert "§194C/194J]" not in _source("routers/year_end_notes.py")


def test_the_salary_papers_are_named_by_the_years_own_form():
    ann = annexure2.AnnexureII()
    new, old = (annexure2.to_csv(ann, financial_year=fy).decode("utf-8-sig") for fy in ("2026-27", "2025-26"))
    assert "Form 138" in new and "24Q" not in new and "Form 130" in new
    assert "Form 24Q Annexure II" in old and "Form 16 Part B" in old
    _block, problems = identity.deductor_block({}, {}, form_no="138")
    assert len(problems) == 4 and not [p for p in problems if "24Q" in p] and all("Form 138" in p for p in problems)
    paper = form24q.to_csv(form24q.Form24QSource(), financial_year="2026-27", quarter="Q1").decode("utf-8-sig")
    assert "File on the e-filing portal (incometax.gov.in)" in paper and "TRACES" not in paper
    assert "in trust" not in _source("domain/payroll/form24q.py")
    assert "shall, after paying the tax deducted to the credit of the Central Government within the prescribed time, prepare such statements" in _flat(
        "income-tax/ita-1961-pages-*.txt")
    no_pan = {"id": "e", "name": "A", "pan": ""}
    blocks = {fy: [r["blocks"] for r in exceptions.for_employee(no_pan, fy=fy) if r["kind"] == "pan"] for fy in ("2025-26", "2026-27")}
    assert blocks == {"2025-26": ["Form 24Q"], "2026-27": ["Form 138"]}


def test_a_maturing_deposit_does_not_say_the_product_lacks_the_limits_it_holds():
    assert "holds only the general one" not in _source("domain/risk/register.py")
    assert section_rates.tds_rates_for("2026-27").sections["194A"].class_thresholds_paise, "the limits are held"
