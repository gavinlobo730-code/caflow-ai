"""Advance tax: what each instalment required, what was paid, and the interest on what was short (IT Act ss.208, 211 and 234C)."""

from __future__ import annotations


from fastapi import HTTPException
from typing import Optional
from core.authz import assert_client_access
from core.permissions import can_user
from domain.income_tax.capital_gains_engine import GainNotKnown, compute_register_entry
from domain.income_tax.assessee import assessee_kind_for_entity_type
from domain.income_tax.advance_tax_interest_engine import (
    compute_234c_interest, installment_schedule, installment_rules, InstallmentPayment, INSTALLMENT_RULES, UnforeseenIncome,
    SENIOR_WITHOUT_BUSINESS_INCOME,
)
from models.fy import FYLabel
from core import db_provider
from models.income_tax_requests import AdvanceTaxInstallmentInput, ComputeAdvanceTaxRequest, SaveAdvanceTaxRequest, UnforeseenIncomeInput
from services.income_tax import return_working

_db = db_provider.service_db


def _may_be_free_of_advance_tax(entity_type: Optional[str]) -> bool:
    """Whether §207(2) could reach this client: an individual, or one whose kind was not given."""
    return (entity_type or "").strip().lower() in ("", "individual")


def _at_response(estimated_tax_paise: int, req_installments: list[AdvanceTaxInstallmentInput],
                 fy: str, *, is_presumptive_44ad_44ada: bool = False,
                 unforeseen_income: Optional[list[UnforeseenIncomeInput]] = None,
                 tds_tcs_paise: int = 0, relief_paise: int = 0, entity_type: Optional[str] = None) -> dict:
    try:
        result = compute_234c_interest(
            fy, estimated_tax_paise,
            [InstallmentPayment(i.installment_number, i.paid_amount_paise, i.paid_date) for i in req_installments],
            is_presumptive_44ad_44ada=is_presumptive_44ad_44ada,
            tds_tcs_paise=tds_tcs_paise, relief_paise=relief_paise,
            unforeseen=[UnforeseenIncome(kind=u.kind, arose_on=u.arose_on,
                                         tax_paise=u.tax_paise,
                                         description=u.description or "")
                        for u in (unforeseen_income or [])],
        )
    except ValueError as exc:
        # An income outside the year, or a kind the proviso does not name, is a
        # refusal the CA reads — never a clamp, because a misdated gain moves
        # the whole answer.
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "fy": fy,
        "estimated_tax_paise": estimated_tax_paise,
        # Explanation 1 to §234C: what every instalment is a percentage of, and what was taken off the estimate to reach it.
        "tds_tcs_paise": result.tds_tcs_paise,
        "relief_paise": result.relief_paise,
        "tax_due_paise": result.tax_due_paise,
        # False where the tax due is under ₹10,000 (§208): no instalment is charged.
        "liable": result.liable,
        # Shown under the instalments: what they were measured against, and who pays no advance tax at all.
        "notes": [n for n in (result.measured_against,
                              SENIOR_WITHOUT_BUSINESS_INCOME
                              if result.installments and result.liable and _may_be_free_of_advance_tax(entity_type) else "")
                  if n],
        "total_interest_paise": result.total_interest_paise,
        # Which limb, not just which section. §234C(1)(a) and §234C(1)(b) are
        # different sentences with different schedules, and a response that says
        # only "Section 234C" leaves a one-instalment answer looking like a
        # three-instalment one that lost its rows.
        "section_ref": ("Section 234C(1)(b)" if result.is_presumptive_44ad_44ada
                        else "Section 234C(1)(a)"),
        "is_presumptive_44ad_44ada": result.is_presumptive_44ad_44ada,
        "basis": result.basis,
        "installments": [
            {
                "installment_number": i.installment_number,
                "due_date": i.due_date.isoformat(),
                "cumulative_required_percent": i.cumulative_required_percent,
                "trigger_percent": i.trigger_percent,
                "required_cumulative_paise": i.required_cumulative_paise,
                "actual_cumulative_paid_paise": i.actual_cumulative_paid_paise,
                "is_short": i.is_short,
                "shortfall_paise": i.shortfall_paise,
                "interest_months": i.interest_months,
                "interest_paise": i.interest_paise,
                # IT-21. What this instalment left out because it arose later,
                # and the tax its percentages were therefore taken of.
                "unforeseen_excluded_paise": i.unforeseen_excluded_paise,
                "base_paise": i.base_paise,
                # The shortfall the 1% was applied to, rounded down to a multiple of ₹100 (Rule 119A(c); rule 269(c)).
                "interest_base_paise": i.interest_base_paise,
            }
            for i in result.installments
        ],
        # IT-21. One line per income handed to the proviso: whether it was
        # excused and, where not, why — the working a CA checks. Always present,
        # empty where nothing was supplied.
        "unforeseen_income": [
            {
                "kind": ln.kind,
                "arose_on": ln.arose_on.isoformat(),
                "tax_paise": ln.tax_paise,
                "description": ln.description,
                "relief": ln.relief,
                "settle_by": ln.settle_by.isoformat(),
                "paid_toward_paise": ln.paid_toward_paise,
                "reason": ln.reason,
            }
            for ln in result.unforeseen_lines
        ],
        "caveats": list(result.caveats),
    }


