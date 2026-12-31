"""Input credit that must be given back, may be taken again or has lapsed (CGST Rules 37, 37A, 42 and 43; Act s.16(4))."""

from __future__ import annotations


import logging
from typing import Optional
from fastapi import HTTPException
from models.gst_period import PeriodMMYYYY
from core.authz import assert_client_access
from core.permission_words import refused_sentence
from core.permissions import can_user
from core.ist_clock import ist_today
from core.query_day import query_day
from models.fy import FYLabel
from models.gst_rule_42 import Rule42Declared, Rule42PeriodIn, Rule42YearIn
from models.gst_workspace_requests import ITCReclaimIn, ITCReversalIn

_logger = logging.getLogger("caflow.gst_workspace")


def itc_paid_without_credit(*, client_id: str, financial_year: FYLabel, current_user: dict):
    """Suppliers paid in the year whose GST the client's GSTR-2B does not give back as credit (POST-B-231). Read-only: it changes no credit and no payment.

    WHO WAS PAID AND WHEN IS THE BOOKS' OWN FACT, so the books' pair is asked too: a member whose access to them is switched off is told so."""
    assert_client_access(current_user, client_id)
    if not can_user(current_user, "accounting", "read"):
        raise HTTPException(status_code=403, detail=f"This report shows what suppliers were paid. {refused_sentence('accounting', 'read')}")
    from core.supabase_client import get_supabase
    from services import paid_without_credit_service
    return paid_without_credit_service.for_year(get_supabase(), current_user["firm_id"], client_id, financial_year, as_of=ist_today())


def itc_time_bar(*, client_id: str, current_user: dict):
    """Credit not yet claimed, each row with the date it lapses — CGST §16(4)
    (gst-15). Nearest lapse first.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Read-only: nothing is claimed,
    # posted or sent to a portal.

    `domain/gst/itc_time_bar` is the rule and `correction_window` is the one
    place that knows the date (30 November following the invoice's financial
    year, or the GSTR-9 date from the books if earlier). The rows are the bills
    the per-document §16(2)(aa) pass WITHHOLDS and the 2B documents the books
    have no bill for; the answer also lists the months with no reconciliation at
    all, and counts, without dating them, the bills the portal itself blocked.
    "Today" is the Indian date.
    """
    assert_client_access(current_user, client_id)
    from core.supabase_client import get_supabase
    from services import itc_time_bar_service
    try:
        return itc_time_bar_service.radar(
            get_supabase(), firm_id=current_user["firm_id"],
            client_id=client_id, as_of=ist_today())
    except HTTPException:
        raise
    except Exception as exc:
        _logger.exception("itc time bar failed for %s", client_id)
        raise HTTPException(status_code=500, detail="Unable to complete GST operation. Please try again.") from exc


def itc_register_for_period(*, client_id: str, period: PeriodMMYYYY, current_user: dict):
    """What this period's GSTR-3B declares in Table 4(B)(2) and Table 4(D)(1)."""
    assert_client_access(current_user, client_id)
    from core.supabase_client import get_supabase
    from services.itc_register_service import for_period
    return for_period(
        get_supabase(), current_user["firm_id"], client_id, period)


def itc_register_reversal(*, body: ITCReversalIn, current_user: dict):
    """Classify an already-posted journal as a Table 4(B)(2) reversal.

    This does NOT post anything. Giving credit back is a real movement and it
    goes through the one posting kernel like every other entry — the CA raises
    the journal, and this says what it was, so the return can declare it.
    Registering a row that claims more than its journal actually moved is
    refused: a return figure the ledger cannot support is the failure this
    exists to prevent.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT.
    """
    assert_client_access(current_user, body.client_id)
    from core.supabase_client import get_supabase
    from services.itc_register_service import ITCRegisterError, record_reversal
    try:
        return record_reversal(
            get_supabase(), current_user["firm_id"], body.client_id,
            journal_entry_id=body.journal_entry_id, period=body.period,
            reason_code=body.reason_code,
            amounts=body.model_dump(),
            purchase_bill_id=body.purchase_bill_id, notes=body.notes,
            actor_id=current_user.get("id"))
    except ITCRegisterError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


def itc_register_reclaim(*, body: ITCReclaimIn, current_user: dict):
    """Classify an already-posted journal as a Table 4(D)(1) reclaim.

    Refused if it would reclaim more than the reversal it names still has
    outstanding — credit can only come back once.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT.
    """
    assert_client_access(current_user, body.client_id)
    from core.supabase_client import get_supabase
    from services.itc_register_service import ITCRegisterError, record_reclaim
    try:
        return record_reclaim(
            get_supabase(), current_user["firm_id"], body.client_id,
            journal_entry_id=body.journal_entry_id, period=body.period,
            reverses_id=body.reverses_id, amounts=body.model_dump(),
            notes=body.notes, actor_id=current_user.get("id"))
    except ITCRegisterError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


