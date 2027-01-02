"""Depreciation under IT Act s.32: each block's opening value, rate and row in the return."""

from __future__ import annotations


from datetime import datetime, timezone
from fastapi import HTTPException
from core.authz import assert_client_access
from services import income_tax_block_names
from models.fy import FYLabel
from core import db_provider
from models.income_tax_requests import (
    Section32BlockIn, Section32BlockRemainsIn, Section32BlockRowIn, Section32BlockSellingCostIn, Section32BusinessIn,
)
from services.income_tax import return_working

_db = db_provider.service_db


def set_section_32_block_row(*, req: Section32BlockRowIn, current_user: dict):
    """Record, or take back, the row of the return a block is declared on (migration 552, POST-A-070).

    A SEPARATE DOOR FROM THE BLOCK'S OWN, because the block's upsert replaces the row it names: the screen does not hold the block's
    `assets_remain` or `notes`, so changing the row through it would put those back to nothing. This writes the one column.

    The row is checked against the block AS RECORDED: a block is a nature at one rate (§2(11)), so a row whose rate is not the block's
    is refused here with the sentence saying which two disagree. A block that does not exist is a 404, not an insert.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal
    """
    from domain.income_tax import itr_depreciation_rows as _rows
    assert_client_access(current_user, req.client_id)
    firm_id = current_user["firm_id"]
    chosen = None
    if req.itr_schedule_row is not None:
        chosen = _rows.row_by_key("ITR-3", req.itr_schedule_row)
        if chosen is None:
            raise HTTPException(
                status_code=422,
                detail=f"{req.itr_schedule_row!r} is not a row of the depreciation schedules of the return. "
                       f"Choose one of: {', '.join(_rows.keys_for('ITR-3'))}.")
    db = _db()
    found = _recorded_block(db, firm_id, req)
    if chosen is not None:
        clash = _rows.disagreement(chosen, int(found["rate_percent"]))
        if clash:
            raise HTTPException(status_code=422, detail=clash)
    return _write_one(firm_id, req, found["id"], {"itr_schedule_row": req.itr_schedule_row})


def _recorded_block(db, firm_id: str, req: Section32BlockRowIn | Section32BlockRemainsIn | Section32BlockSellingCostIn) -> dict:
    """The block the request names, as recorded; a 404 where there is none, never an insert."""
    found = (db.table("income_tax_asset_blocks").select("id, rate_percent")
             .eq("firm_id", firm_id).eq("client_id", req.client_id)
             .eq("financial_year", req.financial_year).eq("block_key", req.block_key)
             .execute().data or [])
    if not found:
        raise HTTPException(status_code=404, detail="No such block is recorded for this client and year.")
    return found[0]


def _write_one(firm_id: str, req: Section32BlockRowIn | Section32BlockRemainsIn | Section32BlockSellingCostIn, block_id: str, change: dict) -> dict:
    """One fact of one recorded block, and nothing else about it."""
    out = (_db().table("income_tax_asset_blocks").update({**change, "updated_at": datetime.now(timezone.utc).isoformat()})
           .eq("id", block_id).eq("firm_id", firm_id).eq("client_id", req.client_id)
           .execute())
    return (out.data or [{"block_key": req.block_key, **change}])[0]


def set_section_32_block_remains(*, req: Section32BlockRemainsIn, current_user: dict):
    """Record, or take back, whether any asset of a block remains at the year end (POST-A-998).

    §50's second limb: a block "ceases to exist ... for the reason that all the assets in that block are transferred during the previous
    year". The register knows what was sold and not what the client still has, so it is asked, and the block's depreciation waits. A
    door of its own for the reason the row's is: the block's own upsert would put the facts this screen does not hold back to nothing.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal
    """
    assert_client_access(current_user, req.client_id)
    db, firm_id = _db(), current_user["firm_id"]
    return _write_one(firm_id, req, _recorded_block(db, firm_id, req)["id"], {"assets_remain": req.assets_remain})


def set_section_32_block_selling_cost(*, req: Section32BlockSellingCostIn, current_user: dict):
    """Record, or take back, what selling the assets that left a block this year cost (POST-A-998).

    §50(1)(i) and §48(i) take "expenditure incurred wholly and exclusively in connection with such transfer" off the price; the register
    of assets holds what each was sold for and not what the sale cost. A door of its own for the reason the two above are.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal
    """
    assert_client_access(current_user, req.client_id)
    db, firm_id = _db(), current_user["firm_id"]
    return _write_one(firm_id, req, _recorded_block(db, firm_id, req)["id"], {"transfer_expense_paise": req.transfer_expense_paise})


