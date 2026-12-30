"""
The TDS deduction register, kept in step with the bills that make the deductions.

WHY THIS EXISTS
    TDS was computed correctly on a purchase bill and went nowhere. The figure
    landed on purchase_bills.tds_paise, was netted off what the vendor is paid,
    and never reached tds_deductions — which nothing in the codebase had ever
    written to. So the deduction was real in the books and invisible to
    compliance: no challan to pay by the 7th (Rule 30), nothing to assemble
    26Q from (Rule 31A), and GET /api/tds/deductions/{client_id} returning an
    empty list.

WHEN A ROW EXISTS, WHICH IS A STATUTORY QUESTION AND NOT A UI ONE
    Section 194C(3), 194J(1) and their neighbours all say the same thing: the
    deduction falls due at the time of CREDIT to the payee's account or of
    PAYMENT, whichever is EARLIER. Booking the bill is the credit.

    A DRAFT bill is not a credit — it posts no journal entry, so nothing has
    been credited to the vendor and no liability has arisen. A cancelled bill
    is a credit undone. So the register carries a row exactly while the bill is
    in the books, and sync_for_bill() is called on every transition rather than
    only on create: an edited bill updates its row, a cancelled one loses it.

    AND A NIL FOREIGN REMITTANCE GETS A ROW TOO. A s.195 bill that withheld
    nothing is still a payment to a non-resident, and Form 27Q reports it with
    a reason for non-deduction. A resident-section bill below its threshold
    does NOT get one, because 26Q reports deductions and that was not one. The
    asymmetry is the statute's.

WHAT THE AMOUNT IS
    payment_amount_paise is the TAXABLE amount, not the gross. Where GST is
    shown separately on the invoice, TDS is deducted on the amount excluding
    GST — CBDT Circular 23/2017 of 19 July 2017. That is also the base the bill
    itself computed the deduction on, so the register and the book agree by
    construction rather than by coincidence.

WHICH RETURN THE ROW BELONGS IN
    26Q for a resident payee, 27Q for a non-resident — Rule 31A(1). The vendor
    carries the fact (migration 308) and domain/tds/residency.py carries the
    rules; nothing is inferred here.

    A vendor NOBODY HAS CLASSIFIED is written as 26Q and REPORTED. That default
    is right for the domestic vendors this platform serves, and refusing every
    bill until every vendor is classified would be a worse failure than the one
    it prevents. What is not acceptable is doing it silently, so sync_for_bill
    returns the gap and a CA can see which deductions were filed on an
    assumption rather than a fact.

    A vendor who IS a non-resident cannot reach this function with a resident
    section on it at all: routers/purchase_bills.py refuses the bill's TDS
    computation first, because s.194C and its neighbours charge only payments
    "to a resident" and s.195 — which this codebase does not rate — is what
    applies instead. So a 27Q row here comes from a bill booked before the
    vendor was reclassified, or from a section that genuinely reaches a
    non-resident. Either way the row states what was true when the tax was
    deducted, which is why the country and TIN are COPIED onto it rather than
    joined at filing time.
"""
from __future__ import annotations

from domain.tds import vocabulary

import logging
from dataclasses import replace
from datetime import date
from decimal import Decimal
from typing import Optional

from domain.currency.document_currency import document_currency_from_row
from domain.tds.residency import (
    GAP_195_RATES_UNVERIFIED, GAP_RESIDENT_RATES_UNVERIFIED,
    GAP_27Q_IDENTIFIERS_MISSING,
    GAP_FORM_15CA_NOT_RECORDED, GAP_NO_PE_DECLARATION_UNDATED,
    GAP_TDS_IS_A_FY_CATCH_UP, GAP_STATEMENT_ALREADY_FILED,
    GAP_RESIDENCY_NOT_CLASSIFIED, FORM_27Q,
    describe_gaps, is_classified, missing_27q_identifiers, return_type_for,
)
from domain.tds.purchase_return import (
    GAP_CREDIT_MOVED_AFTER_DEDUCTION, credit_has_moved,
)
from domain.tds.provisions import certificate, provision
from domain.tds.section_195_rates import rates_are_verified
from domain.tds.section_rates import rates_are_verified as resident_rates_are_verified
from core.ist_clock import ist_today
from core.db_provider import privileged_for
from core.observability import capture_soft_failure
from services import tds_filed_statement

