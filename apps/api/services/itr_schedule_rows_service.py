"""Reads the rows a return's House property and Capital gains schedules are filled from (POST-B-128).

The rules are in `domain/income_tax/schedule_hp_rows` and `schedule_cg_rows`, which read nothing. This is the I/O around them: the
client's house-property worksheet and capital-gains register for the FILING's client and year, the claims recorded against each
gain, and who the client is. The regime is the pinned computation's, because a self-occupied house's interest turns on it.

A worksheet or a register row that cannot be worked is NAMED in the answer and not skipped: a sheet with one sale missing reads as
the whole register.
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Any, Optional

from core.db_paging import fetch_all_in, fetch_all_ordered
from core.ist_clock import fy_bounds
from domain.income_tax import house_property as hp
from domain.income_tax import schedule_cg_rows as cg
from domain.income_tax import schedule_hp_rows
from domain.income_tax.capital_gains_engine import GainNotKnown, compute_register_entry
from models.income_tax_worksheets import HousePropertyPayload
from services import capital_gain_exemption_service as cgx
from services import income_tax_worksheet_service as worksheets
from services.compliance_obligation_service import itr_profile_for

_logger = logging.getLogger("caflow.itr_schedule_rows")


def _register(db, *, firm_id: str, client_id: str, fy: str) -> list[dict]:
    first, last = fy_bounds(fy)
    return fetch_all_ordered(
        lambda: db.table("capital_gains").select(
            "id, client_id, asset_description, asset_type, purchase_date, sale_date, purchase_cost_paise, improvement_cost_paise, sale_value_paise, "
            "gain_type, transferred_asset_nature, is_listed_security, fmv_31_01_2018_paise, is_zero_coupon_bond, assessee_type, improvements, "
            "transfer_expense_paise")
        .eq("firm_id", firm_id).eq("client_id", client_id).gte("sale_date", str(first)).lte("sale_date", str(last)),
        [("sale_date", False)], label="capital_gains.of_the_year")


def _claims(db, *, firm_id: str, gain_ids: list[str]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    rows = fetch_all_in(
        lambda: db.table("capital_gain_reinvestments").select(
            "id, capital_gain_id, section, new_asset_description, acquisition_kind, acquisition_date, cost_paise, cgas_deposit_paise, cgas_deposit_date, "
            "other_residential_houses_owned, agricultural_use_two_years, new_asset_transferred_on, notes, created_at")
        .eq("firm_id", firm_id), "capital_gain_id", gain_ids, label="capital_gain_reinvestments.of_the_year")
    for row in sorted(rows, key=lambda r: str(r.get("created_at") or "")):
        out.setdefault(str(row["capital_gain_id"]), []).append(row)
    return out


def _exempted(entry: dict, claims: list[dict], firm_id: str) -> tuple[cg.Exempted, ...]:
    """What the section 54 working allowed, claim by claim, with the new asset each is for."""
    if not claims:
        return ()
    worked = cgx.exemption_for_entry(entry, claims, client_id=str(entry["client_id"]), firm_id=firm_id)
    asked = [cgx.to_reinvestment(c) for c in claims]
    return tuple(
        cg.Exempted(section=c.section, amount_paise=c.exemption_paise, new_asset=r.description, cost_paise=r.cost_paise, acquired_on=r.acquisition_date,
                    deposit_paise=r.cgas_deposit_paise, deposited_on=r.cgas_deposit_date)
        for c, r in zip(worked.claims, asked, strict=True) if c.exemption_paise)


def _sale(entry: dict, exempted: tuple[cg.Exempted, ...]) -> cg.Sale:
    return cg.Sale(
        name=str(entry.get("asset_description") or "An asset"), asset_type=str(entry["asset_type"]), bought=date.fromisoformat(str(entry["purchase_date"])[:10]),
        sold=date.fromisoformat(str(entry["sale_date"])[:10]), price_paise=int(entry.get("sale_value_paise") or 0),
        paid_paise=int(entry.get("purchase_cost_paise") or 0), improvement_paise=int(entry.get("improvement_cost_paise") or 0),
        working=compute_register_entry(entry), is_listed=entry.get("is_listed_security"), is_zero_coupon=entry.get("is_zero_coupon_bond"),
        fmv_31_01_2018_paise=entry.get("fmv_31_01_2018_paise"), exempted=exempted)


def _houses(*, firm_id: str, client_id: str, fy: str) -> list[hp.Property]:
    saved = worksheets.saved_payload(firm_id=firm_id, client_id=client_id, fy=fy, kind="house_property")
    return HousePropertyPayload.model_validate(saved).to_domain() if saved else []


def _client_is_a_person(client_id: str, firm_id: str) -> Optional[bool]:
    try:
        entity_type, _ = itr_profile_for(client_id, firm_id=firm_id)
    except Exception:  # noqa: BLE001 — the comparison for land is then left out, which the sheet's own row shows
        _logger.warning("ITR schedule rows: could not read who client %s is", client_id)
        return None
    return cgx.individual_or_huf(entity_type)


def for_filing(db: Any, *, firm_id: str, filing: dict, computation: Optional[dict]) -> list[dict]:
    """The schedules of one filing, each with its rows, what a person still has to key and what does not agree."""
    client_id, fy = str(filing.get("client_id") or ""), str(filing.get("financial_year") or "")
    form, assessment_year = str(filing.get("itr_form") or ""), str(filing.get("assessment_year") or "")
    heads = (computation or {}).get("income_heads") or {}
    out: list[dict] = []
    try:
        houses = schedule_hp_rows.schedule(
            form, assessment_year, _houses(firm_id=firm_id, client_id=client_id, fy=fy), fy=fy,
            use_new_regime=(computation or {}).get("regime") == "new", computed_head_paise=heads.get("house_property"))
    except ValueError as why:   # a worksheet the rules refuse, or one saved before a word of it changed: its own sentence is the answer
        houses = {"title": "House property", "blocks": [], "to_key": [], "says": [f"The house property worksheet could not be worked: {why}"]}
    if houses:
        out.append(houses)
    entries = _register(db, firm_id=firm_id, client_id=client_id, fy=fy)
    claims = _claims(db, firm_id=firm_id, gain_ids=[str(e["id"]) for e in entries]) if entries else {}
    sales, unread, waiting = [], [], []
    for entry in entries:
        try:
            sales.append(_sale(entry, _exempted(entry, claims.get(str(entry["id"])) or [], firm_id)))
        except GainNotKnown as asked:
            waiting.append(f"{str(entry.get('asset_description') or 'An asset')} is not on this sheet until this is recorded on the register: {' '.join(asked.questions)}")
        except (KeyError, TypeError, ValueError):   # a register row with no readable date or kind: named below, never left out quietly
            unread.append(str(entry.get("asset_description") or "An asset"))
    gains = cg.schedules(form, assessment_year, sales, individual_or_huf=_client_is_a_person(client_id, firm_id) if sales else None, heads=heads)
    if unread or waiting:
        gains = gains or [{"title": "Capital gains", "blocks": [], "to_key": [], "says": []}]
        gains[0]["says"].extend(waiting)
    if unread:
        gains[0]["says"].append(f"Not on this sheet, because the register's row could not be read: {', '.join(unread)}. Correct it on the register.")
    return out + gains