def rule43_capital_goods(*, client_id: str, period: PeriodMMYYYY, exempt_turnover_paise: Optional[int], total_turnover_paise: Optional[int],
                         current_user: dict):
    """One-sixtieth of the credit on common capital goods, apportioned by exempt turnover.

    CGST Rule 43. A registered person making both taxable and exempt supplies
    cannot keep the whole input tax credit on a machine used for both, so the
    rule spreads that credit over SIXTY tax periods and adds the exempt share
    of each instalment back to output tax:

        A   the credit taken on one common capital good        43(1)(c)
        Tm  a period's share of it, A ÷ 60                     43(1)(e)
        Tr  Σ Tm over goods whose useful life REMAINS          43(1)(f)
        Te  (E ÷ F) × Tr, added to output tax                  43(1)(g)/(h)

    computed per head, because 43(2) says to. E is the aggregate value of
    exempt supplies (§2(47) with §2(78), so nil-rated, exempt and non-GST
    together, and NOT zero-rated); F is the total turnover in the State
    (§2(112)). Both are read off the same posted documents that build GSTR-3B
    Table 3.1, so this working and the return cannot disagree.

    AN ASSET NOBODY HAS CLASSIFIED IS LEFT OUT AND NAMED. `rule_43_use`
    (migration 372) is the CA's own determination of which of 43(1)(a), (b) or
    (c) the asset falls in, and guessing is unsafe in both directions —
    assuming common reverses credit §16(1) gives, assuming exclusively taxable
    leaves Te unpaid with 43(1)(h) interest running on it.

    `exempt_turnover_paise` / `total_turnover_paise` exist for the proviso to
    43(1)(g): where a period's turnover is nil or unavailable, E and F come
    from the last period for which they are. Those are a different period's
    figures, so they are never substituted automatically — the working refuses
    and says so, and a CA who has looked them up passes them here.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. This computes a working. It
    # posts no journal, writes no register row and files nothing: Te reaches
    # Table 4(B)(1) only when the CA raises the reversal journal and registers
    # it with ground 'rule_43'.
    """
    assert_client_access(current_user, client_id)
    supplied = (exempt_turnover_paise is not None) or (total_turnover_paise is not None)
    if supplied and (exempt_turnover_paise is None or total_turnover_paise is None):
        # E without F is a fraction with no denominator, and F without E would
        # silently read as nil exempt turnover — a Te of zero that looks
        # computed. Both or neither.
        raise HTTPException(
            status_code=422,
            detail="Send both exempt_turnover_paise and total_turnover_paise, "
                   "or neither. One alone is not a turnover fraction.")
    override = ({"exempt_paise": exempt_turnover_paise,
                 "total_paise": total_turnover_paise} if supplied else None)
    from core.supabase_client import get_supabase
    from services.gst_rule_43_service import Rule43Error, for_period
    try:
        return for_period(
            get_supabase(), current_user["firm_id"], client_id, period,
            turnover=override)
    except Rule43Error as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


def rule42_inputs(*, body: "Rule42PeriodIn", current_user: dict):
    """The common credit on inputs and input services attributable to exempt supplies and to non-business use, for one period, head by
    head (CGST Rule 42(1), POST-B-093). D1 + D2 is the reversal for GSTR-3B Table 4(B)(1).

    T to T4 are the registered person's own determination (Rule 42(1)(g)), sent in the body; E and F are read off the same posted
    documents that build GSTR-3B Table 3.1, as for Rule 43, unless the second proviso to 42(1)(i) applies, when the caller sends the last
    period's. A POST because it carries those figures; it writes nothing.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. This computes a working. It posts no journal, writes no register row and files nothing:
    # D1 + D2 reaches Table 4(B)(1) only when the CA posts the reversal, which registers it with ground 'rule_42' (`itc_reversals`).
    """
    from domain.gst import rule_42
    assert_client_access(current_user, body.client_id)
    sent = (body.exempt_turnover_paise is not None) or (body.total_turnover_paise is not None)
    if sent and (body.exempt_turnover_paise is None or body.total_turnover_paise is None):
        raise HTTPException(status_code=422, detail="Send both exempt_turnover_paise and total_turnover_paise, or neither. One alone is "
                                                    "not a turnover fraction.")
    turnover_caveats: list[str] = []
    if body.exempt_turnover_paise is not None and body.total_turnover_paise is not None:
        e_paise, f_paise, source = int(body.exempt_turnover_paise), int(body.total_turnover_paise), "supplied"
    else:
        from core.supabase_client import get_supabase
        from services import gst_exempt_turnover_service
        book = gst_exempt_turnover_service.turnover(get_supabase(), current_user["firm_id"], body.client_id, body.period)
        e_paise, f_paise, source = int(book["exempt_paise"]), int(book["total_paise"]), "books"
        # How E and F were measured belongs on the answer they produced, as on
        # the Rule 43 working (POST-A-055: an outward reverse-charge supply
        # counted in F is said).
        turnover_caveats = list(book.get("caveats") or [])
    try:
        w = rule_42.compute(_rule42_declared(body.declared), exempt_paise=e_paise, total_turnover_paise=f_paise,
                            non_business_common=body.non_business_common)
    except rule_42.Rule42Error as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    return {
        "period": body.period, "heads": {h: vars(x) for h, x in w.heads.items()},
        "exempt_turnover_paise": w.exempt_paise, "total_turnover_paise": w.total_turnover_paise, "turnover_source": source,
        "non_business_common": w.non_business_common, "reversal_total_paise": w.reversal_total_paise,
        "caveats": list(w.caveats) + turnover_caveats,
        "how_to_declare": ("Reverse D1 + D2 of each head in GSTR-3B Table 4(B)(1) (or through DRC-03). \"Prepare the reversal\" drafts the "
                           "entry and its register row (ground 'rule_42'), which is what the return counts. Nothing is posted until you "
                           "check the entry and post it."),
        "ca_review_required": True,
    }


