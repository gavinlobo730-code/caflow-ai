"""
What is withheld on a sum credited or paid to a vendor, and on what aggregate.

WHY THIS MODULE EXISTS
    Every §194-series charging section, and §195, charges

        "at the time of credit of such sum to the account of the [payee] or at
         the time of PAYMENT thereof ... whichever is EARLIER"

    — two events, one charge. Until this module existed the code knew only one
    of them: `routers/purchase_bills.py` held both resolvers as private
    functions, and the payment path had no TDS logic at all (PUR-10). An
    advance to a contractor is the earlier event and withheld nothing.

    Reaching the same engine from the payment path meant the resolvers could
    not stay private to the bill router. They are MOVED here rather than
    copied: two implementations of a withholding rule drift, and the one that
    drifts is the one nobody reads.

WHAT IS AND IS NOT HERE
    Here: which section charges (residency), the year's aggregate, the rate,
    the §200 credit, and the sentence saying why. Not here: what the caller
    does with the figure — the journal legs, the register row, the columns.
    Those differ between a bill and a payment and belong to their own paths.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Optional

from fastapi import HTTPException

from core.ist_clock import fy_bounds as _fy_bounds_from_label, ist_fy_label
from domain.currency.open_in_currency import what_is_open
from domain.money_sentence import rupee_whole_text
from domain.money_text import minor_units_text
from domain.tds.provisions import certificate

_logger = logging.getLogger("caflow.vendor_tds")

# NO MOCK-MODE FLAG HERE, DELIBERATELY. The routers carry one because they
# decide whether to touch a database at all; by the time this module is called
# the decision is already made and arrives as `db`, which is None with no database
# (services/purchase_bills/bill_figures._resolve_vendor_and_interstate sets it that way). A
# second flag would be a second answer to the same question, and the test
# harness flips the routers' flag one module at a time — so a copy here would
# read "mock" while its caller was reading a real FakeDB, and the year's
# aggregate would silently come back empty.


# ── The financial year a dated event falls in ──────────────────────────────
# Both helpers take the DATE the money moved, not a label: a bill entered late
# for a prior year is withheld at that year's law, and the rate registries
# default to the current FY when they are given no year at all.

def fy_label(on_date) -> Optional[str]:
    """'YYYY-YY' for the FY a date falls in, or None where the date is unusable.

    None matters. `rates_for()` substitutes LATEST_VERIFIED_FY for a year it
    does not hold, so a caller that passes None gets today's law — which is the
    documented behaviour of the resident path and is why this returns None
    rather than raising.
    """
    try:
        d = datetime.strptime(str(on_date)[:10], "%Y-%m-%d").date()
    except (ValueError, TypeError, KeyError):
        # None where the date is unusable (docstring): the resident path then uses current law, as documented there.
        return None
    return ist_fy_label(d)


def fy_bounds(on_date) -> tuple[str, str]:
    """(1 April, 31 March) of the financial year a date falls in."""
    label = fy_label(on_date)
    if label is None:
        raise ValueError(f"not a date: {on_date!r}")
    return _fy_bounds_from_label(label)


@dataclass(frozen=True)
class Aggregate:
    """This vendor's year so far under one charging section.

    base_paise and tds_paise are the two halves of ONE figure about the year:
    `resolve_tds` takes `fy_prior_taxable_paise` AND `fy_prior_tds_paise`, and
    a caller passing the first without the second re-charges the growing
    aggregate on every later document (CLAUDE.md).

    `base_in_window_paise` is how much of that base fell inside a date window
    the caller asked about — how much of a §197 certificate's
    ceiling earlier documents have already used up. Zero when no window was
    asked for, which is not the same as "none".
    """
    base_paise: int = 0
    tds_paise: int = 0
    unadjusted_advance_paise: int = 0
    base_in_window_paise: int = 0
    #: The deductions TYPED on the TDS screen that this aggregate counted (POST-A-078): how many, what was paid and what was withheld.
    #: Already inside `base_paise` and `tds_paise`; kept apart so a sentence can say a typed deduction moved the figure.
    typed_count: int = 0
    typed_base_paise: int = 0
    typed_tds_paise: int = 0
    #: What the CA recorded the payee was credited earlier in the year, before the client's books came here (POST-B-139, migration 874):
    #: already inside `base_paise` and `tds_paise`, kept apart so the bill's sentence can say it. `carried_in_window_known` is False where a
    #: s.197 certificate runs over only part of the days the figure covers, so how much of its ceiling was used is not known.
    carried_in_base_paise: int = 0
    carried_in_tds_paise: int = 0
    carried_in_up_to: Optional[str] = None
    carried_in_window_known: bool = True
    #: How many OTHER records of this client holding the same PAN were added in (POST-A-444): already inside every figure above, kept
    #: so the bill's sentence can say the year is the person's across their registrations.
    other_records: int = 0
    #: `base_paise` by the section key each sum was recorded under (POST-A-874), because a sum bears the rate of its own clause. An
    #: adjustment put back for an advance that has gone is under no key, and bears the rate of the document that picks it up.
    base_by_key: dict = field(default_factory=dict)


def _advances_charged(db, *, firm_id: str, vendor_id: str, section: str, label: Optional[str], first: str, last: str,
                      exclude_payment_id: Optional[str]) -> tuple[list[dict], int]:
    """The supplier's live advances charged under this section up to `last`: the rows of the year that begins on `first`, and what the earlier years' add up to.

    A REVERSED PAYMENT IS NOT A PAYMENT. reverse_payment reverses its journal and its TDS credit with it (migration 215's is_reversed), so leaving it in
    the aggregate would charge a sum that never left and credit tax that was never withheld."""
    from domain.tds.section_rates import aggregate_counts
    rows = (db.table("purchase_payments").select("id, payment_date, tds_base_paise, tds_paise, tds_section, is_reversed")
            .eq("firm_id", firm_id).eq("vendor_id", vendor_id).gt("tds_base_paise", 0).lte("payment_date", last).execute().data) or []
    live = [p for p in rows if p.get("id") != exclude_payment_id and not p.get("is_reversed")
            and aggregate_counts(section, p.get("tds_section") or "", label)]
    return ([p for p in live if str(p.get("payment_date") or "")[:10] >= first],
            sum(int(p.get("tds_base_paise") or 0) for p in live if str(p.get("payment_date") or "")[:10] < first))


def _absorbed_before(db, *, firm_id: str, vendor_id: str, section: str, label: Optional[str], before: str) -> int:
    """How much of the supplier's advances its bills of earlier years took off their own base."""
    from domain.tds.section_rates import aggregate_counts
    rows = (db.table("purchase_bills").select("id, tds_section, tds_advance_adjusted_paise")
            .eq("firm_id", firm_id).eq("vendor_id", vendor_id).neq("status", "cancelled").is_("deleted_at", "null")
            .gt("tds_advance_adjusted_paise", 0).lt("bill_date", before).execute().data) or []
    return sum(int(r.get("tds_advance_adjusted_paise") or 0) for r in rows
               if aggregate_counts(section, r.get("tds_section") or "", label))


def aggregate_so_far(
    db, *, firm_id: str, vendor_id: str, section: Optional[str], on_date: str,
    exclude_bill_id: Optional[str] = None,
    exclude_payment_id: Optional[str] = None,
    window: Optional[tuple] = None,
    client_id: Optional[str] = None,
    vendor_pan: Optional[str] = None,
    exclude_deduction_id: Optional[str] = None,
    _with_the_same_payee: bool = True,
    payee_cache: Optional[dict] = None,
) -> Aggregate:
    """The year's aggregate credited or paid to this vendor under this section.

    ONE PAYEE IS ONE YEAR, WHICHEVER OF ITS RECORDS A DOCUMENT NAMES (POST-A-444). s.194C(5)'s proviso measures "the aggregate of the
    amounts of such sums credited or paid ... during the financial year" to the contractor, one person, and the Income-tax Act 2025's
    s.393(1) Table Sl. No. 6(i) keeps the "aggregate of such sums" (both stored). A supplier registered in two states has a record per
    GSTIN and one PAN, so the other records of this client holding the same PAN are added in (`_same_payee`): their bills, advances and
    typed rows count toward the threshold, and the tax withheld under them is credited (s.200). The ADVANCE POOL stays the record's own,
    because an advance paid against one registration's supplies is not shown to be absorbed by another's bill, and a deduction typed
    with no supplier named counts once for the person (`_typed_for_the_payee`). A record recorded as non-resident is withheld under s.195
    and is never one of them.

    TWO SOURCES, BECAUSE THE STATUTE HAS TWO EVENTS. Bills carry the credit
    side; `purchase_payments.tds_base_paise` carries the advance side — the
    UNALLOCATED part of a payment, which is the only part that was not already
    charged at a bill.

    EACH RUPEE ONCE. An advance and the bill that later absorbs it are the same
    expenditure, so counting both would charge it twice: a ₹5,00,000 advance
    followed by the ₹5,00,000 bill would be taxed on ₹10,00,000. A bill
    therefore adjusts against the advance pool and records what it took in
    `purchase_bills.tds_advance_adjusted_paise`, and `unadjusted_advance_paise`
    here is what the pool has left — advances charged, less what bills have
    already absorbed. Its own charged base is `taxable − adjusted`, which is
    what this function's `base_paise` already reflects for earlier bills.

    DRAFT BILLS COUNT ON BOTH SIDES, and that is deliberate. §194C(5) reaches
    sums "credited or paid or LIKELY to be credited", so a live draft is
    expected; and the credit side has to count the same documents the charge
    side does, or the draft inflates the base while contributing nothing to the
    credit and the bill over-deducts. Worked through: bill A received
    (₹1,00,000, withheld ₹10,000), bill B a live draft (₹1,00,000), bill C now
    (₹1,00,000). Charging C on ₹3,00,000 and crediting A+B withholds ₹10,000,
    so the ledger holds ₹20,000 against the ₹2,00,000 actually credited —
    correct. Crediting A alone withholds ₹20,000 and the ledger holds ₹30,000 —
    an over-deduction recoverable only by a refund claim.

    SOFT-DELETED BILLS DO NOT. They keep status "draft", so a `.neq("status",
    "cancelled")` filter alone still counted them toward the §194C aggregate
    and wrongly triggered a deduction on later bills.

    THE AGGREGATE IS THE SECTION'S, NOT THE CLAUSE'S, EXCEPT WHERE s.194J SAYS
    OTHERWISE. §194I and §194J each have limbs with their own rate — "194I(A)",
    "194J(A)" — and a vendor moved between limbs mid-year must not lose the
    year's running total, or the threshold is re-crossed and the §200 credit for
    what earlier documents withheld is stranded. s.194J gives a director's fee
    no limit and, in FY 2025-26, each head its own (POST-A-722), so which
    earlier rows count is `section_rates.aggregate_counts`. The keys are
    narrowed in Python: PostgREST has no "starts with this section" that would
    not also match §194IA.
    """
    if not vendor_id or not section:
        return Aggregate()

    from domain.tds.section_rates import aggregate_counts

    fy_start, fy_end = fy_bounds(on_date)
    label = fy_label(on_date)

    base = 0
    withheld = 0
    advance_charged = 0
    advance_absorbed = 0
    in_window = 0
    by_key: dict = {}
    w_from, w_to = (window or (None, None))

    def _inside(on) -> bool:
        """Whether a document's own date falls in the caller's window.

        String comparison on ISO dates, which is exactly what the PostgREST
        range filters above already do — one comparison rule for the query and
        for the arithmetic, rather than two that can disagree at a boundary.
        """
        if not w_from or not w_to:
            return False
        return w_from <= str(on or "")[:10] <= w_to

    bills = (db.table("purchase_bills")
             # bill_date is selected because the §197 window is measured on it
             # — the FakeDB honours a select list exactly as PostgREST does, so
             # a column left out of it reads as None and every bill silently
             # falls OUTSIDE the certificate's validity period.
             .select("id, bill_date, taxable_amount_paise, tds_paise, "
                     "tds_section, tds_advance_adjusted_paise")
             .eq("firm_id", firm_id).eq("vendor_id", vendor_id)
             .neq("status", "cancelled")
             .is_("deleted_at", "null")
             .gte("bill_date", fy_start).lte("bill_date", fy_end)
             .execute().data) or []
    for b in bills:
        if b.get("id") == exclude_bill_id:
            continue
        if not aggregate_counts(section, b.get("tds_section") or "", label):
            continue
        adjusted = int(b.get("tds_advance_adjusted_paise") or 0)
        # The bill's OWN charged base, which is what it was charged on: the
        # part it absorbed from an advance was charged when the advance was
        # paid and is already in the payments loop below.
        own = max(0, int(b.get("taxable_amount_paise") or 0) - adjusted)
        base += own
        _add_by_key(by_key, {b.get("tds_section"): own})
        withheld += int(b.get("tds_paise") or 0)
        advance_absorbed += adjusted
        if _inside(b.get("bill_date")):
            in_window += own

    # THE ADVANCES ARE READ BACK PAST 1 APRIL, BECAUSE ONE PAID IN MARCH AND BILLED IN APRIL IS ONE SUM (POST-B-136). It was charged on the
    # day it was paid, the earlier of the two events, and it counted in that year's total: this year's bill takes it out of its own base
    # and this year's total never holds it. Reading this year's alone charged the April bill on a sum March had already taxed.
    this_year, earlier_charged = _advances_charged(db, firm_id=firm_id, vendor_id=vendor_id, section=section, label=label, first=fy_start,
                                                   last=fy_end, exclude_payment_id=exclude_payment_id)
    for p in this_year:
        charged = int(p.get("tds_base_paise") or 0)
        base += charged
        _add_by_key(by_key, {p.get("tds_section"): charged})
        withheld += int(p.get("tds_paise") or 0)
        advance_charged += charged
        if _inside(p.get("payment_date")):
            in_window += charged

    # A THIRD SOURCE: THE DEDUCTIONS TYPED ON THE TDS SCREEN FOR THIS SUPPLIER (POST-A-078). One payee's year is one year whichever door a
    # payment came in by, so a typed Rs 30,000 professional fee counts toward the s.194J threshold a later bill is judged against, and the
    # tax withheld on it is credited there (s.200), as a bill's is on the typed row. A typed row is its own payment event: it neither
    # absorbs the advance pool nor is absorbed by it. Rows a bill or an advance wrote are NOT read here, because those documents are read
    # above whole; the register's copy of them would count them twice (`manual_register.written_by_a_document`).
    typed_count, typed_base, typed_tds, typed_in_window = _typed_in_year(
        _typed_rows_for(db, firm_id=firm_id, vendor_id=vendor_id, client_id=client_id, vendor_pan=vendor_pan,
                        fy_start=fy_start, fy_end=fy_end, exclude_deduction_id=exclude_deduction_id),
        section, label, _inside, by_key)
    base += typed_base
    withheld += typed_tds
    in_window += typed_in_window

    # A FOURTH SOURCE: WHAT THE CLIENT CREDITED THIS SUPPLIER BEFORE ITS BOOKS CAME HERE (POST-B-139). The year is the payee's whole year, so
    # the amount counts toward the limit and the tax withheld on it is credited (s.200). It is on no statement built here.
    carried = _carried_in(db, firm_id=firm_id, vendor_id=vendor_id, section=section, label=label, year_start=fy_start, window=window)
    base += carried.base_paise
    _add_by_key(by_key, carried.base_by_key)
    withheld += carried.tds_paise
    in_window += carried.base_in_window_paise

    # AN ADJUSTMENT WHOSE ADVANCE HAS SINCE GONE PUTS THE SUM BACK IN THE BASE.
    # A bill that absorbed ₹5,00,000 of advance took that ₹5,00,000 out of its
    # own charged base, because the advance had already carried the tax. If that
    # advance is later reversed — or its bill cancelled — the sum is charged
    # nowhere, and the year's aggregate is short by exactly the difference. A
    # posted bill's withholding cannot be silently rewritten, so the shortfall
    # is restored here instead and the NEXT bill re-charges it, crediting under
    # §200 whatever is still actually withheld. Without this the two figures
    # simply drift apart and the vendor is under-deducted for the rest of the
    # year with nothing saying so.
    #
    # Counted over every year's advances and every year's bills, and never more than this year's bills took: an earlier year's shortfall is
    # that year's.
    earlier_absorbed = _absorbed_before(db, firm_id=firm_id, vendor_id=vendor_id, section=section, label=label,
                                        before=fy_start) if earlier_charged else 0
    left_from_earlier = max(0, earlier_charged - earlier_absorbed)
    orphaned = max(0, advance_absorbed - advance_charged - left_from_earlier)

    own = Aggregate(
        base_paise=base + orphaned,
        tds_paise=withheld,
        unadjusted_advance_paise=max(0, advance_charged + left_from_earlier - advance_absorbed),
        base_in_window_paise=in_window,
        typed_count=typed_count,
        typed_base_paise=typed_base,
        typed_tds_paise=typed_tds,
        carried_in_base_paise=carried.base_paise,
        carried_in_tds_paise=carried.tds_paise,
        carried_in_up_to=carried.carried_in_up_to,
        carried_in_window_known=carried.carried_in_window_known,
        base_by_key=by_key,
    )
    if not _with_the_same_payee:
        return own
    others, typed_rows_have_a_record = _same_payee(db, firm_id=firm_id, client_id=client_id, vendor_id=vendor_id, vendor_pan=vendor_pan,
                                                   cache=payee_cache)
    if not others:
        return own
    # The other records' own years (each with its own advance pool and orphan rule), and the typed rows that name no supplier but carry
    # the PAN, which `_typed_rows_for` gives to no record once two hold the PAN and which are the person's all the same.
    parts = [aggregate_so_far(db, firm_id=firm_id, vendor_id=v, section=section, on_date=on_date, exclude_bill_id=exclude_bill_id,
                              exclude_payment_id=exclude_payment_id, window=window, client_id=client_id, vendor_pan=vendor_pan,
                              exclude_deduction_id=exclude_deduction_id, _with_the_same_payee=False) for v in others]
    # Where one active resident record holds the PAN, `_typed_rows_for` has already given it the rows that name no supplier, and they are
    # inside that record's part: adding them again would count them twice.
    everyones = _by_key_of([own, *parts])
    loose_count, loose_base, loose_tds, loose_in_window = (0, 0, 0, 0) if typed_rows_have_a_record else _typed_in_year(
        _typed_for_the_payee(db, firm_id=firm_id, client_id=client_id, vendor_pan=vendor_pan, fy_start=fy_start, fy_end=fy_end,
                             exclude_deduction_id=exclude_deduction_id),
        section, label, _inside, everyones)
    return Aggregate(
        base_paise=own.base_paise + sum(p.base_paise for p in parts) + loose_base,
        tds_paise=own.tds_paise + sum(p.tds_paise for p in parts) + loose_tds,
        unadjusted_advance_paise=own.unadjusted_advance_paise,
        base_in_window_paise=own.base_in_window_paise + sum(p.base_in_window_paise for p in parts) + loose_in_window,
        typed_count=own.typed_count + sum(p.typed_count for p in parts) + loose_count,
        typed_base_paise=own.typed_base_paise + sum(p.typed_base_paise for p in parts) + loose_base,
        typed_tds_paise=own.typed_tds_paise + sum(p.typed_tds_paise for p in parts) + loose_tds,
        carried_in_base_paise=own.carried_in_base_paise + sum(p.carried_in_base_paise for p in parts),
        carried_in_tds_paise=own.carried_in_tds_paise + sum(p.carried_in_tds_paise for p in parts),
        carried_in_up_to=max((d for d in [own.carried_in_up_to, *(p.carried_in_up_to for p in parts)] if d), default=None),
        carried_in_window_known=own.carried_in_window_known and all(p.carried_in_window_known for p in parts),
        other_records=len(others),
        base_by_key=everyones,
    )


def _by_key_of(parts: list) -> dict:
    """The split by section key of several records' years, added together (one payee across its registrations)."""
    out: dict = {}
    for part in parts:
        _add_by_key(out, part.base_by_key)
    return out


def _add_by_key(into: dict, more: dict) -> None:
    """Add `{section key: paise}` into the running split of an aggregate by the key each sum was recorded under (POST-A-874)."""
    for key, paise in (more or {}).items():
        k = str(key or "").upper().strip()
        if k and paise:
            into[k] = into.get(k, 0) + int(paise)


def _carried_in(db, *, firm_id: str, vendor_id: str, section: str, label: Optional[str], year_start: str, window: Optional[tuple]) -> Aggregate:
    """What this supplier was credited under the section earlier in the year than the client's books came here, as the CA recorded it
    (POST-B-139, `services/vendor_tds_carried_in_service`). A s.194-I row cannot be recorded, so rent's month is never touched.

    THE CERTIFICATE'S WINDOW. A s.197 certificate's ceiling is used up by what was credited while it ran. Where it ran over every day the
    figure covers, the whole of it counts; where it ran over none, none does; where it ran over some, the figure cannot say how much, so
    none is counted and the bill says so."""
    if not label:
        return Aggregate()
    from core.db_provider import privileged_for
    from domain.tds.section_rates import aggregate_counts
    rows = (privileged_for(db).table("vendor_tds_carried_in").select("id, section, credited_paise, tds_paise, up_to")
            .eq("firm_id", firm_id).eq("vendor_id", vendor_id).eq("financial_year", label).execute().data) or []
    base = withheld = in_window = 0
    by_key: dict = {}
    last: Optional[str] = None
    known = True
    w_from, w_to = (window or (None, None))
    for r in rows:
        if not aggregate_counts(section, r.get("section") or "", label):
            continue
        credited, up_to = int(r.get("credited_paise") or 0), str(r.get("up_to") or "")[:10]
        base += credited
        _add_by_key(by_key, {r.get("section"): credited})
        withheld += int(r.get("tds_paise") or 0)
        last = max(last or "", up_to)
        if w_from and w_to and w_from <= up_to and w_to >= year_start:
            if w_from <= year_start and w_to >= up_to:
                in_window += credited
            else:
                known = False
    return Aggregate(base_paise=base, tds_paise=withheld, base_in_window_paise=in_window, carried_in_up_to=last, carried_in_window_known=known,
                     base_by_key=by_key)


def _day_words(iso: Optional[str]) -> str:
    return datetime.strptime(str(iso)[:10], "%Y-%m-%d").strftime("%d %B %Y").lstrip("0")


def _carried_in_sentence(agg: Aggregate, certificate_no: Optional[str]) -> str:
    """What the year's total holds from before the client's books came here, said on the document it moves (POST-B-139)."""
    if not agg.carried_in_base_paise:
        return ""
    said = (f" That total includes {rupee_whole_text(agg.carried_in_base_paise)} credited up to {_day_words(agg.carried_in_up_to)}, before the "
            f"books came here, with {rupee_whole_text(agg.carried_in_tds_paise)} deducted, as recorded on the TDS screen.")
    if certificate_no and not agg.carried_in_window_known:
        said += (f" Certificate {certificate_no} ran for only part of that time, so how much of its limit was used then is not "
                 "known and none is counted: check it.")
    return said


def _same_payee(db, *, firm_id: str, client_id: Optional[str], vendor_id: str, vendor_pan: Optional[str],
                cache: Optional[dict] = None) -> tuple[list, bool]:
    """(the ids of this client's OTHER supplier records holding the same usable PAN and not recorded as non-resident, whether a single
    record already takes the typed rows that name no supplier) (POST-A-444).

    One person has one PAN (s.139A(7) bars a second), so two records with one PAN are one payee; a record with no usable PAN is nobody
    else's, and an inactive record still counts, because a bill it carried this year was still paid to the person. A record itself
    recorded as non-resident is withheld under s.195 and groups with nothing. Read only where a client and a PAN are known, so a call
    with neither reads nothing more than before. The second answer is `sole_holder`'s over all the holders, the rule `_typed_rows_for`
    gives such rows by."""
    if not client_id:
        return [], False
    from core.db_paging import fetch_all
    from domain.tds import manual_register
    pan = manual_register.usable_pan_key(vendor_pan)
    if not pan:
        return [], False
    # A bulk import passes its own `cache`, so a batch of bills to one supplier reads the holders once and not once per bill.
    key = (firm_id, client_id, pan)
    holders = cache.get(key) if cache is not None else None
    if holders is None:
        holders = fetch_all(lambda: (db.table("vendors").select("id, is_active, residential_status")
                                     .eq("firm_id", firm_id).eq("client_id", client_id).eq("pan", pan)),
                            label="vendor_tds.same_payee")
        if cache is not None:
            cache[key] = holders
    me = next((h for h in holders if str(h.get("id")) == str(vendor_id)), None)
    if me is not None and me.get("residential_status") == "non_resident":
        return [], False
    others = [str(h["id"]) for h in holders
              if str(h.get("id")) != str(vendor_id) and h.get("residential_status") != "non_resident"]
    return others, sole_holder(holders) is not None


def _institution_of_the_person(vendor: dict, db, *, firm_id: str, client_id: Optional[str]) -> tuple[Optional[str], str]:
    """(the institution interest paid to this payee is paid to, a sentence where it was read off another record).

    AN INSTITUTION IS A FACT ABOUT THE PERSON, and one PAN is one person (s.139A(7)), as the year's aggregate already treats it
    (POST-A-444). So a record that states nothing takes what this client's other records holding the same PAN state, where they agree
    (the review of 18-12-2026: a bank's exempt interest on one record was charged at 10% through a second record that said nothing).
    A record that says "none" has said so and keeps it; records that disagree decide nothing, and the bill says so. Read only for a
    record that states nothing, has a usable PAN and a client, so every other call reads nothing more than before."""
    own = vendor.get("interest_payee_institution") or None
    if own is not None or not client_id:
        return own, ""
    from core.db_paging import fetch_all
    from domain.tds import manual_register
    pan = manual_register.usable_pan_key(vendor.get("pan"))
    if not pan:
        return None, ""
    holders = fetch_all(lambda: (db.table("vendors").select("id, residential_status, interest_payee_institution")
                                 .eq("firm_id", firm_id).eq("client_id", client_id).eq("pan", pan)),
                        label="vendor_tds.institution_of_the_person")
    stated = {h.get("interest_payee_institution") for h in holders
              if str(h.get("id")) != str(vendor.get("id")) and h.get("residential_status") != "non_resident"
              and h.get("interest_payee_institution")}
    if len(stated) == 1:
        return next(iter(stated)), (f" This supplier record does not say whether the payee is an institution; another record of this "
                                    f"client holding PAN {pan} does, and it is read from there.")
    if len(stated) > 1:
        return None, (f" The supplier records holding PAN {pan} disagree about which institution the payee is, so none is read; "
                      f"state it on this record.")
    return None, ""


def _typed_for_the_payee(db, *, firm_id: str, client_id: Optional[str], vendor_pan: Optional[str], fy_start: str, fy_end: str,
                         exclude_deduction_id: Optional[str]) -> list:
    """The typed rows of the year that name NO supplier and carry this payee's PAN: the person's, counted once for the person where two or
    more of its records hold the PAN (and given to no single record by `_typed_rows_for`)."""
    if not client_id:
        return []
    from core.db_paging import fetch_all
    from domain.tds import manual_register
    pan = manual_register.usable_pan_key(vendor_pan)
    if not pan:
        return []
    rows = fetch_all(lambda: (db.table("tds_deductions")
                              .select("id, section, transaction_date, payment_amount_paise, tds_paise, vendor_id, deductee_pan, "
                                      "purchase_bill_id, purchase_payment_id")
                              .eq("firm_id", firm_id).eq("client_id", client_id)
                              .gte("transaction_date", fy_start).lte("transaction_date", fy_end)),
                     label="vendor_tds.typed_rows_for_the_payee")
    return [r for r in rows if not r.get("vendor_id") and not manual_register.written_by_a_document(r)
            and str(r.get("id")) != str(exclude_deduction_id) and manual_register.usable_pan_key(r.get("deductee_pan")) == pan]


def _typed_in_year(rows: list, section: str, label: Optional[str], inside, by_key: Optional[dict] = None) -> tuple[int, int, int, int]:
    """How many typed rows count toward this section's year there are (`section_rates.aggregate_counts`), what they paid, what they
    withheld and what of it falls in the window. What they paid is added to `by_key` under each row's own section key."""
    from domain.tds.section_rates import aggregate_counts

    count = base = withheld = in_window = 0
    for t in rows:
        if not aggregate_counts(section, t.get("section") or "", label):
            continue
        paid = int(t.get("payment_amount_paise") or 0)
        count += 1
        base += paid
        if by_key is not None:
            _add_by_key(by_key, {t.get("section"): paid})
        withheld += int(t.get("tds_paise") or 0)
        if inside(t.get("transaction_date")):
            in_window += paid
    return count, base, withheld, in_window


def sole_holder(holders: list) -> Optional[dict]:
    """THE ONE SUPPLIER A PAN NAMES, OR NONE: the only supplier among `holders` (a client's suppliers holding one PAN) that is active and
    not recorded as non-resident (POST-A-078). Two such suppliers are normal (a supplier registered in two states has a record per GSTIN),
    and either answer would be a guess, so there is none; an inactive supplier is retired; and a payment to a non-resident is withheld
    under s.195, which neither a typed deduction nor this year charges. One rule, asked by the typed door when it finds a supplier by the
    PAN and by the supplier's year when it counts a typed row that names none, so the two never disagree about whose year a row is in."""
    eligible = [h for h in holders if h.get("is_active") is not False and h.get("residential_status") != "non_resident"]
    return eligible[0] if len(eligible) == 1 else None


def _typed_rows_for(db, *, firm_id: str, vendor_id: str, client_id: Optional[str], vendor_pan: Optional[str],
                    fy_start: str, fy_end: str, exclude_deduction_id: Optional[str]) -> list:
    """The deductions typed on the TDS screen that belong to this supplier's year (POST-A-078).

    Two kinds, and only these: a typed row that NAMES the supplier (`tds_deductions.vendor_id`, migration 594), and a typed row that names
    NO supplier but carries the supplier's PAN, counted only while this supplier is the one its client's suppliers holding that PAN name
    (`sole_holder`). The second is what a row typed before the supplier existed, or typed with no supplier picked, looks like. A row a
    purchase bill or a vendor advance wrote is never one of them (`manual_register.written_by_a_document`).

    ONE READ: the client's typed rows of the financial year, paged, naming the firm and the client, narrowed here; the supplier list is
    asked only when a row with no supplier carries this supplier's PAN, so a bulk import of bills to one supplier does not read it per
    bill (tests/test_purchase_bill_bulk_create.py). A supplier with no client (none is written without one) reads the rows that name it."""
    if not vendor_id:
        return []
    from core.db_paging import fetch_all
    from domain.tds import manual_register

    if client_id:
        rows = fetch_all(lambda: (db.table("tds_deductions")
                                  .select("id, section, transaction_date, payment_amount_paise, tds_paise, vendor_id, deductee_pan, "
                                          "purchase_bill_id, purchase_payment_id")
                                  .eq("firm_id", firm_id).eq("client_id", client_id)
                                  .gte("transaction_date", fy_start).lte("transaction_date", fy_end)),
                         label="vendor_tds.typed_rows")
    else:
        rows = fetch_all(lambda: (db.table("tds_deductions")
                                  .select("id, section, transaction_date, payment_amount_paise, tds_paise, vendor_id, deductee_pan, "
                                          "purchase_bill_id, purchase_payment_id")
                                  .eq("firm_id", firm_id).eq("vendor_id", vendor_id)
                                  .gte("transaction_date", fy_start).lte("transaction_date", fy_end)),
                         label="vendor_tds.typed_rows")
    rows = [r for r in rows if not manual_register.written_by_a_document(r) and str(r.get("id")) != str(exclude_deduction_id)]
    named = [r for r in rows if str(r.get("vendor_id") or "") == str(vendor_id)]

    pan = manual_register.usable_pan_key(vendor_pan)
    unnamed = [r for r in rows if not r.get("vendor_id") and pan and manual_register.usable_pan_key(r.get("deductee_pan")) == pan]
    if unnamed and client_id:
        holders = fetch_all(lambda: (db.table("vendors").select("id, is_active, residential_status")
                                     .eq("firm_id", firm_id).eq("client_id", client_id).eq("pan", pan)),
                            label="vendor_tds.pan_holders")
        one = sole_holder(holders)
        if one is not None and str(one.get("id")) == str(vendor_id):
            named += unnamed
    return named


def _threshold_class_words(key: str) -> str:
    """The class as the supplier form names it, quoted, from the registry's own label rather than a second spelling of it, without
    the bracketed figure the sentence states itself. Quoted rather than folded into the sentence, because since POST-A-722 a label
    says WHOSE interest it is ("Interest paid by a bank or co-operative bank, ..."), which does not follow "recorded as a"."""
    from domain.tds.section_rates import THRESHOLD_CLASS_LABELS
    label = THRESHOLD_CLASS_LABELS.get(key, key)
    return f"“{label.split(' (')[0]}”"


@dataclass(frozen=True)
class ResidentWithholding:
    """What the §194 series takes out of one bill or one advance."""
    tds_paise: int
    rate_bps: int
    why: str
    advance_adjusted_paise: int = 0
    #: IT Act §197 — the certificate that lowered the rate, for the 26Q
    #: deductee row's own lower-deduction fields (migration 037 has carried
    #: them since it was written and nothing ever set them).
    is_lower_deduction: bool = False
    certificate_no: Optional[str] = None
    #: What the resolver read, so a caller's explanation states the figures the charge was computed on rather than reading the year a
    #: second time (a second read can disagree with the first, the certificate's window being one reason). `applies` is the engine's.
    applies: bool = False
    fy_prior_paise: int = 0
    fy_prior_tds_paise: int = 0
    typed_count: int = 0
    #: Rent only (s.194-I, POST-A-723): the tax this document withholds FOR each month it is for, as {"YYYY-MM": paise}. Stored on a
    #: bill (`purchase_bills.tds_by_month`) so a later document of the same month credits exactly what was withheld for that month.
    tds_by_month: Optional[dict] = None
    #: "year", or "month" for rent: what `fy_prior_paise` and `fy_prior_tds_paise` were added up over.
    aggregate_period: str = "year"


# ── RENT, A MONTH AT A TIME (POST-A-723) ─────────────────────────────────────
#
# The proviso to s.194-I (as the Finance Act 2025's s.64 put it) excuses rent "credited or paid for a month or part of a month by such person
# to the account of, or to, the payee" up to ₹50,000, and the 2025 Act's s.393(1) Table Sl. No. 2(ii) keeps "₹ 50,000 for a month or part of
# a month" with s.393(1)(a)'s "on the entire amount". So the test is the rent FOR each month, added up across every rent document from this
# payer to this payee for that month, and the whole month is charged once it is crossed. A bill records the month or months it is for
# (`purchase_bills.rent_month_from`, `rent_month_count`; none means the bill's own month), an advance and a typed deduction are for the month
# they are dated in, and a bill for several months is spread evenly over them, which the explanation says.


def rent_months_of(on_date, month_from=None, month_count=None) -> list[str]:
    """The months ("YYYY-MM") a rent document is for: from `month_from`'s month for `month_count` months, or the document's own month."""
    from domain.tds.section_rates import month_key
    start = month_key(month_from) if month_from else month_key(on_date)
    n = max(1, int(month_count or 1))
    year, month = int(start[:4]), int(start[5:7])
    out = []
    for i in range(n):
        y, m = year + (month - 1 + i) // 12, (month - 1 + i) % 12 + 1
        out.append(f"{y:04d}-{m:02d}")
    return out


def spread_over(amount_paise: int, months: list[str]) -> dict:
    """An amount spread evenly over months, the paise that do not divide going to the LAST month, so the parts add up to the whole."""
    whole = max(0, int(amount_paise or 0))
    each, left = divmod(whole, len(months))
    out = {k: each for k in months}
    out[months[-1]] += left
    return out


def month_words(key: str) -> str:
    """"2025-06" -> "June 2025"."""
    import calendar
    return f"{calendar.month_name[int(key[5:7])]} {key[:4]}"


@dataclass
class MonthRent:
    """What other documents put in one month: the rent, the tax they withheld FOR that month, what of the rent was credited inside a
    s.197 certificate's window, and the section keys they were under with the rent under each (two clauses in one month are each
    charged at their own rate, POST-A-874)."""
    base: int = 0
    tds: int = 0
    in_window: int = 0
    documents: int = 0
    keys: tuple = ()
    typed: int = 0
    by_key: dict = field(default_factory=dict)


def _shift_month(key: str, by: int) -> str:
    year, month = int(key[:4]), int(key[5:7]) - 1 + by
    return f"{year + month // 12:04d}-{month % 12 + 1:02d}"


def rent_by_month(
    db, *, firm_id: str, vendor_id: str, section: str, months: list[str], fy: Optional[str],
    exclude_bill_id: Optional[str] = None, exclude_payment_id: Optional[str] = None, window: Optional[tuple] = None,
    client_id: Optional[str] = None, vendor_pan: Optional[str] = None, exclude_deduction_id: Optional[str] = None,
) -> dict:
    """{month: MonthRent} for the months asked about, from every OTHER rent document to this supplier: its bills (a bill for several
    months put in each by `spread_over`, its tax by `tds_by_month` where the bill recorded one and spread the same way where it did not, which
    is exact for a bill computed before months existed, since one bill had one rate), its advances and the deductions typed on the TDS
    screen that belong to it (`_typed_rows_for`).

    TWO BILL READS AND NO GUESS ABOUT HOW FAR A BILL'S DATE MAY BE FROM ITS MONTHS: one for bills that record their months (a first month
    no more than eleven months before the first month asked about can still reach it, since a bill is for at most twelve), one for bills
    that do not, which are for their own month."""
    from domain.tds.section_rates import aggregate_counts, month_bounds

    out = {k: MonthRent() for k in months}
    if not vendor_id or not months:
        return out
    first_day, last_day = month_bounds(months[0])[0], month_bounds(months[-1])[1]
    w_from, w_to = (window or (None, None))

    def inside(on) -> bool:
        return bool(w_from and w_to and w_from <= str(on or "")[:10] <= w_to)

    def add(month: str, base: int, tds: int, on, key: str, typed: bool = False) -> None:
        if month not in out:
            return
        r = out[month]
        r.base += base
        r.tds += tds
        r.documents += 1
        r.typed += int(typed)
        if inside(on):
            r.in_window += base
        if key not in r.keys:
            r.keys = (*r.keys, key)
        _add_by_key(r.by_key, {key: base})

    # Two reads, each scoped in its own chain and naming its columns where the column check can read them: bills that recorded
    # their months (a bill for up to twelve months can reach the first month from eleven months before it), and bills that recorded
    # none, which are for their own month.
    recorded = (db.table("purchase_bills")
                .select("id, bill_date, taxable_amount_paise, tds_paise, tds_section, tds_advance_adjusted_paise, rent_month_from, "
                        "rent_month_count, tds_by_month")
                .eq("firm_id", firm_id).eq("vendor_id", vendor_id).neq("status", "cancelled").is_("deleted_at", "null")
                .gte("rent_month_from", month_bounds(_shift_month(months[0], -11))[0])
                .lte("rent_month_from", month_bounds(months[-1])[0])
                .execute().data) or []
    own_month = (db.table("purchase_bills")
                 .select("id, bill_date, taxable_amount_paise, tds_paise, tds_section, tds_advance_adjusted_paise, rent_month_from, "
                         "rent_month_count, tds_by_month")
                 .eq("firm_id", firm_id).eq("vendor_id", vendor_id).neq("status", "cancelled").is_("deleted_at", "null")
                 .is_("rent_month_from", "null").gte("bill_date", first_day).lte("bill_date", last_day)
                 .execute().data) or []
    for b in {str(b.get("id")): b for b in [*recorded, *own_month] if b.get("id") != exclude_bill_id}.values():
        key = (b.get("tds_section") or "").upper().strip()
        if not aggregate_counts(section, key, fy):
            continue
        for m, share, tax in _bill_rent_months(b):
            add(m, share, tax, b.get("bill_date"), key)

    for month, base, tds, on, key, typed in _advances_and_typed_rent(
            db, firm_id=firm_id, vendor_id=vendor_id, client_id=client_id, vendor_pan=vendor_pan, first_day=first_day,
            last_day=last_day, exclude_payment_id=exclude_payment_id, exclude_deduction_id=exclude_deduction_id):
        if aggregate_counts(section, key, fy):
            add(month, base, tds, on, key, typed)
    return out


def _advances_and_typed_rent(db, *, firm_id: str, vendor_id: str, client_id: Optional[str], vendor_pan: Optional[str], first_day: str,
                             last_day: str, exclude_payment_id: Optional[str], exclude_deduction_id: Optional[str]) -> list[tuple]:
    """(month, base, tax, date, section key, typed?) for this supplier's live advances and typed deductions dated in the months asked
    about: each is for the month it is dated in. A reversed payment is not a payment (migration 215's is_reversed)."""
    from domain.tds.section_rates import month_key
    out = []
    payments = (db.table("purchase_payments")
                .select("id, payment_date, tds_base_paise, tds_paise, tds_section, is_reversed")
                .eq("firm_id", firm_id).eq("vendor_id", vendor_id)
                .gte("payment_date", first_day).lte("payment_date", last_day)
                .execute().data) or []
    for p in payments:
        if p.get("id") == exclude_payment_id or p.get("is_reversed") or not int(p.get("tds_base_paise") or 0):
            continue
        out.append((month_key(p.get("payment_date")), int(p.get("tds_base_paise") or 0), int(p.get("tds_paise") or 0),
                    p.get("payment_date"), (p.get("tds_section") or "").upper().strip(), False))
    for t in _typed_rows_for(db, firm_id=firm_id, vendor_id=vendor_id, client_id=client_id, vendor_pan=vendor_pan,
                             fy_start=first_day, fy_end=last_day, exclude_deduction_id=exclude_deduction_id):
        out.append((month_key(t.get("transaction_date")), int(t.get("payment_amount_paise") or 0), int(t.get("tds_paise") or 0),
                    t.get("transaction_date"), (t.get("section") or "").upper().strip(), True))
    return out


def _bill_rent_months(b: dict) -> list[tuple[str, int, int]]:
    """(month, rent, tax withheld for it) for each month one stored bill is for: its own charged base spread evenly, and its tax as
    `tds_by_month` recorded it, or spread the same way where the bill recorded none (a bill computed before months existed had one
    rate, so the spread is exact for it)."""
    its_months = rent_months_of(b.get("bill_date"), b.get("rent_month_from"), b.get("rent_month_count"))
    own = max(0, int(b.get("taxable_amount_paise") or 0) - int(b.get("tds_advance_adjusted_paise") or 0))
    shares = spread_over(own, its_months)
    recorded_tds = b.get("tds_by_month")
    taxes = ({k: int(v or 0) for k, v in recorded_tds.items()} if isinstance(recorded_tds, dict)
             else spread_over(int(b.get("tds_paise") or 0), its_months))
    return [(m, shares[m], int(taxes.get(m, 0))) for m in its_months]


def capped_by_month(by_month: Optional[dict], cap_paise: int) -> Optional[dict]:
    """A document's tax for each month, cut back from its LAST month until it adds up to what the document could carry, so what is
    stored for each month is what was withheld for it and a later document of a month left short re-charges that month's difference."""
    if not by_month:
        return by_month
    out = {k: int(v or 0) for k, v in by_month.items()}
    over = sum(out.values()) - max(0, int(cap_paise or 0))
    for k in sorted(out, reverse=True):
        if over <= 0:
            break
        cut = min(out[k], over)
        out[k] -= cut
        over -= cut
    return out


def certificates_for(db, *, firm_id: str, client_id: Optional[str],
                     vendor_id: Optional[str]) -> list:
    """This vendor's §197 certificates, or an empty list.

    Firm- AND client-scoped: the service-role key bypasses RLS, so the
    app-layer filter is the primary isolation control (CLAUDE.md). client_id is
    tolerated as None only because the resident resolver is reachable from a
    preview that does not carry one — the firm filter still holds, and a vendor
    belongs to exactly one client.
    """
    if not vendor_id:
        return []
    q = (db.table("tds_lower_deduction_certificates").select("*")
         .eq("firm_id", firm_id).eq("vendor_id", vendor_id))
    if client_id:
        q = q.eq("client_id", client_id)
    try:
        return q.execute().data or []
    except Exception:                                            # noqa: BLE001
        # A certificate table that cannot be read must not stop a bill being
        # booked. The consequence of missing one is an OVER-deduction the payee
        # can reclaim; the consequence of failing the save is a CA who cannot
        # record a real purchase. Never silent: the caller's `why` says the
        # certificate was not consulted only when one was actually found, so an
        # unreadable table shows as the ordinary section rate.
        _logger.warning("could not read §197 certificates for vendor %s", vendor_id)
        return []


#: The day the Board gave rule 114AAA(3)'s consequences effect: CBDT Circular 3 of 2023, paragraph 2, "from 1st July, 2023".
INOPERATIVE_PAN_EFFECT_FROM = "2023-07-01"


def pan_inoperative_on(vendor: dict, on_date) -> bool:
    """Whether the CA has recorded this supplier's PAN as inoperative on or before `on_date` (POST-A-408, migration 845). A date not
    recorded is never "inoperative"; one recorded after the document's date does not reach back to it; and no document dated before
    the Board gave the rule effect bears the higher rate for it."""
    raw = vendor.get("pan_inoperative_from")
    if not raw:
        return False
    day = str(on_date or "")[:10]
    return day >= INOPERATIVE_PAN_EFFECT_FROM and str(raw)[:10] <= day


def inoperative_pan_date_note(fy: Optional[str]) -> str:
    """What gives the higher rate effect. The 1962 Rules' Rule 114AAA(4) leaves the date to the Board, and Circular 3 of 2023 set 1 July
    2023; the 2026 Rules' rule 162(3) runs from the rule's own commencement."""
    if fy and fy >= "2026-27":
        return "From FY 2026-27 rule 162(3) of the 2026 Rules applies from that rule's commencement."
    return "The Board gave this effect from 1 July 2023 (Rule 114AAA(4); CBDT Circular 3 of 2023)."


def inoperative_pan_relief(on_date) -> str:
    """When the deductor is NOT liable at the higher rate after all: the PAN was made operative in time. CBDT Circular 9 of 2025,
    paragraph 3, for a sum paid or credited from 1 April 2024; for an earlier one Circular 6 of 2024, as that circular recounts it.
    The product cannot see when a PAN became operative again, so it says the rule and leaves the tax as computed."""
    day = str(on_date or "")[:10]
    if day < INOPERATIVE_PAN_EFFECT_FROM:
        return ""
    if day <= "2024-03-31":
        in_time, source = "by 31 May 2024", "CBDT Circular 6 of 2024"
    elif day <= "2025-07-31":
        in_time, source = "by 30 September 2025", "CBDT Circular 9 of 2025"
    else:
        in_time, source = "within two months from the end of the month of the payment or credit", "CBDT Circular 9 of 2025"
    said = f" The higher rate is not due if the PAN was linked with Aadhaar and made operative {in_time} ({source})"
    if day >= "2026-04-01":
        said += ("; the 2025 Act keeps a circular of the 1961 Act in force only so far as it is not inconsistent with it "
                 "(s.536(2)(j)), so check that it still applies")
    return said + "."


def _payee_pan(vendor: dict, on_date) -> tuple[bool, bool]:
    """(whether the payee has a PAN for TDS, whether it is recorded as inoperative on `on_date`).

    AN INOPERATIVE PAN IS NO PAN FOR TDS (POST-A-408): Rule 114AAA(3)(iii) of the 1962 Rules and rule 162(3)(c) of the Income-tax
    Rules 2026 deduct at the higher rate of s.206AA / s.397(2) while the PAN is inoperative. The product cannot see the department's
    records, so it is what the CA recorded (`vendors.pan_inoperative_from`, migration 845), from the day recorded."""
    from domain.tds.tds_computer import has_pan
    holds = has_pan(vendor.get("pan"))
    inoperative = holds and pan_inoperative_on(vendor, on_date)
    return holds and not inoperative, inoperative


def _no_pan_sentence(vendor: dict, inoperative: bool, event_fy: Optional[str], section: str, on_date) -> str:
    """Why a withholding is floored: the PAN recorded as inoperative, or no PAN on file.

    The floor is the ROW'S, as the engine applied it, and not always 20%: a purchase of goods has 5% (the second proviso to
    s.206AA(1) of the 1961 Act; s.397(2)(b)(i)(C) of the 2025 Act, Table Sl. No. 8(ii))."""
    from domain.tds.section_rates import no_pan_floor_bps
    from domain.tds.tds_computer import no_pan_provision
    floor_pct = no_pan_floor_bps(section, event_fy) / 100
    floor = f"{floor_pct:g}%"
    if not inoperative:
        return f" Floored at {floor} — no PAN on file ({no_pan_provision(event_fy)})."
    return (f" Floored at {floor}: the PAN is recorded as inoperative from " + str(vendor.get("pan_inoperative_from"))[:10]
            + ", and an inoperative PAN deducts at the higher rate (Rule 114AAA(3)(iii); rule 162(3)(c) of the 2026 Rules). "
            + inoperative_pan_date_note(event_fy) + inoperative_pan_relief(on_date))


def _above_the_limit(section: Optional[str], fy: Optional[str], year_paise: int, limit_paise: int) -> str:
    """The part a purchase of goods is charged on, or "" for every other section.

    s.194Q(1) charges "such sum exceeding fifty lakh rupees" (Note 1 to s.393(1) Table Sl. No. 8(ii) of the 2025 Act), where the
    other sections charge the whole once the limit is crossed, so the rate and the year's total alone do not multiply out to the tax."""
    from domain.tds.section_rates import tds_rates_for
    rule = tds_rates_for(fy).sections.get((section or "").upper().strip())
    if rule is None or not rule.charge_on_excess_only:
        return ""
    return f", charged on the {rupee_whole_text(max(0, year_paise - limit_paise))} above {rupee_whole_text(limit_paise)}"


def _old_books_sentence(db, firm_id: str, client_id: Optional[str], vendor: dict, section: str, fy: Optional[str], on_date: str, agg: "Aggregate") -> str:
    """POST-A-945: what the client's old books credited the supplier in the year, after the day the CA's recorded figure runs to, is not in the total the limit was
    tested on. Asked only where the section adds the year up."""
    from services import carried_over_voucher_service
    from services.vendor_tds_carried_in_service import section_problem
    if not client_id or not vendor.get("id") or fy is None or section_problem(section, fy) is not None:
        return ""
    first = str(_fy_bounds_from_label(fy)[0])
    if agg.carried_in_up_to:
        first = max(first, (date.fromisoformat(agg.carried_in_up_to) + timedelta(days=1)).isoformat())
    return carried_over_voucher_service.supplier_sentence(db, firm_id, client_id, str(vendor["id"]), first, str(on_date)[:10])


def _other_records_sentence(agg: "Aggregate", vendor: dict) -> str:
    """POST-A-444: the year is the person's, across every record of this client holding the same PAN, and the bill says so."""
    if not agg.other_records:
        return ""
    return (f" The year counts this payee's {agg.other_records + 1} supplier records holding PAN "
            f"{vendor.get('pan') or ''} together, because the limit is on the sums paid to one person.")


def resolve_resident_tds(
    vendor: dict, tds_section: Optional[str], taxable_paise: int, on_date: str,
    firm_id: str, db, exclude_bill_id: Optional[str] = None, *,
    exclude_payment_id: Optional[str] = None,
    adjust_against_advances: bool = False,
    event_noun: str = "bill",
    client_id: Optional[str] = None,
    exclude_deduction_id: Optional[str] = None,
    rent_month_from: Optional[str] = None,
    rent_month_count: Optional[int] = None,
    payee_cache: Optional[dict] = None,
    threshold_class: Optional[str] = None,
) -> ResidentWithholding:
    """TDS on a sum credited or paid to a RESIDENT payee — the §194 series.

    MOVED here from routers/purchase_bills.py, where it was
    `_resolve_bill_resident_tds`, so the payment path can charge an advance
    through the same engine instead of a second copy of it.

    `adjust_against_advances` is the one thing a BILL does that an advance does
    not: absorb an earlier advance's charged base so the same expenditure is
    not taxed twice. See aggregate_so_far.

    RENT IS CHARGED A MONTH AT A TIME (POST-A-723): for a section whose aggregate is a month's (`section_rates.is_monthly`, s.194-I)
    the year read below supplies only the advance pool and the certificate's window, and `_resolve_rent_by_month` charges each month
    the document is for (`rent_month_from` and `rent_month_count`, a bill's; none means the document's own month).
    """
    if not tds_section:
        raise HTTPException(
            status_code=422,
            detail="Vendor is marked TDS-applicable but has no TDS section set.",
        )
    from domain.tds.section_rates import which_clause
    asked = which_clause(tds_section)
    if asked:
        raise HTTPException(status_code=422, detail=asked)
    from domain.tds.tds_computer import TDSComputer, is_company_pan, pan_is_a_companys
    from domain.tds.residency import deduction_section_refusal
    from domain.tds import lower_deduction

    payee_has_pan, pan_inoperative = _payee_pan(vendor, on_date)
    # IT Act §197 — read BEFORE the aggregate, because the certificate's
    # validity period is the window the aggregate has to measure against. Asked
    # of the YEAR rather than of this document's date: the charge is on the
    # year's aggregate, so a bill dated after the certificate expired still
    # recomputes the whole year, and dropping the certificate at that point
    # would re-charge the earlier certified slice at the full rate.
    fy_start, fy_end = fy_bounds(on_date)
    position = lower_deduction.position_for(
        certificates_for(db, firm_id=firm_id, client_id=client_id,
                         vendor_id=vendor.get("id")),
        section=tds_section, fy_start=fy_start, fy_end=fy_end,
        has_pan=payee_has_pan)
    cert = position.certificate
    window = ((cert.valid_from.isoformat(), cert.valid_to.isoformat())
              if cert else None)

    agg = aggregate_so_far(
        db, firm_id=firm_id, vendor_id=vendor.get("id"), section=tds_section,
        on_date=on_date, exclude_bill_id=exclude_bill_id,
        exclude_payment_id=exclude_payment_id, window=window,
        # The deductions typed on the TDS screen for this supplier count in its year too (POST-A-078); the client and the PAN are what a
        # typed row naming no supplier is matched by, and the row being corrected is left out of its own year.
        client_id=(client_id or vendor.get("client_id")), vendor_pan=vendor.get("pan"), payee_cache=payee_cache,
        exclude_deduction_id=exclude_deduction_id,
    )
    fy_prior = agg.base_paise
    fy_prior_tds = agg.tds_paise
    # A bill absorbs so much of the outstanding advance pool as it can, and no
    # more than its own value. What it absorbs was charged when the advance was
    # paid, so it is not charged again here — it is already inside fy_prior.
    adjusted = (min(taxable_paise, agg.unadjusted_advance_paise)
                if adjust_against_advances else 0)
    own_base = max(0, taxable_paise - adjusted)
    # THE s.194Q BUYER TEST (POST-A-612). The section binds only a buyer, whose turnover in the preceding year exceeded ten crore
    # rupees (the Explanation to s.194Q(1); s.402(6) of the 2025 Act). A recorded turnover at or under it withholds nothing; an
    # unrecorded one leaves the section applied as the supplier is marked, and says so.
    # And INTEREST PAID TO AN INSTITUTION THE ACT NAMES (POST-A-737): a bank, a financial corporation, LIC, the UTI, an insurer or a
    # notified body bears no s.194A deduction (s.194A(3)(iii); s.393(4), Table Sl. No. 7(a) of the 2025 Act).
    stop, buyer_tail = _payee_gates(vendor, tds_section, on_date, firm_id, client_id or vendor.get("client_id"), agg,
                                    adjusted=adjusted, event_noun=event_noun, db=db)
    if stop is not None:
        return stop
    from domain.tds.section_rates import is_monthly
    if is_monthly(tds_section, fy_label(on_date)):
        return _resolve_rent_by_month(
            vendor, tds_section, own_base, adjusted, on_date, db, firm_id=firm_id, agg=agg, cert=cert, window=window,
            payee_has_pan=payee_has_pan, client_id=(client_id or vendor.get("client_id")), exclude_bill_id=exclude_bill_id,
            exclude_payment_id=exclude_payment_id, exclude_deduction_id=exclude_deduction_id, event_noun=event_noun,
            months=rent_months_of(on_date, rent_month_from, rent_month_count), position=position)
    # HOW MUCH OF THE YEAR'S AGGREGATE THE CERTIFICATE REACHES. The certificate's
    # ceiling is on the sums credited or paid INSIDE the validity period, so the
    # certified slice is what earlier documents in the window already used plus
    # this one — capped at the ceiling. The rest of the aggregate, including any
    # document dated outside the window, stays at the section rate.
    certified_base = 0
    this_doc_inside = False
    headroom_before = 0
    if cert is not None:
        this_doc_inside = window is not None and window[0] <= str(on_date)[:10] <= window[1]
        # What the ceiling still had when THIS document was reached, which is
        # what decides the rate that goes on ITS 26Q row — separately from how
        # much of the whole year the certificate reaches.
        headroom_before = max(0, cert.ceiling_paise - agg.base_in_window_paise)
        in_window = agg.base_in_window_paise + (own_base if this_doc_inside else 0)
        # consumed_paise=0 and the whole in-window total as the base: this is
        # not an incremental draw-down but a restatement of the year so far, so
        # what the certificate reaches is min(in-window total, ceiling) in one
        # step. Capped at the charge base as well, because a window can reach
        # into a prior document that this aggregate excludes.
        certified_base = lower_deduction.certified_base(
            cert, consumed_paise=0,
            charge_base_paise=min(in_window, fy_prior + own_base))
    # Resolve thresholds/rates for the FY the EVENT falls in, not "today" —
    # a bill entered late for a prior FY must use that year's law.
    event_fy = fy_label(on_date)
    # A YEAR THAT CHARGED THE SECTION AT TWO RATES (POST-A-721: FY 2024-25 and ss.194G, 194H and 194-O, from 1-10-2024). The year's
    # tax is each part at the rate of its own day, so the engine is told how much of the year so far fell before the day.
    prior_before_split = _prior_before_a_rate_change(
        db, tds_section, event_fy, fy_prior, firm_id=firm_id, vendor=vendor, on_date=on_date, client_id=client_id,
        exclude_bill_id=exclude_bill_id, exclude_payment_id=exclude_payment_id, exclude_deduction_id=exclude_deduction_id,
        payee_cache=payee_cache)
    try:
        _tds = TDSComputer().resolve_tds(
            section=tds_section,
            taxable_paise=own_base,
            fy_prior_taxable_paise=fy_prior,
            fy_prior_tds_paise=fy_prior_tds,
            is_company=is_company_pan(vendor.get("pan")),
            on=on_date, fy_prior_taxable_before_split_paise=prior_before_split,
            payee_is_a_company=pan_is_a_companys(vendor.get("pan")),
            # A sum recorded under another clause of the section bears that clause's rate (POST-A-874).
            fy_prior_by_key=agg.base_by_key,
            fy=event_fy,
            # IT Act §206AA: no real PAN on file floors the rate at
            # 20% (R3.10) — previously computed with zero PAN
            # awareness, silently under-deducting for no-PAN vendors.
            has_pan=payee_has_pan,
            certified_base_paise=certified_base,
            certificate_rate_bps=(cert.rate_bps if cert is not None else None),
            # §194A(3)(i)'s class (TDS-30), a fact recorded on the supplier and
            # NULL on every supplier that existed before the column did — which
            # is the section's own ₹10,000, exactly as it was. Passed only for the
            # supplier's OWN section: a deduction typed under another section
            # (POST-A-078) carries a class the engine refuses for a section with
            # one limit, and the class says nothing about that payment.
            # A payment typed with its own answer (POST-B-133) is tested by that and not by the supplier's record.
            threshold_class=threshold_class or _class_for(vendor, tds_section, event_fy),
        )
    except ValueError as ve:
        # The ENGINE's ValueError is the backstop, not the message. A vendor
        # created before models/parties.py started refusing an unanswerable
        # section still reaches here, and "Unknown TDS section '194IA'" is an
        # internal string with no statute and no next step. Ask the same rule
        # the vendor master asks, so the legacy row gets the same sentence.
        named = deduction_section_refusal(tds_section, event_fy)
        raise HTTPException(status_code=422, detail=named or str(ve)) from ve
    # Persist the rate ACTUALLY applied — 0 when below threshold (nothing
    # deducted), the section/payee rate when TDS was deducted (H6, §203 audit).
    #
    # `why` is NOT persisted and is for the preview: a sentence saying WHY this
    # figure. A number with no reason is a number a CA cannot check, and this
    # one moves with the year's running total — the same vendor and the same
    # amount deduct differently on the document that crosses the aggregate.
    # Composed here, from what the engine returned, rather than in the browser:
    # which facts matter is a statutory judgement, and the frontend holds none
    # of them.
    above = _above_the_limit(tds_section, event_fy, fy_prior + own_base, _tds.threshold_paise)
    if not _tds.applies:
        why = (f"Nothing withheld: §{tds_section} does not charge this "
               f"{event_noun}. The year's payments to this payee under this "
               f"section so far are {rupee_whole_text((fy_prior + own_base))}.")
        if _tds.threshold_class:
            # Said on the document it affects. A supplier recorded as a bank
            # deposit whose bill withholds nothing at ₹30,000 looks, from the
            # figure alone, like the software ignoring the ₹10,000 limit.
            why += (f" The limit applied is {rupee_whole_text(_tds.threshold_paise)} "
                    f"— the supplier is recorded under "
                    f"{_threshold_class_words(_tds.threshold_class)} "
                    f"(§194A(3)(i)).")
    elif fy_prior > 0:
        earlier = ("what was credited earlier in the year" if agg.carried_in_base_paise
                   else "earlier bills, advances and deductions typed on the TDS screen" if agg.typed_count
                   else "earlier bills and advances")
        why = _year_aggregate_sentence(tds_section, event_fy, on_date, own_base, fy_prior, prior_before_split, fy_prior_tds, earlier,
                                       rate_pct=_tds.rate_pct, above=above, resolution=_tds)
    else:
        why = f"§{tds_section} at {_tds.rate_pct:g}% on {rupee_whole_text(own_base)}{above}."
    why += _other_records_sentence(agg, vendor) + _carried_in_sentence(agg, cert.certificate_no if cert else None)
    why += _old_books_sentence(db, firm_id, client_id, vendor, tds_section, event_fy, on_date, agg)
    if _tds.applies and _tds.threshold_class:
        why += (f" Tested against the {rupee_whole_text(_tds.threshold_paise)} limit — "
                f"the supplier is recorded under "
                f"{_threshold_class_words(_tds.threshold_class)} (§194A(3)(i)).")
    why += _adjusted_sentence(adjusted, event_noun)
    # IT Act §197, said on the document. A certificate that lowered the rate and
    # a certificate that was REFUSED are both facts a CA has to see: the second
    # looks, from the figure alone, exactly like the software ignoring a
    # certificate they know they recorded.
    if _tds.applies and _tds.certified_base_paise and cert is not None:  # noqa: E501
        why += _certificate_sentence(_tds, cert, fy_prior + own_base, event_fy)
    elif position.refusal:
        why += " " + position.detail
    if _tds.applies and not payee_has_pan:
        why += _no_pan_sentence(vendor, pan_inoperative, event_fy, tds_section, on_date)
    why += _what_the_section_leaves_open(tds_section, event_fy, applies=bool(_tds.applies)) + buyer_tail
    # THE RATE THAT GOES ON THE 26Q ROW. Form 26Q's annexure has ONE rate
    # column, so where the certificate covers the whole charge base it is the
    # certified rate — that, with the certificate number, is what the FVU
    # requires whenever a below-normal rate is used. Where the ceiling was
    # crossed mid-year two rates genuinely applied to one aggregate and no
    # single figure is true; the section rate goes on the row and the sentence
    # above says why the arithmetic does not close, which is the same treatment
    # the FY catch-up already gets (GAP_TDS_IS_A_FY_CATCH_UP).
    # THIS DOCUMENT carried the certified rate only if it fell inside the
    # window AND the ceiling still had room for the whole of it. A document
    # dated after the certificate expired benefits from the year's certified
    # slice through the aggregate, but its own 26Q row is at the section rate —
    # which is what happened.
    used_certificate = bool(
        _tds.applies and cert is not None and this_doc_inside and headroom_before > 0)
    fully_certified = used_certificate and headroom_before >= own_base
    rate_bps = _tds.rate_bps if _tds.applies else 0
    if fully_certified and cert is not None:
        rate_bps = cert.rate_bps
    return ResidentWithholding(
        tds_paise=_tds.tds_paise,
        rate_bps=rate_bps,
        why=why,
        advance_adjusted_paise=adjusted,
        is_lower_deduction=used_certificate,
        certificate_no=(cert.certificate_no if used_certificate and cert else None),
        applies=bool(_tds.applies),
        fy_prior_paise=fy_prior,
        fy_prior_tds_paise=fy_prior_tds,
        typed_count=agg.typed_count,
    )


def _resolve_rent_by_month(
    vendor: dict, section: str, own_base: int, adjusted: int, on_date: str, db, *, firm_id: str, agg, cert, window,
    payee_has_pan: bool, client_id: Optional[str], exclude_bill_id: Optional[str], exclude_payment_id: Optional[str],
    exclude_deduction_id: Optional[str], event_noun: str, months: list[str], position,
) -> ResidentWithholding:
    """s.194-I, each month this document is for charged on that month's rent to the payee (POST-A-723; see `rent_by_month`).

    The engine's arithmetic is the year's, asked of one month: the month's earlier rent is the prior base and the tax earlier documents
    withheld FOR that month is the s.200 credit, so the document that takes a month over ₹50,000 carries the month's whole tax and a
    later one in the same month carries its own share. A s.197 certificate reaches each month as it reaches the year
    (`lower_deduction.certified_base`): the month's rent inside the window, capped at what the ceiling has left after every other
    document in the window and this document's earlier months.
    """
    event_fy = fy_label(on_date)
    rent = rent_by_month(db, firm_id=firm_id, vendor_id=vendor.get("id"), section=section, months=months, fy=event_fy,
                         exclude_bill_id=exclude_bill_id, exclude_payment_id=exclude_payment_id, window=window,
                         client_id=client_id, vendor_pan=vendor.get("pan"), exclude_deduction_id=exclude_deduction_id)
    shares = spread_over(own_base, months)
    this_inside = bool(cert is not None and window and window[0] <= str(on_date)[:10] <= window[1])
    used_by_this = 0
    charged = []
    for m in months:
        cert_m = 0
        if cert is not None:
            from domain.tds import lower_deduction
            in_window_m = rent[m].in_window + (shares[m] if this_inside else 0)
            outside = max(0, agg.base_in_window_paise - rent[m].in_window) + used_by_this
            cert_m = lower_deduction.certified_base(cert, consumed_paise=outside,
                                                    charge_base_paise=min(in_window_m, rent[m].base + shares[m]))
        used_by_this += shares[m] if this_inside else 0
        charged.append((m, _charge_rent_month(vendor, section, shares[m], rent[m], event_fy, payee_has_pan, cert, cert_m), cert_m))
    applied = [(m, res, cert_m) for m, res, cert_m in charged if res.applies]
    certified_any = any(cert_m for _, _, cert_m in applied)
    all_certified = all(cert_m >= rent[m].base + shares[m] for m, _, cert_m in applied)
    threshold = next((res.threshold_paise for _, res, _ in charged if res.threshold_paise), None)
    why = (f"§{section} is tested on the rent for each month: {rupee_whole_text(threshold) if threshold else '₹50,000'} for a month or "
           f"part of a month, added up over every rent document to this payee for that month (the proviso to s.194-I; s.393(1) Table "
           f"Sl. No. 2(ii) of the 2025 Act). "
           + " ".join(_rent_month_line(m, res, rent[m], shares[m], event_noun) for m, res, _ in charged))
    no_pan = "" if payee_has_pan else _no_pan_sentence(vendor, _payee_pan(vendor, on_date)[1], event_fy, section, on_date)
    why += _rent_why_tail(section, months, own_base, adjusted, event_noun, rent, cert, position, applied=bool(applied),
                          certified_any=certified_any, all_certified=all_certified, no_pan=no_pan, fy=event_fy,
                          two_clauses_part_certified=any(res.uncertified_part_is_a_ceiling for _, res, _ in applied))
    used_certificate = bool(applied and certified_any and this_inside)
    rate_bps = applied[-1][1].rate_bps if applied else 0
    if used_certificate and all_certified and cert is not None:
        rate_bps = cert.rate_bps
    return ResidentWithholding(
        tds_paise=sum(res.tds_paise for _, res, _ in charged),
        rate_bps=rate_bps,
        why=why,
        advance_adjusted_paise=adjusted,
        is_lower_deduction=used_certificate,
        certificate_no=(cert.certificate_no if used_certificate and cert is not None else None),
        applies=bool(applied),
        fy_prior_paise=sum(rent[m].base for m in months),
        fy_prior_tds_paise=sum(rent[m].tds for m in months),
        typed_count=sum(rent[m].typed for m in months),
        tds_by_month={m: res.tds_paise for m, res, _ in charged},
        aggregate_period="month",
    )


def _charge_rent_month(vendor: dict, section: str, own_m: int, r: "MonthRent", fy: Optional[str], payee_has_pan: bool, cert,
                       cert_m: int):
    """The engine asked about one month: this document's share of it on top of the month's earlier rent, less the tax withheld for it."""
    from domain.tds.residency import deduction_section_refusal
    from domain.tds.tds_computer import TDSComputer, is_company_pan
    try:
        return TDSComputer().resolve_tds(
            section=section, taxable_paise=own_m, fy_prior_taxable_paise=r.base, fy_prior_tds_paise=r.tds,
            is_company=is_company_pan(vendor.get("pan")), fy=fy, has_pan=payee_has_pan,
            certified_base_paise=cert_m, certificate_rate_bps=(cert.rate_bps if cert is not None else None),
            fy_prior_by_key=r.by_key)
    except ValueError as ve:
        named = deduction_section_refusal(section, fy)
        raise HTTPException(status_code=422, detail=named or str(ve)) from ve


def _rent_month_line(m: str, res, r: "MonthRent", own_m: int, event_noun: str) -> str:
    """One month of a rent document's explanation, with the figures it was charged on."""
    total = r.base + own_m
    earlier = f" ({rupee_whole_text(r.base)} of it on earlier documents)" if r.base else ""
    if not res.applies:
        return (f"{month_words(m)}: {rupee_whole_text(total)} of rent to this payee{earlier}, within the month's limit, so nothing "
                f"is withheld for it.")
    credit = f", less {rupee_whole_text(r.tds)} already withheld for the month" if r.tds else ""
    if res.other_key_parts:
        # Two clauses in the month (POST-A-874): each clause's rent at its own rate.
        rest = total - sum(paise for _, paise, _ in res.other_key_parts)
        return (f"{month_words(m)}: {rupee_whole_text(total)} of rent to this payee{earlier}, over the month's limit, so the whole "
                f"month is charged, {_other_clauses_words(res.other_key_parts)} and the other {rupee_whole_text(rest)} at "
                f"{res.rate_pct:g}%{credit}: {rupee_whole_text(res.tds_paise)} on this {event_noun}.")
    return (f"{month_words(m)}: {rupee_whole_text(total)} of rent to this payee{earlier}, over the month's limit, so the whole month "
            f"is charged at {res.rate_pct:g}%{credit}: {rupee_whole_text(res.tds_paise)} on this {event_noun}.")


def _rent_why_tail(section: str, months: list[str], own_base: int, adjusted: int, event_noun: str, rent: dict, cert, position, *,
                   applied: bool, certified_any: bool, all_certified: bool, no_pan: str, fy: Optional[str],
                   two_clauses_part_certified: bool = False) -> str:
    """What a rent document's explanation says after its months: the spread, a second clause, an advance, a certificate, no PAN."""
    out = ""
    if len(months) > 1:
        out += (f" This {event_noun}'s {rupee_whole_text(own_base)} is spread evenly over the {len(months)} months it is for; where the "
                f"rent differs from month to month, record one bill for each month.")
    key = section.upper().strip()
    if any(k != key for m in months for k in rent[m].keys):
        out += (" Rent recorded under the other clause of s.194-I in the same month is added in, and each clause's rent is charged at "
                "its own rate.")
    if adjusted:
        out += (f" {rupee_whole_text(adjusted)} of this {event_noun} was already charged as an advance and is not charged again "
                f"(tax is deducted at credit or payment, whichever is earlier).")
    if applied and certified_any and cert is not None:
        out += f" {_certificate_words(cert.certificate_no, fy)} at {cert.rate_bps / 100:g}% reaches the rent inside its window."
        if not all_certified:
            out += (f" The certificate's {rupee_whole_text(cert.ceiling_paise)} ceiling or its window does not reach "
                    f"all of it, so the rest is at the section rate.")
            if two_clauses_part_certified:
                out += _CEILING_SENTENCE
    elif position.refusal:
        out += " " + position.detail
    if applied:
        out += no_pan
    return out + _what_the_section_leaves_open(section, fy, applies=applied)


def _adjusted_sentence(adjusted: int, event_noun: str) -> str:
    """Said on the document it affects. A bill that withholds nothing because an advance already carried the tax looks, on its
    own, like a bill the software forgot."""
    if not adjusted:
        return ""
    return (f" {rupee_whole_text(adjusted)} of this {event_noun} was already charged as an advance and is not charged again "
            f"(tax is deducted at credit or payment, whichever is earlier).")


def _payee_gates(vendor: dict, tds_section: Optional[str], on_date, firm_id: str, client_id: Optional[str], agg, *,
                 adjusted: int = 0, event_noun: str = "bill", db=None) -> tuple:
    """The two facts about the payer and the payee that stop a section before any figure (POST-A-737, POST-A-612): an institution
    interest paid to bears no s.194A deduction, then the s.194Q buyer test. (an answer that withholds nothing, or None; the
    sentence for the document). A stop still absorbs the advance it meets, as `_buyer_gate` says why."""
    from domain.tds.interest_payee import SECTION, reading
    institution, read_from = (None, "")
    if (tds_section or "").upper().strip() == SECTION:
        institution, read_from = _institution_of_the_person(vendor, db, firm_id=firm_id, client_id=client_id)
    inst = reading(institution, tds_section, fy_label(on_date) or "")
    if inst is not None:
        return ResidentWithholding(tds_paise=0, rate_bps=0, why=inst.sentence + read_from + _adjusted_sentence(adjusted, event_noun),
                                   applies=False, fy_prior_paise=agg.base_paise, fy_prior_tds_paise=agg.tds_paise,
                                   typed_count=agg.typed_count, advance_adjusted_paise=adjusted), ""
    stop, tail = _buyer_gate(tds_section, on_date, firm_id, client_id, agg, adjusted=adjusted, event_noun=event_noun)
    return stop, tail + read_from


def buyer_test_reading(tds_section: Optional[str], on_date, firm_id: str, client_id: Optional[str]):
    """The s.194Q buyer test for a deduction on `on_date` by this client (POST-A-612; domain/tds/buyer_test.py), or None for any
    other section. A fact about the CLIENT, so every door that charges s.194Q asks it, a bill, a payment and a deduction typed on the
    TDS screen with or without a supplier named (the review of 18-12-2026)."""
    if (tds_section or "").upper().strip() != "194Q":
        return None
    from domain.tds.buyer_test import buyer_reading, preceding_year
    from services.buyer_turnover_service import turnover_for
    purchase_fy = fy_label(on_date) or ""
    return buyer_reading(purchase_fy, turnover_for(firm_id, client_id, preceding_year(purchase_fy)))


def _buyer_gate(tds_section: Optional[str], on_date, firm_id: str, client_id: Optional[str], agg, *, adjusted: int = 0,
                event_noun: str = "bill") -> tuple:
    """The s.194Q buyer test as a stop: (an answer that withholds nothing, or None; the sentence for the document). A recorded
    turnover at or under ten crore rupees in the preceding year stops the charge; an unrecorded one leaves the section applied as the
    supplier is marked and says so; any other section is untouched.

    THE STOP STILL ABSORBS THE ADVANCE (the review of 18-12-2026): an advance paid earlier already counts in the year, and a bill that
    withholds nothing and absorbs nothing would leave it counted again beside the bill, so the next charge, once the test stops
    applying (a turnover corrected upwards), would fall on both."""
    buyer = buyer_test_reading(tds_section, on_date, firm_id, client_id)
    if buyer is None:
        return None, ""
    if buyer.is_buyer is False:
        return ResidentWithholding(tds_paise=0, rate_bps=0, why=buyer.sentence + _adjusted_sentence(adjusted, event_noun),
                                   applies=False, fy_prior_paise=agg.base_paise, fy_prior_tds_paise=agg.tds_paise,
                                   typed_count=agg.typed_count, advance_adjusted_paise=adjusted), ""
    return None, " " + buyer.sentence


def _prior_before_a_rate_change(db, section: str, fy: Optional[str], fy_prior: int, *, firm_id: str, vendor: dict, on_date: str,
                                client_id: Optional[str], exclude_bill_id: Optional[str], exclude_payment_id: Optional[str],
                                exclude_deduction_id: Optional[str], payee_cache: Optional[dict]) -> Optional[int]:
    """How much of the year's earlier sums to this payee fell BEFORE the day the year changed the section's rate, or None for a
    section and year with one rate (every one but ss.194G, 194H and 194-O in FY 2024-25, POST-A-721).

    Read with the aggregate's own window, the way a certificate's validity is: the days from the year's first to the day before
    the change. A figure the CA recorded as credited before the books came here covers a run of days; where that run crosses the
    day, how much fell on each side is not known, and the deduction is refused in words rather than divided by a guess."""
    from datetime import timedelta
    from domain.tds.section_rates import split_for, split_note
    split = split_for(section, fy)
    if split is None:
        return None
    if not fy_prior:
        return 0
    fy_start, _ = fy_bounds(on_date)
    before = aggregate_so_far(
        db, firm_id=firm_id, vendor_id=vendor.get("id"), section=section, on_date=on_date, exclude_bill_id=exclude_bill_id,
        exclude_payment_id=exclude_payment_id, window=(fy_start, (split[0] - timedelta(days=1)).isoformat()),
        client_id=(client_id or vendor.get("client_id")), vendor_pan=vendor.get("pan"), payee_cache=payee_cache,
        exclude_deduction_id=exclude_deduction_id)
    if not before.carried_in_window_known:
        raise HTTPException(status_code=422, detail=(
            f"{split_note(section, fy)} The amount recorded as credited to this supplier before the books came here covers days on "
            "both sides of that day, so how much of it bears each rate is not known. Work this deduction out by hand."))
    return before.base_in_window_paise


def _other_clauses_words(parts: tuple) -> str:
    """ "₹40,000 recorded under §194J(A) at 2%" for each earlier part charged at another clause's rate, joined."""
    from domain.money_text import percent_text
    return " and ".join(f"{rupee_whole_text(paise)} recorded under §{key} at {percent_text(bps)}" for key, paise, bps in parts)


def _certificate_words(number: str, fy: Optional[str]) -> str:
    """The certificate at the start of a sentence, named by the year's own Act."""
    words = certificate(number, fy_label=fy)
    return words[0].upper() + words[1:]


def _certificate_sentence(resolution, cert, year_total: int, fy: Optional[str]) -> str:
    """What a s.197 certificate did to a year's aggregate, said on the document: the slice it reached, and what was left outside."""
    from domain.tds.section_rates import split_for
    said = (f" {_certificate_words(cert.certificate_no, fy)} at "
            f"{cert.rate_bps / 100:g}% on {rupee_whole_text(resolution.certified_base_paise)} "
            f"of that.")
    if resolution.certified_base_paise < year_total:
        said += (f" The certificate's {rupee_whole_text(cert.ceiling_paise)} ceiling "
                 f"is used up, so the excess is at the "
                 f"section rate.")
        if resolution.uncertified_part_is_a_ceiling:
            said += _CEILING_SENTENCE_OF_TWO_RATES if split_for(resolution.section, fy) else _CEILING_SENTENCE
    return said


#: Said after the certificate's own sentence, where it reached only part of sums recorded under two clauses (POST-A-874).
_CEILING_SENTENCE = (" The sums it does not reach are under two clauses with different rates, and which clause's sums the certificate "
                     "reached is not worked out here: the part outside it is charged at the higher rate first, which cannot "
                     "under-deduct and may over-deduct. Check it.")
#: The same where the section's rate changed on a day inside the year (POST-A-873).
_CEILING_SENTENCE_OF_TWO_RATES = (" The section's rate changed during the year, and which side of that day the certificate reached is not worked out "
                                  "here: the part outside it is charged at the higher rate first, which cannot under-deduct and may over-deduct. "
                                  "Check it.")


def _year_aggregate_sentence(section: str, fy: Optional[str], on_date: str, own_base: int, fy_prior: int, prior_before: Optional[int],
                             fy_prior_tds: int, earlier: str, *, rate_pct: float, above: str, resolution=None) -> str:
    """What was charged on a document that follows earlier ones in its year: the rate on the year's aggregate, less what was withheld.

    A YEAR WITH TWO RATES (POST-A-721, `prior_before` is not None): one rate times the year's total is not the tax, so the aggregate
    is named in its two parts, each at the rate of its own day (the two rates are said by `split_note`, which follows on the same
    document)."""
    from domain.tds.section_rates import split_for
    others = tuple(getattr(resolution, "other_key_parts", ()) or ())
    if prior_before is None and others:
        # TWO CLAUSES IN ONE AGGREGATE (POST-A-874): one rate times the total is not the tax, so each clause's part is named.
        rest = fy_prior + own_base - sum(paise for _, paise, _ in others)
        return (f"§{section} on the year's aggregate of {rupee_whole_text(fy_prior + own_base)}: {_other_clauses_words(others)}, and "
                f"the other {rupee_whole_text(rest)} at {rate_pct:g}%, each sum at the rate of its own clause, less "
                f"{rupee_whole_text(fy_prior_tds)} already withheld on {earlier}.")
    if prior_before is None:
        return (f"§{section} at {rate_pct:g}% on the year's aggregate of "
                f"{rupee_whole_text((fy_prior + own_base))}{above}, less {rupee_whole_text(fy_prior_tds)} "
                f"already withheld on {earlier}.")
    two = split_for(section, fy)
    assert two is not None      # `prior_before` is only ever worked out for a year whose rate changed inside it
    day = two[0]
    before = prior_before + (own_base if str(on_date)[:10] < day.isoformat() else 0)
    words = f"{day.day} {day.strftime('%B %Y')}"
    return (f"§{section} on the year's aggregate of {rupee_whole_text(fy_prior + own_base)}: {rupee_whole_text(before)} credited or "
            f"paid before {words} and {rupee_whole_text(fy_prior + own_base - before)} from that day, each at the rate of its own "
            f"day, less {rupee_whole_text(fy_prior_tds)} already withheld on {earlier}.")


def _what_the_section_leaves_open(section: str, fy: Optional[str], *, applies: bool) -> str:
    """Two sentences about the SECTION rather than this document, each said on the document it affects.

    THE LIMB THIS SOFTWARE CANNOT PRICE, rather than left in a module comment: where a section charges one limb at a lower rate
    than another and only the higher is held, a payment under the lower over-deducts, recoverable only if somebody knows; said
    only when something is charged. And WHICH EARLIER PAYMENTS THE YEAR COUNTED, where s.194J's text makes that a choice
    (POST-A-722): said whether or not this document is charged, because a payment left uncharged since an earlier one under
    another head was not counted is the case the CA most needs to see.
    """
    from domain.tds.section_rates import aggregate_note, rate_gap_for, split_note
    said = ""
    gap = rate_gap_for(section, fy)
    if applies and gap:
        said += " " + gap
    two_rates = split_note(section, fy)
    if two_rates:
        said += " " + two_rates
    counted = aggregate_note(section, fy)
    if counted:
        said += " " + counted
    return said


def _class_for(vendor: dict, section: Optional[str], fy: Optional[str]) -> Optional[str]:
    """The supplier's §194A(3)(i) class, for a charge under the supplier's own section only (POST-A-078)."""
    cls = vendor.get("interest_threshold_class") or None
    if not cls or not section:
        return None
    from domain.tds.section_rates import parent_of
    own = (vendor.get("tds_section") or "").upper().strip()
    if not own or parent_of(own, fy) != parent_of(section, fy):
        return None
    return cls


def resolve_non_resident_tds(vendor: dict, taxable_paise: int, on_date: str,
                             firm_id: str = "", db=None):
    """Withholding on a sum paid to a NON-RESIDENT payee — IT Act §195.

    MOVED here from routers/purchase_bills.py, where it was
    `_resolve_bill_section_195`.

    A different charging section from §194C and its neighbours, not a
    different rate for the same one: they charge sums paid "to a resident" and
    do not reach a non-resident at all. So there is no threshold, no FY
    aggregate, and the rate keys on the NATURE of the income rather than the
    kind of work — plus surcharge and cess, which the resident series does not
    carry. domain/tds/section_195.py holds the reasoning and the citations.

    Refuses rather than guessing. A refusal stops the document and makes a
    human decide; a wrong number is withheld, paid to the Government, reported
    on 27Q and discovered by the supplier.
    """
    from domain.tds.section_195 import payee_class_from_pan, resolve_section_195
    from domain.tds.tds_computer import has_pan
    from services.treaty_rate_service import treaty_position

    nature = vendor.get("section_195_nature_of_income")
    # The treaty position comes from the firm's own reading, keyed by (country,
    # nature) — migration 310. A per-vendor treaty_rate_bps still overrides it.
    pos = treaty_position(db, firm_id, vendor, nature)

    res = resolve_section_195(
        amount_paise=taxable_paise,
        nature=nature,
        # THE RECORDED CLASS WINS OVER THE DERIVED ONE, the same precedence
        # treaty_position already gives a per-vendor treaty rate over the
        # firm's country table. A non-resident payee often has no Indian PAN,
        # so the derivation answers "unknown" in the ordinary case — and
        # "unknown" is a refusal, not a guess.
        payee_class=(vendor.get("non_resident_payee_class")
                     or payee_class_from_pan(vendor.get("pan"))),
        has_pan=has_pan(vendor.get("pan")),
        trc_on_file=bool(vendor.get("trc_on_file")),
        form_10f_on_file=bool(vendor.get("form_10f_on_file")),
        no_pe_declaration_on_file=bool(vendor.get("no_pe_declaration_on_file")),
        treaty_rate_bps=(pos.rate_bps if pos.found else None),
        treaty_has_no_article=(pos.found and pos.no_article),
        treaty_choice_needed=pos.choice_needed,
        # Rule 37BC's six particulars. Name, address, email and phone are
        # ordinary vendor fields; the TRC and the country TIN are the two that
        # a domestic vendor never has, so they are what actually gate it.
        rule_37bc_particulars_held=bool(
            vendor.get("trc_on_file")
            and (vendor.get("tax_identification_number") or "").strip()
            and (vendor.get("country_of_residence") or "").strip()
            and (vendor.get("email") or "").strip()
            and (vendor.get("phone") or "").strip()
            and (vendor.get("address") or "").strip()
        ),
        fy=fy_label(on_date),
        on_date=date.fromisoformat(str(on_date)[:10]),
    )
    if not res.applies:
        raise HTTPException(status_code=422, detail=res.refusal_detail)
    return res


@dataclass(frozen=True)
class Withholding:
    """One answer for either charging regime, so a caller need not branch twice.

    `section` is what was actually charged — "195" for a non-resident, whatever
    the vendor master says for a resident — and None where the vendor is not
    TDS-applicable at all.
    """
    tds_paise: int = 0
    rate_bps: int = 0
    section: Optional[str] = None
    surcharge_paise: int = 0
    cess_paise: int = 0
    nature: Optional[str] = None
    basis: Optional[str] = None
    citation: str = ""
    why: Optional[str] = None
    advance_adjusted_paise: int = 0
    #: The same in the bill's own currency, on a foreign bill of a supplier outside India (POST-B-136). None on every other document.
    advance_adjusted_txn: Optional[int] = None
    #: IT Act §197 — the certificate number that lowered the rate, or None.
    #: `is_lower_deduction` on the register row is exactly "this is not None",
    #: so only one of the two is ever stored.
    certificate_no: Optional[str] = None
    #: Rent only (POST-A-723): the tax withheld for each month the document is for, and what the aggregate was added up over.
    tds_by_month: Optional[dict] = None
    aggregate_period: str = "year"


@dataclass(frozen=True)
class ForeignSum:
    """The document's taxable value in its own currency, with the rate its TDS is worked at (a `DocumentCurrency`)."""
    minor: int
    at: Any


@dataclass(frozen=True)
class _PaidInAdvance:
    """What was paid to a supplier outside India before any bill, charged then, and not yet taken off a bill's own base."""
    unadjusted: int = 0
    other_currencies: tuple[str, ...] = ()


def _paid_in_advance_abroad(db, *, firm_id: str, vendor_id: Optional[str], currency: str, on_date: str,
                            exclude_bill_id: Optional[str]) -> _PaidInAdvance:
    """The advances under s.195 this supplier's bills have not yet taken up, in the units of `currency` (POST-B-136).

    s.195 deducts "at the time of credit ... or at the time of payment thereof ... whichever is earlier" (s.393(2)(b) of the 2025 Act says the
    same), so a sum taxed when it was paid is not taxed again when its bill is booked. The product charged both.

    COUNTED IN THE CURRENCY OF THE SUM. An advance of 1,000 dollars is 1,000 dollars of the bill, whatever each day's rate says it is in
    rupees. One paid in another currency than the bill's is not shown to be part of it: it is named and left to the CA.

    Every year's, for the reason `aggregate_so_far` gives, and with no limit to test there is no year to keep apart here."""
    if not vendor_id:
        return _PaidInAdvance()
    _start, fy_end = fy_bounds(on_date)
    paid = (db.table("purchase_payments").select("id, txn_currency, tds_base_paise, tds_base_txn, tds_section, is_reversed")
            .eq("firm_id", firm_id).eq("vendor_id", vendor_id).eq("tds_section", "195").gt("tds_base_paise", 0)
            .lte("payment_date", fy_end).execute().data) or []
    pool: dict[str, int] = {}
    for p in paid:
        if not p.get("is_reversed"):
            code = _currency_of(p)
            pool[code] = pool.get(code, 0) + int((p.get("tds_base_paise") if code == "INR" else p.get("tds_base_txn")) or 0)
    if not pool:
        return _PaidInAdvance()
    bills = (db.table("purchase_bills").select("id, txn_currency, tds_advance_adjusted_paise, tds_advance_adjusted_txn")
             .eq("firm_id", firm_id).eq("vendor_id", vendor_id).eq("tds_section", "195").neq("status", "cancelled")
             .is_("deleted_at", "null").gt("tds_advance_adjusted_paise", 0).execute().data) or []
    for b in bills:
        if b.get("id") != exclude_bill_id:
            code = _currency_of(b)
            pool[code] = pool.get(code, 0) - int((b.get("tds_advance_adjusted_paise") if code == "INR" else b.get("tds_advance_adjusted_txn")) or 0)
    return _PaidInAdvance(unadjusted=max(0, pool.get(currency, 0)),
                          other_currencies=tuple(sorted(c for c, left in pool.items() if c != currency and left > 0)))


def _currency_of(row: dict) -> str:
    return (str(row.get("txn_currency") or "").strip() or "INR").upper()


def _less_what_was_paid_in_advance(db, vendor: dict, taxable_paise: int, foreign: Optional[ForeignSum], *, firm_id: str, on_date: str,
                                   exclude_bill_id: Optional[str]) -> tuple[int, int, Optional[int], str]:
    """A bill of a supplier outside India, less what was taxed when it was paid in advance: (the rupees to charge, the rupees taken off,
    the same in the bill's currency or None, the sentence for the screen)."""
    code = foreign.at.currency if foreign else "INR"
    held = _paid_in_advance_abroad(db, firm_id=firm_id, vendor_id=vendor.get("id"), currency=code, on_date=on_date, exclude_bill_id=exclude_bill_id)
    said = ""
    if held.other_currencies:
        said = (f" This supplier was also paid in advance in {' and '.join(held.other_currencies)}, and tax was considered on that payment then. "
                "It is not taken off this bill, because it is in another currency: if it was paid for this bill, the tax here is worked on that "
                "part a second time.")
    whole = foreign.minor if foreign else taxable_paise
    taken = min(whole, held.unadjusted)
    if taken <= 0:
        return taxable_paise, 0, (0 if foreign else None), said
    if foreign is None:
        return taxable_paise - taken, taken, None, _adjusted_sentence(taken, "bill") + said
    left = foreign.at.to_base(foreign.minor - taken)
    return left, taxable_paise - left, taken, (
        f" {code} {minor_units_text(taken, foreign.at.minor_unit)} of this bill was already charged as an advance, when it was paid, and is not "
        f"charged again.{said}")


def resolve_withholding(
    vendor: dict, taxable_paise: int, on_date: str, firm_id: str, db, *,
    exclude_bill_id: Optional[str] = None,
    exclude_payment_id: Optional[str] = None,
    adjust_against_advances: bool = False,
    event_noun: str = "bill",
    client_id: Optional[str] = None,
    rent_month_from: Optional[str] = None,
    rent_month_count: Optional[int] = None,
    payee_cache: Optional[dict] = None,
    foreign: Optional[ForeignSum] = None,
) -> Withholding:
    """Which section charges, and how much — the whole dispatch in one place.

    RESIDENCY DECIDES THE CHARGING SECTION, NOT JUST THE RETURN FORM. §194C,
    §194J and their neighbours charge, in their own words, sums paid "to a
    resident". A payment to a non-resident is deducted under §195 at the rates
    in force, so it does not go through the resident engine at all — different
    section, different base, no threshold, plus surcharge and cess.
    """
    if not vendor.get("tds_applicable"):
        return Withholding()

    from domain.tds.residency import is_non_resident, residence_not_said

    unsaid = residence_not_said(True, vendor.get("residential_status"))
    if unsaid:
        raise HTTPException(status_code=422, detail=unsaid)
    tds_section = (vendor.get("tds_section") or "").upper().strip() or None
    if is_non_resident(vendor.get("residential_status")):
        charged, adjusted, adjusted_txn, adjusted_words = (
            _less_what_was_paid_in_advance(db, vendor, taxable_paise, foreign, firm_id=firm_id, on_date=on_date, exclude_bill_id=exclude_bill_id)
            if adjust_against_advances else (taxable_paise, 0, None, ""))
        res = resolve_non_resident_tds(vendor, charged, on_date, firm_id, db)
        # A §197 CERTIFICATE ON A §195 PAYEE IS NOT APPLIED, and is not silent.
        # §197(1) does reach §195, but the §195 engine resolves by NATURE of
        # income against §115A, Part II's surcharge ladders and the DTAA under
        # §90(2) — applying a flat certified rate on top of that would be a
        # fourth rate in a comparison the statute already defines, and getting
        # it wrong disallows the WHOLE expenditure under §40(a)(i). So the
        # figure stands at the §195 rate and the CA is told the certificate was
        # not used, rather than shown a number that quietly ignored it.
        from domain.tds import lower_deduction
        from domain.tds.section_195 import treaty_names as _treaty_names
        from domain.tds.tds_computer import has_pan as _has_pan
        _fy_start, _fy_end = fy_bounds(on_date)
        _pos = lower_deduction.position_for(
            certificates_for(db, firm_id=firm_id, client_id=client_id,
                             vendor_id=vendor.get("id")),
            section="195", fy_start=_fy_start, fy_end=_fy_end,
            has_pan=_has_pan(vendor.get("pan")))
        _note = None
        _treaty_section = _treaty_names(fy_label(on_date) or "")[0]
        if _pos.found and _pos.certificate is not None:
            _note = (
                f"{_certificate_words(_pos.certificate.certificate_no, fy_label(on_date))} is on "
                f"file for this payee and was NOT applied: a payment to a non-resident is charged by "
                f"the nature of the income, at the rates in force, "
                f"with the DTAA under {_treaty_section}, and this software does "
                f"not combine a certified rate with that comparison. Withhold "
                f"the certified amount outside the software if the certificate "
                f"governs.")
        return Withholding(
            tds_paise=res.tds_paise,
            # The BASE rate, not the effective one: Form 27Q's deductee
            # annexure asks for the rate at which tax was deducted and reports
            # surcharge and cess in their own columns.
            rate_bps=res.rate_bps,
            section="195",
            surcharge_paise=res.surcharge_paise,
            cess_paise=res.cess_paise,
            nature=res.nature,
            # How the number was arrived at — not_chargeable / treaty / act /
            # 206aa_floor. Persisted so a NIL can be told apart from an absence
            # months later, and so the register can say WHY nothing was
            # withheld on a remittance that still belongs on 27Q.
            basis=res.basis,
            citation=res.citation,
            why=((_note or "") + adjusted_words).strip() or None,
            advance_adjusted_paise=adjusted,
            advance_adjusted_txn=adjusted_txn,
        )

    out = resolve_resident_tds(
        vendor, tds_section, taxable_paise, on_date, firm_id, db,
        exclude_bill_id, exclude_payment_id=exclude_payment_id,
        adjust_against_advances=adjust_against_advances,
        event_noun=event_noun, client_id=client_id,
        rent_month_from=rent_month_from, rent_month_count=rent_month_count, payee_cache=payee_cache,
    )
    return Withholding(
        tds_paise=out.tds_paise,
        rate_bps=out.rate_bps,
        section=tds_section,
        why=out.why,
        advance_adjusted_paise=out.advance_adjusted_paise,
        certificate_no=out.certificate_no,
        tds_by_month=out.tds_by_month,
        aggregate_period=out.aggregate_period,
    )


# The vendor columns the two resolvers actually read. Not used to narrow a
# query — both callers select("*"), as the bill path does — but written down so
# a reviewer can see what a withholding decision depends on without reading two
# engines: PAN and residency decide WHICH section, the §195 paperwork decides
# whether a treaty or a nil is available at all.
VENDOR_FIELDS_THAT_DECIDE_WITHHOLDING = (
    "pan", "tds_applicable", "tds_section", "residential_status",
    "country_of_residence", "tax_identification_number", "trc_on_file",
    "form_10f_on_file", "no_pe_declaration_on_file",
    "section_195_nature_of_income", "non_resident_payee_class",
    "treaty_rate_bps", "treaty_rate_condition", "email", "phone", "address",
)


# The bill states in which the vendor's account has actually been credited —
# transcribed from services/tds_register_service.IN_THE_BOOKS, which says why: a
# draft posts no journal, so nothing has been credited and nothing is owed.
_IN_THE_BOOKS = frozenset({"received", "partially_paid", "paid", "overdue"})


def open_payable_paise(db, *, firm_id: str, client_id: str, vendor_id: str) -> int:
    """What this vendor is still owed on bills already in the books.

    Computed from the parts rather than read from purchase_bills.outstanding_-
    paise, which is a GENERATED column (migration 278) and therefore exists only
    in Postgres — the in-memory source every in-memory test runs against has the
    parts and not the total. The formula is migration 278's own, character for
    character: net payable + credit notes − paid − debited (CGST Act §34).
    """
    if not vendor_id:
        return 0
    rows = (db.table("purchase_bills")
            .select("status, net_payable_paise, credit_note_paise, "
                    "paid_paise, debited_paise, deleted_at")
            .eq("firm_id", firm_id).eq("client_id", client_id)
            .eq("vendor_id", vendor_id)
            .neq("status", "cancelled")
            .execute().data) or []
    total = 0
    for b in rows:
        if b.get("deleted_at") or (b.get("status") or "").lower() not in _IN_THE_BOOKS:
            continue
        total += (int(b.get("net_payable_paise") or 0)
                  + int(b.get("credit_note_paise") or 0)
                  - int(b.get("paid_paise") or 0)
                  - int(b.get("debited_paise") or 0))
    return max(0, total)


def columns_for_advance(
    vendor: dict, unallocated_paise: int, payment_date: str, firm_id: str, db, *,
    payment_total_paise: int,
    open_payable_paise: int = 0,
    exclude_payment_id: Optional[str] = None,
) -> dict:
    """The TDS columns a vendor payment carries, for the ADVANCE part of it.

    WHAT COUNTS AS AN ADVANCE, WHICH IS THE WHOLE QUESTION

        advance = max(0, unallocated − open payable)

    §194 charges a sum at its CREDIT or its PAYMENT, whichever is EARLIER. So
    the part of a payment that discharges a liability already on the books is
    the LATER event for a sum already charged, and is not charged again — even
    where the CA never linked it to a bill. Only the excess is a sum paid for
    which no credit has yet been made, and only that is charged here.

    Leaving the `unallocated` figure to speak for itself was wrong and the
    end-to-end purchase cycle caught it: a ₹1,08,000 payment settling a
    ₹1,08,000 bill, recorded without a bill link (which that test records as a
    known gap), withheld a second ₹10,800 on money the bill had already
    withheld from. `unallocated` means "not tied to a bill row", not "not owed".

    THE RESIDUAL, NAMED RATHER THAN GUESSED AT. A CA who advances ₹5,00,000,
    never links it, and then pays the whole bill again has paid the vendor
    twice; the second payment discharges a real credit, so it is not charged,
    and the first advance stays unlinked for ever. Charging it would over-deduct
    on every CA who is merely slow to allocate, which is recoverable only by the
    payee claiming a refund. The books show it as a debit balance on the vendor,
    which is where it belongs.

    ONE HELPER BECAUSE THERE ARE TWO PAYMENT PATHS. routers/purchase_payments
    (single-bill, legacy) and services/purchase_payment_service (multi-bill
    allocations) both create payments, and a withholding computed two ways is
    a withholding that will eventually be computed two different ways.

    `advance_paise` is the UNALLOCATED part of the payment and nothing else.
    The allocated part settles bills that were charged when they were credited;
    charging it again here would deduct the same sum twice.

    THE BASE IS RECORDED EVEN WHERE NOTHING IS WITHHELD, and that is the point
    of `tds_base_paise` being separate from `tds_paise`. §194C(5) aggregates
    "the amounts of such sums credited or paid", not the sums that bore tax —
    so a ₹25,000 advance under the ₹30,000 single limb still counts toward the
    year's ₹1,00,000 aggregate, and the advance that eventually crosses it
    carries the whole year's tax. A base of zero would silently forgive it.

    THE DEDUCTION IS BOUNDED BY THE PAYMENT, which is not academic here. The
    charge falls on the YEAR'S AGGREGATE, so the document that crosses a
    threshold carries the whole year's tax and that can exceed its own value: a
    §194J payee advanced ₹49,000 (nil, inside the ₹50,000 limb) and then ₹2,000
    owes ₹5,100 on the ₹51,000 aggregate. Unbounded, the bank leg goes negative
    — a payment that took money OUT of the vendor — and migration 358's own
    CHECK rejects the row AFTER the journal has posted, so the payment cannot be
    recorded at all. The bill path bounds at the bill total for exactly this
    reason; this bounds at the payment total, which is the cash actually leaving
    and therefore what can be held back out of it.

    THE SHORTFALL IS NOT LOST. `tds_base_paise` records the whole advance while
    `tds_paise` records what was actually withheld, so the next document to this
    payee sees the base charged and less tax withheld, and re-charges the
    difference through §200. No state is needed for it.

    Returns the payload keys verbatim so a caller merges rather than maps, plus
    `_tds_why` and `_tds_citation`, which are NOT columns: the first is the
    sentence the CA reads beside the figure, the second is what the register
    quotes as the reason a §195 remittance withheld nothing.
    """
    empty = {
        "tds_paise": 0, "tds_base_paise": 0, "tds_section": None,
        "tds_rate_bps": None, "tds_surcharge_paise": 0, "tds_cess_paise": 0,
        "tds_nature_of_income": None, "tds_basis": None,
        "tds_certificate_no": None,
    }
    advance_paise = max(0, int(unallocated_paise) - int(open_payable_paise))
    if advance_paise <= 0 or not (vendor or {}).get("tds_applicable"):
        return empty

    w = resolve_withholding(
        vendor, advance_paise, payment_date, firm_id, db,
        exclude_payment_id=exclude_payment_id,
        client_id=vendor.get("client_id"),
        # An advance absorbs nothing: it IS the earlier event. Only a bill
        # adjusts, because only a bill can arrive second.
        adjust_against_advances=False,
        event_noun="advance",
    )
    if not w.section:
        return empty
    return _advance_columns(w, base_paise=advance_paise, withheld=min(w.tds_paise, max(0, int(payment_total_paise))))


def _advance_columns(w: Withholding, *, base_paise: int, withheld: int) -> dict:
    return {
        "tds_paise": withheld,
        "tds_base_paise": base_paise,
        "tds_section": w.section,
        "tds_rate_bps": w.rate_bps,
        "tds_surcharge_paise": w.surcharge_paise,
        "tds_cess_paise": w.cess_paise,
        "tds_nature_of_income": w.nature,
        "tds_basis": w.basis,
        "tds_certificate_no": w.certificate_no,
        "_tds_why": w.why,
        "_tds_citation": w.citation,
    }


def columns_for_foreign_advance(vendor: dict, advance_minor: int, *, tax_at: Any, payment_date: str, firm_id: str, db,
                                payment_minor: int) -> dict:
    """The TDS columns of a payment in a foreign currency, for the part of it no bill has credited yet (POST-B-136). {} where it withholds nothing
    and reports nothing. `advance_minor` and `payment_minor` are in the payment's currency; `tax_at` is that currency at the rate the tax is worked at.

    THE TAX IS IN RUPEES AND IS TAKEN OUT OF WHAT THE SUPPLIER IS SENT. The tax is worked on the advance in rupees, and what is held back from the
    supplier is that tax at the SAME rate: 20 per cent. of 1,000 dollars is 200 dollars, whatever rate the bank sold the dollars at. `_tds_minor`
    is that figure; the books' side of it is the caller's.

    A supplier resident in India is charged the same way, at the payment's own rate: the rule that names a rate for the tax is for income payable
    outside India, and the caller has refused one here (`domain/tds/exchange_rate.problem`)."""
    if advance_minor <= 0 or not (vendor or {}).get("tds_applicable"):
        return {}
    base = tax_at.to_base(advance_minor)
    w = resolve_withholding(vendor, base, payment_date, firm_id, db, client_id=vendor.get("client_id"), event_noun="advance")
    if not w.section:
        return {}
    withheld = min(w.tds_paise, tax_at.to_base(payment_minor))
    return {**_advance_columns(w, base_paise=base, withheld=withheld), "tds_base_txn": advance_minor,
            "_tds_minor": min(payment_minor, tax_at.to_txn(withheld))}


def open_payable_abroad(db, *, firm_id: str, client_id: str, vendor_id: str, currency: str) -> int:
    """What this supplier is still owed in `currency` on bills in the books, in that currency's minor units: `open_payable_paise` for bills in a
    foreign currency. A bill whose rupees are all accounted for has nothing left whatever its foreign figure says: before POST-A-585 a debit
    note moved a bill's rupees alone."""
    rows = (db.table("purchase_bills")
            .select("status, txn_net_payable, paid_txn, net_payable_paise, credit_note_paise, paid_paise, debited_paise, debited_txn, "
                    "credit_note_txn, txn_outstanding, outstanding_paise, deleted_at")
            .eq("firm_id", firm_id).eq("client_id", client_id).eq("vendor_id", vendor_id).eq("txn_currency", currency)
            .neq("status", "cancelled").execute().data) or []
    total = 0
    for b in rows:
        if b.get("deleted_at") or (b.get("status") or "").lower() not in _IN_THE_BOOKS:
            continue
        left = what_is_open(b, is_bill=True)
        if left.paise > 0:
            total += max(0, left.minor)
    return total


def strip_non_columns(payload: dict) -> dict:
    """The same dict without the two underscore keys, ready for an insert.

    PostgREST rejects the WHOLE write with PGRST204 when one key is not a
    column, so the explanation the CA reads must not travel into the row by
    accident.
    """
    return {k: v for k, v in payload.items() if not k.startswith("_")}
