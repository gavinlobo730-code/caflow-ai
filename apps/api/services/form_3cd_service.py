"""Fetching Form 3CD's derivable clauses from the modules that already answer
each one, and reading/writing the CA's own answers for the rest.

WHY A SERVICE RATHER THAN MORE OF THE DOMAIN MODULE: `domain/income_tax/
form_3cd.py` holds the clause vocabulary and assembles a register from figures
handed to it — it touches no database. This is the layer CLAUDE.md's
architecture puts a database handle in, and it is deliberately a THIN one: every
figure below is fetched by CALLING an existing service or domain function, never
by re-deriving it from raw tables. Re-deriving the §43B(h) disallowance, the §32
block depreciation, or the brought-forward-loss balances here would be a second
implementation of a rule this codebase already has exactly one of — the same
"MOVE it, don't copy it" discipline `domain/recurrence.py`'s docstring states.

STORAGE FOR THE CLAUSES THIS PRODUCT CANNOT DERIVE: `public.tax_audit_checklists`
(migration 014) has existed since the very first schema sweep, keyed UNIQUE on
(firm_id, client_id, financial_year), with a `clauses_json` JSONB column and a
draft/review/finalised `status` — and had NO READER OR WRITER ANYWHERE in this
codebase until this file. It is exactly the shape a manual-clause store needs,
so this is the FIRST caller rather than a new migration.
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Optional

from core.db_paging import fetch_all
from core.db_provider import privileged_for
from domain.income_tax import form_3cd as f3cd
from domain.tds import deposit_state  # the one definition of a duplicated challan, shared with the TDS screen

_logger = logging.getLogger("caflow.form_3cd")


def _fy_window(financial_year: str) -> tuple[str, str]:
    start_year = int(str(financial_year)[:4])
    return f"{start_year}-04-01", f"{start_year + 1}-03-31"


def _clause_8(db, firm_id: str, client_id: str, financial_year: str,
             nature: Optional[str]) -> tuple[Optional[object], str]:
    """Which limb of §44AB the audit is conducted under.

    Needs the client's ACTIVITY (business/profession, never inferred from the
    amount — `domain/income_tax/tax_audit.py`'s own rule) and the year's
    turnover. The activity is not a field this product stores anywhere, so it
    is asked of the CALLER; the turnover comes off the Tax Audit tracker's own
    row for this client and year, because that is the turnover the audit was
    actually opened against.
    """
    # Read through the privileged client, naming the firm (POST-A-605): the signed-in role's grants on `tax_audits` go in a later
    # migration, and a read on the caller's own session would then come back empty under USE_USER_JWT.
    rows = (privileged_for(db).table("tax_audits").select("turnover_paise, form_type")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .eq("financial_year", financial_year).limit(1)
            .execute().data or [])
    if not rows:
        return None, ("No Tax Audit tracker entry exists for this client and "
                       "year — open one on /income-tax/tax-audit first, then "
                       "this clause can be answered.")
    if not nature:
        return None, ("Turnover is on record (from the Tax Audit tracker), "
                       "but WHICH ACTIVITY it is from — business or profession "
                       "— is not stored anywhere and is never inferred from "
                       "the amount. Pass nature=business or nature=profession "
                       "to resolve this clause.")
    from domain.income_tax import tax_audit as ta
    try:
        result = ta.answer(nature=nature,
                           turnover_paise=int(rows[0]["turnover_paise"] or 0),
                           financial_year=financial_year)
    except ValueError as e:
        return None, str(e)
    return {"clause": result.clause, "form_type": result.form_type,
            "basis": result.basis}, (
        f"§44AB({result.clause.split('(')[-1].rstrip(')')}) — computed from "
        f"the Tax Audit tracker's turnover for {financial_year} and the "
        f"activity supplied. See domain/income_tax/tax_audit.py.")


def _clause_14(db, firm_id: str, client_id: str) -> tuple[Optional[object], str]:
    rows = (db.table("clients").select("inventory_costing_method")
            .eq("firm_id", firm_id).eq("id", client_id).limit(1)
            .execute().data or [])
    method = (rows[0].get("inventory_costing_method") if rows else None)
    if not method:
        return "weighted_average", (
            "No policy is recorded on the client, which reads as the "
            "weighted average — every book in this product was kept that way "
            "before FIFO existed as an option (migration 394). Deviation "
            "from §145A is not tracked and is the CA's own answer.")
    return method, ("clients.inventory_costing_method — the client's own "
                    "AS-2 paragraph 16 policy. Deviation from §145A is not "
                    "tracked and is the CA's own answer.")


def _clause_18(db, firm_id: str, client_id: str,
              financial_year: str) -> tuple[Optional[object], str]:
    from services.section_32_service import section_32_service
    try:
        out = section_32_service.assemble(db, firm_id, client_id, financial_year)
    except Exception as e:                                        # noqa: BLE001
        _logger.warning("form 3CD clause 18 for %s %s: %s", client_id,
                        financial_year, e)
        return None, "§32 block depreciation could not be assembled."
    return out, ("services/section_32_service.py — §32 written-down-value "
                "depreciation by block. Blocks with no opening WDV or rate "
                "recorded, and assets with no block assigned, are named in "
                "the value's own 'unclassified' / 'gaps' — not silently "
                "included or excluded.")


def _clause_22_and_26(db, firm_id: str, client_id: str, financial_year: str,
                      bank_rate_bps: Optional[int]) -> dict[str, tuple]:
    from services.msme_43bh_service import for_financial_year
    try:
        out = for_financial_year(db, firm_id, client_id, financial_year,
                                 bank_rate_bps=bank_rate_bps)
    except Exception as e:                                        # noqa: BLE001
        _logger.warning("form 3CD clause 22/26 for %s %s: %s", client_id,
                        financial_year, e)
        return {}
    clause_22 = out.get("msmed_interest")
    clause_26 = {
        "msme_sums_disallowed_paise": out.get("disallowed_paise"),
        "gaps": out.get("gaps"),
    }
    return {
        "22": (clause_22, "services/msme_43bh_service.py's own msmed_interest "
              "— §16 of the MSMED Act, compound interest with monthly rests "
              "at three times the RBI Bank Rate, from the same appointed day "
              "§43B(h) uses. §23 disallows this interest outright. The rate "
              "is the one supplied, or the RBI's own notices where one rate "
              "covers the period, and is refused where the RBI changed it."),
        "26": (clause_26, "The MSME-dues limb of §43B ONLY — "
              "domain/income_tax/section_43b_h.py's own disallowed_paise. "
              "The tax/duty/cess/fee, employer PF/gratuity/welfare-fund, "
              "bonus and interest-on-specified-loan limbs of §43B are not "
              "assembled here and are the CA's to add."),
    }


#: Form 3CD clause 32(a) columns (5) and (6), which nothing here holds: the losses and allowances not allowed on opting for section 115BAA,
#: 115BAC, 115BAD or 115BAE, and the amount adjusted by withdrawal of additional depreciation on that option. Said on the clause, not left blank.
CLAUSE_32_COLUMNS_NOT_HELD = (
    "Columns (5) and (6) of clause 32(a) (the losses or allowances not allowed, and the amount as adjusted by withdrawal of additional "
    "depreciation, on opting for taxation under section 115BAA, 115BAC, 115BAD or 115BAE) are not held here and are the CA's own entry.")


def _clause_32_row(r: dict, financial_year: str) -> dict:
    """One loss as clause 32(a) asks it (POST-A-367): the amount as returned (column 4), the amount as assessed with the order (column 7)
    or a sentence that no assessment is recorded, and the loss carried into the reported year, read from the record's own entries.

    THE POSITION AT THE START OF THE REPORTED YEAR is the loss as returned less the part recorded by hand with no year and less every
    year's use before the reported one, so a later year's return does not change this year's report; `remaining_amount_paise`, the
    position after the latest return on record, is kept beside it under its own name."""
    from domain.income_tax.loss_utilisation import baseline_paise, entries_of, is_earlier_year
    entries = entries_of(r)
    earlier = sorted({e["financial_year"] for e in entries.values() if is_earlier_year(e["financial_year"], financial_year)})
    used_before = sum(e["amount_paise"] for e in entries.values() if e["financial_year"] in earlier)
    hand = baseline_paise(r)
    original = int(r.get("original_amount_paise") or 0)
    row: dict = {
        "assessment_year": r.get("assessment_year"),
        "nature_of_loss": r.get("loss_type"),
        "amount_as_returned_paise": original,
    }
    if r.get("assessed_amount_paise") is not None:
        row["amount_as_assessed_paise"] = int(r["assessed_amount_paise"])
        row["assessment_order"] = r.get("assessment_order_reference")
    else:
        row["amount_as_assessed"] = "No assessment is recorded for this loss (record it under the loss on the Tax Computation screen)."
    row["carried_into_the_year_paise"] = max(0, original - hand - used_before)
    row["earlier_years_counted"] = ", ".join(f"FY {fy}" for fy in earlier) or "none on record"
    if hand:
        row["recorded_by_hand_with_no_year_paise"] = hand
    row["remaining_after_the_latest_return_paise"] = r.get("remaining_amount_paise")
    row["expiry_assessment_year"] = r.get("expiry_assessment_year")
    return row


def _clause_32(db, firm_id: str, client_id: str, financial_year: str) -> tuple[Optional[object], str]:
    from domain.income_tax.computation_workspace import list_bf_losses
    try:
        rows = list_bf_losses(firm_id, client_id)
    except Exception as e:                                        # noqa: BLE001
        _logger.warning("form 3CD clause 32 for %s: %s", client_id, e)
        return None, "Brought-forward losses could not be read."
    if not rows:
        return [], ("brought_forward_losses — no rows recorded for this "
                    "client. §79 shareholding-change, §73 speculation loss "
                    "and §73A specified-business loss are not tracked here "
                    "and are the CA's own answer regardless.")
    losses = [_clause_32_row(r, financial_year) for r in rows]
    return losses, (
        "brought_forward_losses, one row per year and head, laid out as clause 32(a) asks: the amount as returned (column 4) and the "
        "amount as assessed with the order that assessed it (column 7), read with the ICAI Guidance Note on Tax Audit (Revised 2023), "
        "para 62.1 (each loss quantified as per return and assessment orders read with appellate orders); a loss with no assessment "
        "recorded says so and is never shown as allowed in full. The loss carried into the year is the amount as returned less the "
        f"uses recorded for years before FY {financial_year} (and any part recorded by hand with no year); the remaining figure after "
        f"the latest return on record is shown beside it. {CLAUSE_32_COLUMNS_NOT_HELD} Expiry is "
        "domain/income_tax/loss_carry_forward.py's. §79, §73 and §73A are NOT tested here and are named regardless of whether any row "
        "exists.")


GAP_CHALLAN_RECORDED_MORE_THAN_ONCE = deposit_state.GAP_CHALLAN_RECORDED_MORE_THAN_ONCE


def _deposits_by_deduction(rows: list, challans: list, fy_label: str) -> tuple[dict[str, int], list[dict]]:
    """(each deduction's covered tax in paise by deduction id, the register's own warnings), from the CHALLAN REGISTER.

    A challan pays the deductions of its own financial year and quarter under its own section, first in first out
    (`domain/tds/challan_mapping`, through `deposit_due.mapping_from_register`): the worksheet's match. Nothing else says a
    deduction was deposited. The two columns this clause used to read for it, a deduction's `status` and its `challan_no`,
    are never written for a deduction a purchase bill wrote (`POST /challans` records the challan and never touches the
    deductions it paid), so for nearly every deduction the clause said the whole tax was deducted and not deposited. A
    challan number typed on a hand-keyed deduction is a note and is not read.

    The warnings are what the register itself says about the year, so that a figure is not read without them: a challan
    that paid more than its quarter and section deducted (which is also what a challan filed under the wrong quarter looks
    like), and a challan recorded more than once under the same branch code, serial and date, which would otherwise be
    counted as two deposits."""
    from domain.tds import challan_mapping, deposit_due
    from services.compliance_engine import tds_quarter_of_month

    quarters: dict[str, list] = {}
    for row in rows:
        # A row with no usable date cannot be placed in a quarter: it stays uncovered, which is what the clause then says of it.
        on = challan_mapping.as_date(row.get("transaction_date"))
        if on is not None:
            quarters.setdefault(tds_quarter_of_month(on.month), []).append(row)
    covered: dict[str, int] = {}
    warnings: list[dict] = []
    # A quarter with challans and no deductions is read too: that is where a challan filed under the wrong quarter shows.
    for quarter in sorted(set(quarters) | {c.get("quarter") for c in challans}):
        theirs = [c for c in challans if c.get("quarter") == quarter]
        mapping = deposit_due.mapping_from_register(quarters.get(quarter, []), theirs, fy=fy_label)
        for row in quarters.get(quarter, []):
            covered[str(row.get("id"))] = mapping.for_deduction(row.get("id")).deposited_paise
        warnings.extend({**g, "quarter": quarter} for g in mapping.gaps
                        if g.get("code") == challan_mapping.GAP_CHALLAN_EXCEEDS_DEDUCTIONS)
    warnings.extend(deposit_state.duplicate_challan_warnings(challans))
    return covered, warnings


def _clause_34(db, firm_id: str, client_id: str,
              financial_year: str) -> tuple[Optional[object], str]:
    """Form 3CD clause 34 (Rule 6G; IT Act §44AB): tax deducted or collected, by section, and how much of it has not been
    deposited to the credit of the Central Government (§200, Rule 30). THE DEPOSIT IS READ FROM THE CHALLAN REGISTER, and a
    quarter in which no challan at all is recorded is NOT "nothing was deposited": the books cannot say, so its tax is
    reported apart (`deposit_not_recorded_paise`), never as a deposit default."""
    from domain.tds import deposit_due

    start, end = _fy_window(financial_year)
    fy_label = f"{start[:4]}-{(int(start[:4]) + 1) % 100:02d}"
    ident_rows = (db.table("client_statutory_identity").select("tan")
                  .eq("firm_id", firm_id).eq("client_id", client_id)
                  .limit(1).execute().data or [])
    tan = (ident_rows[0].get("tan") if ident_rows else None)

    rows = fetch_all(
        lambda: (db.table("tds_deductions")
                 .select("id, section, payment_amount_paise, tds_paise, surcharge_paise, cess_paise, transaction_date, "
                         "purchase_bill_id, purchase_payment_id")
                 .eq("firm_id", firm_id).eq("client_id", client_id)
                 .gte("transaction_date", start).lte("transaction_date", end)),
        label="form_3cd.tds_deductions")
    challans = fetch_all(
        lambda: (db.table("tds_challans")
                 .select("id, challan_no, bsr_code, section, financial_year, quarter, tds_paise, surcharge_paise, payment_date")
                 .eq("firm_id", firm_id).eq("client_id", client_id)
                 .eq("financial_year", fy_label)),
        label="form_3cd.tds_challans")

    # Salary (section 192) is deposited from payroll and its challans are matched in the 24Q, not in this register's
    # deductions: a row under it is left out and counted, not shown as undeposited.
    salary_rows = [r for r in rows if deposit_due.is_salary(str(r.get("section") or ""))]
    rows = [r for r in rows if not deposit_due.is_salary(str(r.get("section") or ""))]
    challans = [c for c in challans if not deposit_due.is_salary(str(c.get("section") or ""))]
    # NOT DEPOSITED IS MEASURED AT THE DATE OF THE AUDIT (POST-A-726 (5)): the ICAI Guidance Note on Tax Audit under Section 44AB
    # (Revised 2023), para 68.12, tells the auditor to verify tax deducted but not paid "till the date of the audit", so a challan
    # paid late but by that date is a deposit here (its lateness is clause 34(c)'s), and one paid after it is not. The date is the
    # audit date recorded on the client's tax audit for the year; with none recorded the clause is measured as at today and says so.
    measured_at, measured_basis = _clause_34_measure_date(db, firm_id, client_id, financial_year)
    by_then = [c for c in challans if _paid_by(c, measured_at)]
    after = len(challans) - len(by_then)
    covered, warnings = _deposits_by_deduction(rows, by_then, fy_label)
    quarters_with_a_challan = {c.get("quarter") for c in challans}

    from domain.tds import challan_mapping
    from services.compliance_engine import tds_quarter_of_month

    by_section: dict[str, dict] = {}
    for r in rows:
        section = r.get("section") or "—"
        bucket = by_section.setdefault(section, {
            "section": section, "count": 0,
            "total_amount_paise": 0, "total_tds_deducted_paise": 0,
            "total_tds_deposited_paise": 0, "tax_deducted_not_deposited_paise": 0,
            "deposit_not_recorded_paise": 0, "surcharge_or_cess_makes_the_split_approximate": False,
        })
        bucket["count"] += 1
        bucket["total_amount_paise"] += int(r.get("payment_amount_paise") or 0)
        deducted = int(r.get("tds_paise") or 0)
        bucket["total_tds_deducted_paise"] += deducted
        # Measured against the tax column this clause has always summed (tds_paise); the register's cover is of tax, surcharge
        # and cess together, so it is capped at the row's own tax.
        paid = min(deducted, covered.get(str(r.get("id")), 0))
        bucket["total_tds_deposited_paise"] += paid
        on = challan_mapping.as_date(r.get("transaction_date"))
        quarter = tds_quarter_of_month(on.month) if on is not None else None
        # Not deposited where the register has spoken about the quarter; not RECORDED where it holds no challan for it.
        key = ("tax_deducted_not_deposited_paise" if quarter in quarters_with_a_challan
               else "deposit_not_recorded_paise")
        bucket[key] += deducted - paid
        if int(r.get("surcharge_paise") or 0) or int(r.get("cess_paise") or 0):
            bucket["surcharge_or_cess_makes_the_split_approximate"] = True

    value = {"tan": tan, "by_section": list(by_section.values()),
             "challans_read": len(challans), "salary_rows_left_out": len(salary_rows),
             "register_warnings": warnings, "measured_at": measured_at.isoformat(), "measured_at_basis": measured_basis,
             "challans_paid_after_the_measure_date": after}
    return value, (
        "tds_deductions, grouped by section for the financial year — a "
        "SIMPLIFIED summary (total payment, total tax deducted, total "
        "deposited, the shortfall). DEPOSITED is what the CHALLAN REGISTER covers: "
        + (f"the {len(challans)} challan(s) recorded for FY {fy_label}, each paying the deductions of its own quarter and "
           "section first in first out, the worksheet's match"
           if challans else f"no challan is recorded for FY {fy_label}, so no deduction is covered")
        + ". NOT DEPOSITED is the tax the register does not cover in a quarter for which at least one challan is recorded; "
        "the tax of a quarter for which NO challan is recorded is shown apart as NOT RECORDED, because the books cannot say "
        "whether it was deposited (a deposit made outside this product, or recorded under another quarter, would change "
        "it): record the challan to have it counted. A challan number typed on a deduction is not read. NOT DEPOSITED is "
        f"measured at {measured_at.isoformat()}, {measured_basis}: the ICAI Guidance Note on Tax Audit under Section 44AB "
        "(Revised 2023), para 68.12, has the auditor verify tax deducted but not paid \"till the date of the audit\", so a "
        "challan paid late but by that date counts as deposited and one paid after it does not"
        + (f" ({after} challan(s) of the year are dated after it and are not counted)" if after else "")
        + ". Whether a deposit was made on time is clause 34(c)'s, and is not judged here (the worksheet judges the date and "
        "§201(1A)/§206C(7) interest is in domain/tds/interest.py). Where a row carries surcharge or cess (section 195) the register covers tax, surcharge "
        "and cess together and the tax column is the tax alone, so the split for that section is approximate. Salary tax "
        "(section 192) is deposited from payroll and matched in the 24Q, and is not in this summary. "
        "`register_warnings` lists a challan that paid more than its quarter and section deducted (which is also what a "
        "challan recorded under the wrong quarter looks like) and a challan recorded more than once. The form's own finer "
        "columns — amount on "
        "which tax was required to be deducted against what was actually "
        "deducted, and at the specified rate against a lesser one — need a "
        "per-line comparison against domain/tds/section_rates.py this "
        "summary does not attempt; "
        "TAN is read from client_statutory_identity.")


def _clause_34_measure_date(db, firm_id: str, client_id: str, financial_year: str) -> tuple[date, str]:
    """The day clause 34's "not deposited" is measured at, and why that day: the audit date recorded on the client's tax audit for
    the year (`tax_audits.audit_date`), or today where none is recorded (POST-A-726 (5))."""
    from core.ist_clock import ist_today
    rows = (privileged_for(db).table("tax_audits").select("audit_date").eq("firm_id", firm_id).eq("client_id", client_id)
            .eq("financial_year", financial_year).limit(1).execute().data) or []
    raw = str((rows[0] if rows else {}).get("audit_date") or "")[:10]
    try:
        return date.fromisoformat(raw), "the audit date recorded on the tax audit"
    except ValueError:
        # No date: the column is a DATE and always reads back as ISO text, so this is an absent value, and today is used and said.
        return ist_today(), "today, because no audit date is recorded on the tax audit for the year"


def _paid_by(challan: dict, day: date) -> bool:
    """Whether a challan was paid on or before `day`. A challan with no payment date is counted, as it always was: the register
    cannot say it was late, and leaving it out would report a deposit default nobody can see."""
    raw = str(challan.get("payment_date") or "")[:10]
    try:
        return date.fromisoformat(raw) <= day
    except ValueError:
        # No usable payment date: counted (see above), so no default is reported that the register cannot show.
        return True


def _clause_44(db, firm_id: str, client_id: str,
              financial_year: str) -> tuple[Optional[object], str]:
    from domain.accounting.opening_documents import without_carried_over

    start, end = _fy_window(financial_year)
    bills = without_carried_over(fetch_all(
        lambda: (db.table("purchase_bills")
                 .select("id, vendor_id, total_paise, status, is_opening")
                 .eq("firm_id", firm_id).eq("client_id", client_id)
                 .gte("bill_date", start).lte("bill_date", end)
                 .neq("status", "cancelled")),
        label="form_3cd.purchase_bills"))

    vendor_ids = {str(b["vendor_id"]) for b in bills if b.get("vendor_id")}
    vendors: dict[str, dict] = {}
    if vendor_ids:
        for v in fetch_all(
            lambda: (db.table("vendors").select("id, gst_registration_status")
                     .eq("firm_id", firm_id).in_("id", list(vendor_ids))),
            label="form_3cd.vendors"):
            vendors[str(v["id"])] = v

    buckets = {"registered": 0, "unregistered": 0, "unrecorded": 0}
    total = 0
    for b in bills:
        amt = int(b.get("total_paise") or 0)
        total += amt
        v = vendors.get(str(b.get("vendor_id"))) or {}
        status = v.get("gst_registration_status")
        key = status if status in ("registered", "unregistered") else "unrecorded"
        buckets[key] += amt

    value = {"total_expenditure_paise": total,
             "registered_paise": buckets["registered"],
             "unregistered_paise": buckets["unregistered"],
             "unrecorded_paise": buckets["unrecorded"]}
    return value, (
        "purchase_bills joined to vendors.gst_registration_status "
        "(PUR-19), excluding opening/carried-over bills and cancelled ones. "
        "A THREE-WAY split only — registered / unregistered / unrecorded — "
        "not the form's finer columns (goods or services exempt from GST, a "
        "composition-scheme vendor, versus other registered entities), which "
        "this product does not track as separate facts about a vendor.")


# ── Clause 33 — Chapter VI-A / Chapter III deductions claimed, section-wise (POST-A-069) ──────────────────────────────────────

def _clause_33(db, firm_id: str, client_id: str, financial_year: str) -> tuple[Optional[object], str]:
    """The deductions the CA has recorded for the year on the ITR computation workspace, grouped by the section each names.

    Read from `tax_deduction_claims` (`computation_workspace.list_deduction_claims`), the CA's own entries, and nothing is added to
    them: a section is whatever the CA typed, so a claim under §10A or §10AA (Chapter III) appears under that name and none is
    inferred, and a year with NO claim recorded is NOT "no deduction claimed" (the table says nothing about what was never
    entered), so it answers nothing rather than a nil. Clause 33 of Form 3CD is the form's own particulars; the columns the form
    prints for it are not recorded in this repository, so this states what is held (claimed, allowed, status) and no more.
    """
    from domain.income_tax.computation_workspace import list_deduction_claims
    try:
        rows = list_deduction_claims(firm_id, client_id, financial_year)
    except Exception as e:                                        # noqa: BLE001
        _logger.warning("form 3CD clause 33 for %s %s: %s", client_id, financial_year, e)
        return None, "The deduction claims could not be read for this client and year."
    if not rows:
        return None, ("No deduction claim is recorded on the computation workspace for this client and year. That is not the same "
                      "as none claimed: record the claims there, or enter this clause directly.")
    by_section: dict[str, dict] = {}
    for r in rows:
        sec = str(r.get("section") or "").strip() or "(no section named)"
        row = by_section.setdefault(sec, {"section": sec, "claims": 0, "claimed_paise": 0, "allowed_paise": 0,
                                          "pending_claims": 0})
        row["claims"] += 1
        row["claimed_paise"] += int(r.get("claimed_amount_paise") or 0)
        row["allowed_paise"] += int(r.get("allowed_amount_paise") or 0)
        if str(r.get("status") or "pending") == "pending":
            row["pending_claims"] += 1
    lines = sorted(by_section.values(), key=lambda x: x["section"])
    value = {"by_section": lines,
             "total_claimed_paise": sum(x["claimed_paise"] for x in lines),
             "total_allowed_paise": sum(x["allowed_paise"] for x in lines),
             "pending_claims": sum(x["pending_claims"] for x in lines)}
    return value, (
        "tax_deduction_claims — the CA's own entries on the ITR computation workspace, grouped by the section each names, with "
        "the claimed and the allowed amounts as recorded. A claim still 'pending' has not been reviewed and is counted in "
        "'pending_claims'. Nothing here checks a claim against the Act's limits, and a deduction nobody recorded is not listed.")


# ── Clause 40 — the five ratios, this year and the preceding year (POST-A-069) ────────────────────────────────────────────────

#: POST-A-659, read 18-12-2026 from the ICAI Guidance Note on Tax Audit under section 44AB (Revised 2023; its file is the one recorded
#: in docs/compliance/sources/icai/README.md, checksum b7ae746d...): paragraph 78.2, "All the ratios mentioned in this clause are to be
#: calculated in terms of value only"; 78.5, material consumed includes "stores, spare parts and loose tools"; 78.6, the value of
#: finished goods produced is raw material consumption, stores and spare parts consumption, wages and other manufacturing expenses
#: excluding depreciation, plus opening and less closing stock in process; 78.1, the ratio "need not be required to be furnished for
#: trading concern". The ledger does not mark which wages and expenses are manufacturing ones, so the ratio is the CA's to compute.
_NO_PRODUCTION_RECORD = (
    "Material consumed / finished goods produced is not computed. The ICAI Guidance Note on Tax Audit (Revised 2023) takes it by "
    "value (paragraph 78.2), counts stores, spare parts and loose tools in material consumed (78.5), and values finished goods "
    "produced as raw material and stores consumed, wages and other manufacturing expenses other than depreciation, adjusted for "
    "stock in process (78.6). The books do not mark which wages and expenses are manufacturing ones, so the CA computes it; a "
    "trading concern need not give it (78.1). Where the client records production runs, clause 35 gives the quantities used and made.")


def _year_figures(db, firm_id: str, client_id: str, fy: str, current_user: dict) -> tuple[Optional[dict], Optional[str]]:
    """One year's turnover, gross profit, net profit and closing stock from the Profit & Loss and the stock ledger, or (None, why)."""
    from domain.reporting import ratios
    start, end = _fy_window(fy)
    try:
        from routers.accounting import _reporting_service
        pl = _reporting_service(current_user).profit_loss(firm_id, client_id, start, end, basis="accrual")
    except Exception as e:                                        # noqa: BLE001
        _logger.warning("form 3CD clause 40 P&L for %s %s: %s", client_id, fy, e)
        return None, f"The Profit & Loss for {fy} could not be read from the ledger."
    lines = [ln for sec in ("revenue", "cost_of_sales", "operating_expenses") for ln in ((pl.get(sec) or {}).get("lines") or [])]
    if not lines:
        return None, f"The ledger has no income or expense entry for {fy}, so there is nothing to compute the year's ratios from."
    turnover = sum(int(ln.get("amount_paise") or 0) for ln in (pl.get("revenue") or {}).get("lines") or []
                   if ln.get("schedule_iii_caption") == "Revenue from operations")
    cost_of_sales = int((pl.get("cost_of_sales") or {}).get("total_paise") or 0)
    gross_profit = turnover - cost_of_sales
    net_profit = pl.get("net_profit_paise")
    stock = None
    stock_why = None
    try:
        from services import stock_position_service
        position = stock_position_service.position(db, firm_id, client_id, end)
        # An item with movements to the date is listed even where it nets to nil, so an EMPTY list means the stock ledger holds
        # nothing for this client, not that the closing stock is nil: stock kept only as a ledger balance (a trial-balance
        # import, a closing-stock journal) is not seen there, and a nil read off an empty ledger would be an unknown shown as 0.
        if position.get("items"):
            stock = int(position.get("total_value_paise") or 0)
        else:
            stock_why = (f"No item is kept in the stock ledger as at {end}, so closing stock is not read from it (stock held only "
                         "as a ledger balance is not seen there) and no stock-in-trade ratio is given.")
    except Exception as e:                                        # noqa: BLE001
        _logger.warning("form 3CD clause 40 stock for %s %s: %s", client_id, fy, e)
        stock_why = f"Closing stock as at {end} could not be read from the stock ledger."
    figures = {
        "financial_year": fy,
        "turnover_paise": turnover,
        "gross_profit_paise": gross_profit,
        "net_profit_paise": None if net_profit is None else int(net_profit),
        "closing_stock_paise": stock,
        "gross_profit_to_turnover_bps": ratios.ratio_bps(gross_profit, turnover),
        "net_profit_to_turnover_bps": None if net_profit is None else ratios.ratio_bps(int(net_profit), turnover),
        "stock_to_turnover_bps": None if stock is None else ratios.ratio_bps(stock, turnover),
    }
    gaps = []
    if turnover == 0:
        gaps.append(f"No income is posted under 'Revenue from operations' for {fy}, so no ratio to turnover exists for it.")
    if stock_why:
        gaps.append(stock_why)
    figures["gaps"] = gaps
    return figures, None


