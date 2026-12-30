"""The two lists of questions the product comes with (POST-A-207): one for a person's income-tax return and one for a month's GST. Data only.

THEY ASK FOR FACTS AND STATE NO LAW. No rate, no limit and no section number stands here: what a fact means for the return is decided on the tax and GST screens,
for the year or month the list is about, so a list never goes stale with a Finance Act. A firm that wants other questions copies one and changes it.
"""
from __future__ import annotations

from typing import Any, Optional


def _q(key: str, section: str, kind: str, words: str, *, only: Optional[tuple[str, str]] = None, required: bool = False, help: Optional[str] = None,
       work: Optional[str] = None, choices: Optional[list[str]] = None) -> dict[str, Any]:
    out: dict[str, Any] = {"key": key, "section": section, "kind": kind, "words": words, "required": required}
    if only:
        out["only_if"] = {"key": only[0], "is": only[1]}
    for name, value in (("help", help), ("work", work), ("choices", choices)):
        if value:
            out[name] = value
    return out


ITR: list[dict[str, Any]] = [
    _q("changed", "About you", "yes_no", "Did your address, phone, bank account or marital status change this year?", required=True),
    _q("changed_what", "About you", "words", "What changed?", only=("changed", "yes"), required=True, work="Update the client's details"),
    _q("refund_same", "About you", "yes_no", "Should any refund go to the same bank account as last year?", required=True),
    _q("refund_where", "About you", "words", "Which account? Give the bank, the account number and the IFSC.", only=("refund_same", "no"), required=True, work="Change the refund account"),
    _q("abroad", "About you", "yes_no", "Did you spend part of the year outside India?", required=True),
    _q("abroad_days", "About you", "number", "How many days were you in India between 1 April and 31 March?", only=("abroad", "yes"), required=True, work="Work out residential status from the days in India"),

    _q("salary", "Salary and pension", "yes_no", "Did you receive a salary or a pension?", required=True),
    _q("form16", "Salary and pension", "files", "Form 16 from each employer", only=("salary", "yes"), work="Enter salary from Form 16"),
    _q("two_jobs", "Salary and pension", "yes_no", "Did you change jobs during the year?", only=("salary", "yes"), required=True, work="Check that both employers' salary is taken"),
    _q("rent_paid", "Salary and pension", "yes_no", "Did you pay rent for the home you live in?", required=True),
    _q("rent_amount", "Salary and pension", "amount", "Rent paid in the year", only=("rent_paid", "yes"), required=True, work="Check the claim for rent paid"),
    _q("rent_landlord", "Salary and pension", "words", "The landlord's name, and PAN if you have it", only=("rent_paid", "yes")),
    _q("rent_proof", "Salary and pension", "files", "Rent receipts or the rent agreement", only=("rent_paid", "yes")),

    _q("house", "House property", "yes_no", "Do you own a house, flat or shop?", required=True),
    _q("house_what", "House property", "words", "Where is each one, and is it lived in, let out or empty?", only=("house", "yes"), required=True, work="Work out house property income"),
    _q("house_rent", "House property", "amount", "Rent received in the year", only=("house", "yes")),
    _q("house_tax", "House property", "amount", "Municipal tax you paid in the year", only=("house", "yes")),
    _q("home_loan", "House property", "yes_no", "Do you have a home loan?", only=("house", "yes"), required=True),
    _q("home_loan_paper", "House property", "files", "The bank's certificate of interest and principal for the year", only=("home_loan", "yes"), work="Enter home loan interest and principal"),

    _q("sold_shares", "Things you sold", "yes_no", "Did you sell shares, mutual funds or bonds?", required=True),
    _q("sold_shares_paper", "Things you sold", "files", "The broker's or fund's capital gains statement", only=("sold_shares", "yes"), work="Enter capital gains from the statement"),
    _q("sold_property", "Things you sold", "yes_no", "Did you sell land, a building or gold?", required=True),
    _q("sold_property_what", "Things you sold", "words", "What was sold, when and for how much, and when you had bought it", only=("sold_property", "yes"), required=True, work="Work out the capital gain on what was sold"),
    _q("sold_property_paper", "Things you sold", "files", "The sale and purchase papers", only=("sold_property", "yes")),
    _q("crypto", "Things you sold", "yes_no", "Did you sell or swap crypto or any other digital asset?", required=True),
    _q("crypto_paper", "Things you sold", "files", "The exchange's statement for the year", only=("crypto", "yes"), work="Enter gains on digital assets"),

    _q("interest", "Interest, dividends and other income", "yes_no", "Did you receive interest from a bank, a deposit, the post office or a loan you gave?", required=True),
    _q("interest_paper", "Interest, dividends and other income", "files", "Interest certificates or bank statements", only=("interest", "yes"), work="Enter interest income"),
    _q("dividend", "Interest, dividends and other income", "amount", "Dividends received in the year, if any", work="Enter dividends"),
    _q("other_income", "Interest, dividends and other income", "yes_no", "Any other income: commission, family pension, winnings, or gifts from people outside the family?", required=True),
    _q("other_income_what", "Interest, dividends and other income", "words", "From whom, and how much?", only=("other_income", "yes"), required=True, work="Enter the other income"),
    _q("business", "Interest, dividends and other income", "yes_no", "Did you run a business or a profession?", required=True),
    _q("business_books", "Interest, dividends and other income", "choice", "Where are its books?", only=("business", "yes"), required=True, choices=["With you, our accountant", "I keep them", "There are none"], work="Take the business income into the return"),

    _q("invested", "Payments that may reduce your tax", "yes_no", "Did you pay life insurance, put money in PPF or a tax-saving fund, or pay children's school fees?", required=True),
    _q("invested_paper", "Payments that may reduce your tax", "files", "The receipts", only=("invested", "yes"), work="Enter investments and payments from the receipts"),
    _q("health", "Payments that may reduce your tax", "amount", "Health insurance paid for yourself, your family or your parents, if any", work="Enter health insurance"),
    _q("nps", "Payments that may reduce your tax", "amount", "Your own payments into NPS, if any", work="Enter NPS"),
    _q("education_loan", "Payments that may reduce your tax", "amount", "Interest paid on an education loan, if any", work="Enter education loan interest"),
    _q("donations", "Payments that may reduce your tax", "files", "Donation receipts, if any", work="Enter donations from the receipts"),

    _q("foreign", "Outside India", "yes_no", "Did you hold a bank account, shares, property or anything else outside India at any time in the year?", required=True),
    _q("foreign_what", "Outside India", "words", "What, in which country, and any income from it", only=("foreign", "yes"), required=True, work="Fill in foreign assets and income"),

    _q("tax_paid", "Tax already paid", "files", "Challans for any advance tax or other income tax you paid yourself", work="Match the challans with the tax statement"),
    _q("else", "Anything else", "words", "Anything else we should know?", work="Read what the client added"),
]

