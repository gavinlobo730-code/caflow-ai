"""Capital gains: worked (IT Act s.48), kept, and the claims made against them (ss.54, 54B, 54EC, 54F)."""

from __future__ import annotations


from datetime import date
from fastapi import HTTPException
from core.authz import assert_client_access, can_access_client
from domain.income_tax.capital_gains_engine import (
    ASSESSEE_UNSPECIFIED, CII_BY_FY, LATEST_CII_FY, CapitalGainsResult, GainNotKnown, Improvement, compute_capital_gains, fy_for_date, register_entry_gain,
)
from domain.income_tax import act_2025_places
from domain.income_tax import reinvestment_exemption as rex
from services import capital_gain_exemption_service as cgx
from core import db_provider
from models.income_tax_requests import CapitalGainSellingCostIn, ComputeCapitalGainsRequest, CreateCapitalGainsRequest, ReinvestmentIn
from services.income_tax import return_working

_db = db_provider.service_db


def get_cii_table(*, current_user: dict):
    """Cost Inflation Index table, Section 48 2nd proviso — the single
    source of truth the frontend's reference display reads, instead of
    keeping its own hardcoded copy (which would silently drift from the one
    domain/income_tax/capital_gains_engine.py actually computes with)."""
    return {"cii_by_fy": CII_BY_FY, "latest_verified_fy": LATEST_CII_FY}


def _cg_response(r: CapitalGainsResult) -> dict:
    """The working as the screen reads it. The indexed figures are left out where the index or the year of an improvement is not known, and the tax
    where the gain is taxed at the assessee's own slab rate. `gaps` is a choice the assessee still has, `caveats` are settled reasons a section does
    not reach this transfer, and `questions` is empty because there would be no working otherwise."""
    return {
        "questions": [],
        "holding_months": r.holding_months,
        "is_long_term": r.is_long_term,
        "gain_type": "LTCG" if r.is_long_term else "STCG",
        "gain_paise": r.gain_paise,
        "indexed_cost_paise": r.indexed_cost_paise if r.indexed_cost_is_known else None,
        "gain_with_indexation_paise": r.gain_with_indexation_paise if r.indexed_cost_is_known else None,
        "tax_rate_percent": r.tax_rate_percent,
        "tax_with_indexation_percent": r.tax_with_indexation_percent,
        "tax_without_indexation_paise": r.tax_without_indexation_paise,
        "tax_with_indexation_paise": r.tax_with_indexation_paise,
        "tax_liability_paise": r.tax_liability_paise,
        "section_ref": r.section_ref,
        "note": r.note,
        "is_at_slab_rate": r.is_at_slab_rate,
        "index_source_note": r.index_source_note,
        # The index each year was worked out with, so the screen does not look one up: an asset bought before 2001-02 takes that
        # year's (Explanation (iii) to §48).
        "cii_purchase": r.cii_purchase,
        "cii_sale": r.cii_sale,
        # The cost §48 was computed on: the actual cost, or the §55(2)(ac) deemed cost where the substitution ran (IT-19).
        "cost_of_acquisition_paise": r.cost_of_acquisition_paise,
        # What selling it cost, as it came off the price; None on a crypto asset, where none of it is allowed.
        "transfer_expense_paise": r.transfer_expense_paise,
        "grandfathered_cost_is_applied": r.grandfathered_cost_is_applied,
        "grandfathering_working": list(r.grandfathering_working),
        "gaps": list(r.gaps),
        "caveats": list(r.caveats),
    }


#: What the same answer holds while a fact is missing: how long it was held, what to say, and no figure.
_NO_FIGURE = {k: None for k in (
    "is_long_term", "gain_type", "gain_paise", "indexed_cost_paise", "gain_with_indexation_paise", "tax_rate_percent", "tax_with_indexation_percent",
    "tax_without_indexation_paise", "tax_with_indexation_paise", "tax_liability_paise", "section_ref", "note", "is_at_slab_rate", "index_source_note",
    "cii_purchase", "cii_sale", "cost_of_acquisition_paise", "transfer_expense_paise",
    "grandfathered_cost_is_applied")}


def _work(req: ComputeCapitalGainsRequest) -> CapitalGainsResult:
    return compute_capital_gains(
        req.asset_type, req.purchase_date, req.sale_date, req.purchase_cost_paise, req.sale_value_paise, req.improvement_cost_paise,
        assessee_type=req.assessee_type, is_listed_security=req.is_listed_security, fmv_31_01_2018_paise=req.fmv_31_01_2018_paise,
        is_zero_coupon_bond=req.is_zero_coupon_bond, transfer_expense_paise=req.transfer_expense_paise,
        improvements=[Improvement(i.cost_paise, i.financial_year) for i in req.improvements] if req.improvements else None)