def _clause_40(db, firm_id: str, client_id: str, financial_year: str,
               current_user: Optional[dict]) -> tuple[Optional[object], str]:
    """Clause 40's turnover, gross-profit, net-profit and stock-in-trade ratios for this year and the preceding one, composed from
    two Profit & Loss calls and the stock ledger (POST-A-069).

    Turnover is the P&L's income under the Schedule III caption 'Revenue from operations' (other income is not turnover);
    gross profit is that turnover less the P&L's cost of sales; net profit is the P&L's own figure; stock is the stock ledger's
    closing value as at the year end. Ratios are in basis points and are absent where turnover is nil. Material consumed and
    finished goods produced are named as a gap, not computed. A year with no ledger entry is named, never shown as nil."""
    if current_user is None:
        return None, "The caller's scope was not given, so the Profit & Loss could not be read for this clause."
    first_year = int(financial_year[:4])
    prior = "%d-%02d" % (first_year - 1, first_year % 100)          # the preceding year's label: 2025-26 -> 2024-25
    this, why_this = _year_figures(db, firm_id, client_id, financial_year, current_user)
    before, why_prior = _year_figures(db, firm_id, client_id, prior, current_user)
    if this is None:
        return None, why_this or ""
    gaps = [_NO_PRODUCTION_RECORD]
    if before is None:
        gaps.append(why_prior or f"The preceding year, {prior}, could not be read.")
    value = {"this_year": this, "preceding_year": before, "gaps": gaps}
    return value, (
        "The Profit & Loss for each year (accrual basis, through the reporting service so the caller's scope applies) and the stock "
        "ledger's closing value (a stock ledger holding no item is named, not read as nil). Turnover is the income under 'Revenue from operations'; gross profit is turnover less cost of "
        "sales; net profit is the P&L's own. Ratios are in basis points. Where a figure could not be derived the value names it "
        "under 'gaps' and gives no number.")


