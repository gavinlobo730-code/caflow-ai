"""Form No. 26, the tax-audit report under the Income-tax Act 2025, read against the Form 3CD register (POST-A-629).

WHAT CHANGES AND WHEN

    A tax audit for a year up to FY 2025-26 (AY 2026-27) is Form 3CA or 3CB with the statement of particulars in Form 3CD, under
    section 44AB of the 1961 Act. From tax year 2026-27 it is one form, Form No. 26, headed "Audit report and Statement of particulars
    required to be furnished under section 63" and "[See rule 47]": the report where the accounts are audited under another law is
    Part A, any other is Part B, and the particulars are Part C (the assessee) and Part D. The form is stored under
    docs/compliance/sources/income-tax/, and so is rule 47 (income-tax-rules-2026-pages-001-100.txt), which says the same.

WHAT THIS MODULE IS

    The register (`domain/income_tax/form_3cd`) keeps 3CD's clauses for every year, because they are the questions its engines answer.
    This says, for a year under the 2025 Act, which item of Form 26 each clause's answer goes to, which clauses that form no longer
    asks, and what it asks that no clause does. It computes nothing. `ITEM_WORDS` carries the form's own words for each item, and a
    test holds every one of them to the stored form, so an item number cannot be cited for something the form does not say there.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal
"""
from __future__ import annotations

from typing import Optional

from domain.tds import vocabulary

FORM_NAME = "Form No. 26"

#: Each item of Form 26 the map uses, with words the form prints for it (Part C is items 1 to 8, Part D is 9 to 53).
ITEM_WORDS: dict[str, str] = {
    "1": "Name", "2": "Address", "3": "Permanent Account Number", "4": "Status", "8": "Tax year",
    "9": "Relevant provision under which the audit", "10": "Whether the assessee has opted for",
    "11": "If assessee is a firm or an association", "12(a)": "Furnish nature of all businesses or professions",
    "12(b)": "Whether there is any change in the nature of", "12(c)": "Whether any cost audit was carried out",
    "12(d)": "Furnish particulars regarding turnover, gross profit", "13": "List of books of account maintained",
    "14": "Address at which such books of account are", "15": "Method of accounting employed in the tax year",
    "16": "Method of valuation of inventory employed", "17": "Whether any adjustment is required to be made to",
    "18": "Whether any disclosure is required as per ICDS", "19": "Whether the profit and loss account includes any",
    "20": "Particulars of amounts chargeable to income-tax but not credited to profit & loss account",
    "21": "Particulars of amount chargeable to income-tax under section 92(2)(m) but not credited to profit & loss account",
    "22": "Any capital asset converted into stock-in-trade", "23": "Any land or building or both transferred during the tax",
    "24": "Any amount borrowed through a negotiable instrument or", "25": "Any amount repaid (including interest on borrowed",
    "26": "Amount of deduction inadmissible in respect of the", "27(a)": "disallowable under sections 29, 31 &",
    "27(b)": "disallowable under section 29(1)(e)", "27(c)": "disallowable under section 34",
    "27(d)": "disallowable under section 35", "28": "Any penalty levied under any law in force in or outside",
    "29": "Whether any payment has been made or to be made to a", "30": "disallowable under section 36(4)",
    "31": "Amounts debited to profit and loss account in any", "32": "disallowable as per provisions of section 37(2)(a) to",
    "33(a)": "Amount of interest not allowable under section 23 of", "33(b)": "extent disallowable under section 37(2)(g)",
    "33(c)": "Amount disallowed under section 37(2)(g) in any", "34": "Amount allowable as deduction under various sections",
    "35": "Any amount of income of prior period credited to the", "36": "Depreciation allowable as per the Act in respect of each",
    "37": "Any brought forward loss or depreciation allowance", "38": "Any deductions admissible under Chapter VIII of the Act",
    "39": "Any utilisation of MAT/AMT credit available", "40": "Any primary adjustment to transfer price, as per section",
    "41": "Any expenditure incurred during the tax year by way of", "42": "disallowable as per section 60",
    "43": "Any remittances reported in Part-D of Form 145 during the", "44": "Any amount not to be included as income chargeable under",
    "45": "Whether any loan, deposit or specified sum taken or", "46": "Whether the assessee is required to furnish a statement in",
    "47": "Any transactions in unquoted share", "48": "Whether the assessee has paid any amount as advance or",
    "49": "Furnish all Tax deduction and collection account", "50": "Whether the assessee is required to deduct or collect",
    "51": "extent disallowable under section 35(b)(i)", "52": "Whether the assessee is liable to pay indirect tax like excise duty",
    "53": "Whether the assessee has a trading unit",
}

