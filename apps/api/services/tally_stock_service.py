"""A client's stock items, and what was on hand of each when the books began, brought in from Tally (POST-C-157).

TWO THINGS. The item goes on the client's catalogue with the unit, HSN code and GST rate Tally holds for it, and what Tally does not hold is left
empty and not assumed. What was on hand goes to the stock ledger through `inventory_service.seed_opening_balances_batch`, the way a product list
brought in from a spreadsheet does, which posts its value once for all of them (inventory against opening balance equity).

AN ITEM COMES IN EVEN WHERE ITS STOCK CANNOT. A quantity below nil, one with no cost, one in a unit that is not the item's own, and every quantity
where the opening day is shut or another day is already the books' first: the item is recorded, its stock is not, and the run says which and why.

AN HSN CODE THE FIRM DOES NOT KEEP IS LEFT OFF AND NAMED. A code on an item must be one of the firm's own library, where somebody read what it
covers and its rate; a code typed in Tally years ago is not that.

A PLACE IS NAMED AND NOT MADE. Stock at more than one of Tally's godowns comes in as one quantity: a godown here carries a State and the GST
registration it works under, which Tally's does not say.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Optional

from fastapi import HTTPException
from pydantic import ValidationError

from core.db_paging import fetch_all, fetch_all_in
from core.db_provider import privileged_for
from core.exceptions import document_failure_detail
from core.ist_clock import fy_bounds
from core.observability import capture_posting_failure
from domain.day_text import day_text
from domain.gst import uqc
from domain.inventory import opening_stock_report
from services.inventory_service import ledger_writer, post_opening_stock_journal_entry, seed_opening_balances_batch
from domain.money_sentence import rupee_text
from domain.spreadsheet_cells import fold_name
from models.service_catalogue import ServiceCatalogueIn
from services import catalogue_usage
from services.opening_balance_service import existing_opening_date
from services.tally_openings_service import Outcome, why_the_day_is_shut

_logger = logging.getLogger("caflow.tally.stock")

RECORD = "service_catalogue"
_CHUNK = 200


def _quantity(text: Any) -> Decimal:
    return Decimal(str(text or 0))


def _listed(names: list[str], show: int = 20) -> str:
    return ", ".join(sorted(names)[:show]) + (f" and {len(names) - show} more" if len(names) > show else "")


def _on_record(db: Any, firm_id: str, client_id: str) -> dict[str, dict]:
    rows = fetch_all(lambda: db.table("service_catalogue").select("id, name, is_active").eq("firm_id", firm_id).eq("client_id", client_id),
                     label="tally_stock.items")
    return {fold_name(r["name"]): r for r in rows if r.get("is_active", True)}


def _opening_rows(db: Any, firm_id: str, item_ids: list[str]) -> dict[str, dict]:
    rows = fetch_all_in(lambda: db.table("inventory_stock_ledger")
                        .select("id, service_catalogue_id, quantity_delta, value_delta_paise, movement_date, journal_entry_id")
                        .eq("firm_id", firm_id).eq("movement_type", "opening"), "service_catalogue_id", item_ids, label="tally_stock.openings")
    return {str(r["service_catalogue_id"]): r for r in rows}


def _library(db: Any, firm_id: str) -> set[str]:
    return {str(r["hsn_code"]) for r in fetch_all(lambda: db.table("firm_hsn_library").select("id, hsn_code").eq("firm_id", firm_id)
                                                  .eq("is_active", True), label="tally_stock.library")}


def _against_the_one_on_record(data: dict, held: Optional[dict]) -> Outcome:
    """The item is in the catalogue already. The same opening stock, or none in the file, is nothing to do; anything else is left and said."""
    wanted = (_quantity(data.get("opening_qty")), int(data.get("opening_value_paise") or 0))
    has = (_quantity((held or {}).get("quantity_delta")), int((held or {}).get("value_delta_paise") or 0))
    if not wanted[0] or wanted == has:
        return Outcome()
    here = f"with opening stock of {has[0].normalize():f} worth {rupee_text(has[1])}" if held else "with no opening stock"
    return Outcome(problem=f"{data['name']} is already in this client's catalogue {here}, and the file says {wanted[0].normalize():f} worth "
                           f"{rupee_text(wanted[1])}. It was left as it is.")


class _Stock:
    """One run over the stock items of one job."""

    def __init__(self, db: Any, firm_id: str, client_id: str, on: str, closed: Optional[str]):
        self.db, self.firm_id, self.client_id, self.on, self.closed = db, firm_id, client_id, on, closed
        self.outcomes: dict[str, Outcome] = {}
        self.no_code: list[str] = []
        self.no_unit: list[str] = []
        self.library = _library(db, firm_id)

    def _row(self, data: dict) -> dict:
        """The catalogue row. Raises `ValidationError` for what the catalogue's own rules refuse."""
        hsn = data.get("hsn") or None
        if hsn and hsn not in self.library:
            self.no_code.append(f"{data['name']} ({hsn})")
            hsn = None
        if data.get("unit") and not uqc.is_valid(data["unit"]):
            self.no_unit.append(f"{data['name']} ({data['unit']})")
        stocked = bool(data.get("opening_qty")) and not self.closed and data["kind"] == "good"
        now = datetime.now(timezone.utc).isoformat()
        row = ServiceCatalogueIn(
            client_id=self.client_id, name=data["name"], kind=data["kind"], hsn_sac=hsn, gst_rate_bps=data.get("gst_rate_bps"), unit=data.get("unit"),
            opening_qty_units=float(data["opening_qty"]) if stocked else None, opening_cost_paise=data["opening_value_paise"] if stocked else None,
            opening_balance_date=self.on if stocked else None).model_dump()
        return {**row, "id": str(uuid.uuid4()), "firm_id": self.firm_id, "is_active": True, "created_at": now, "updated_at": now}

    def add(self, items: list[dict]) -> list[dict]:
        """Record each item that is not there yet: the rows that went in."""
        here = _on_record(self.db, self.firm_id, self.client_id)
        openings = _opening_rows(self.db, self.firm_id, [here[k]["id"] for k in {fold_name(i["tally_data"]["name"]) for i in items} & set(here)])
        new: list[tuple[dict, dict]] = []
        for item in items:
            data = item["tally_data"]
            existing = here.get(fold_name(data["name"]))
            if existing:
                self.outcomes[item["id"]] = _against_the_one_on_record(data, openings.get(str(existing["id"])))
                continue
            try:
                row = self._row(data)
            except ValidationError as refused:
                self.outcomes[item["id"]] = Outcome(problem=" ".join(str(e["msg"]).removeprefix("Value error, ") for e in refused.errors()))
                continue
            here[fold_name(data["name"])] = row
            new.append((item, row))
        went_in: list[dict] = []
        for at in range(0, len(new), _CHUNK):
            part = new[at:at + _CHUNK]
            try:
                self.db.table("service_catalogue").insert([{**row, "firm_id": self.firm_id} for _i, row in part]).execute()
            except Exception as refused:                                        # noqa: BLE001 - said on each item of the chunk
                _logger.warning("Tally stock items of client %s were refused: %s", self.client_id, refused)
                reason = document_failure_detail(refused, action="add this stock item")
                self.outcomes.update({i["id"]: Outcome(problem=reason) for i, _row in part})
                continue
            went_in += [row for _i, row in part]
            self.outcomes.update({i["id"]: Outcome(row["id"], RECORD) for i, row in part})
        return went_in

    def left_out(self, items: list[dict]) -> list[str]:
        """What came in without something it had in Tally. Only of the items this run recorded."""
        mine = [i["tally_data"] for i in items if self.outcomes[i["id"]].record_id]
        said = []
        without = [f"{d['name']}: {d['opening_problem']}" for d in mine if d.get("opening_problem")]
        if without:
            said.append(f"{len(without)} item{' came' if len(without) == 1 else 's came'} in without opening stock. {_listed(without)}.")
        held_back = [d["name"] for d in mine if d.get("opening_qty")] if self.closed else []
        if held_back:
            said.append(f"No opening stock was brought in for {_listed(held_back)}. {self.closed}")
        if self.no_code:
            said.append(f"The HSN code was left off {_listed(self.no_code)}: it is not in your firm's HSN/SAC library. Add it there, then on the item.")
        if self.no_unit:
            said.append(f"The unit is not one GST knows on {_listed(self.no_unit)}. Choose one on the item before its sales go on a return.")
        places = [f"{d['name']} ({', '.join(p['godown'] + ' ' + p['quantity'] for p in d['places'])})" for d in mine
                  if d.get("opening_qty") and not self.closed and len({p["godown"] for p in d.get("places") or []}) > 1]
        if places:
            said.append(f"Stock held at more than one place came in as one quantity with no godown on it: {_listed(places)}.")
        return said