# ── Clause 35 — quantitative details of the principal items traded or manufactured (POST-B-217) ─────────────────────────────

def _clause_35(db, firm_id: str, client_id: str, financial_year: str) -> tuple[Optional[object], str]:
    """Clause 35's quantities for the year, from the stock ledger: the closing position at the year end and the year's movements
    totalled by item and kind (migration 815), assembled by `domain/income_tax/form_3cd_clause_35`. A client whose stock ledger
    holds no item is named and not answered: stock kept only as a ledger balance is not seen there, and a nil would be an unknown
    shown as a value."""
    from domain.income_tax import form_3cd_clause_35 as c35
    from services import stock_position_service
    start, end = _fy_window(financial_year)
    try:
        closing = stock_position_service.position(privileged_for(db), firm_id, client_id, end)
        totals = stock_position_service.movement_totals(privileged_for(db), firm_id, client_id, start, end)
    except Exception as e:                                        # noqa: BLE001
        _logger.warning("form 3CD clause 35 for %s %s: %s", client_id, financial_year, e)
        return None, "The stock ledger could not be read for this client and year."
    value = c35.quantitative_details(totals, closing, start, end)
    if value is None:
        return None, (f"No item is kept in the stock ledger for this client up to {end}, so no quantity is read from it (stock kept "
                      "only as a ledger balance is not seen there). Enter this clause directly.")
    return value, (
        "The stock ledger: closing stock is the position at the year end, the year's purchases, sales, production and adjustments "
        "are its movements totalled by item and kind, and opening stock is the closing stock less the year's net movement. An item "
        "a posted production run used is a raw material, one a run made is a finished product or by-product, and any other is a "
        "traded good. Quantities only, each in the item's own unit; the percentage of yield is not computed (see the notes).")


