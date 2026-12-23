"""The control accounts the posting kernel finds by key: one vocabulary, and which standard-chart row carries each key (POST-B-174).

`chart_of_accounts.system_account_key` (migration 092) is how the posting kernel finds the receivable, payable, bank, GST, stock and
sales ledgers whatever a CA has renamed them to: `services/phase2_journal_service._find_account(pattern, system_key=...)` asks the key
first and the name pattern only for a chart nobody has keyed. Until POST-B-174 a firm onboarded through the product got no key on any
of these (the standard chart seeded only the payroll keys), so every posting fell back to the name, and a renamed "Trade Receivables"
stopped every sale. This module names, for each key the kernel asks, the account the standard chart seeds and the pattern the kernel
searches an unkeyed chart with (the posting's own, unchanged). The seed stamps the key on that row for a new firm, and migration 827
stamps it on an existing firm's row where exactly one firm-level active account is the answer, the rule migration 640 used for the
payroll ledgers, so no firm is moved onto a different account. `tests/test_control_accounts_carry_a_key.py` holds the migration's list
equal to this one and the patterns equal to the kernel's own calls.

Deliberately NOT here: the GST output keys (`gst_cgst`, `gst_sgst`, `gst_igst`), because the standard chart seeds ONE "GST Output Tax
Payable" for all three heads and stamping one of them on it would say that ledger is the CGST one; a firm that keeps three ledgers keys
them itself. The bank is keyed only on an ASSET account, because "%Bank%" also matches "Bank Charges".
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping


@dataclass(frozen=True)
class ControlLedger:
    key: str            # chart_of_accounts.system_account_key
    name: str           # the canonical name on the standard chart (services/coa_seed_service.STANDARD_COA)
    code: str           # its code on the standard chart
    pattern: str        # the ILIKE pattern the kernel searches an unkeyed chart with; "" where only the key is asked
    account_type: str   # the only account type that may carry the key
    what: str           # what the account is for, in a person's words


AR = ControlLedger("ar", "Trade Receivables", "1201", "%Trade Receivable%", "Asset", "what customers owe")
AP = ControlLedger("ap", "Trade Payables", "2001", "%Trade Payable%", "Liability", "what is owed to suppliers")
BANK = ControlLedger("bank", "Bank Account", "1101", "%Bank%", "Asset", "the bank account money is received into and paid from")
GST_INPUT = ControlLedger("gst_input", "GST Input Tax Credit", "1301", "%GST Input%", "Asset", "GST input tax credit")
# One ledger per head (POST-B-176), seeded for a new firm beside the one above, which then takes only what records no head. Found by
# `phase2_journal_service.gst_input_ledger`, by key alone: no name pattern may lead a purchase to a ledger the GST tie-out does not count.
GST_INPUT_CGST = ControlLedger("gst_input_cgst", "Input CGST", "1303", "", "Asset", "CGST input credit")
GST_INPUT_SGST = ControlLedger("gst_input_sgst", "Input SGST", "1304", "", "Asset", "SGST input credit")
GST_INPUT_IGST = ControlLedger("gst_input_igst", "Input IGST", "1305", "", "Asset", "IGST input credit")
CESS_INPUT = ControlLedger("gst_cess_input", "Compensation Cess Input Credit", "1302", "%Compensation Cess Input%", "Asset",
                           "compensation cess input credit")
CESS_OUTPUT = ControlLedger("gst_cess_output", "Compensation Cess Payable", "2010", "%Compensation Cess Payable%", "Liability",
                            "compensation cess payable")
TDS_RECEIVABLE = ControlLedger("tds_receivable", "TDS Receivable", "1401", "%TDS Receivable%", "Asset",
                               "tax customers deducted, claimable against the client's own tax")
INVENTORY = ControlLedger("inventory", "Inventory", "1202", "%Inventor%", "Asset", "stock in hand")
COGS = ControlLedger("cogs", "Cost of Goods Sold", "5000", "%Cost of Goods Sold%", "Expense", "the cost of goods sold")
REVENUE = ControlLedger("revenue", "Sales Revenue", "4001", "%Sales%", "Revenue", "sales")
ROUND_OFF = ControlLedger("round_off", "Round Off", "5015", "%Round Off%", "Expense", "the rounding of an invoice total")

#: The three seeded for a new firm only; an existing chart is not given them (the owner, 29-11-2026: no backfill).
GST_INPUT_BY_HEAD: tuple[ControlLedger, ...] = (GST_INPUT_CGST, GST_INPUT_SGST, GST_INPUT_IGST)
ALL: tuple[ControlLedger, ...] = (AR, AP, BANK, GST_INPUT, CESS_INPUT, CESS_OUTPUT, TDS_RECEIVABLE, INVENTORY, COGS, REVENUE,
                                  ROUND_OFF)
BY_KEY: Mapping[str, ControlLedger] = {ledger.key: ledger for ledger in (*ALL, *GST_INPUT_BY_HEAD)}
BY_CODE: Mapping[str, ControlLedger] = {ledger.code: ledger for ledger in (*ALL, *GST_INPUT_BY_HEAD)}