def compute_advance_tax_interest(*, req: ComputeAdvanceTaxRequest, current_user: dict):
    """Stateless Section 234C interest estimator — does not persist anything.

    TWO SCHEDULES, AND THE CALLER SAYS WHICH (IT-06). §211(1)(a) gives four
    instalments; §211(1)(b) gives a §44AD/§44ADA assessee ONE, the
    whole amount by 15 March. This charged such an assessee for deferring three
    instalments that were never due — ₹1,00,000 paid in full on 15 March, exactly
    as the statute requires, came back with ₹4,050 of interest.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal"""
    return return_working._about_year(_at_response(
        req.estimated_tax_paise, req.installments, req.fy,
        is_presumptive_44ad_44ada=req.is_presumptive_44ad_44ada,
        unforeseen_income=req.unforeseen_income,
        tds_tcs_paise=req.tds_tcs_paise, relief_paise=req.relief_paise, entity_type=req.entity_type), req.fy)


def advance_tax_unforeseen_income(*, client_id: str, fy: FYLabel, total_income_paise: Optional[int] = None, current_user: dict):
    """The capital gains register's transfers in this financial year, offered as
    candidates for §234C(1)'s proviso (IT-21). Reads and writes nothing else.

    A CANDIDATE, NEVER AN ANSWER. Whether a gain is "income that arose after an
    instalment fell due" is decided by its date, which the register holds, and
    what it ADDS to the year's tax is a figure from the computation. The tax
    offered here is `domain/income_tax/unforeseen_offer`'s (POST-A-075): the
    register's rate on the gain with the ANNUAL §112A exemption used once across
    the year's listed-equity gains in date order, and the surcharge from the
    FY-versioned registry's bracket for `total_income_paise` where the caller
    gives the year's total income (without it none is included, and it says so).
    That bracket is the slab path's, so it is offered only where the client's
    own entity type (read here, firm-scoped) makes it an individual, a HUF, an
    AOP or a BOI; a firm, an LLP, a company or a client with no tax basis
    recorded is offered no surcharge, and the sentence says why.
    A year the registry does not hold is never filled with another year's figure.
    It is still an estimate and is marked one: the CA replaces it with the
    computation's figure where they have it, and a candidate nobody includes
    affects nothing: prepare-only, with an accept and a reject on every line.

    Only transfers that produced a GAIN with tax on it are offered. A loss, or a
    gain wholly inside an exemption, adds no tax and has nothing to excuse.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal"""
    assert_client_access(current_user, client_id)
    from core.ist_clock import fy_bounds
    from domain.income_tax import unforeseen_offer

    caveats = [
        "The tax shown is an ESTIMATE of what each gain adds to the year's tax: replace it with the figure from the computation "
        "where you have one. What it includes and leaves out is listed below.",
    ]
    from domain.income_tax.advance_tax_interest_engine import (
        UNFORESEEN_KIND_LABELS, UNFORESEEN_KINDS)
    # SERVED, so the screen spells neither the three kinds the proviso names nor
    # the words for them. `kinds` rides on every answer.
    kinds = [{"key": k, "label": UNFORESEEN_KIND_LABELS[k]} for k in UNFORESEEN_KINDS]
    db = _db()

    start, end = fy_bounds(fy)
    rows = (db.table("capital_gains").select("*")
            .eq("firm_id", current_user["firm_id"]).eq("client_id", client_id)
            .gte("sale_date", start).lte("sale_date", end)
            .order("sale_date").execute().data) or []
    transfers, computed = [], []
    for r in rows:
        try:
            res = compute_register_entry(r)
        except GainNotKnown as asked:
            caveats.append(f"{str(r.get('asset_description') or 'One sale')[:200]} is not offered until this is recorded on the register: {' '.join(asked.questions)}")
            continue
        except (ValueError, KeyError, TypeError):
            # A register row the engine cannot recompute is left out and not
            # guessed at; the register screen is where it is repaired.
            continue
        transfers.append(unforeseen_offer.Transfer(
            r.get("id"), str(r["sale_date"])[:10], res.section_ref, res.gain_paise, res.tax_liability_paise))
        computed.append((r, res))
    client_rows = (db.table("clients").select("entity_type")
                   .eq("firm_id", current_user["firm_id"]).eq("id", client_id)
                   .limit(1).execute().data) or []
    kind, _no_basis = assessee_kind_for_entity_type(client_rows[0].get("entity_type") if client_rows else None)
    offers, notes = unforeseen_offer.offer(transfers, fy, total_income_paise, assessee_kind=kind)
    caveats.extend(notes)
    out = []
    for (r, res), o in zip(computed, offers, strict=True):
        if res.gain_paise <= 0 or (o.tax_paise is not None and o.tax_paise <= 0):
            continue
        out.append({
            "source": "capital_gains_register",
            "register_id": r.get("id"),
            "kind": "capital_gain",
            "arose_on": str(r["sale_date"])[:10],
            "description": str(r.get("asset_description") or "")[:200],
            "gain_paise": res.gain_paise,
            "tax_paise": o.tax_paise,
            "surcharge_paise": o.surcharge_paise,
            "is_estimate": o.tax_paise is not None,
            "is_at_slab_rate": res.is_at_slab_rate,
        })
    if any(c["is_at_slab_rate"] for c in out):
        caveats.append(
            "A gain taxed at the client's own slab rate is offered without its tax: "
            "enter the tax it adds from the computation of income.")
    return return_working._about_year({"fy": fy, "kinds": kinds, "candidates": out,
                               "caveats": caveats}, fy)