def section_32_appendix_i(*, current_user: dict):
    """Appendix I's common blocks with their item and rate (POST-A-634), offered to the block register as a choice that
    fills a new block's name and rate, which the CA confirms. Nothing is applied from it, and no client is read."""
    from domain.income_tax import appendix_i, block_names
    by_row = {b.itr_schedule_row: b.key for b in block_names.blocks()}
    return {"source": appendix_i.APPENDIX_I_SOURCE,
                               "blocks": [{**b, "block_key": by_row[b["itr_schedule_row"]]} for b in appendix_i.APPENDIX_I_BLOCKS]}


def section_32_itr_rows(*, current_user: dict):
    """The rows of the return's depreciation schedules a block can be declared on, and the rate each implies.

    Read from the Department's own committed schemas (domain/income_tax/itr_depreciation_rows), so the screen holds no list of its own
    and no rate: the rows are identical across ITR-3, ITR-5 and ITR-6 (pinned by a test), which is why one form answers for all.
    """
    from domain.income_tax import itr_depreciation_rows as _rows
    return {"rows": _rows.vocabulary("ITR-3")}


def section_32_depreciation(*, client_id: str, fy: FYLabel, current_user: dict):
    """Depreciation allowable under IT Act §32 for one client and one year.

    Per BLOCK, at the block's rate, on the block's written-down value — not per
    asset over a useful life, which is Schedule II and is what the accounts
    carry. See domain/income_tax/section_32.py for what the engine refuses to
    decide and why each refusal is a human step.

    `is_complete` is the field to read before using the figure: false means an
    asset is unassigned, a block has no opening written-down value, or an
    addition has no put-to-use date — each named in `statutory_gaps`.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal
    """
    assert_client_access(current_user, client_id)
    db = _db()
    from services.section_32_service import section_32_service
    return return_working._about_year(section_32_service.assemble(
        db, current_user["firm_id"], client_id, fy), fy)


def upsert_section_32_block(*, req: Section32BlockIn, current_user: dict):
    """Record a block's opening written-down value and rate for a year.

    One row per (client, year, block): the computation reads exactly one, and a
    second would silently double the opening figure — which is why the unique
    key is on the table and this is an upsert rather than an insert.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal
    """
    assert_client_access(current_user, req.client_id)
    db = _db()
    row = {
        "firm_id": current_user["firm_id"], "client_id": req.client_id,
        "financial_year": req.financial_year,
        "block_key": income_tax_block_names.for_a_block(
            db, current_user["firm_id"], req.client_id, req.financial_year, req.block_key.strip(), req.rate_percent),
        "rate_percent": req.rate_percent,
        "opening_wdv_paise": req.opening_wdv_paise,
        "assets_remain": req.assets_remain, "notes": req.notes,
        # public.users.id — the INTERNAL user id, not the Supabase auth id
        # (CLAUDE.md).
        "created_by": current_user.get("id"),
    }
    if "transfer_expense_paise" in req.model_fields_set:
        row["transfer_expense_paise"] = req.transfer_expense_paise
    if "itr_schedule_row" in req.model_fields_set:
        # Written only when it was SENT, so a request that predates the field does not null a row somebody recorded, and so the
        # upsert names no column the database may not have yet (migration 552) for a caller that never meant to touch it.
        row["itr_schedule_row"] = req.itr_schedule_row
    out = (db.table("income_tax_asset_blocks")
           .upsert(row, on_conflict="firm_id,client_id,financial_year,block_key")
           .execute())
    return (out.data or [row])[0]


def set_section_32_1_iia_business(*, req: Section32BusinessIn, current_user: dict):
    """Record whether the client is within §32(1)(iia) (IT-09).

    THE WHO HALF. Until migration 406 this fact did not exist anywhere and
    `section_32_service` passed a hardcoded `False` for every addition, so the
    screen's "Additional u/s 32(1)(iia)" row was a structural ₹0 for every
    client — a nil meaning "we cannot see it" rendered as a nil meaning "there
    was none".

    It is recorded on the CLIENT rather than on each asset because it is true
    of every asset they own or of none, and one column asserting both halves
    would give a trading company's new forklift the same answer as a factory's.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal
    """
    assert_client_access(current_user, req.client_id)
    db = _db()
    answer = {"client_id": req.client_id,
              "section_32_1_iia_business": req.section_32_1_iia_business}
    # The payload is written out HERE rather than built above and passed by
    # name. It has one literal key and nothing dynamic about it, and
    # `test_backend_columns_exist_pg` can only check a column it can read: a
    # `.update(patch)` is invisible to it, which on a single-column write is
    # the one place a typo would have nothing else to catch it. That file's
    # own budget comments record the same trade made five times before.
    out = (db.table("clients")
           .update({"section_32_1_iia_business": req.section_32_1_iia_business})
           .eq("id", req.client_id).eq("firm_id", current_user["firm_id"])
           .execute())
    if not (out.data or []):
        raise HTTPException(status_code=404, detail="Client not found")
    return answer