def build(db, firm_id: str, client_id: str, financial_year: str, *,
         nature: Optional[str] = None,
         bank_rate_bps: Optional[int] = None,
         current_user: Optional[dict] = None) -> dict:
    """The whole register: every derivable clause computed, every manual
    clause read from `tax_audit_checklists` if the CA has recorded one."""
    derived: dict[str, tuple[Optional[object], str]] = {}
    derived["8"] = _clause_8(db, firm_id, client_id, financial_year, nature)
    derived["14"] = _clause_14(db, firm_id, client_id)
    derived["18"] = _clause_18(db, firm_id, client_id, financial_year)
    derived.update(_clause_22_and_26(db, firm_id, client_id, financial_year,
                                     bank_rate_bps))
    derived["32"] = _clause_32(db, firm_id, client_id, financial_year)
    derived["33"] = _clause_33(db, firm_id, client_id, financial_year)
    derived["34"] = _clause_34(db, firm_id, client_id, financial_year)
    derived["35"] = _clause_35(db, firm_id, client_id, financial_year)
    derived["40"] = _clause_40(db, firm_id, client_id, financial_year, current_user)
    derived["44"] = _clause_44(db, firm_id, client_id, financial_year)

    manual_rows = (db.table("tax_audit_checklists")
                   .select("clauses_json, status")
                   .eq("firm_id", firm_id).eq("client_id", client_id)
                   .eq("financial_year", financial_year).limit(1)
                   .execute().data or [])
    manual: dict = (manual_rows[0].get("clauses_json") or {}) if manual_rows else {}
    status = manual_rows[0].get("status") if manual_rows else "draft"

    register = f3cd.build_register(client_id=client_id,
                                   financial_year=financial_year,
                                   derived=derived, manual=manual)
    out = register.to_dict()
    out["checklist_status"] = status
    return out