# ── "This figure goes in this field" (IT-17) ─────────────────────────────────
#
# itr_field_placements is the useful half of a return generator without the
# dangerous half: it says where each computed number belongs in the form and
# leaves the FILE to the department's own utility. Every path in it is checked
# against the seven committed schemas in domain/income_tax/schemas/ by
# tests/test_itr_schema_paths.py — and until now neither it nor build_itr_payload
# was imported anywhere outside those tests, so a CA had the computation and no
# way to see where any of it went.
#
# This deliberately does NOT expose generate_itr_json. That function refuses
# with SoftwareProviderNotRegistered until the Third Party Software Utility
# Developer registration exists, and the refusal is right: a JSON this software
# emits without that registration is not a file the portal will take. See
# docs/compliance/07-getting-permission-to-file.md.

# The list is `itr_json`'s, derived from its own `ITRForm` Literal — the
# same seven the field mappings and the committed Department schemas are
# keyed on. It was restated here, which is one more copy to keep in step
# (IT-23: the filing SCREEN's copy had already fallen behind at four).
def list_advance_tax(*, client_id: str, fy: FYLabel, current_user: dict):
    # Same gap as list_capital_gains above — client_id was filtered into the
    # query but never checked against the caller's assignment.
    assert_client_access(current_user, client_id)
    db = _db()
    res = (db.table("advance_tax_payments").select("*")
           .eq("firm_id", current_user["firm_id"]).eq("client_id", client_id).eq("financial_year", fy)
           .order("installment_number").execute())
    return res.data or []
_REQUIRED_PERCENT_BY_INSTALLMENT = {r.number: r.cumulative_required_percent for r in INSTALLMENT_RULES}


