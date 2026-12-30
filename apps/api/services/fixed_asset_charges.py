"""What a fixed asset's own depreciation entries charged, read back from the ledger."""
from __future__ import annotations

from typing import Any, Mapping

from core.db_paging import fetch_all_in
from domain.fixed_assets import charge


def charged_in(db, asset: Mapping[str, Any], first_month: str, last_month: str) -> int:
    """What this asset's live depreciation entries charged from one 'YYYY-MM' month to another."""
    prefix = f"FA-DEPN-{asset.get('asset_code') or str(asset['id'])[:8]}-"
    entries = fetch_all_in(
        lambda: db.table("journal_entries").select("id, reference_no").eq("firm_id", asset["firm_id"]).eq("client_id", asset["client_id"]).eq("is_reversed", False),
        "reference_no", [prefix + month for month in charge.months_in_range(first_month, last_month)], label="fixed_asset_charges.entries")
    lines = fetch_all_in(lambda: db.table("journal_lines").select("id, journal_entry_id, debit_paise"), "journal_entry_id", [e["id"] for e in entries],
                         label="fixed_asset_charges.lines") if entries else []
    return sum(int(line.get("debit_paise") or 0) for line in lines)