_logger = logging.getLogger("caflow.tds_register")

# A bill is "in the books" — the vendor's account has been credited — in these
# states. A draft has posted no journal entry; a cancelled bill's credit is
# undone. Transcribed from routers/purchase_bills.py's own status vocabulary.
IN_THE_BOOKS = frozenset({"received", "partially_paid", "paid", "overdue"})


def fy_label(on: date) -> str:
    """'2025-26' — the Indian financial year a date falls in, 1 Apr to 31 Mar."""
    start = on.year if on.month >= 4 else on.year - 1
    return f"{start}-{str(start + 1)[2:]}"


def fy_quarter(on: date) -> str:
    """'Q3' — the quarter of the financial year, and nothing else.

    Q1 Apr-Jun, Q2 Jul-Sep, Q3 Oct-Dec, Q4 Jan-Mar, because the FY runs 1 April
    to 31 March.

    THIS USED TO RETURN 'Q3 2025-26', the compound form migration 014 documented
    for tds_deductions.quarter. Its three sibling tables — tds_returns,
    tds_challans, tds_certificates — all hold the year in `financial_year` and
    CHECK `quarter IN ('Q1'..'Q4')`, and every reader was written against that:
    /tds/returns filters .eq("financial_year", fy).eq("quarter", "Q3"), and so
    does routers/tds_workspace.py::list_deductions. Against a register storing
    the compound string those filters matched nothing and the screen reported
    "No TDS deductions found" whatever the books held (TDS-03). Migration 347
    normalises the column and adds the sibling CHECK; this is the writing half.

    The name is kept deliberately: every caller had to be visited to add
    financial_year alongside, so a caller that still wants a display string is
    one this change would have had to touch anyway.
    """
    return f"Q{((on.month - 4) % 12) // 3 + 1}"


def _as_date(v) -> Optional[date]:
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except (ValueError, TypeError):
        # Not a date. A DATE or timestamp column always reads back as ISO text, so a stored one never lands here: this is an absent value or text that
        # was never a date, and None says there is none.
        return None


def _display_form(return_type: str, when) -> str:
    """The period's own name for a statement the register routes by KEY.

    `when` is the bill's event date — the credit or the payment, whichever the
    register recorded — which is exactly what the 2025 Act's transition rule
    turns on, so this asks by date rather than by financial year.

    Falls back to the routing key rather than raising. The register is a
    reporting read over rows that may predate any of this; a row that cannot
    name its Act is better than a register that will not load. Reuses the
    module's own _as_date, which returns None on anything unparseable — and
    None is what makes statement_form refuse, which is what triggers the
    fallback. One date parser in this file, not two.
    """
    kind = (vocabulary.NON_RESIDENT if return_type == FORM_27Q
            else vocabulary.RESIDENT_NON_SALARY)
    try:
        return vocabulary.statement_form(kind, event_date=_as_date(when))
    except Exception:
        return return_type


def notes_against_bill(db, firm_id: str, bill: dict) -> tuple[int, int]:
    """(returned, increased) TAXABLE paise from the notes raised on one bill.

    TAXABLE, never the note totals. The deductee row's `payment_amount_paise`
    excludes GST (CBDT Circular 23/2017), so measuring the movement against a
    note total including tax would overstate it by the tax on it — which is why
    the bill's own `debited_paise` / `credit_note_paise` rollups are used only
    as the CHEAP TEST for whether to ask at all, never as the figures.

    That test is the point: a freshly received bill has both at zero and
    nothing settled, so the ordinary path takes no extra read. A bill somebody
    has PAID is asked although both are nil: goods sent back after the payment
    take nothing off a bill that owes nothing, and the return is there all the
    same (POST-A-585).
    """
    if (int(bill.get("debited_paise") or 0) == 0 and int(bill.get("credit_note_paise") or 0) == 0
            and bill.get("status") == "received"):
        return 0, 0
    bill_id = bill.get("id")
    if not bill_id or db is None:
        return 0, 0
    returned = increased = 0
    try:
        # A DEBIT note is the purchase return and REDUCES what is credited; a
        # purchase CREDIT note is the supplier's §34(3) undercharge correction
        # and INCREASES it. The names run opposite to the intuition and
        # CLAUDE.md records the trap; getting them the wrong way round would
        # report a supplier's extra charge as a return.
        for row in (db.table("debit_notes")
                    .select("taxable_amount_paise, status, deleted_at")
                    .eq("firm_id", firm_id).eq("purchase_bill_id", bill_id)
                    .execute().data or []):
            if (row.get("status") or "") == "issued" and not row.get("deleted_at"):
                returned += int(row.get("taxable_amount_paise") or 0)
        for row in (db.table("purchase_credit_notes")
                    .select("taxable_amount_paise, status, deleted_at")
                    .eq("firm_id", firm_id).eq("purchase_bill_id", bill_id)
                    .execute().data or []):
            if (row.get("status") or "") == "issued" and not row.get("deleted_at"):
                increased += int(row.get("taxable_amount_paise") or 0)
    except Exception as e:                                      # noqa: BLE001
        # Degrade to "no notes seen" rather than failing a sync. A gap that
        # cannot be measured is worse reported as nil than as a crash on a
        # path whose whole contract is never to raise into the caller.
        _logger.error("could not read the notes against bill %s: %s", bill_id, e)
        return 0, 0
    return returned, increased