def _bring_forward(db: Any, firm_id: str, rows: list[dict], user_id: Optional[str]) -> list[str]:
    """The opening stock of the items that went in, and what the stock ledger and the general ledger say of it afterwards."""
    stocked = [r for r in rows if r.get("opening_qty_units")]
    if not stocked:
        return []
    seed_opening_balances_batch(db, firm_id=firm_id, created_by=user_id, rows=stocked)
    landed = _opening_rows(db, firm_id, [r["id"] for r in stocked])
    said = [opening_stock_report.report(stocked, set(landed))["message"]]
    unposted = sum(int(r["value_delta_paise"]) for r in landed.values() if not r.get("journal_entry_id"))
    if unposted:
        said.append(f"The opening stock is on the stock register and its value, {rupee_text(unposted)}, was not posted to the ledger: this client's "
                    f"chart of accounts may be missing Inventory or Opening Balance Equity.")
    return [s for s in said if s]


def import_stock(db: Any, *, firm_id: str, client_id: str, financial_year: str, items: list[dict],
                 user_id: Optional[str]) -> tuple[dict[str, Outcome], list[str]]:
    """({item id: what became of it}, the sentences the run ends with)."""
    on = fy_bounds(financial_year)[0]
    stands = existing_opening_date(db, firm_id, client_id)
    closed = (f"This client's books were opened on {day_text(stands)} and this job's year begins on {day_text(on)}." if stands and stands != on
              else why_the_day_is_shut(db, firm_id, client_id, on))
    run = _Stock(db, firm_id, client_id, on, closed)
    said = _bring_forward(db, firm_id, run.add(items), user_id)
    return run.outcomes, run.left_out(items) + said