def compute_capital_gains_endpoint(*, req: ComputeCapitalGainsRequest, current_user: dict):
    """Stateless capital-gains estimator — does not persist anything.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal"""
    try:
        answer = _cg_response(_work(req))
    except GainNotKnown as asked:
        answer = {**_NO_FIGURE, "questions": list(asked.questions), "holding_months": asked.holding_months,
                  "grandfathering_working": [], "gaps": [], "caveats": []}
    except ValueError as wrong:
        raise HTTPException(status_code=422, detail=str(wrong)) from wrong
    return return_working._about_year(answer, fy_for_date(req.sale_date))


def list_capital_gains(*, client_id: str, current_user: dict):
    # Sweep finding: client_id came from the query string and was only
    # ever filtered into the firm-scoped WHERE clause, never checked
    # against the caller's assignment — an unassigned Executive/Reviewer
    # could list another staff member's assigned client's capital-gains
    # register just by supplying its id. create_capital_gains already
    # closed this for the write side (see the task #238 comment below).
    assert_client_access(current_user, client_id)
    db = _db()
    res = (db.table("capital_gains").select("*")
           .eq("firm_id", current_user["firm_id"]).eq("client_id", client_id)
           .order("sale_date", desc=True).execute())
    return [{**r, **_entry_gain(r)} for r in res.data or []]


def _entry_gain(row: dict) -> dict:
    """The gain s.48 gives on a register row, or None and what the row still has to say. The screen subtracted the costs itself, so a
    holding bought before 01-02-2018 was listed with a larger gain than the one it is taxed on."""
    try:
        return {"gain_paise": register_entry_gain(row)[0], "questions": []}
    except GainNotKnown as asked:
        return {"gain_paise": None, "questions": list(act_2025_places.say(list(asked.questions), fy_for_date(date.fromisoformat(str(row["sale_date"])[:10]))))}
    except (KeyError, TypeError, ValueError):
        # A row with no readable date or cost has no gain to state: the screen shows None as a dash, never as nil, and the row
        # itself is still listed so the CA can see it.
        return {"gain_paise": None, "questions": []}


def create_capital_gains(*, req: CreateCapitalGainsRequest, current_user: dict):
    """Computes AND persists a capital-gains register entry — the gain
    classification, indexed cost, and applicable tax rate are computed here,
    server-side, not trusted from the client.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal"""
    # task #238 audit finding: client_id was caller-supplied and never checked
    # against the caller's firm, unlike this file's own save_advance_tax
    # (task #230 fix) — the identical gap, missed on this sibling endpoint.
    assert_client_access(current_user, req.client_id)
    db = _db()
    try:
        result = _work(req)
    except GainNotKnown as asked:
        raise HTTPException(status_code=422, detail=" ".join((
            "Say this first, because the tax on this sale depends on it.",
            *act_2025_places.say(list(asked.questions), fy_for_date(req.sale_date))))) from asked
    except ValueError as wrong:
        raise HTTPException(status_code=422, detail=str(wrong)) from wrong
    payload = {
        "firm_id": current_user["firm_id"],
        "client_id": req.client_id,
        "asset_description": req.asset_description,
        "asset_type": req.asset_type,
        "purchase_date": req.purchase_date.isoformat(),
        "sale_date": req.sale_date.isoformat(),
        "purchase_cost_paise": req.purchase_cost_paise,
        "improvement_cost_paise": req.improvement_cost_paise,
        "sale_value_paise": req.sale_value_paise,
        # NULL where the index or the year of an improvement is not known (IT-29). The entry was taken because its tax does not turn on it.
        "indexed_cost_paise": result.indexed_cost_paise if result.indexed_cost_is_known else None,
        "gain_type": "LTCG" if result.is_long_term else "STCG",
        "tax_rate_percent": result.tax_rate_percent,
        # IT-19. What was SOLD, in the vocabulary the s.54 family charges on.
        # `asset_type` cannot carry it: 'property' covers both a residential
        # house and a plot, and s.54 reaches one while s.54F reaches the
        # other. None is stored where the caller did not say, and the
        # exemption working then REFUSES rather than guessing.
        "transferred_asset_nature": req.transferred_asset_nature,
        # IT-28 and IT-19 (migration 402). Two facts nothing here can derive,
        # stored as given and NULL where the caller did not say. Unlike
        # `indexed_cost_paise` above these are INPUTS, not derived figures:
        # whether the security was listed and what it was worth on
        # 31-01-2018 are fixed facts that do not go stale, so storing them is
        # what makes the entry complete. The DEEMED cost §55(2)(ac) builds out
        # of the second one is deliberately not stored — it is derived on
        # every read, because the section's own limbs move by Finance Act.
        "is_listed_security": req.is_listed_security,
        "fmv_31_01_2018_paise": req.fmv_31_01_2018_paise,
        # POST-A-741 (migration 851): a notified zero coupon bond (s.2(48)), the third fact; NULL is NOT RECORDED.
        "is_zero_coupon_bond": req.is_zero_coupon_bond,
        # Migration 1021: who sold, and when each improvement was made. NULL is NOT RECORDED.
        "assessee_type": None if req.assessee_type == ASSESSEE_UNSPECIFIED else req.assessee_type,
        "improvements": [i.model_dump() for i in req.improvements] or None,
        # Migration 1024: what selling it cost (s.48(i)). Kept on a crypto asset too where it was said, though none of it is allowed there.
        "transfer_expense_paise": req.transfer_expense_paise,
    }
    row = db.table("capital_gains").insert(payload).execute()
    record = (row.data or [{}])[0]
    return {**record, **act_2025_places.say(_cg_response(result), fy_for_date(req.sale_date))}