def _filed_statement_gaps(db, *, firm_id: str, client_id: str, when: date, return_type: str, document: str, document_id: str) -> list[str]:
    """The gap where the row about to be written is NEW to a quarter whose statement is recorded as filed (POST-B-170). A document already on the
    register is not: its deduction was there when the statement was prepared, and a later sync of it (a note issued, a repair) is not news.
    `document` is the column that names it. A register that cannot be read is treated as new: the sentence itself says "unless"."""
    if not tds_filed_statement.is_filed(db, firm_id=firm_id, client_id=client_id, financial_year=fy_label(when),
                                        quarter=fy_quarter(when), return_type=return_type):
        return []
    try:
        held = (privileged_for(db).table("tds_deductions").select("id, financial_year, quarter, return_type")
                .eq(document, document_id).eq("firm_id", firm_id).eq("client_id", client_id).execute().data) or []
    except Exception as exc:                                # noqa: BLE001
        capture_soft_failure(exc, operation="tds.register.joins_a_filed_statement", firm_id=firm_id, client_id=client_id)
        return [GAP_STATEMENT_ALREADY_FILED]
    quarter = (fy_label(when), fy_quarter(when), return_type)
    known = any((r.get("financial_year"), r.get("quarter"), r.get("return_type")) == quarter for r in held)
    return [] if known else [GAP_STATEMENT_ALREADY_FILED]


def value_the_tax_was_worked_on(db, bill: dict) -> int:
    """The sum the statement says was paid or credited: the bill's taxable value in rupees, at the rate its TDS was worked at where the bill records one of
    its own (Rule 26 of the 1962 Rules, rule 207 of the 2026 Rules, POST-A-859), less what an earlier advance already reported (POST-B-136).

    AN ADVANCE AND ITS BILL ARE TWO ROWS AND ONE SUM. The advance has its own row, for what was paid, on the day it was paid. The bill's used to say its whole
    value, so an advance of Rs 1,00,000 and its bill of Rs 1,50,000 told the payee's Form 26AS they were paid Rs 2,50,000. A bill whose tax is more than what is
    left of it (the year's limit was crossed on it) keeps its whole value: a row cannot say more was deducted than was paid."""
    whole, left = _value_and_what_is_left(db, bill)
    return whole if left < int(bill.get("tds_paise") or 0) else left


def _value_and_what_is_left(db, bill: dict) -> tuple[int, int]:
    """The bill's taxable value in rupees as its tax was worked, and the same less what an advance carried."""
    whole, taken_txn = int(bill.get("taxable_amount_paise") or 0), int(bill.get("tds_advance_adjusted_txn") or 0)
    rate = bill.get("tds_exchange_rate")
    if rate in (None, "") and not taken_txn:
        return whole, max(0, whole - int(bill.get("tds_advance_adjusted_paise") or 0))
    dc = document_currency_from_row(db, bill)
    at = dc if rate in (None, "") else replace(dc, rate=Decimal(str(rate)))
    minor = int(bill.get("txn_taxable") or 0)
    return at.to_base(minor), at.to_base(max(0, minor - taken_txn))


