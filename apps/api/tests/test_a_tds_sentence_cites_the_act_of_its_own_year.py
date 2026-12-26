"""A TDS sentence names the section and the rule of the Act its own year is under (POST-A-855, 26-12-2026).

THE DEFECT. The duties around a deduction (the TAN, the day it is paid over, the interest and the fee for being late, the certificate
that lowers it) were carried from the 1961 Act into the 2025 Act with new numbers. A sentence about tax deducted in May 2026 still sent the
reader to "§201(1A)(ii)", in an Act that does not govern that year.

THE RULES
    * The table's 2025 side is what the stored Act and Rules say, checked here against their text.
    * The DEDUCTION's date, or the statement's year, chooses the Act: tax deducted in March 2026 and paid in June is under the 1961 Act.
    * A sentence about no year names both. Nothing defaults to today.
    * No stored key changes.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pytest

from domain.compliance_engine import payroll_deposit_due_dates
from domain.tds import deposit_due, interest, vocabulary
from domain.tds.provisions import PROVISIONS, both, certificate, provision, salary_words, section_words

SOURCES = Path(__file__).resolve().parents[3] / "docs/compliance/sources/income-tax"


def _flat(name: str) -> str:
    return re.sub(r"\s+", " ", (SOURCES / name).read_text(encoding="utf-8"))


#: provision -> the words the 2025 Act or the 2026 Rules use at that number.
ACT_WORDS = {
    "tan": "397. (1)(a) Every person deducting or collecting tax shall apply for allotment of",
    "lower_certificate": "395. (1) Where tax is required to be deducted on any income or sum under",
    "in_default": "398. (1) If a person, including the principal officer of a company",
    "not_in_default": "shall not be deemed to be an assessee in default in respect of such tax, if the payee or buyer",
    "late_deduction": "(i) at 1% for every month or part of a month on the amount of such tax from the date on which such tax was deductible",
    "late_deposit": "(ii) at 1.5% for every month or part of a month on the amount of such tax from the date on which such tax was deducted",
    "duty_to_deposit": "shall pay the amount so deducted or collected or determined as per section 392(2)(b) to the credit of the Central Government",
    "credit_to_payee": "(5) The tax deducted at source or collected at source or sum referred to in section 392(2)(a) under this Chapter and paid to",
    "late_statement_fee_first": "(b) be paid before delivering or causing to be delivered the statement, as per sub-section (1)",
}
RULE_WORDS = {
    "deposit_date_march": "(a) on or before 30th April, where the income or amount is credited or paid, or debited or received in the month of March",
    "statement_date": "(4) The statements referred to in sub-rules (1) and (2) for the quarter of the financial year ending with the date",
    "accountants_form": "(a) in Form No. 149, for non-deduction or short deduction of tax",
}


@pytest.mark.parametrize("name", sorted(ACT_WORDS))
def test_the_2025_act_says_it_where_the_table_says_it_does(name):
    assert ACT_WORDS[name] in _flat("income-tax-act-2025.txt")


@pytest.mark.parametrize("name", sorted(RULE_WORDS))
def test_the_2026_rules_say_it_where_the_table_says_they_do(name):
    assert RULE_WORDS[name] in _flat("income-tax-rules-2026-pages-201-300.txt")


def test_the_year_or_the_day_chooses_and_nothing_defaults_to_today():
    assert provision("tan", fy_label="2025-26") == "IT Act s.203A"
    assert provision("tan", fy_label="2026-27") == "s.397(1) of the Income-tax Act 2025"
    assert provision("deposit_date", event_date=date(2026, 3, 31)) == "Rule 30(2)"
    assert provision("deposit_date", event_date=date(2026, 4, 1)) == "rule 218(2) of the Income-tax Rules 2026"
    for bad in ({}, {"fy_label": "2026-27", "event_date": date(2026, 4, 1)}):
        with pytest.raises(ValueError):
            provision("tan", **bad)


@pytest.mark.parametrize("name", sorted(PROVISIONS))
def test_a_sentence_about_no_year_names_both(name):
    old, new = PROVISIONS[name]
    said = both(name)
    assert old in said and new in said and "FY 2026-27" in said


def test_interest_is_named_by_the_deduction_not_the_deposit():
    def late(deducted, due, paid):
        return interest.interest_on_late_deposit(tax_paise=10_000_00, deducted_on=deducted, due_date=due, deposited_on=paid).reason
    old = late(date(2026, 3, 20), date(2026, 4, 30), date(2026, 6, 10))
    assert "§201(1A)(ii)" in old and "398" not in old
    new = late(date(2026, 5, 20), date(2026, 6, 7), date(2026, 7, 10))
    assert "Section 398(3)(a)(ii) of the Income-tax Act 2025 charges 1.5%" in new and "201(1A)" not in new
    never = interest.interest_on_late_deduction(tax_paise=1, deductible_on=date(2026, 5, 1), deducted_on=None).reason
    assert "s.398(2)" in never and "Form No. 149" in never and "26A" not in never
    # The limb is a key a screen and a test read, and it does not move.
    assert interest.LIMB_LATE_DEPOSIT == "201(1A)(ii)"


def test_the_worksheet_and_the_calendar_name_the_months_own_rule():
    may = deposit_due.build([], month="2026-05", due_date=date(2026, 6, 7), as_at=date(2026, 6, 1)).as_dict()
    march = deposit_due.build([], month="2026-03", due_date=date(2026, 4, 30), as_at=date(2026, 6, 1)).as_dict()
    assert may["due_date_rule"].startswith("rule 218(2)") and may["interest_rule"].startswith("s.398(3)")
    assert march["due_date_rule"] == "Rule 30(2)" and march["interest_rule"] == "§201(1A)(ii)"
    salary = {m: next(d["statute"] for d in payroll_deposit_due_dates(2026, m) if d["label"] == "TDS on salary") for m in (3, 5)}
    assert salary[3] == "IT Act §192 with Rule 30(2)"
    assert salary[5] == "s.392 of the Income-tax Act 2025 with rule 218(2) of the Income-tax Rules 2026"


def test_a_ledger_entrys_words_keep_the_key_beside_the_new_section():
    assert section_words("194C", event_date=date(2026, 3, 31)) == "IT Act §194C"
    assert section_words("194C", event_date=date(2026, 4, 1)) == "s.393(1) of the Income-tax Act 2025 (§194C)"
    assert section_words("NOPE", event_date=date(2026, 4, 1)) == "IT Act §NOPE", "a section with no recorded 2025 number claims none"
    assert salary_words("2026-03") == "IT Act §192" and salary_words("2026-04").startswith("s.392")
    assert "s.392" in salary_words("") and "§192" in salary_words("")


def test_a_certificate_is_named_by_the_section_it_was_issued_under():
    assert certificate("LDC-1", fy_label="2025-26") == "section 197 certificate LDC-1"
    assert certificate("LDC-1", event_date=date(2026, 4, 1)) == "certificate LDC-1 under section 395(1) of the Income-tax Act 2025"


def test_every_entry_the_kernel_writes_for_tds_takes_its_words_from_here():
    kernel = (Path(__file__).resolve().parents[1] / "services/phase2_journal_service.py").read_text(encoding="utf-8")
    code = "\n".join(line for line in kernel.splitlines() if not line.lstrip().startswith("#"))
    assert not re.search(r'f?"[^"\n]*IT Act §(19|\{)', code), "a narration writes the 1961 Act's section for every year"
    assert vocabulary.section_code("194C", fy_label="2025-26") == "194C"