def record_the_cost_of_selling(*, record_id: str, req: CapitalGainSellingCostIn, current_user: dict):
    """What selling the asset of one recorded entry cost, and nothing else about it (POST-A-998).

    Every entry saved before the question was asked waits for it, and deleting one to add it again would take its section 54 claims
    with it. Neither the holding period, the rate nor the indexed cost turns on it, so no other column of the row moves.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal
    """
    db = _db()
    _assert_capital_gains_scope(current_user, record_id, db)
    out = (db.table("capital_gains").update({"transfer_expense_paise": req.transfer_expense_paise})
           .eq("id", record_id).eq("firm_id", current_user["firm_id"]).execute())
    row = (out.data or [{"id": record_id, "transfer_expense_paise": req.transfer_expense_paise}])[0]
    return {**row, **_entry_gain(row)}


def _assert_capital_gains_scope(current_user: dict, record_id: str, db) -> None:
    """Resolve a capital_gains row and 404 unless it belongs to the caller's
    firm and the caller may access its client. Row-addressed by record_id, so
    (unlike list/create) there is no client_id to check until the row is
    fetched — delete_capital_gains previously checked only firm_id, letting
    an unassigned Executive/Reviewer delete another staff member's assigned
    client's capital-gains record. Nothing is asked where `db` is None."""
    row = (db.table("capital_gains").select("client_id").eq("id", record_id)
           .eq("firm_id", current_user["firm_id"]).execute())
    rec = (row.data or [None])[0]
    if not rec or not can_access_client(current_user, rec.get("client_id")):
        raise HTTPException(status_code=404, detail="Capital gains record not found")


def delete_capital_gains(*, record_id: str, current_user: dict):
    db = _db()
    _assert_capital_gains_scope(current_user, record_id, db)
    row = (db.table("capital_gains").delete().eq("id", record_id)
           .eq("firm_id", current_user["firm_id"]).execute())
    if not row.data:
        raise HTTPException(status_code=404, detail="Capital gains record not found")
    return {"id": record_id}


def _claim_response(c: rex.ClaimResult) -> dict:
    return {
        "section": c.section,
        "heading": c.heading,
        "allowed": c.allowed,
        "exemption_paise": c.exemption_paise,
        "amount_considered_paise": c.amount_considered_paise,
        "deadline": c.deadline.isoformat() if c.deadline else None,
        "within_time": c.within_time,
        "working": c.working,
        "gaps": c.gaps,
        "caveats": c.caveats,
    }


def _exemption_response(r: rex.ExemptionResult, claim_rows: list[dict]) -> dict:
    by_index = list(claim_rows)
    claims = []
    for i, c in enumerate(r.claims):
        row = by_index[i] if i < len(by_index) else {}
        claims.append({**_claim_response(c),
                       "id": row.get("id"),
                       "new_asset_description": row.get("new_asset_description")})
    return {
        "gain_paise": r.gain_paise,
        "total_exemption_paise": r.total_exemption_paise,
        "taxable_gain_paise": r.taxable_gain_paise,
        "claims": claims,
        "gaps": r.gaps,
        "caveats": r.caveats,
    }


