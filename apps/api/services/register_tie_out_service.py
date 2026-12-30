"""Fetches for the comparison of a client's fixed-asset register with its ledger (POST-B-227; the rule is
`domain/fixed_assets/register_tie_out`). It reads and never writes.

The ledger's side comes from the monthly balances the reports read (`account_period_balances`), a few rows a ledger whatever the volume. Which
ledgers are fixed assets is the balance sheet's own answer (`line_of`: the account's subtype, outranked by the CA's Schedule III mapping), so a
practice's own chart is read as its balance sheet reads it. An ARCHIVED ledger is asked too: its balance is still on the balance sheet.
"""
from __future__ import annotations

from core.db_paging import fetch_all
from domain.fixed_assets import register_tie_out as rule
from services.fixed_asset_accumulated_ledger import line_of


def _ledgers(db, firm_id: str, client_id: str) -> list[rule.LedgerBalance]:
    accounts = [r for r in fetch_all(
        lambda: (db.table("chart_of_accounts")
                 .select("id, account_code, account_name, account_type, account_subtype, schedule_iii_mapping")
                 .eq("firm_id", firm_id).or_(f"client_id.eq.{client_id},client_id.is.null").eq("account_type", "Asset")),
        label="register_tie_out.accounts") if line_of(r) in rule.LINES]
    if not accounts:
        return []
    held: dict[str, int] = {}
    for r in fetch_all(
            lambda: (db.table("account_period_balances").select("id, account_id, debit_paise, credit_paise")
                     .eq("firm_id", firm_id).eq("client_id", client_id).in_("account_id", [a["id"] for a in accounts])),
            label="register_tie_out.balances"):
        held[str(r["account_id"])] = held.get(str(r["account_id"]), 0) + int(r.get("debit_paise") or 0) - int(r.get("credit_paise") or 0)
    return [rule.LedgerBalance(account_code=a.get("account_code") or "", account_name=a.get("account_name") or "",
                               debit_paise=held.get(str(a["id"]), 0)) for a in accounts]


def tie_out(db, firm_id: str, client_id: str) -> dict:
    assets = fetch_all(
        lambda: (db.table("fixed_assets").select("id, purchase_cost_paise, accumulated_depreciation_paise, revaluation_paise, impairment_paise, is_disposed")
                 .eq("firm_id", firm_id).eq("client_id", client_id).is_("deleted_at", "null")),
        label="register_tie_out.assets")
    return rule.compare(assets, _ledgers(db, firm_id, client_id))