GST: list[dict[str, Any]] = [
    _q("sales_all", "Sales", "yes_no", "Have you sent or entered every sales invoice of this month?", required=True),
    _q("sales_missing", "Sales", "words", "Which ones are still to come?", only=("sales_all", "no"), required=True, work="Wait for the missing sales invoices"),
    _q("sales_files", "Sales", "files", "The sales register or the invoices, if they are not entered here", work="Enter the sales sent as files"),
    _q("notes", "Sales", "yes_no", "Did you give or take back anything after invoicing: a return, a discount or a corrected bill?", required=True),
    _q("notes_what", "Sales", "words", "For which invoices, and how much?", only=("notes", "yes"), required=True, work="Raise the credit and debit notes"),
    _q("advance", "Sales", "yes_no", "Did you receive money in advance for something not yet invoiced?", required=True),
    _q("advance_what", "Sales", "words", "From whom, for what, and how much?", only=("advance", "yes"), required=True, work="Record the advances received"),
    _q("online", "Sales", "yes_no", "Did you sell through a website or app such as a marketplace?", required=True),
    _q("online_paper", "Sales", "files", "Its settlement report for the month", only=("online", "yes"), work="Check sales through the marketplace"),

    _q("bills_all", "Purchases and expenses", "yes_no", "Have you sent or entered every purchase and expense bill of this month?", required=True),
    _q("bills_missing", "Purchases and expenses", "words", "Which ones are still to come?", only=("bills_all", "no"), required=True, work="Wait for the missing purchase bills"),
    _q("bills_files", "Purchases and expenses", "files", "The bills, if they are not entered here", work="Enter the bills sent as files"),
    _q("imports", "Purchases and expenses", "yes_no", "Did you import goods, or pay anybody outside India for a service?", required=True),
    _q("imports_paper", "Purchases and expenses", "files", "The Bill of Entry or the foreign supplier's invoice", only=("imports", "yes"), work="Record the imports"),
    _q("self_tax", "Purchases and expenses", "yes_no", "Did you pay a goods transporter, a lawyer, or anybody else whose bill says you must pay the GST yourself?", required=True),
    _q("self_tax_what", "Purchases and expenses", "words", "Whom, and how much?", only=("self_tax", "yes"), required=True, work="Check the bills on which the client pays the tax"),
    _q("lost", "Purchases and expenses", "yes_no", "Were any goods lost, spoiled, given away free or used by the family?", required=True),
    _q("lost_what", "Purchases and expenses", "words", "Which goods, how many, and what happened to them?", only=("lost", "yes"), required=True, work="Reverse the credit on goods lost or given away"),

    _q("bank", "Bank", "files", "The bank statement for the month", work="Import the bank statement"),
    _q("else", "Anything else", "words", "Anything else about the month we should know?", work="Read what the client added"),
]

#: key -> (name, purpose, what it is for, the questions). The keys are what `client_questionnaires.list_key` stores.
BUILT_IN: dict[str, tuple[str, str, str, list[dict[str, Any]]]] = {
    "itr_season": ("Income-tax return: your year", "itr", "Everything we need to prepare your income-tax return. Leave anything you are not sure of and we will ask.", ITR),
    "gst_month": ("GST: your month", "gst", "A short check before we prepare this month's GST returns.", GST),
}