def _close_the_instalment_obligations(current_user: dict, req, rows: list[dict]) -> list[dict]:
    """Close the advance-tax obligations the register just saved shows paid, and say what became of each one that was not.
    NEVER FAILS THE SAVING: the payments are stored. Whatever stops an obligation closing comes back in the answer for the screen
    to show and goes to the error reporter (POST-A-267)."""
    from core.observability import capture_soft_failure
    from services import advance_tax_closes_obligation as closes
    firm_id = current_user["firm_id"]
    try:
        return closes.close_for_saved_register(
            firm_id=firm_id, client_id=req.client_id, financial_year=req.fy, rows=rows, actor=current_user,
            may_write_compliance=can_user(current_user, "compliance", "write"),
            tds_tcs_paise=req.tds_tcs_paise, relief_paise=req.relief_paise)
    except Exception as exc:                                    # noqa: BLE001
        capture_soft_failure(exc, operation="income_tax.close_the_instalment_obligations",
                             firm_id=firm_id, client_id=req.client_id)
        return [{"state": "not_closed", "closed": False, "obligation_id": None, "needs_action": True,
                 "message": "The payments are recorded, but the compliance calendar could not be updated just now. "
                            "Mark the advance-tax obligations filed from Compliance."}]


def save_advance_tax(*, req: SaveAdvanceTaxRequest, current_user: dict):
    """Persists the recorded payment facts (paid amount/date/challan) for
    each instalment, with the CA's estimate and the tax deducted at source
    and relief it is measured net of — due_date and required_percent are always derived
    server-side from the FY's advance-tax schedule, never trusted from the
    client. Interest itself is never stored (it is derived, not a fact);
    call /advance-tax/compute for the current computed breakdown.

    WHICH SCHEDULE (IT-06). §211(1)(a)'s four instalments, or the ONE
    §211(1)(b) gives a §44AD/§44ADA assessee. Writing four rows for a presumptive
    client records three instalments the statute never required, and the
    register would then disagree with the interest computation beside it — which
    is worse than either being wrong alone.

    Changing a client's basis DELETES the rows the new schedule does not have.
    An upsert alone would leave the three §208 rows behind, and a stale row with
    a real paid_date on it reads as a payment against a live obligation.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal"""
    # task #230 audit finding: client_id was caller-supplied and never
    # checked against the caller's firm. Combined with the (now-fixed, see
    # migration 238) firm_id-blind UNIQUE(client_id, financial_year,
    # installment_number), any authenticated income-tax user could upsert
    # against ANOTHER firm's client_id, silently overwriting that firm's
    # real advance-tax payment record (amount/date/challan) with attacker
    # values and reassigning it to their own firm_id.
    assert_client_access(current_user, req.client_id)
    db = _db()
    due_dates = dict(installment_schedule(
        req.fy, is_presumptive_44ad_44ada=req.is_presumptive_44ad_44ada))
    required_percent = {
        r.number: r.cumulative_required_percent
        for r in installment_rules(
            is_presumptive_44ad_44ada=req.is_presumptive_44ad_44ada)
    }
    by_number = {i.installment_number: i for i in req.installments}
    # The tax deducted at source and the relief every instalment is measured net of (Explanation 1 to s.234C), kept with the register
    # since migration 909 (POST-A-869). NULL where the request did not say: a blank box is not a statement that there was none.
    credits = {f: (getattr(req, f) if f in req.model_fields_set else None) for f in ("tds_tcs_paise", "relief_paise")}
    rows = []
    for number, due_date in due_dates.items():
        inst = by_number.get(number)
        rows.append({
            "firm_id": current_user["firm_id"],
            "client_id": req.client_id,
            "financial_year": req.fy,
            "installment_number": number,
            "due_date": due_date.isoformat(),
            "required_percent": required_percent[number],
            "estimated_tax_paise": req.estimated_tax_paise,
            **credits,
            "paid_amount_paise": inst.paid_amount_paise if inst else 0,
            "paid_date": inst.paid_date.isoformat() if inst and inst.paid_date else None,
            "challan_number": inst.challan_number if inst else None,
        })
    result = (db.table("advance_tax_payments")
              .upsert(rows, on_conflict="firm_id,client_id,financial_year,installment_number").execute())
    # Rows the schedule no longer has. Only ever non-empty when a client's basis
    # changed — a presumptive client keeps instalment 4 and loses 1, 2 and 3.
    stale = [n for n in (1, 2, 3, 4) if n not in due_dates]
    if stale:
        (db.table("advance_tax_payments").delete()
         .eq("firm_id", current_user["firm_id"]).eq("client_id", req.client_id)
         .eq("financial_year", req.fy).in_("installment_number", stale).execute())
    return {"installments": result.data or rows,
                               "compliance_obligations": _close_the_instalment_obligations(current_user, req, rows)}