def _an_advance_covered_it(db, bill: dict) -> bool:
    """Whether nothing is left to report of this bill: what was paid in advance covered it in full, and the advance's own row says it all."""
    return bool(int(bill.get("tds_advance_adjusted_paise") or 0)) and value_the_tax_was_worked_on(db, bill) <= 0


def with_the_value_taxed(db, bill: dict) -> dict:
    """The bill with `_value_taxed_paise`, for the statement builders: what `value_the_tax_was_worked_on` says, so the register and the statement say one figure."""
    return {**bill, "_value_taxed_paise": value_the_tax_was_worked_on(db, bill)}


def sync_for_bill(db, firm_id: str, client_id: str, bill: dict,
                  vendor: Optional[dict] = None) -> dict:
    """Make the register agree with one bill. Returns what it did.

    Never raises into the caller's path: a bill that posted correctly must not
    be rolled back because its register row could not be written. A failure is
    logged loudly and reported in the return value, because a silently missing
    deduction is a missed challan and an under-reported 26Q.
    """
    bill_id = bill.get("id")
    if db is None or not bill_id:
        return {"synced": False, "reason": "no database"}

    deducted = int(bill.get("tds_paise") or 0)
    status = (bill.get("status") or "").lower()
    # A FOREIGN REMITTANCE THAT WITHHELD NOTHING IS STILL A REMITTANCE.
    #
    # This used to require deducted > 0, so a payment to a non-resident that
    # withheld NIL — business profits with no permanent establishment, or a
    # treaty with no article for the nature — left no row at all. Those are the
    # two an assessing officer is most likely to ask about: both rest on a
    # CLAIM, and the register 27Q is assembled from had no record the payment
    # happened. It also put the missing-15CA and undated-declaration checks
    # beyond reach, since they sit after this line.
    #
    # A resident-section bill below its threshold still gets NO row: 26Q
    # reports deductions, and a payment that never crossed s.194C's limit is
    # not one. The asymmetry is the statute's, not an inconsistency.
    is_195 = (bill.get("tds_section") or "").strip() == "195"
    on_books = status in IN_THE_BOOKS and not bill.get("deleted_at")
    # A §197 NIL IS A ROW TOO, for the same reason a §195 nil is. §197(1) lets
    # the Assessing Officer certify "no deduction of tax", and Form 26Q's
    # deductee annexure reports exactly that — with the certificate number and
    # a lower-deduction flag the FVU requires whenever a below-normal rate is
    # used. A payment below §194C's threshold still gets no row: that is a sum
    # the section never charged, not a deduction the AO relieved.
    certified = bool(bill.get("tds_certificate_no"))
    live = on_books and (deducted > 0 or ((is_195 or certified) and not _an_advance_covered_it(db, bill)))

    try:
        if not live:
            # Draft, cancelled, deleted, or nothing was deducted — no row.
            # The privileged client writes the register (POST-A-443), naming the firm and the client: the bill's own route asked the role
            # tier and the client before it called this.
            privileged_for(db).table("tds_deductions").delete().eq(
                "purchase_bill_id", bill_id).eq("firm_id", firm_id).eq("client_id", client_id).execute()
            return {"synced": True, "action": "removed", "reason": status or "no tds"}

        when = _as_date(bill.get("bill_date")) or ist_today()
        # bps -> percent for a NUMERIC(5,2) column: 2000 bps is 20.00%.
        rate_pct = round(int(bill.get("tds_rate_bps") or 0) / 100, 2)
        v = vendor or {}
        status = v.get("residential_status")
        return_type = return_type_for(status)          # Rule 31A(1)
        # Country and TIN are reported on 27Q and are meaningless on 26Q, which
        # has no field for either — so they go on the row only when the row is
        # a 27Q one. Writing them on a 26Q row would put a value in a column the
        # return never reads, which reads later as "somebody meant something by
        # this".
        is_27q = return_type == FORM_27Q
        # Why nothing was withheld, where nothing was. The engine's own
        # sentence, not an FVU remark code: those are a published list and
        # guessing one would put a wrong code in a filed return, so mapping
        # this to a code is a human step (migration 312).
        non_deduction_reason = None
        if deducted == 0 and certified:
            non_deduction_reason = (
                f"Nil withheld under {certificate(bill.get('tds_certificate_no'), event_date=_as_date(bill.get('bill_date')))}.")
        elif deducted == 0 and is_195:
            non_deduction_reason = (
                bill.get("_tds_citation")
                or f"Nil withheld under {provision('non_resident_payment', event_date=_as_date(bill.get('bill_date')))} — basis "
                   f"'{bill.get('tds_basis') or 'not recorded'}'.")
        gaps: list[str] = []
        if not is_classified(status):
            gaps.append(GAP_RESIDENCY_NOT_CLASSIFIED)
        elif is_27q:
            missing = missing_27q_identifiers(v)
            if missing:
                gaps.append(GAP_27Q_IDENTIFIERS_MISSING)
        # A s.195 withholding computed on a year nobody has confirmed against
        # the Finance Act. Asked of the year the BILL falls in, not today's:
        # a bill entered late for a prior year was withheld at that year's law.
        is_195 = (bill.get("tds_section") or "").strip() == "195"
        if is_195 and not rates_are_verified(fy_label(when)):
            gaps.append(GAP_195_RATES_UNVERIFIED)
        # THE RESIDENT SIDE HAD NO SUCH GAP AT ALL, and it needs one more than
        # s.195 does. `tds_rates_for` substitutes the latest verified year for a
        # year it does not hold — for a year BEFORE the registry starts as well
        # as after — and Finance Act 2025 raised most thresholds, so a bill
        # entered late for FY 2024-25 is measured against a bar that year's law
        # had not lifted. Nothing said so; the deduction simply came back nil.
        elif not is_195 and (bill.get("tds_section") or "").strip() \
                and not resident_rates_are_verified(fy_label(when)):
            gaps.append(GAP_RESIDENT_RATES_UNVERIFIED)
        # A nil resting on a declaration nobody dated or attributed. Reported
        # only where the nil was actually RELIED ON — a vendor that holds a
        # declaration and is withheld at a rate anyway has not used it.
        if (is_195 and v.get("no_pe_declaration_on_file")
                and not (v.get("no_pe_declaration_on")
                         and v.get("no_pe_declaration_by"))):
            gaps.append(GAP_NO_PE_DECLARATION_UNDATED)
        # Rule 37BB with s.195(6) wants Form 15CA before the remittance. This
        # cannot block the bill — the form is filed on a portal, and CLAUDE.md
        # forbids submitting to one from here — but the gap between money
        # leaving and the form existing should not be invisible.
        if is_195 and not (bill.get("form_15ca_ack_no") or "").strip():
            gaps.append(GAP_FORM_15CA_NOT_RECORDED)
        # THE THREE MONEY COLUMNS DO NOT MULTIPLY OUT ON A CATCH-UP BILL, and
        # each of them is still right. Form 26Q's deductee annexure asks for the
        # amount paid or credited on this date, the rate the deduction was made
        # under, and the tax deducted — so payment_amount_paise stays this
        # bill's taxable value and tds_rate_pct stays the section rate, while
        # tds_paise is the year's aggregate liability less what earlier bills
        # withheld. On the bill that crosses a threshold that reads, correctly,
        # as ₹2,000 paid at 10% with ₹5,100 deducted.
        #
        # Restating any one of the three to make the arithmetic close would put
        # a figure in the return that is not what happened. Naming it is the
        # honest option and the one the rest of this module already takes.
        _value_taxed = value_the_tax_was_worked_on(db, bill)
        _expected = _value_taxed * int(bill.get("tds_rate_bps") or 0) // 10000
        if deducted != _expected:
            gaps.append(GAP_TDS_IS_A_FY_CATCH_UP)
        # A PURCHASE RETURN AFTER THE TAX WAS WITHHELD (PUR-23 ≡ TDS-32).
        # `sync_for_bill`'s own docstring says it is called on every
        # transition; issuing a note was the transition nothing called it on,
        # so the deductee row kept reporting a credit that had been partly
        # reversed and the vendor's 26AS showed income they did not earn.
        # REPORTED and not adjusted — domain/tds/purchase_return explains why
        # the statute leaves two lawful answers; which applies turns on whether
        # the tax has been paid over, and the challan register says so.
        _returned, _increased = notes_against_bill(db, firm_id, bill)
        # ONLY WHETHER A NOTE MOVED THE CREDIT LEAVES THIS FUNCTION, as a code.
        # Which of the two lawful answers applies turns on whether the tax has
        # gone, and that sentence is written by the quarterly statement
        # (`tds_return_service._credit_moved_gaps`), which asks the challan
        # register. This used to build the same sentence from the existing
        # deduction's `challan_date` and `status` and discard it: those two
        # columns have been in the schema since migration 014 and nothing writes
        # either, so the read was a query per noted bill for an answer nobody
        # used (POST-A-271).
        if credit_has_moved(tds_paise=deducted, returned_taxable_paise=_returned,
                            increased_taxable_paise=_increased):
            gaps.append(GAP_CREDIT_MOVED_AFTER_DEDUCTION)
        gaps.extend(_filed_statement_gaps(db, firm_id=firm_id, client_id=client_id, when=when, return_type=return_type,
                                          document="purchase_bill_id", document_id=bill_id))
        # Payload written INLINE with literal keys — tests/test_backend_columns_
        # exist_pg.py can only read a query whose table name and payload keys
        # are both string constants.
        privileged_for(db).table("tds_deductions").upsert({
            "firm_id": firm_id,
            "client_id": client_id,
            "purchase_bill_id": bill_id,
            "deductee_name": (v.get("name") or "(vendor not found)"),
            "deductee_pan": (v.get("pan") or None),
            "section": (bill.get("tds_section") or ""),
            # 27Q needs to say what the remittance was FOR. nature_of_payment
            # has existed since migration 037 and nothing ever wrote it.
            "nature_of_payment": (bill.get("tds_nature_of_income") or None),
            "transaction_date": when.isoformat(),
            # Excluding GST — CBDT Circular 23/2017.
            "payment_amount_paise": _value_taxed,
            "tds_rate_pct": rate_pct,
            "tds_paise": deducted,
            # Form 27Q reports tax, surcharge and cess in separate columns of
            # the deductee annexure, so the split has to survive from the bill
            # to the register. Always 0 on a resident-section bill, which
            # deducts at the bare section rate and carries neither.
            "surcharge_paise": int(bill.get("tds_surcharge_paise") or 0),
            "cess_paise": int(bill.get("tds_cess_paise") or 0),
            # Both halves of the period, in the vocabulary the other three TDS
            # tables use. financial_year has existed since migration 263 and
            # nothing wrote it until now, which is half of why the register was
            # unreadable; the other half was the compound quarter above.
            "financial_year": fy_label(when),
            "quarter": fy_quarter(when),
            # THE ROUTING KEY IS STORED; THE DISPLAY NAME IS NOT. return_type
            # stays "26Q"/"27Q" — what is_27q compares against and what every
            # row already on this table carries. The period's own form number
            # (140 or 144 from FY 2026-27) is DERIVED from this row and the
            # bill's date whenever it is read, so it is on the response and not
            # in the column list. Storing it would add a column that says
            # nothing the row does not already imply, and this codebase stores a
            # figure only when it cannot be derived back out later.
            "return_type": return_type,
            "country_of_residence": (v.get("country_of_residence") or None) if is_27q else None,
            "deductee_tin": (v.get("tax_identification_number") or None) if is_27q else None,
            "non_deduction_reason": non_deduction_reason,
            # IT Act §197. Both columns have existed since migration 037 and
            # NOTHING had ever written to them, so Form 26Q's own
            # lower-deduction fields were permanently blank — and the FVU
            # requires the certificate number wherever a below-normal rate is
            # used. `is_lower_deduction` is exactly "a number is present", so
            # the document stores one fact and this derives the other.
            "lower_deduction_cert": (bill.get("tds_certificate_no") or None),
            "is_lower_deduction": bool(bill.get("tds_certificate_no")),
        }, on_conflict="purchase_bill_id").execute()
        out = {"synced": True, "action": "recorded", "tds_paise": deducted,
               "financial_year": fy_label(when),
               "quarter": fy_quarter(when), "return_type": return_type,
               "return_form": _display_form(return_type, when)}
        if gaps:
            # Named, machine-readable, and beside the vendor it is about — the
            # same shape payroll's statutory_gaps uses. A gap that only exists
            # in a log is the failure this whole module was written to fix.
            out["statutory_gaps"] = gaps
            # The codes AND what they mean. A caller that only had codes would
            # have to re-implement the wording, which is how two screens end up
            # describing the same gap differently.
            out["gap_details"] = describe_gaps(gaps)
            out["vendor_id"] = v.get("id")
            out["vendor_name"] = v.get("name")
        return out
    except Exception as e:                                      # noqa: BLE001
        _logger.error(
            "TDS register out of step with bill %s (firm=%s client=%s, %s paise "
            "deducted under %s): %s — the deduction is in the books but will be "
            "missing from the challan and from 26Q until this is repaired.",
            bill_id, firm_id, client_id, deducted, bill.get("tds_section"), e)
        return {"synced": False, "reason": str(e)}