class FinalisedNeedsApprover(PermissionError):
    """The checklist is, or would become, `finalised` and the caller may not approve income tax work."""


def save_manual_clauses(db, firm_id: str, client_id: str, financial_year: str,
                        clauses: dict, status: Optional[str] = None, *,
                        may_approve: bool = False) -> dict:
    """Upsert the CA's own answers for clauses this product does not derive.

    RECORDING THE CHECKLIST AS `finalised` IS AN APPROVER'S ACT, like recording a tax audit as completed
    (migration 496) or a return as filed. `may_approve` is the caller's `income_tax:approve`, asked per PERSON
    (`can_user`), and it DEFAULTS TO FALSE so a caller that forgets to ask is refused and not trusted. It is
    needed to give the checklist that status AND to change one that already has it, whatever the new status is:
    an Executive who may write the clauses cannot reopen or rewrite a finalised checklist by saving it as
    `draft`. Nothing reads `status` for a figure today, so no number moves; what the status says is that someone
    who may approve has signed the checklist off.

    `status` None means "do not touch the status": a checklist keeps the one it has (a new one starts as `draft`), so
    saving a clause never silently reopens a finalised checklist. A status is changed only when one is sent.

    `clauses` may name ANY clause code, including a derivable one — the
    caller's value does not win there (`build` above reads `manual` only for
    codes `derived` holds no figure for: absent, or derived as None), so
    recording a note against clause 18 does not shadow the computed §32 figure. That is a deliberate asymmetry from
    `domain/tds/deductor.resolve`'s "caller wins": the derived clauses here are
    figures from the client's own live books, and a stale manual override
    sitting underneath one would go stale the next time a bill was entered.
    """
    existing = (db.table("tax_audit_checklists").select("id, status")
                .eq("firm_id", firm_id).eq("client_id", client_id)
                .eq("financial_year", financial_year).limit(1)
                .execute().data or [])
    current = existing[0].get("status") if existing else None
    new_status = status if status is not None else (current or "draft")
    reopen_refusal = ("This Form 3CD checklist is recorded as finalised, so only someone who may approve income tax "
                      "work can change or reopen it.")
    if not may_approve:
        if status == "finalised":
            raise FinalisedNeedsApprover(
                "Only someone who may approve income tax work can record the Form 3CD checklist as finalised.")
        if current == "finalised":
            raise FinalisedNeedsApprover(reopen_refusal)
    # Inline at both calls rather than built once and passed by name: the
    # schema-safety scanner (tests/test_backend_columns_exist_pg.py) reads a
    # write's columns off a literal dict argument, not off whatever a variable
    # happens to be bound to, so a shared `payload` is invisible to it twice.
    if existing:
        write = (db.table("tax_audit_checklists")
                 .update({"firm_id": firm_id, "client_id": client_id,
                          "financial_year": financial_year, "clauses_json": clauses,
                          "status": new_status})
                 .eq("id", existing[0]["id"]))
        if not may_approve:
            # ONE statement, `UPDATE ... WHERE status <> 'finalised'`: the read above and this write are two requests, and
            # an approver can finalise the checklist between them. Without the condition a non-approver's save that read
            # `draft` would overwrite the `finalised` that landed in that gap.
            written = write.neq("status", "finalised").execute().data
            if not written:
                raise FinalisedNeedsApprover(reopen_refusal)
        else:
            write.execute()
    else:
        db.table("tax_audit_checklists").insert(
            {"firm_id": firm_id, "client_id": client_id,
             "financial_year": financial_year, "clauses_json": clauses,
             "status": new_status}).execute()
    return {"firm_id": firm_id, "client_id": client_id,
            "financial_year": financial_year, "clauses_json": clauses,
            "status": new_status}