#: The form numbers two items one way where it asks and the other way where the particulars are entered. Part D asks at 20 for the
#: "Amount chargeable to income-tax under the head 'income from other sources' as per section 92(2)(m) but not credited to profit &
#: loss account" and at 21 for "Amounts chargeable to income-tax (other than covered in Sl. No. 20 above)"; the Schedule – Computation
#: of receipt/income heads its table of the other amounts 20 and its section 92(2)(m) table 21. The schedule's numbers are used here.
ITEMS_20_AND_21 = ("Items 20 and 21 are given as the form's schedule numbers them, where the particulars are entered: 20 is the table of "
                   "amounts not credited to the profit and loss account and 21 is the amount under section 92(2)(m). Part D's own two "
                   "questions carry the numbers the other way round.")

#: Clause of Form 3CD -> the items of Form 26 its answer goes to, in the form's order.
CLAUSE_ITEMS: dict[str, tuple[str, ...]] = {
    "1": ("1",), "2": ("2",), "3": ("3",), "4": ("52",), "5": ("4",), "6": ("8",), "7": ("8",), "8": ("9",), "8A": ("10",),
    "9": ("11",), "10": ("12(a)", "12(b)"), "11": ("13", "14"), "12": ("19",), "13": ("15", "17", "18"), "14": ("16",), "15": ("22",),
    "16": ("20", "21"), "17": ("23",), "18": ("36",), "19": ("34",),
    # Clause 20 is two questions: the bonus paid in place of profit (27(a), section 32(a)) and the employees' own fund money (27(b)).
    "20": ("27(a)", "27(b)"),
    # Clause 21 gathers what Form 26 asks apart: section 14 expenditure, gratuity and contingent liabilities, capital and personal
    # expenditure, tax not deducted, penalties, and payments in cash.
    "21": ("26", "27(a)", "27(c)", "27(d)", "28", "30", "31", "51"),
    "22": ("33(a)",), "23": ("29",),
    # Clauses 24 and 25 are the deemed profits of item 20's schedule, rows (iv) to (vi): sections 38, 48 and 49.
    "24": ("20",), "25": ("20",), "26": ("32", "33(b)", "33(c)"), "27": ("35",),
    # Clause 29A is row (vii) of item 20's schedule (section 92(2)(h), "Advance Forfeiture"); clause 29B is item 21, the amount
    # chargeable under section 92(2)(m) and not credited to the profit and loss account.
    "29A": ("20",), "29B": ("21",),
    "30": ("24", "25"), "30A": ("40",), "30B": ("41",),
    "31": ("45",), "32": ("37",), "33": ("38",), "34": ("49", "50"), "35": ("53",),
    # Rows (i) and (ii) of item 20's schedule: sections 2(40)(e) and 2(40)(f).
    "36A": ("20",), "36B": ("20",), "37": ("12(c)",), "40": ("12(d)",), "42": ("46",), "44": ("52",),
}

#: Clauses Form 26 has no item for. Stated, so a CA does not go looking and an answer already recorded is not taken for wanted.
NOT_ASKED: tuple[str, ...] = ("28", "29", "30C", "36", "38", "39", "41", "43")

#: What Form 26 asks that no clause of 3CD does, so nothing on this register answers it.
ASKED_ONLY_BY_FORM_26: tuple[tuple[str, str], ...] = (
    ("14", "The accounting software used, any cloud or other storage of the books with its location and internet address, whether rule "
           "46(8) was complied with, and where in India the backup server is"),
    ("39", "Use of minimum or alternate minimum tax credit"),
    ("42", "Amounts disallowable under section 60"),
    ("43", "Remittances reported in Part D of Form 145"),
    ("44", "Receipts not to be included as income under section 92(2)(m), with the reason"),
    ("47", "Purchases and sales of unquoted shares, with their book and fair market values"),
    ("48", "Advances and loans the assessee paid that section 2(40)(e) reaches"),
)


def applies_to(financial_year: str) -> bool:
    """Whether a year's tax audit is reported on Form 26: a tax year under the 2025 Act."""
    return vocabulary.act_for_fy(financial_year) == vocabulary.ACT_2025


def items_for(clause: str, financial_year: str) -> Optional[list[str]]:
    """The items of Form 26 a clause's answer goes to; an empty list where that form does not ask it; None for an earlier year."""
    return list(CLAUSE_ITEMS.get(clause, ())) if applies_to(financial_year) else None


def notice(financial_year: str) -> Optional[dict]:
    """What the register says about the form of its year, or None where the form is 3CD."""
    if not applies_to(financial_year):
        return None
    return {
        "form": FORM_NAME,
        "sentence": (f"For tax year {financial_year} the audit report is {FORM_NAME} under section 63 of the Income-tax Act 2025 (see rule "
                     f"47 of the Income-tax Rules 2026), not Forms 3CA, 3CB and 3CD. This register keeps Form 3CD's clauses and shows, beside "
                     f"each, the item of {FORM_NAME} its answer goes to. The section numbers in the clauses are the 1961 Act's. "
                     f"{ITEMS_20_AND_21}"),
        "asked_only_here": [{"item": item, "asks": asks} for item, asks in ASKED_ONLY_BY_FORM_26],
    }