def rule42_true_up(*, body: "Rule42YearIn", current_user: dict):
    """The annual true-up of Rule 42 (Rule 42(2), POST-B-093): the year's final D1 + D2 against what was reversed month by month. A
    further reversal is made by the September return after the year, with section 50(1) interest from 1 April of the next year to the
    date of payment; a shortfall is claimed back as credit by the same return. Writes nothing.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT.
    """
    from datetime import date as _date
    from domain.gst import late_filing, rule_42
    assert_client_access(current_user, body.client_id)
    try:
        final = rule_42.compute(_rule42_declared(body.declared), exempt_paise=body.exempt_turnover_paise,
                                total_turnover_paise=body.total_turnover_paise, non_business_common=body.non_business_common)
        result = rule_42.true_up(final, {"igst": body.reversed_igst_paise, "cgst": body.reversed_cgst_paise,
                                         "sgst": body.reversed_sgst_paise})
    except rule_42.Rule42Error as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    fy_end = _date(int(str(body.financial_year)[:4]) + 1, 3, 31)
    paid_on = _date.fromisoformat(str(body.paid_on)[:10]) if body.paid_on else ist_today()
    further = sum(t.further_reversal_paise for t in result.values())
    interest = late_filing.interest_on_rule_42_true_up(further_reversal_paise=further, financial_year_end=fy_end, paid_on=paid_on)
    return {
        "financial_year": str(body.financial_year), "heads": {h: vars(t) for h, t in result.items()},
        "further_reversal_paise": further, "credit_back_paise": sum(t.credit_back_paise for t in result.values()),
        "interest": interest.as_dict(), "interest_to": paid_on.isoformat(),
        "by_return": f"the return for September {fy_end.year}",
        "caveats": final.caveats, "ca_review_required": True,
    }


def _rule42_declared(d: "Rule42Declared") -> dict:
    from domain.gst import rule_42
    return {h: rule_42.Declared(t=x.t, t1=x.t1, t2=x.t2, t3=x.t3, t4=x.t4)
            for h, x in (("igst", d.igst), ("cgst", d.cgst), ("sgst", d.sgst))}


def rule37_itc_reversal(*, client_id: str, as_of: Optional[str], current_user: dict):
    """Purchase bills 180 days unpaid, and the input tax credit that reverses.

    CGST Act §16(2) second proviso and Rule 37: credit taken on an inward supply
    is reversed, proportionate to the amount not paid, when the supplier goes
    unpaid for 180 days from the invoice date. It is not optional and it is not
    a warning — the credit stops being available whether or not anyone noticed,
    and interest under §50 runs from the date it was availed.

    `as_of` because the CA asks this at a period end, not on the day they open
    the screen: the reversal belongs in one specific return (Rule 37(1) — the
    period immediately following the one the 180 days expired in).

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. This reports; it posts no journal
    # and files nothing.
    """
    assert_client_access(current_user, client_id)
    as_of = query_day(as_of, "as_of")
    from core.supabase_client import get_supabase
    from services.itc_reversal_service import rule37_report
    return rule37_report(
        get_supabase(), current_user["firm_id"], client_id, as_of=as_of)


def rule37a_supplier_not_filed(*, client_id: str, financial_year: FYLabel, current_user: dict):
    """The credit that rests on a supplier having filed their GSTR-3B.

    CGST Rule 37A (Notification 26/2022-Central Tax): where a supplier declared
    the invoice in GSTR-1 but has NOT furnished the GSTR-3B for that period by
    the 30th of September following the end of the financial year the credit
    was availed in, the recipient reverses it on or before the 30th of
    November following — and an unreversed credit is payable with §50 interest.

    THIS IS NOT RULE 37 AND SHARES ONLY A BOX. Rule 37 is about what the
    RECIPIENT did (the supplier went unpaid for 180 days); this is about what
    the SUPPLIER did. One the client can fix by paying, the other only the
    supplier can fix.

    The one fact this product cannot hold — whether the supplier filed — is
    NAMED on every answer rather than guessed, because guessing either way is
    expensive in opposite directions.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. This reports; it posts no
    # journal and files nothing.
    """
    assert_client_access(current_user, client_id)
    from core.supabase_client import get_supabase
    from services.rule_37a_service import build as rule37a_build
    return rule37a_build(
        get_supabase(), current_user["firm_id"], client_id,
        financial_year=financial_year)
