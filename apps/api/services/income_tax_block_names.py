"""The Income-tax block names a client already uses, and a typed one settled against them (POST-B-220; the rule is
`domain/income_tax/block_names`)."""
from __future__ import annotations

from typing import Optional

from fastapi import HTTPException

from core.db_paging import fetch_all
from domain.income_tax import block_names
from domain.spreadsheet_cells import fold_name


def held(db, firm_id: str, client_id: str) -> list[str]:
    """Every name this client's blocks (any year) and live assets carry. None without a database."""
    if db is None:
        return []
    names = {r["block_key"] for r in fetch_all(
        lambda: (db.table("income_tax_asset_blocks").select("id, block_key").eq("firm_id", firm_id).eq("client_id", client_id)),
        label="income_tax_block_names.blocks") if r.get("block_key")}
    names |= {r["it_block_key"] for r in fetch_all(
        lambda: (db.table("fixed_assets").select("id, it_block_key").eq("firm_id", firm_id).eq("client_id", client_id)
                 .is_("deleted_at", "null").not_.is_("it_block_key", "null")),
        label="income_tax_block_names.assets") if r.get("it_block_key")}
    return sorted(names)


def settled(db, firm_id: str, client_id: str, typed: Optional[str]) -> Optional[str]:
    """The name to record for a typed one; a 422 with the list where it is not a block. A blank asks for nothing and is None."""
    if not (typed or "").strip():
        return None
    key, problem = block_names.settle(typed, held(db, firm_id, client_id))
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    return key


def for_a_block(db, firm_id: str, client_id: str, financial_year: str, typed: str, rate_percent: int) -> str:
    """The name a block of a year is recorded under. Refused where the name says one rate and the block another, and where the year already has
    the same class at the same rate under another name: recording it would replace that block's opening written-down value unseen."""
    key = settled(db, firm_id, client_id, typed) or typed
    block = block_names.read(key)
    if block is not None and (block.rate_percent or 0) != rate_percent:
        raise HTTPException(status_code=422, detail=(f"\"{key}\" is a block at {block.rate_percent}%" if block.rate_percent is not None else
                                                     "No rate of depreciation is prescribed for land")
                            + f", and the rate given is {rate_percent}%.")
    if db is not None and fold_name(key) != fold_name(typed) and (
            db.table("income_tax_asset_blocks").select("id").eq("firm_id", firm_id).eq("client_id", client_id)
            .eq("financial_year", financial_year).eq("block_key", key).limit(1).execute().data):
        raise HTTPException(status_code=422, detail=(
            f"This client already has this block for FY {financial_year}, as \"{key}\". Assets of one class at one rate are one block "
            "(section 2(11)), so it is not recorded a second time under another name."))
    return key
