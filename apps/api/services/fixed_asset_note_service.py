"""The year's movement of a client's fixed assets, with what was revalued and impaired: the reads behind the year-end note, the register's own report and the income-tax return's
gross block. The arithmetic is `domain/reporting/fixed_asset_movement`'s and the words `domain/fixed_assets/value_disclosure`'s.

`through_the_profit` is the other half: what fixed assets put through the profit and loss account besides depreciation, off the ledger."""
from __future__ import annotations

from typing import Optional

from core.db_paging import fetch_all
from core.db_provider import privileged_for
from core.observability import capture_soft_failure
from domain.fixed_assets import value_disclosure
from domain.income_tax import bridge_fixed_assets
from domain.reporting import fixed_asset_movement
from services import control_ledger_service
from services import fixed_asset_valuation_service as valuations
from services.fixed_asset_accumulated_ledger import ledger_monthly_credit


def _charged_by_year(db, firm_id: str, client_id: str, rows: list[dict], fy_start: Optional[str]) -> Optional[dict[str, dict[int, int]]]:
    """{asset id: {the year its financial year starts in: what it was charged}}, off the ledger's own depreciation entries, summed by the database. Asked only where an asset has been
    charged in a later year than the one looked at; None where it could not be read, which the movement then says."""
    if not fy_start or not any(str(r.get("depreciation_fy") or "")[:4] > fy_start[:4] for r in rows):
        return {}
    try:
        got = privileged_for(db).rpc("fixed_asset_charges_by_year", {"p_firm_id": firm_id, "p_client_id": client_id, "p_from": fy_start}).execute().data or {}
        return {str(asset): {int(year): int(paise) for year, paise in years.items()} for asset, years in got.items()}
    except Exception as exc:  # noqa: BLE001 - the note goes on without it and says what it does not know
        capture_soft_failure(exc, operation="fixed_asset_note.charged_by_year", firm_id=firm_id, client_id=client_id)
        return None


def movement_of(db, firm_id: str, client_id: str, fy_end: Optional[str], *, label: str) -> tuple[fixed_asset_movement.Movement, list[str]]:
    """(the movement by class, what the note says of the revaluations and impairments behind it). Every asset is read, those sold included; a soft-deleted one was never there."""
    rows = fetch_all(lambda: db.table("fixed_assets").select("*").eq("firm_id", firm_id).eq("client_id", client_id).is_("deleted_at", "null"), label=label)
    entries = valuations.value_changes_on(db, firm_id, client_id, [r["id"] for r in rows if r.get("id")])
    start, end = fixed_asset_movement.fy_window(fy_end)
    said: list[str] = []
    if entries and start and end:
        names = {str(r["id"]): ", ".join(str(r[k]) for k in ("asset_code", "asset_name") if r.get(k)) for r in rows}
        said = value_disclosure.sentences(valuations.for_the_note(entries, names), start, end)
    return fixed_asset_movement.movement_from_rows(rows, fy_end, entries, _charged_by_year(db, firm_id, client_id, rows, start)), said


def through_the_profit(db, firm_id: str, client_id: str, fy_start: str, fy_end: str) -> dict[str, int]:
    """{key of `bridge_fixed_assets`: what its ledger put through the profit between two month ends, a charge positive on an expense and an income on a revenue}. A client whose chart
    has no such ledger put nothing through it. Raises where a ledger could not be read."""
    out: dict[str, int] = {}
    for row in bridge_fixed_assets.ROWS:
        found = control_ledger_service.resolve(db, firm_id=firm_id, client_id=client_id, ledger=row.ledger)
        months = ledger_monthly_credit(db, firm_id, client_id, found.id) if found else []
        if months is None:
            raise ValueError(f"the monthly balances of {row.ledger.name} were not read")
        credited = sum(net for month, net in months if fy_start[:7] <= month[:7] <= fy_end[:7])
        out[row.key] = credited if row.ledger.account_type == "Revenue" else -credited
    return out