def sync_for_payment(db, firm_id: str, client_id: str, payment: dict,
                     vendor: Optional[dict] = None) -> dict:
    """Make the register agree with one vendor PAYMENT. Returns what it did.

    WHY A SECOND FUNCTION AND NOT A BRANCH IN sync_for_bill

    The two record different events, and almost every field differs in what it
    means. A bill has a status vocabulary and a draft state; a payment has
    neither — money either left the account or it did not. A bill's base is its
    taxable value; a payment's is `tds_base_paise`, the UNALLOCATED part alone,
    because the allocated part settles a bill that was already charged at
    credit. A bill's row is keyed on purchase_bill_id, a payment's on
    purchase_payment_id (migration 358), and the same CHECK forbids a row from
    carrying both.

    What is deliberately shared is everything statutory: the same Rule 31A(1)
    routing, the same 27Q identifier checks, the same §195 gaps, the same
    quarter and financial-year vocabulary. Those are called, not re-stated.

    WHEN A ROW EXISTS

    A payment is in the books the moment it is recorded, so — unlike a bill —
    there is no draft to exclude. A REVERSED payment loses its row, the same
    way a cancelled bill does: the credit is undone and there is nothing to
    report on 26Q. A payment that withheld nothing under a resident section
    gets no row (26Q reports deductions), and a §195 remittance that withheld
    nothing does, with a reason (27Q reports the remittance).

    Never raises into the caller's path: a payment that posted correctly must
    not be rolled back because its register row could not be written.
    """
    payment_id = payment.get("id")
    if db is None or not payment_id:
        return {"synced": False, "reason": "no database"}

    deducted = int(payment.get("tds_paise") or 0)
    charged_base = int(payment.get("tds_base_paise") or 0)
    is_195 = (payment.get("tds_section") or "").strip() == "195"
    certified = bool(payment.get("tds_certificate_no"))
    live = (not payment.get("is_reversed")) and charged_base > 0 and (
        deducted > 0 or is_195 or certified)

    try:
        if not live:
            # The privileged client writes the register (POST-A-443), naming the firm and the client.
            privileged_for(db).table("tds_deductions").delete().eq(
                "purchase_payment_id", payment_id).eq("firm_id", firm_id).eq("client_id", client_id).execute()
            return {"synced": True, "action": "removed",
                    "reason": "reversed" if payment.get("is_reversed") else "no tds"}

        when = _as_date(payment.get("payment_date")) or ist_today()
        # bps -> percent for a NUMERIC(5,2) column: 2000 bps is 20.00%.
        rate_pct = round(int(payment.get("tds_rate_bps") or 0) / 100, 2)
        v = vendor or {}
        residency = v.get("residential_status")
        return_type = return_type_for(residency)       # Rule 31A(1)
        is_27q = return_type == FORM_27Q
        non_deduction_reason = None
        if deducted == 0 and is_195:
            non_deduction_reason = (
                payment.get("_tds_citation")
                or f"Nil withheld under {provision('non_resident_payment', event_date=_as_date(payment.get('payment_date')))} — basis "
                   f"'{payment.get('tds_basis') or 'not recorded'}'.")
        gaps: list[str] = []
        if not is_classified(residency):
            gaps.append(GAP_RESIDENCY_NOT_CLASSIFIED)
        elif is_27q:
            if missing_27q_identifiers(v):
                gaps.append(GAP_27Q_IDENTIFIERS_MISSING)
        if is_195 and not rates_are_verified(fy_label(when)):
            gaps.append(GAP_195_RATES_UNVERIFIED)
        # The resident twin, on the advance path too — an advance is a deduction
        # event under s.194's "credit or payment, whichever is earlier", so it
        # meets the same substituted year the bill path does.
        elif not is_195 and (payment.get("tds_section") or "").strip() \
                and not resident_rates_are_verified(fy_label(when)):
            gaps.append(GAP_RESIDENT_RATES_UNVERIFIED)
        if (is_195 and v.get("no_pe_declaration_on_file")
                and not (v.get("no_pe_declaration_on")
                         and v.get("no_pe_declaration_by"))):
            gaps.append(GAP_NO_PE_DECLARATION_UNDATED)
        # Rule 37BB with §195(6) wants Form 15CA BEFORE the remittance, and an
        # advance is the remittance — so this reaches the payment path for the
        # same reason it reaches the bill path, at the moment the money left.
        if is_195 and not (payment.get("form_15ca_ack_no") or "").strip():
            gaps.append(GAP_FORM_15CA_NOT_RECORDED)
        # The three money columns do not multiply out on a catch-up advance
        # either — the payment that crosses §194C's ₹1,00,000 aggregate carries
        # the year's tax on its own base. Same reasoning as the bill path: 26Q
        # asks for the amount paid on this date, the rate deducted at, and the
        # tax deducted, and restating any of the three to make the arithmetic
        # close would put a figure in the return that is not what happened.
        if deducted != charged_base * int(payment.get("tds_rate_bps") or 0) // 10000:
            gaps.append(GAP_TDS_IS_A_FY_CATCH_UP)
        gaps.extend(_filed_statement_gaps(db, firm_id=firm_id, client_id=client_id, when=when, return_type=return_type,
                                          document="purchase_payment_id", document_id=payment_id))
        # Payload written INLINE with literal keys — tests/test_backend_columns_
        # exist_pg.py can only read a query whose table name and payload keys
        # are both string constants.
        privileged_for(db).table("tds_deductions").upsert({
            "firm_id": firm_id,
            "client_id": client_id,
            "purchase_payment_id": payment_id,
            "deductee_name": (v.get("name") or "(vendor not found)"),
            "deductee_pan": (v.get("pan") or None),
            "section": (payment.get("tds_section") or ""),
            "nature_of_payment": (payment.get("tds_nature_of_income") or None),
            "transaction_date": when.isoformat(),
            # The ADVANCE, not the whole payment: the allocated part settles
            # bills that were already charged when they were credited.
            "payment_amount_paise": charged_base,
            "tds_rate_pct": rate_pct,
            "tds_paise": deducted,
            "surcharge_paise": int(payment.get("tds_surcharge_paise") or 0),
            "cess_paise": int(payment.get("tds_cess_paise") or 0),
            "financial_year": fy_label(when),
            "quarter": fy_quarter(when),
            "return_type": return_type,
            "country_of_residence": (v.get("country_of_residence") or None) if is_27q else None,
            "deductee_tin": (v.get("tax_identification_number") or None) if is_27q else None,
            "non_deduction_reason": non_deduction_reason,
            # As on the bill path — §194 and §195 charge at credit or payment
            # whichever is earlier, so an advance can be certified too.
            "lower_deduction_cert": (payment.get("tds_certificate_no") or None),
            "is_lower_deduction": bool(payment.get("tds_certificate_no")),
        }, on_conflict="purchase_payment_id").execute()
        out = {"synced": True, "action": "recorded", "tds_paise": deducted,
               "financial_year": fy_label(when),
               "quarter": fy_quarter(when), "return_type": return_type,
               "return_form": _display_form(return_type, when)}
        if gaps:
            out["statutory_gaps"] = gaps
            out["gap_details"] = describe_gaps(gaps)
            out["vendor_id"] = v.get("id")
            out["vendor_name"] = v.get("name")
        return out
    except Exception as e:                                      # noqa: BLE001
        _logger.error(
            "TDS register out of step with payment %s (firm=%s client=%s, %s paise "
            "deducted under %s): %s — the deduction is in the books but will be "
            "missing from the challan and from 26Q until this is repaired.",
            payment_id, firm_id, client_id, deducted, payment.get("tds_section"), e)
        return {"synced": False, "reason": str(e)}