# ── undoing it ────────────────────────────────────────────────────────────────────────────────────────────────

def _name_the_entry(db: Any, firm_id: str, rows: list[dict], entry_id: Optional[str]) -> None:
    for at in range(0, len(rows), _CHUNK):
        (ledger_writer(db).table("inventory_stock_ledger").update({"journal_entry_id": entry_id}).eq("firm_id", firm_id)
         .in_("id", [r["id"] for r in rows[at:at + _CHUNK]]).execute())


def _take_back_the_value(db: Any, firm_id: str, client_id: str, going: dict[str, dict], user_id: Optional[str]) -> None:
    """The items' opening value off the ledger. One entry carries the opening stock of every item of an import, so it is reversed whole and, where
    some of those items stay, their part is posted again and their rows named to it. Both on the opening's own day, so the period nets to theirs.
    A row stops naming the entry the moment it is reversed, so a run that stops half way can be run again."""
    from services.phase2_journal_service import phase2_journal_service
    entries = {str(r["journal_entry_id"]): str(r["movement_date"])[:10] for r in going.values() if r.get("journal_entry_id")}
    for entry_id, day in sorted(entries.items()):
        rest = fetch_all(lambda entry_id=entry_id: db.table("inventory_stock_ledger").select("id, value_delta_paise").eq("firm_id", firm_id)
                         .eq("client_id", client_id).eq("journal_entry_id", entry_id), label="tally_stock.entry")
        staying = [r for r in rest if r["id"] not in {g["id"] for g in going.values()}]
        phase2_journal_service.reverse_entry(db, firm_id, entry_id, day, narration="Reversal: the import this opening stock came from was undone",
                                             created_by=user_id)
        _name_the_entry(db, firm_id, rest, None)
        if not staying:
            continue
        again = post_opening_stock_journal_entry(db, firm_id=firm_id, client_id=client_id, movement_date=day, created_by=user_id,
                                                 value_paise=sum(int(r["value_delta_paise"]) for r in staying), item_count=len(staying))
        if again is None:
            raise RuntimeError("the opening stock of the items that stay was not posted again")
        _name_the_entry(db, firm_id, staying, again)


def undo_stock(db: Any, *, firm_id: str, client_id: str, items: list[dict], user_id: Optional[str]) -> tuple[set[str], list[tuple[str, list[str]]]]:
    """Take back the items `import_stock` recorded, with their opening stock: (the items undone, the ones kept with why). An item anything has used
    since stays, with its stock. Raises, with nothing changed, where the opening day is shut."""
    mine = fetch_all_in(lambda: db.table("service_catalogue").select("id, name").eq("firm_id", firm_id).eq("client_id", client_id),
                        "id", [i["created_record_id"] for i in items], label="tally_stock.mine")
    held = {str(r["id"]): r for r in mine}
    used = catalogue_usage.what_uses_items(db, firm_id, [r["id"] for r in mine], opening_row_counts=False)
    going = [i for i in items if not used.get(str(i["created_record_id"]))]
    kept = [(held[str(i["created_record_id"])]["name"], used[str(i["created_record_id"])]) for i in items if used.get(str(i["created_record_id"]))]
    ids = [str(i["created_record_id"]) for i in going if str(i["created_record_id"]) in held]
    openings = _opening_rows(db, firm_id, ids)
    for day in sorted({str(r["movement_date"])[:10] for r in openings.values()}):
        shut = why_the_day_is_shut(db, firm_id, client_id, day)
        if shut:
            raise HTTPException(status_code=422, detail=shut)
    if openings:
        _take_back_the_value(db, firm_id, client_id, openings, user_id)
    try:
        for at in range(0, len(ids), _CHUNK):
            # The API's own client: the database lets no signed-in session delete an item that has stock (migration 543), and these are the ones this
            # import made that nothing else uses, asked above.
            (privileged_for(db).table("service_catalogue").delete().eq("firm_id", firm_id).eq("client_id", client_id)
             .in_("id", ids[at:at + _CHUNK]).execute())
    except Exception as refused:
        # The value is off the ledger and the items still hold their stock: the stock reconciliation names the difference.
        capture_posting_failure(refused, operation="tally_stock.undo", firm_id=firm_id, client_id=client_id)
        raise
    return {i["id"] for i in going}, kept