def get_reinvestment_sections(*, current_user: dict):
    """The four sections and what each one reaches — served so the screen has
    no second copy of the vocabulary to drift from."""
    return {
        "sections": [{
            "section": r.section,
            "heading": r.heading,
            "reaches": list(r.reaches),
            "requires_long_term": r.requires_long_term,
            "new_asset": r.new_asset,
            "proportionate": r.proportionate,
            "cgas_available": r.cgas_available,
            "invested_cap_paise": r.invested_cap_paise,
            "lock_in_years": r.lock_in_years,
        } for r in rex.RULES.values()],
        "asset_natures": list(rex.ASSET_NATURES),
        "acquisition_kinds": list(rex.ACQUISITION_KINDS),
    }


def _entry_and_claims(current_user: dict, record_id: str, db):
    """The register entry, scope-checked, and its claims — or a 404."""
    row = (db.table("capital_gains").select("*").eq("id", record_id)
           .eq("firm_id", current_user["firm_id"]).limit(1).execute())
    entry = (row.data or [None])[0]
    if not entry or not can_access_client(current_user, entry.get("client_id")):
        raise HTTPException(status_code=404, detail="Capital gains record not found")
    # THE PROJECTION IS SPELLED OUT rather than passed as `cgx.CLAIM_COLUMNS`,
    # and that is not a style choice: `tests/test_backend_columns_exist_pg.py`
    # reads every `.select()` against the real schema and can only do so on a
    # literal — a constant is invisible to it and counts against the
    # unreadable-reference budget. The service keeps CLAIM_COLUMNS as the
    # documented projection and a test holds the two identical.
    claims = (db.table("capital_gain_reinvestments").select(
                  "id, capital_gain_id, section, new_asset_description, "
                  "acquisition_kind, acquisition_date, cost_paise, "
                  "cgas_deposit_paise, cgas_deposit_date, "
                  "other_residential_houses_owned, agricultural_use_two_years, "
                  "new_asset_transferred_on, notes, created_at")
              .eq("capital_gain_id", record_id)
              .eq("firm_id", current_user["firm_id"])
              .order("created_at").execute())
    return entry, (claims.data or [])


def get_capital_gain_exemption(*, record_id: str, current_user: dict):
    """What s.54 / 54B / 54EC / 54F exempt on this transfer, claim by claim."""
    db = _db()
    entry, claim_rows = _entry_and_claims(current_user, record_id, db)
    result = cgx.exemption_for_entry(entry, claim_rows,
                                     client_id=entry["client_id"],
                                     firm_id=current_user["firm_id"])
    return return_working._about_year(_exemption_response(result, claim_rows), fy_for_date(date.fromisoformat(str(entry["sale_date"])[:10])))


def add_capital_gain_reinvestment(*, record_id: str, req: ReinvestmentIn, current_user: dict):
    """Record a claim against one register entry.

    THE CLAIM IS RECORDED WHETHER OR NOT IT QUALIFIES, and the working says
    which. A claim refused for a missing fact is the ordinary state of one
    entered before the CA has asked the client how many other houses they own
    — refusing the WRITE would leave them nowhere to put what they do know.
    """
    db = _db()
    entry, _ = _entry_and_claims(current_user, record_id, db)
    # Written inline for the same reason the projection above is: the column
    # guard reads a literal dict and a `payload` variable is invisible to it.
    row = db.table("capital_gain_reinvestments").insert({
        "firm_id": current_user["firm_id"],
        "client_id": entry["client_id"],
        "capital_gain_id": record_id,
        "section": req.section,
        "new_asset_description": req.new_asset_description,
        "acquisition_kind": req.acquisition_kind,
        "acquisition_date": req.acquisition_date.isoformat() if req.acquisition_date else None,
        "cost_paise": req.cost_paise,
        "cgas_deposit_paise": req.cgas_deposit_paise,
        "cgas_deposit_date": req.cgas_deposit_date.isoformat() if req.cgas_deposit_date else None,
        "other_residential_houses_owned": req.other_residential_houses_owned,
        "agricultural_use_two_years": req.agricultural_use_two_years,
        "new_asset_transferred_on": (req.new_asset_transferred_on.isoformat()
                                     if req.new_asset_transferred_on else None),
        "notes": req.notes,
        "created_by": current_user.get("id"),
    }).execute()
    return (row.data or [{}])[0]


def delete_capital_gain_reinvestment(*, record_id: str, claim_id: str, current_user: dict):
    db = _db()
    # Scope-checked through the parent entry, which is what carries the
    # client_id — the same shape as _assert_capital_gains_scope.
    _entry_and_claims(current_user, record_id, db)
    row = (db.table("capital_gain_reinvestments").delete()
           .eq("id", claim_id).eq("capital_gain_id", record_id)
           .eq("firm_id", current_user["firm_id"]).execute())
    if not row.data:
        raise HTTPException(status_code=404, detail="Reinvestment claim not found")
    return {"id": claim_id}
