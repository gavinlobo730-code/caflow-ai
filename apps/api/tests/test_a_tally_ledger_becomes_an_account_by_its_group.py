"""Which account a Tally ledger becomes, by the group it is under (POST-C-155): the type, the kind, and the line of the balance sheet the kind gives."""
from __future__ import annotations

import pytest

from domain.banking import account_kind
from domain.reporting import schedule_iii
from domain.tally import export_reader, ledger_groups as lg
from domain.tally.ledger_groups import Group, Place, place

#: Tally's 28 groups, less the two whose ledgers are customers and suppliers -> the Schedule III line each kind of account gives, and whether the
#: kind SAYS so ("subtype") or the account only lands on an "Other" line because nothing says more ("residual"), which the statements count aloud.
CAPTIONS = {
    "branch / divisions": ("Other current liabilities", "residual"), "capital account": ("Share capital", "subtype"),
    "reserves & surplus": ("Reserves and surplus", "subtype"), "current assets": ("Other current assets", "residual"),
    "bank accounts": ("Cash and cash equivalents", "subtype"), "cash-in-hand": ("Cash and cash equivalents", "subtype"),
    "deposits (asset)": ("Other current assets", "residual"), "loans & advances (asset)": ("Short-term loans and advances", "subtype"),
    "stock-in-hand": ("Inventories", "subtype"), "current liabilities": ("Other current liabilities", "residual"),
    "duties & taxes": ("Other current liabilities", "residual"), "provisions": ("Short-term provisions", "subtype"),
    "direct expenses": ("Other expenses", "residual"), "indirect expenses": ("Other expenses", "residual"),
    "purchase accounts": ("Cost of materials consumed", "subtype"), "direct incomes": ("Revenue from operations", "subtype"),
    "indirect incomes": ("Other income", "subtype"), "sales accounts": ("Revenue from operations", "subtype"),
    "fixed assets": ("Property, Plant and Equipment", "subtype"), "investments": ("Non-current investments", "subtype"),
    "loans (liability)": ("Long-term borrowings", "subtype"), "bank od a/c": ("Short-term borrowings", "subtype"),
    "secured loans": ("Long-term borrowings", "subtype"), "unsecured loans": ("Long-term borrowings", "subtype"),
    "misc. expenses (asset)": ("Other current assets", "residual"), "suspense a/c": ("Other current liabilities", "residual"),
}


def test_every_group_tally_ships_has_its_place_and_its_line():
    assert {g: schedule_iii.classify(kind, subtype) for g, (kind, subtype) in lg.PLACES.items()} == CAPTIONS
    assert len(lg.PLACES) == 26, "Tally ships 28 groups; two of them hold parties"
    assert not {g for g in ("Sundry Debtors", "Sundry Creditors") if g.lower() in lg.PLACES or export_reader.party_kind(g, {}) is None}, (
        "a ledger there is a customer or a supplier, never an account")
    assert {lg.BANK_ACCOUNTS, lg.BANK_OD, lg.STOCK_IN_HAND, lg.DUTIES_AND_TAXES} | lg.LOANS <= set(lg.PLACES)


def test_a_bank_and_an_overdraft_are_what_the_bank_screen_takes():
    """The CA picks these ledgers for the bank account, and that screen refuses one of any other shape (POST-A-492)."""
    assert lg.PLACES[lg.BANK_ACCOUNTS] == account_kind.ledger_shape_for(account_kind.CURRENT)
    assert lg.PLACES[lg.BANK_OD] == account_kind.ledger_shape_for(account_kind.OVERDRAFT)
    for group in (lg.BANK_ACCOUNTS, lg.BANK_OD):
        assert account_kind.ledger_problem_for_a_bank(*lg.PLACES[group]) is None


TREE = {
    "Fixed Assets": Group("", "Fixed Assets", debit=True), "Works": Group("Fixed Assets", ""), "Machines": Group("Works", ""),
    "Our banks": Group("Current Assets", "Bank OD A/c"), "Current Assets": Group("", "Current Assets", debit=True),
    "Loop A": Group("Loop B", ""), "Loop B": Group("Loop A", ""), "Orphan": Group("Not in the file", ""),
    "Own asset": Group("", "", debit=True), "Own debt": Group("", ""), "Own cost": Group("", "", revenue=True, debit=True), "Own income": Group("", "", revenue=True),
}


@pytest.mark.parametrize("group, want", [
    ("Machines", Place("Asset", "Fixed Asset", "Fixed Assets")), ("Our banks", Place("Liability", "Bank Overdraft", "Bank OD A/c")),
    ("Secured Loans", Place("Liability", "Long Term Loan - Secured", "Secured Loans")),
    ("Own asset", Place("Asset", None, "Own asset")), ("Own debt", Place("Liability", None, "Own debt")),
    ("Own cost", Place("Expense", None, "Own cost")), ("Own income", Place("Revenue", None, "Own income")),
    ("Orphan", None), ("Loop A", None), ("Nowhere", None),
], ids=lambda v: v if isinstance(v, str) else "")
def test_the_nearest_group_tally_named_decides_at_any_depth(group, want):
    assert place("A ledger", "", group, TREE) == want


def test_the_ledgers_own_name_is_never_read_but_for_the_one_tally_keeps_under_no_group():
    assert place("Bank of India", "", "Capital Account", {}) == Place("Equity", "Capital", "Capital Account")
    assert place("Profit & Loss A/c", "", "", {}) == Place("Equity", "Reserves & Surplus", "Profit & Loss A/c")
    assert place("Result b/f", "Profit & Loss A/c", "", {}).account_type == "Equity", "renamed, it is still Tally's"
    assert place("Cash", "", "", {}) is None
