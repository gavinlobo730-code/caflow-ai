"""GSTR-3B computation engine.

CGST Act Section 39 — furnishing of returns.
CGST Rule 36(4) — ITC restricted to eligible credit reflected in GSTR-2A/2B.
Notification 40/2021-Central Tax (w.e.f. 1 Jan 2022) removed the prior 105%
provisional buffer; ITC is now capped strictly at 100% (Section 16(2)(aa)).
CGST Act Section 49 — payment of tax, interest, penalty and fee.

All amounts are integer paise. Never float.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Optional, Sequence

from domain.gst import ecommerce_operator, rule_36_4
from domain.gst.inward_untaxed import Table5
from domain.gst.credit_ledger import CreditBalance

# GSTR-3B is declared and paid in WHOLE rupees (CGST Act §170) — not the 2-decimal
# rupees GSTR-1 uses. Conversion lives in the shared GST money module.
from domain.gst.money import paise_to_rupees_whole


@dataclass(frozen=True)
class SalesTransaction:
    """Posted sales invoice or credit/debit note fields for GSTR-3B."""
    transaction_type: str
    taxable_amount_paise: int
    cgst_paise: int
    sgst_paise: int
    igst_paise: int
    cess_paise: int
    supply_type: str       # taxable | zero_rated | nil_rated | exempt | non_gst
    is_reverse_charge: bool
    # Table 3.2 needs to know, of the supplies in 3.1(a), which were made
    # INTER-STATE and to whom. Defaulted so existing callers are unaffected;
    # a supply left at the defaults simply never reaches 3.2.
    is_interstate: bool = False
    place_of_supply: str = ""     # 2-digit state code
    # registered | unregistered | composition | uin. Only the last three are
    # reported in 3.2 — a supply to an ordinary registered person is not.
    recipient_type: str = "registered"
    # Who pays the tax where the supply is made through an e-commerce operator (`ecommerce_operator`): Table 3.1.1 (POST-B-094). None is an
    # ordinary supply, and so is one of a period whose form had no such table.
    ecommerce_supply: "str | None" = None


@dataclass(frozen=True)
class PurchaseTransaction:
    """Posted purchase invoice fields for ITC computation."""
    taxable_amount_paise: int
    cgst_paise: int
    sgst_paise: int
    igst_paise: int
    cess_paise: int
    is_reverse_charge: bool
    # CGST Act §17(5): the portion of cgst/sgst/igst/cess_paise above that is
    # BLOCKED input tax credit (CA-flagged at the purchase-bill-line level —
    # see services/purchase_bills/bill_figures.py._compute_bill_lines_and_totals). Always
    # <= the corresponding *_paise field. Defaulted so existing call sites
    # (no §17(5) lines) are unaffected.
    ineligible_igst_paise: int = 0
    ineligible_cgst_paise: int = 0
    ineligible_sgst_paise: int = 0
    ineligible_cess_paise: int = 0
    # Table 4(A)(2) rather than 4(A)(3). An IMPORT OF SERVICES is IGST Act
    # §2(11) — supplier outside India, recipient in India, place of supply in
    # India — and Notification 10/2017-Integrated Tax (Rate) entry 1 puts it on
    # the recipient under reverse charge. So it reaches this dataclass looking
    # exactly like a domestic §9(3) purchase, and the form has a separate line
    # for it. Defaulted, so a caller that does not know stays where it was.
    #
    # IMPORT OF GOODS never sets this and could not: IGST on goods is collected
    # at customs against a Bill of Entry, not self-assessed by the recipient,
    # so it is not a reverse-charge purchase bill at all. That is 4(A)(1), and
    # it needs a document type this product does not have.
    is_import_of_services: bool = False
    #: Whether the supplier of a reverse-charge purchase is registered: "registered", "unregistered", or "unrecorded" where nobody has
    #: said (`rcm_documents.registration_of`). GSTR-9 puts the two in rows of their own, 6C and 6D; nothing in the GSTR-3B turns on it.
    supplier_registration: str = "unrecorded"
    # WHICH `purchase_bills` ROW THIS IS, so §16(2)(aa) can be asked per
    # document (GST-19). The 2B reconciliation stores its match as
    # `gstr2a_records.purchase_bill_id` (migration 340) and nothing read it
    # into the return, so Rule 36(4) was compared on per-head SUMS — and a
    # month with one unfiled bill and one over-claimed bill netted out and the
    # cap never fired.
    #
    # None is the honest answer for everything that is not a supplier's own
    # invoice: a note this product issued, a bank charge carrying GST
    # (BANK-24, which has no supplier document at all), an import. Those are
    # passed through the per-document pass untouched and named — see
    # `domain/gst/rule_36_4.py`.
    document_id: Optional[str] = None
    document_label: str = ""
    supplier_name: str = ""
    #: Did the stored 2B match actually examine this document? See
    #: `rule_36_4.BookDocument.was_examined` — the default is the withholding
    #: direction and the caller supplies the exception.
    was_examined: bool = True


@dataclass(frozen=True)
class CreditFromDistributors:
    """Table 4(A)(4): the invoices Input Service Distributors sent one registration less their credit notes, so any figure may be negative (POST-B-102). The first four are the whole and the
    ineligible part is inside them."""
    igst_paise: int = 0
    cgst_paise: int = 0
    sgst_paise: int = 0
    cess_paise: int = 0
    ineligible_igst_paise: int = 0
    ineligible_cgst_paise: int = 0
    ineligible_sgst_paise: int = 0
    ineligible_cess_paise: int = 0


@dataclass(frozen=True)
class ImportOfGoods:
    """IGST and cess assessed on a BILL OF ENTRY — Table 4(A)(1) (PUR-18).

    A TYPE OF ITS OWN RATHER THAN A FLAG ON PurchaseTransaction, and the reason
    is the one flag it must never grow. Reverse-charge tax is SELF-assessed by
    the recipient and creates a Table 3.1(d) liability; this tax was assessed
    and collected by CUSTOMS (IGST Act s.5(1) proviso with Customs Tariff Act
    s.3(7)) and creates none. A field sitting beside `is_import_of_services`
    invites the next reader to set `is_reverse_charge` too, because every other
    import is reverse-charged — and that declares a liability the client does
    not owe.

    NO CGST OR SGST FIELD, deliberately. IGST Act s.7(2) makes goods imported
    into India an inter-state supply until they cross the customs frontier, so
    integrated tax and cess are the only heads an assessment can charge.

    The customs DUTIES are not here at all: basic customs duty and the social
    welfare surcharge are recoverable from nobody, so AS-2 paragraph 6 makes
    them cost rather than input tax and they never reach a return.
    """
    igst_paise: int = 0
    cess_paise: int = 0
    #: The part CGST Act s.17(5) blocks. Same shape as PurchaseTransaction's.
    ineligible_igst_paise: int = 0
    ineligible_cess_paise: int = 0


@dataclass(frozen=True)
class GSTR2ARecord:
    """Supplier-filed invoice from GSTR-2A."""
    cgst_paise: int
    sgst_paise: int
    igst_paise: int


@dataclass
class ITCReversal:
    """Credit already taken that is being given back in this period.

    `reclaimable` is the whole classification, and it is the one GSTR-3B asks
    for (Notification 14/2022-Central Tax, Circular 170/02/2022-GST, live on
    the portal from 01-09-2022 and so for periods from August 2022).

    THE CIRCULAR'S OWN TEST (para 4.3, B and C), which is what to reason from
    when a new kind of reversal appears and none of the named rules fits it:

      4(B)(1)  "reversal of ITC, which are absolute in nature and are not
               reclaimable, such as on account of rule 38 (reversal of credit
               by a banking company or a financial institution), rule 42
               (reversal on input and input services on account of supply of
               exempted goods or services), rule 43 (reversal on capital goods
               on account of supply of exempted goods or services) of the CGST
               Rules and for reporting ineligible ITC under section 17(5) of
               the CGST Act".

      4(B)(2)  "reversal of ITC, which are not permanent in nature and can be
               reclaimed in future subject to fulfilment of specific
               conditions, such as on account of rule 37 of CGST Rules
               (non-payment of consideration to supplier within 180 days),
               section 16(2)(b) and section 16(2)(c) of the CGST Act". "Such
               ITC may be reclaimed in Table 4(A)(5) on fulfilment of necessary
               conditions. Further, all such reclaimed ITC shall also be shown
               in Table 4(D)(1)." It "may also be used ... for reversal of any
               ITC availed in Table 4(A) in previous tax periods because of
               some inadvertent mistake."

    Note "such as" in both: the lists illustrate the test, they do not exhaust
    it. The test is ABSOLUTE AND NOT RECLAIMABLE against NOT PERMANENT AND
    RECLAIMABLE, so a reversal belongs where it meets the test whether or not
    the circular names it. Rule 37 and §16(2)(b) and (c) are named. Rule 37A
    came later (Notification 26/2022-Central Tax, 26-12-2022) and is not named,
    but its second proviso lets the recipient "re-avail" the credit once the
    supplier files, so by the circular's test it is 4(B)(2) too.

    So:
      False -> 4(B)(1). Rules 38/42/43, §17(5), and anything else that is gone
               for good — a purchase cancelled after its credit was taken,
               stock written off.
      True  -> 4(B)(2). Comes back later through 4(A)(5), reported in 4(D)(1).

    Getting the side wrong is not a rounding matter: 4(B)(2) tells the portal a
    credit is coming back, and the electronic credit reversal and re-claimed
    statement reconciles against it. A permanent reversal declared there leaves
    a balance in that statement which never clears.

    PROVENANCE: the wording above is the circular's own, read on 8-12-2026
    from the GST Council's copy and stored in
    docs/compliance/sources/gst-notifications/circular-170-02-2022-gst.txt
    (POST-A-598). Until then it was quoted from secondary sources, which gave
    4(B)(2) a defining sentence the circular does not contain; the test the
    circular states is the same one.
    """
    igst_paise: int = 0
    cgst_paise: int = 0
    sgst_paise: int = 0
    cess_paise: int = 0
    reclaimable: bool = False
    reason: str = ""


@dataclass(frozen=True)
class AdvanceTaxOnReceipts:
    """GSTR-1 Table 11, in paise, for one period — the input 3.1(a) was missing.

    WHY 3.1(a) HAS TO CARRY THIS (GST-15)
        CGST Act §13(2) puts the time of supply for SERVICES at the earlier of
        invoice or payment, so tax on an advance for services falls due when it
        is received — before any invoice exists. GSTR-1 declares it in Table
        11A, and `services/gst_advance_service.table_11_sections` has computed
        real 11A rows all along. GSTR-3B had no advances input at all, so it
        never paid them: a client with `gst_advance_tax_applicable` ticked
        filed a GSTR-1 declaring a liability and a GSTR-3B that discharged
        none of it.

        Notification 66/2017-Central Tax removed the charge for GOODS (a person
        not under composition pays at §12(2)(a)'s invoice), which is why the
        default is no Table 11 and why the client flag exists.

    WHY 11B IS SUBTRACTED, AND WHY OMITTING IT WOULD BE WORSE THAN THE BUG
        `received` is 11A — advances taken this period and not yet invoiced.
        `adjusted` is 11B — advances taken in an EARLIER period, whose tax that
        period's 3.1(a) already paid, now settled against an invoice raised in
        THIS one. That invoice is in `sales` and contributes its whole value to
        3.1(a) again, so without the subtraction the same rupee is taxed twice.
        Adding 11A without 11B would replace an under-declaration with a
        double charge, which is the worse error of the two.

    ⚠️ [S] on the form instruction that 3.1(a) is where advances belong and is
    reported net of adjustments. Written from knowledge — this environment's
    proxy refuses every `.gov.in`, so the GSTN instruction could not be
    fetched. What IS verifiable here is the internal contradiction the
    netting removes: the two returns declared different tax on one receipt.

    The figures come from `table_11_sections`'s own buckets through the same
    `split_inclusive_charge`, so they cannot disagree with the GSTR-1 rows.
    """
    received: dict = field(default_factory=dict)     # Table 11A
    adjusted: dict = field(default_factory=dict)     # Table 11B

    @staticmethod
    def _head(bucket: dict, key: str) -> int:
        return int((bucket or {}).get(key) or 0)

    def net(self, key: str) -> int:
        """11A less 11B for one head, in paise. May be negative, and that is
        not clamped: an adjustment larger than the period's own advances is a
        real fact about the books, and a silent floor would hide it behind a
        3.1(a) that looks ordinary."""
        return self._head(self.received, key) - self._head(self.adjusted, key)

    @property
    def is_empty(self) -> bool:
        return not any(self.net(k) for k in
                       ("taxable_paise", "igst_paise", "cgst_paise", "sgst_paise"))


def _interest_5_1(result: "GSTR3BResult", period: str, filed_on: "date | None",
                  interest_by_head: "dict[str, int] | None" = None) -> dict:
    """Table 5.1's four interest cells, in whole rupees.

    `interest_by_head` ({"igst": paise, ...}) is the working the caller already did for the screen. `gst_return_service` hands it over,
    because it knows what this computer does not: whether the filer is quarterly, the State and the preceding year's turnover. Worked
    here instead, the file declared interest from the MONTHLY due date at a flat 18% while the screen beside it showed another figure
    for the same return (POST-A-763). What follows is for a caller with no such working.

    Zeros where no filing date is given — a return being PREPARED has none, and
    putting today's on the form would give it a figure that changes every day
    it is not filed.

    The due date is derived from the period rather than passed in, so one
    answer cannot disagree with the compliance calendar's; `compliance_engine`
    is the single source for every statutory date (CLAUDE.md). The MONTHLY due
    date is used: a QRMP taxpayer's 3B is quarterly and this computer is handed
    a monthly period string, so the two cannot be told apart here — and the
    monthly date is the EARLIER of the two, which over-states the delay rather
    than hiding it. A recorded extension for every state moves it where its notification says it moves the interest too
    (POST-A-624); one confined to some states does not, because no state reaches this computer, which again over-states the delay
    rather than hiding it.
    """
    if interest_by_head is not None:
        return {key: paise_to_rupees_whole(int(interest_by_head.get(head) or 0))
                for key, head in (("iamt", "igst"), ("camt", "cgst"), ("samt", "sgst"), ("csamt", "cess"))}
    zeros = {"iamt": 0, "camt": 0, "samt": 0, "csamt": 0}
    if filed_on is None or len(period) != 6 or not period.isdigit() or not result.set_off_is_known:
        return zeros
    from domain.compliance import dates_in_force
    from domain.compliance.due_date_extensions import CLOCK_INTEREST
    from domain.gst.late_filing import interest_on_late_return

    due = dates_in_force.gstr3b(int(period[2:]), int(period[:2]), clock=CLOCK_INTEREST)
    per_head = {
        "iamt": result.cash_payable_igst,
        "camt": result.cash_payable_cgst,
        "samt": result.cash_payable_sgst,
        "csamt": result.cash_payable_cess,
    }
    out = {}
    for key, cash in per_head.items():
        assert cash is not None  # the set-off was run, asked above
        charge = interest_on_late_return(
            due_date=due, filed_on=filed_on, cash_payable_paise=cash, period_start=date(int(period[2:]), int(period[:2]), 1))
        out[key] = paise_to_rupees_whole(charge.interest_paise)
    return out


def _added(*paise: Optional[int]) -> Optional[int]:
    """The sum, or None where any part of it is not known."""
    known = [p for p in paise if p is not None]
    return sum(known) if len(known) == len(paise) else None


@dataclass
class GSTR3BResult:
    """Computed GSTR-3B values — all amounts in paise."""

    # Table 3.1: Outward supplies (CGST Act Section 37)
    outward_taxable_value: int = 0   # taxable VALUE of taxable outward supplies (not the tax)
    # The part of `outward_taxable_value` that is the client's OWN supplies on which the RECIPIENT pays the tax (CGST s.9(3),
    # GSTR-1 Table 4B). FORM GSTR-3B's row (a) is "Outward taxable supplies (other than zero rated, nil rated and exempted)"
    # and such a supply is a taxable one (s.2(47) lists what is exempt), and GSTN's GSTR-3B FAQs give the GSTR-1 tables the
    # portal fills 3.1(a) from as "4A, 4B, 4C, 5A, 5B, 6C ..." (read 24-12-2026, POST-A-732). Until then the value landed in
    # NO row of Table 3.1. The supplier declares no tax on it, so it is in the value and in none of the tax heads; it is kept
    # apart here for the readers that hold it out (the GSTR-1 tie-out) or show it apart (turnover for rules 42 and 43).
    outward_reverse_charge_value: int = 0
    outward_taxable_igst: int = 0
    outward_taxable_cgst: int = 0
    outward_taxable_sgst: int = 0
    outward_taxable_cess: int = 0
    outward_zero_rated: int = 0      # zero-rated (export) taxable value
    # Table 3.1(b) has TWO figures, not one. IGST Act §16 gives a zero-rated
    # supplier a choice: supply under a bond or LUT with no tax and claim a
    # refund of the unutilised credit (§16(3)), or supply ON PAYMENT of
    # integrated tax and claim a refund of the tax paid (§16(4), with CGST
    # Act §54). The second route is only worth taking because the tax is
    # declared and paid — so 3.1(b) carries the integrated tax as well as the
    # turnover, and a return that files the turnover with a nil tax has
    # declared an export under LUT that was not one, and claims no refund.
    #
    # This is whatever IGST the transaction actually carries. An LUT/bond
    # export has none and this stays zero, which is the correct declaration
    # for it; nothing is invented for a supply that bore no tax.
    outward_zero_rated_igst: int = 0
    outward_nil_exempt: int = 0      # nil-rated + exempt taxable value

    # Table 3.1(e) — NON-GST outward supplies. A separate line from 3.1(c),
    # and a different thing: 3.1(c) is a supply GST reaches and charges at nil
    # or exempts (§11), 3.1(e) is a supply GST does not reach at all —
    # petroleum products and alcoholic liquor for human consumption, excluded
    # by §9(1) and §9(2), and anything in Schedule III.
    #
    # This used to be a literal 0 in the payload while the accumulation loop
    # had no branch for `non_gst` at all, so such a supply fell off the end
    # silently (GST-06). The same invoice IS declared by GSTR-1, which maps
    # `non_gst` to `ngsup_amt` (gstr1_builder.py), so one document produced two
    # returns that disagreed about whether it existed. 3.1(e) carries no tax by
    # definition, so nothing was underpaid — what was wrong is the disclosure,
    # and the mismatch is the kind a portal comparison surfaces months later.
    outward_non_gst: int = 0         # non-GST outward supply value

    # Table 3.1.1, "supplies notified under sub-section (5) of section 9", which are in no row of 3.1 (Notification 14/2022-Central Tax,
    # instructions (4) and (5)). Row (i) is what THIS client supplies as the e-commerce operator, with the tax it pays on it; row (ii) is what
    # this client supplied through an operator who pays the tax, a value and nothing else (POST-B-094).
    operator_value: int = 0
    operator_igst: int = 0
    operator_cgst: int = 0
    operator_sgst: int = 0
    operator_cess: int = 0
    through_operator_value: int = 0

    # Of the 3.1(a) figures above, the part that came from GSTR-1 Table 11
    # rather than from an invoice — 11A received less 11B adjusted, per head.
    # Carried separately so the CA can see it and check it against the GSTR-1
    # they filed; a figure folded into a total with no account of itself is
    # what made GST-15 invisible for as long as it was.
    advance_taxable_value: int = 0
    advance_igst: int = 0
    advance_cgst: int = 0
    advance_sgst: int = 0

    # Table 3.2 of the FORM (not of this dataclass's old numbering): of the
    # supplies declared in 3.1(a), the inter-state ones made to unregistered
    # persons, composition taxable persons and UIN holders, per place of
    # supply. Keyed by 2-digit state code -> {"txval": paise, "iamt": paise}.
    inter_sup_unreg: dict = field(default_factory=dict)
    inter_sup_comp: dict = field(default_factory=dict)
    inter_sup_uin: dict = field(default_factory=dict)

    # Reverse-charge INWARD supplies (CGST Act Section 9(3), 9(4)): their value and their tax, both of which Table 3.1(d) asks for. The value was
    # filed as nil beside the tax until 26-12-2026 (POST-A-803).
    rcm_taxable_value: int = 0
    rcm_igst: int = 0
    rcm_cgst: int = 0
    rcm_sgst: int = 0
    # Compensation cess self-assessed on a reverse-charge inward supply.
    # s.11(2) of the GST (Compensation to States) Act 2017 applies the CGST
    # Act to this levy mutatis mutandis, s.9(3)/(4) included, so an RCM supply
    # of cess goods carries cess the recipient must declare in Table 3.1(d)
    # and pay in cash. Held apart from rcm_igst/cgst/sgst because it discharges
    # a different head.
    rcm_cess: int = 0

    # Of the reverse-charge tax above, the part that is an IMPORT OF SERVICES.
    # A SUBSET of rcm_*, never added to it: the liability in Table 3.1(d) and
    # the cash it is paid with are identical either way. This exists only to
    # split Table 4(A), where the form gives an import of services its own line
    # — see itc_avl_rows().
    imps_igst: int = 0
    imps_cgst: int = 0
    imps_sgst: int = 0
    imps_cess: int = 0

    # Table 4(A)(3)'s reverse charge by whether the supplier is registered, in paise: what GSTR-9's rows 6C and 6D ask for a year later.
    # An import of services is not in it, because it is a row of its own on both forms.
    rcm_by_supplier: dict = field(default_factory=dict)

    # Table 4(A)(1) — IGST and cess paid at customs on a Bill of Entry.
    # NOT a subset of anything above: this tax is on no purchase bill, creates
    # no Table 3.1(d) liability, and is added to the credit in its own right.
    impg_igst: int = 0
    impg_cess: int = 0
    # The part of that tax blocked under s.17(5). It is not credit (`impg_*` above leaves it out), and it is still shown in row
    # 4(A)(1) before Table 4(B)(1) takes it out: Circular 170/02/2022-GST, paragraph 4.3(A), "Total ITC (eligible as well as
    # ineligible) is being auto-populated from statement in FORM GSTR-2B in different fields of Table 4A" (POST-A-732). It used to
    # fall into row 4(A)(5), so 4(A)(1) was short of the portal's own figure by exactly the blocked tax.
    impg_ineligible_igst: int = 0
    impg_ineligible_cess: int = 0

    # Table 4: ITC available
    itc_igst: int = 0
    itc_cgst: int = 0
    itc_sgst: int = 0
    itc_cess: int = 0

    # CGST Act §17(5) blocked credit. Excluded from itc_igst/cgst/sgst/cess
    # above and from the Rule 36(4) cap (ineligibility is a hard bar, applied
    # before matching against 2A/2B).
    #
    # WHERE IT IS REPORTED CHANGED. Until August 2022 this was Table 4(D)(1).
    # Notification 14/2022 moved it into Table 4(B)(1) — it is a REVERSAL, and
    # 4(A) now carries all ITC including it, so that 4(A) ties to the
    # auto-populated GSTR-2B and 4(C) = 4(A) - 4(B) nets it back out. Reporting
    # it in 4(D) understates 4(A) against the portal's own figure, which is
    # precisely the mismatch that draws a notice.
    itc_ineligible_igst: int = 0
    itc_ineligible_cgst: int = 0
    itc_ineligible_sgst: int = 0
    itc_ineligible_cess: int = 0

    # Table 4(B)(1) — permanent reversals OTHER than §17(5) (which is added to
    # this line in the payload): Rules 38/42/43, a cancelled purchase, stock
    # written off.
    itc_rev_perm_igst: int = 0
    itc_rev_perm_cgst: int = 0
    itc_rev_perm_sgst: int = 0
    itc_rev_perm_cess: int = 0

    # Table 4(B)(2) — reclaimable reversals: Rule 37/37A, §16(2)(b)/(c).
    # Table 4(D)(1) — credit reversed under 4(B)(2) in an EARLIER period and
    # reclaimed now. A separate declaration from 4(B): it does not reduce this
    # period's 4(C), because the credit comes back through 4(A)(5) instead.
    itc_reclaimed_igst: int = 0
    itc_reclaimed_cgst: int = 0
    itc_reclaimed_sgst: int = 0
    itc_reclaimed_cess: int = 0

    # Table 4(D)(2): credit the period's GSTR-2B shows as not available, because the supplier's document came after the s.16(4) cut-off
    # or its place of supply bars this recipient (POST-A-064). In no other row: GSTN's manual says of it "ensure it is not availed or
    # reversed in A & B above", and `rule_36_4` keeps the same documents out of 4(A).
    itc_barred_igst: int = 0
    itc_barred_cgst: int = 0
    itc_barred_sgst: int = 0
    itc_barred_cess: int = 0

    #: Table 5, the purchases that bear no GST (POST-A-059, `inward_untaxed`).
    inward_untaxed: "Table5" = field(default_factory=Table5)

    itc_rev_temp_igst: int = 0
    itc_rev_temp_cgst: int = 0
    itc_rev_temp_sgst: int = 0
    itc_rev_temp_cess: int = 0

    #: Table 4(A)(4): what Input Service Distributors sent, invoices less credit notes, so it may be negative (POST-B-102). Inside `itc_avail_*`.
    isd_igst: int = 0
    isd_cgst: int = 0
    isd_sgst: int = 0
    isd_cess: int = 0
    #: The part of a negative 4(A)(4) this return's other credit cannot bear: Rule 39(1)(n)(ii) adds it to the output tax. Inside `liability_*`.
    isd_owed_igst: int = 0
    isd_owed_cgst: int = 0
    isd_owed_sgst: int = 0
    isd_owed_cess: int = 0

    # ITC working — raw figures before Rule 36(4) cap
    itc_book_igst: int = 0
    itc_book_cgst: int = 0
    itc_book_sgst: int = 0
    itc_2a_igst: int = 0
    itc_2a_cgst: int = 0
    itc_2a_sgst: int = 0
    #: The part of the book figure that is SELF-ASSESSED reverse-charge tax —
    #: §9(3)/(4), on the recipient's own §31(3)(f) invoice. Rule 36(4) does not
    #: reach it (it reaches only what a supplier furnishes under §37(1)), so it
    #: sits outside the cap. Reported because a CA who sees book ₹68,000
    #: against a 2A of ₹18,000 and NO cap applied needs to be able to see why
    #: without re-deriving it: the difference is tax they paid in cash.
    itc_self_assessed_igst: int = 0
    itc_self_assessed_cgst: int = 0
    itc_self_assessed_sgst: int = 0
    itc_capped_by_2a: bool = False   # True if Rule 36(4) cap was applied
    #: The §16(2)(aa) working, DOCUMENT BY DOCUMENT (GST-19). `applied` is
    #: false where no GSTR-2B was reconciled for the period, and the answer
    #: says so rather than reading as "every document is fine". Its `withheld`
    #: list is what a CA acts on — the aggregate cap could only ever say that
    #: credit had been trimmed, never which bills.
    rule_36_4: "rule_36_4.Rule364Assessment" = field(
        default_factory=lambda: rule_36_4.Rule364Assessment())

    # ── Table 4 derived views ────────────────────────────────────────────
    # Kept as properties rather than stored fields so they can never drift from
    # the parts they are made of.

    @property
    def itc_avail_igst(self) -> int:
        """4(A): ALL credit availed, blocked credit included."""
        return self.itc_igst + self.itc_ineligible_igst

    @property
    def itc_avail_cgst(self) -> int:
        return self.itc_cgst + self.itc_ineligible_cgst

    @property
    def itc_avail_sgst(self) -> int:
        return self.itc_sgst + self.itc_ineligible_sgst

    @property
    def itc_avail_cess(self) -> int:
        return self.itc_cess + self.itc_ineligible_cess

    @property
    def itc_rev_total_igst(self) -> int:
        """4(B) = 4(B)(1) + 4(B)(2), §17(5) included in the permanent half."""
        return self.itc_ineligible_igst + self.itc_rev_perm_igst + self.itc_rev_temp_igst

    @property
    def itc_rev_total_cgst(self) -> int:
        return self.itc_ineligible_cgst + self.itc_rev_perm_cgst + self.itc_rev_temp_cgst

    @property
    def itc_rev_total_sgst(self) -> int:
        return self.itc_ineligible_sgst + self.itc_rev_perm_sgst + self.itc_rev_temp_sgst

    @property
    def itc_rev_total_cess(self) -> int:
        return self.itc_ineligible_cess + self.itc_rev_perm_cess + self.itc_rev_temp_cess

    def net_on_the_form(self, head: str) -> int:
        """4(C) by the form's own arithmetic. Below nil only where a distributor took back more than the return's other credit can bear, which `liability_*`
        then adds to the tax payable (Rule 39(1)(n)(ii)); the portal shows it so ("If net ITC is negative then it will become non-nil filing", its GSTR-3B manual)."""
        return int(getattr(self, f"itc_net_{head}")) - int(getattr(self, f"isd_owed_{head}"))

    @property
    def itc_net_igst(self) -> int:
        """4(C) = 4(A) - 4(B). Never negative: a reversal cannot exceed the
        credit there was to reverse, and if the data says otherwise the return
        must not carry a negative into the electronic credit ledger."""
        return max(self.itc_avail_igst - self.itc_rev_total_igst, 0)

    @property
    def itc_net_cgst(self) -> int:
        return max(self.itc_avail_cgst - self.itc_rev_total_cgst, 0)

    @property
    def itc_net_sgst(self) -> int:
        return max(self.itc_avail_sgst - self.itc_rev_total_sgst, 0)

    @property
    def itc_net_cess(self) -> int:
        return max(self.itc_avail_cess - self.itc_rev_total_cess, 0)

    def itc_avl_rows(self) -> list[tuple[str, int, int, int, int]]:
        """Table 4(A), one tuple per row: (ty, igst, cgst, sgst, cess).

        The form has never had a single 4(A) line. It has five, and the GSTN
        offline utility (GSTR3B_Excel_Utility V5.8, sheet rows 31-35) writes one
        JSON object for each, unconditionally, in this order:

            4(A)(1) Import of goods                            IMPG
            4(A)(2) Import of services                         IMPS
            4(A)(3) Inward supplies liable to reverse charge   ISRC
            4(A)(4) Inward supplies from ISD                   ISD
            4(A)(5) All other ITC                              OTH

        This used to emit ONE object typed "ISRC" carrying the whole credit, so
        every rupee of a client's ITC was declared on the reverse-charge line
        of a filed return. "ISRC" is Inward Supplies Reverse Charge; the
        general bucket is "OTH".

        IMPG, IMPS AND ISD ARE FILLED FROM THEIR OWN DOCUMENTS.

        An IMPORT OF SERVICES is a reverse-charge purchase like any other — the
        recipient self-assesses under Notification 10/2017-IT(R) entry 1 — so
        until GST-24 every rupee of it went out on 4(A)(3), the line for
        domestic §9(3)/(4) supplies. `PurchaseTransaction.is_import_of_services`
        is what separates them, and `gst_return_service` sets it from the
        vendor's own recorded residency.

        IMPORT OF GOODS comes off its own document (PUR-18). IGST on goods is
        paid at customs against a BILL OF ENTRY, so it is never a
        reverse-charge purchase bill — `ImportOfGoods` carries it and
        `migrations/389` holds the document.

        CREDIT FROM A DISTRIBUTOR (POST-B-102) is its invoices less its credit
        notes, and the portal fills the row "on net basis (i.e., values can be
        positive or negative)". It is outside Rule 36(4), which reaches what a
        supplier furnishes under s.37 and not a GSTR-6, so it is taken out
        before the rows below are held to the ceiling and stands whole.

        All five rows are always emitted. The GSTN utility writes all five
        unconditionally, and a row that is absent is not the same as a row that
        is nil.

        IMPG IS CAPPED TOO, AND IT IS CAPPED LAST. The five rows must sum to
        exactly 4(A), and `itc_avail_*` is the ceiling the Rule 36(4) cap may
        already have trimmed. Import credit goes LAST rather than first because
        the two reverse-charge rows carry tax the client has already paid in
        CASH and Rule 36(4) cannot reach at all, while import credit rides
        inside the cap — GSTR-2B communicates it in its own `impg` section, so
        it is capped like any other matched credit and is the row that should
        give way if the ceiling binds.

        ISRC AND IMPS ARE CAPPED TOGETHER, and the order matters. The five rows
        must sum to exactly 4(A), so the reverse-charge lines are capped at the
        credit available — without it, a period where the Rule 36(4) cap
        trimmed credit below the reverse-charge tax would file a 4(A) that does
        not reconcile with its own 4(C). Capping each line independently
        against the same ceiling would let the two together exceed it, so IMPS
        takes the ceiling first and ISRC takes what is left of it.
        """
        def _split(imps_head: int, rcm_head: int, avail: int) -> tuple[int, int]:
            imps = min(imps_head, avail)
            return imps, min(rcm_head - imps_head, avail - imps)

        avail_i, avail_c = self.itc_avail_igst - self.isd_igst, self.itc_avail_cgst - self.isd_cgst
        avail_s, avail_x = self.itc_avail_sgst - self.isd_sgst, self.itc_avail_cess - self.isd_cess
        imps_i, isrc_i = _split(self.imps_igst, self.rcm_igst, avail_i)
        imps_c, isrc_c = _split(self.imps_cgst, self.rcm_cgst, avail_c)
        imps_s, isrc_s = _split(self.imps_sgst, self.rcm_sgst, avail_s)
        imps_x, isrc_x = _split(self.imps_cess, self.rcm_cess, avail_x)
        # Gross of the s.17(5) part, like the two reverse-charge rows (whose heads are the whole tax): each field of Table 4(A)
        # carries eligible and ineligible credit together, and Table 4(B)(1) takes the blocked part out (Circular 170, 4.3(A), (B)).
        impg_i = min(self.impg_igst + self.impg_ineligible_igst, max(avail_i - imps_i - isrc_i, 0))
        impg_x = min(self.impg_cess + self.impg_ineligible_cess, max(avail_x - imps_x - isrc_x, 0))
        return [
            # IGST Act s.5(1) proviso with Customs Tariff Act s.3(7): assessed
            # and collected by customs on a Bill of Entry. Integrated tax and
            # cess only — s.7(2) makes an import an inter-state supply.
            ("IMPG", impg_i, 0, 0, impg_x),
            # IGST Act §2(11): supplier outside India, recipient in India.
            ("IMPS", imps_i, imps_c, imps_s, imps_x),
            # Reverse-charge tax is self-assessed by the recipient and taken as
            # credit in the same return (CGST Act §9(3)/(4) with §16).
            ("ISRC", isrc_i, isrc_c, isrc_s, isrc_x),
            ("ISD", self.isd_igst, self.isd_cgst, self.isd_sgst, self.isd_cess),
            ("OTH",
             avail_i - imps_i - isrc_i - impg_i,
             avail_c - imps_c - isrc_c,
             avail_s - imps_s - isrc_s,
             avail_x - imps_x - isrc_x - impg_x),
        ]

    # Table 6: tax on OUTWARD supplies still payable after the §49 set-off.
    # This is not the whole of what the return pays — see the reverse-charge
    # block below, which never touches these figures.
    # None until the set-off is run, and it is run only against an opening balance somebody gave (POST-A-998).
    net_igst: Optional[int] = None
    net_cgst: Optional[int] = None
    net_sgst: Optional[int] = None
    net_cess: Optional[int] = None

    # ── The credit ledger's own balance, either side of this return (gst-06) ─
    # Table 6 is set off against what the electronic credit ledger HOLDS, which
    # is this return's 4(C) PLUS whatever the ledger opened with — a running
    # balance, per head. `opening_*` is that balance as the caller resolved it
    # (domain/gst/credit_ledger: recorded, or carried from the previous return)
    # and `closing_*` is what the set-off below LEFT in each head, which is the
    # next return's opening. Where the opening is not known all eight are None,
    # and so is every figure that depends on them: an opening nobody gave used
    # to be taken as nil and a cash figure shown on it.
    opening_igst: Optional[int] = None
    opening_cgst: Optional[int] = None
    opening_sgst: Optional[int] = None
    opening_cess: Optional[int] = None
    closing_igst: Optional[int] = None
    closing_cgst: Optional[int] = None
    closing_sgst: Optional[int] = None
    closing_cess: Optional[int] = None
    #: Which credit paid which head: {credit head: {liability head: paise}}, as `_set_off` applied it. The portal's payment table by head,
    #: which the annual return's Table 9 adds up over the year (POST-A-630).
    credit_applied: Optional[dict] = None

    @property
    def set_off_is_known(self) -> bool:
        """Was Table 6 worked out? Only where the ledger's opening balance was given."""
        return self.net_igst is not None

    @property
    def opening_credit_paise(self) -> Optional[int]:
        return _added(self.opening_igst, self.opening_cgst, self.opening_sgst, self.opening_cess)

    @property
    def closing_credit_paise(self) -> Optional[int]:
        return _added(self.closing_igst, self.closing_cgst, self.closing_sgst, self.closing_cess)

    @property
    def net_tax_paise(self) -> Optional[int]:
        """What the three heads come to after the set-off: NOT the challan, which is `cash_payable_paise`."""
        return _added(self.net_igst, self.net_cgst, self.net_sgst)

    # ── The liability the set-off is run against ─────────────────────────────
    # Derived, so Table 6 and the credit-utilisation figures below can never be
    # run against two different liabilities.
    #
    # Each head floors at zero. A period's credit notes can exceed its invoices
    # (CGST Act §34), and a negative liability is not a set-off against which
    # credit can be spent — it reduces the next period's outward tax, not this
    # one's credit ledger.

    @property
    def liability_igst(self) -> int:
        """Table 6.1 integrated tax: 3.1(a) plus the 3.1(b) zero-rated supplies
        made WITH payment of integrated tax (IGST Act §16(4)). An export on
        payment of tax is a real IGST liability, discharged here and refunded
        under CGST Act §54; an LUT/bond export contributes nothing because it
        carries no tax."""
        return max(self.outward_taxable_igst + self.outward_zero_rated_igst, 0) + self.isd_owed_igst

    @property
    def liability_cgst(self) -> int:
        return max(self.outward_taxable_cgst, 0) + self.isd_owed_cgst

    @property
    def liability_sgst(self) -> int:
        return max(self.outward_taxable_sgst, 0) + self.isd_owed_sgst

    @property
    def liability_cess(self) -> int:
        return max(self.outward_taxable_cess, 0) + self.isd_owed_cess

    # ── Reverse charge is paid in CASH and never out of credit ───────────────
    #
    # CGST Act §49(4): the electronic credit ledger "may be used for making any
    # payment towards OUTPUT TAX". Output tax is defined by §2(82) as the tax
    # chargeable on a taxable supply made by the person or by his agent "but
    # EXCLUDES tax payable by him on reverse charge basis". So the §9(3)/(4)
    # liability declared in Table 3.1(d) is discharged out of the electronic
    # CASH ledger, in full, every time — and only then does the corresponding
    # credit become available (§16 with §49(2)), which is why it is claimed on
    # the 4(A)(3) ISRC row of the same return.
    #
    # That is why these are separate from net_igst/cgst/sgst rather than added
    # into them: adding the reverse-charge tax to the net figures would let the
    # set-off above discharge it out of credit, which §49(4) forbids. It used
    # to be omitted from the payable side altogether while its credit was still
    # deducted, so a return with reverse-charge purchases understated the tax
    # by twice the reverse-charge amount — once for the liability that was
    # never added, once for the credit that reduced everything else.

    @property
    def rcm_cash_paise(self) -> int:
        """Table 3.1(d) tax — payable in cash, no set-off available."""
        return self.rcm_igst + self.rcm_cgst + self.rcm_sgst + self.rcm_cess

    # THE OPERATOR'S TAX OF 3.1.1(i) IS PAID IN CASH TOO, and for another reason: Circular 167/23/2021-GST Q.6 and Q.7 ("ECO shall pay the entire
    # GST liability in cash (No ITC could be utilised ...)") and Circular 240/34/2024-GST para 6, for every service of section 9(5). GSTN's
    # GSTR-3B FAQs say the same of Table 6. So it is beside the set-off, as the reverse-charge tax is, and never in it. A head the period's notes
    # turned negative pays nothing here.

    @property
    def operator_cash_igst(self) -> int:
        return max(self.operator_igst, 0)

    @property
    def operator_cash_cgst(self) -> int:
        return max(self.operator_cgst, 0)

    @property
    def operator_cash_sgst(self) -> int:
        return max(self.operator_sgst, 0)

    @property
    def operator_cash_cess(self) -> int:
        return max(self.operator_cess, 0)

    @property
    def operator_cash_paise(self) -> int:
        return self.operator_cash_igst + self.operator_cash_cgst + self.operator_cash_sgst + self.operator_cash_cess

    @property
    def cash_payable_igst(self) -> Optional[int]:
        """Everything this return pays in cash under the integrated head: what
        the set-off could not cover, plus the reverse-charge tax and the
        operator's tax it could never have covered."""
        return _added(self.net_igst, self.rcm_igst, self.operator_cash_igst)

    @property
    def cash_payable_cgst(self) -> Optional[int]:
        return _added(self.net_cgst, self.rcm_cgst, self.operator_cash_cgst)

    @property
    def cash_payable_sgst(self) -> Optional[int]:
        return _added(self.net_sgst, self.rcm_sgst, self.operator_cash_sgst)

    @property
    def cash_payable_cess(self) -> Optional[int]:
        """Set-off residue plus the reverse-charge cess, which s.49(4) with
        s.2(82) never lets credit discharge — same reasoning as the three
        heads above, and the cess head has the extra bar of the s.11(2)
        proviso on top of it."""
        return _added(self.net_cess, self.rcm_cess, self.operator_cash_cess)

    @property
    def cash_payable_paise(self) -> Optional[int]:
        """Total cash outgo for the period across every head, or None where the set-off it rests on was not run."""
        return _added(self.cash_payable_igst, self.cash_payable_cgst, self.cash_payable_sgst, self.cash_payable_cess)

    # ── What is LEFT of the credit once Table 6 has set off what it can ──────
    #
    # WHY THIS EXISTS
    #   Net tax of zero has two entirely different meanings and the return
    #   cannot tell them apart on its own:
    #
    #       liability and credit cancelled out, nothing carries forward
    #       credit exceeded liability, and the excess sits in the ledger
    #
    #   Apex, April 2026: liability Rs 17,77,664.34, credit Rs 54,32,625.99,
    #   net tax Rs 0 — and Rs 36,54,961.65 of that credit carrying into May with
    #   nothing on screen saying so. Both readings of that zero are consistent
    #   with the figures shown, and the difference is a third of a crore.
    #
    #   The set-off itself is unchanged. §49(4) allows payment only out of
    #   credit available in the electronic credit ledger, and net tax already
    #   floors at zero because there is no such thing as negative tax payable.
    #   What was missing was the residual, not a correction.
    #
    # WHY IT IS DERIVED FROM net_* RATHER THAN RECOMPUTED
    #   Credit consumed is (what was owed) minus (what is still payable). Taking
    #   the residual from the same net_* figures the screen displays means the
    #   balance cannot drift from them — a second set-off calculation, run
    #   beside the first and printed next to it, is exactly the kind of pair
    #   that disagrees six months later.
    #
    # THE LEDGER'S OWN OPENING BALANCE IS NOW AN INPUT (gst-06). This used to say
    # "NOT the electronic credit ledger balance ... this is the credit this ONE
    # return leaves behind", which was true and was the defect: the set-off ran
    # against 4(C) alone, so credit an earlier return left unspent was invisible
    # to the next one and a client holding lakhs paid cash. `opening_*` carries
    # the ledger's balance in (resolved by domain/gst/credit_ledger and stated
    # honestly where it is unknown) and `closing_*` is what is left, per head.
    # It is still not the PORTAL's balance — nothing here can read the portal —
    # but it is the balance this return computes the set-off from and hands on.

    @property
    def itc_consumed_paise(self) -> Optional[int]:
        """Credit actually used to discharge this period's liability.

        The reverse-charge tax is deliberately NOT in `owed`: §49(4) with
        §2(82) keeps it out of the credit ledger's reach, so no credit is
        consumed by it and none of it may be netted here."""
        owed = (self.liability_igst + self.liability_cgst
                + self.liability_sgst + self.liability_cess)
        still_payable = _added(self.net_igst, self.net_cgst, self.net_sgst, self.net_cess)
        return None if still_payable is None else max(owed - still_payable, 0)

    @property
    def itc_available_paise(self) -> Optional[int]:
        """Credit this return may actually spend: Table 4(C) across all heads
        PLUS whatever the electronic credit ledger opened with (gst-06).

        None where the opening is not known. The opening is added because CGST
        Act s.49(4) lets the whole of the ledger pay output tax, not only the
        credit this return availed."""
        return _added(self.itc_net_igst, self.itc_net_cgst, self.itc_net_sgst, self.itc_net_cess, self.opening_credit_paise)

    @property
    def itc_carried_forward_paise(self) -> Optional[int]:
        """4(C) less what Table 6 spent. Floors at zero: the set-off can never
        spend credit that is not there, and a negative here would be a bug
        reported as a refund."""
        available, consumed = self.itc_available_paise, self.itc_consumed_paise
        return None if available is None or consumed is None else max(available - consumed, 0)

    def as_gstn_payload(self, gstin: str, period: str,
                        filed_on: "date | None" = None, interest_by_head: "dict[str, int] | None" = None) -> dict:
        """Return GSTN-compatible GSTR-3B JSON.

        Format follows GSTN API specification v1.3. Every monetary field is in
        WHOLE RUPEES — internal computation is integer paise, but GSTR-3B is
        declared and paid in whole rupees (CGST Act §170, round half up). Finding
        F16: the earlier version emitted raw paise, making every amount 100x too
        large.

        `filed_on` fills TABLE 5.1's interest (GST-21). Omit it and 5.1 stays
        zeros, exactly as before — a return being prepared has no filing date,
        and inventing today's would put a figure on the form that changes every
        day it is not filed. The LATE FEE stays nil whatever is passed: the
        portal works it out itself from the filing date and the due date
        (GSTR-3B manual, 5.1), and the screen shows what `late_filing` says of it.
        # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
        """
        r = paise_to_rupees_whole
        # Table 3.1.1: supplies notified under CGST Act §9(5) (POST-B-094). The GSTN utility gates this block on the return period and writes it
        # for every period from July 2022; before that the row did not exist on the form. Row (ii) carries its value alone, because the
        # operator pays the tax and the utility writes no other key there.
        eco_dtls = (
            {"eco_dtls": {
                "eco_sup": {"txval": r(self.operator_value), "iamt": r(self.operator_igst), "camt": r(self.operator_cgst),
                            "samt": r(self.operator_sgst), "csamt": r(self.operator_cess)},
                "eco_reg_sup": {"txval": r(self.through_operator_value)}}}
            if _period_at_or_after(period, 7, 2022) else {}
        )
        # TABLE 3.2 LEAVES THE FILE FROM THE NOVEMBER 2025 PERIOD. The portal fills it from GSTR-1, GSTR-1A and the IFF and it cannot be edited
        # (GSTN advisory 640 of 05-12-2025), and the utility writes no `inter_sup` for those periods (`removeInterSupValidation`). The figures are
        # still worked out and shown, for the CA to compare with the portal's.
        inter_sup = {} if _period_at_or_after(period, 11, 2025) else {"inter_sup": {
            "unreg_details": _inter_sup_rows(self.inter_sup_unreg, r),
            "comp_details": _inter_sup_rows(self.inter_sup_comp, r),
            "uin_details": _inter_sup_rows(self.inter_sup_uin, r),
        }}
        return {
            "gstin": gstin,
            "ret_period": period,
            # Section 5 of the form — values of EXEMPT, NIL-RATED and NON-GST
            # INWARD supplies, split inter-state / intra-state. Not reverse
            # charge: this block previously carried the RCM figures under an
            # invented {"ty": "RCM", "inter", "intra_cgst", "intra_sgst"}, none
            # of which the schema has. The reverse-charge liability belongs in
            # sup_details.isup_rev (Table 3.1(d)) and is already there.
            #
            # From what each bill's 0% line says of itself (POST-A-059). A line that says nothing is in neither row and is named for the CA
            # in gst_return_service._undeclarable_rows, row 5. Both rows are emitted regardless: the utility defaults the cells to 0 and
            # always writes GST and NONGST. A month whose returns exceed its purchases of a kind leaves its cell at nil (same place).
            "inward_sup": {
                "isup_details": [
                    {"ty": "GST", "inter": r(max(0, self.inward_untaxed.gst_inter_paise)),
                     "intra": r(max(0, self.inward_untaxed.gst_intra_paise))},
                    {"ty": "NONGST", "inter": r(max(0, self.inward_untaxed.non_gst_inter_paise)),
                     "intra": r(max(0, self.inward_untaxed.non_gst_intra_paise))},
                ]
            },
            "sup_details": {
                "osup_det": {
                    "txval": r(self.outward_taxable_value),
                    "iamt": r(self.outward_taxable_igst),
                    "camt": r(self.outward_taxable_cgst),
                    "samt": r(self.outward_taxable_sgst),
                    "csamt": r(self.outward_taxable_cess),
                },
                # Table 3.1(b) — zero-rated. "iamt" used to be hardcoded 0,
                # which files every export as though it were made under a bond
                # or LUT. IGST Act §16(4) lets a supplier export ON PAYMENT
                # of integrated tax and claim that tax back under CGST Act §54;
                # the refund is processed against what 3.1(b) declares, so a
                # nil there forfeits it. camt/samt/csamt stay nil: a zero-rated
                # supply is inter-state by IGST Act §7(5), so it can bear no
                # central or state tax.
                "osup_zero": {
                    "txval": r(self.outward_zero_rated),
                    "iamt": r(self.outward_zero_rated_igst),
                    "camt": 0, "samt": 0, "csamt": 0,
                },
                "osup_nil_exmp": {"txval": r(self.outward_nil_exempt), **_NO_TAX},
                "isup_rev": {
                    "txval": r(self.rcm_taxable_value),
                    "iamt": r(self.rcm_igst),
                    "camt": r(self.rcm_cgst),
                    "samt": r(self.rcm_sgst),
                    "csamt": r(self.rcm_cess),
                },
                # 3.1(e). Value only: a supply outside the levy bears no tax. The utility writes the four heads as nil on this row and on
                # 3.1(c), so the file does.
                "osup_nongst": {"txval": r(self.outward_non_gst), **_NO_TAX},
            },
            # Table 3.2 — of the supplies in 3.1(a), the inter-state ones made
            # to unregistered persons, composition taxable persons and UIN
            # holders, per place of supply. Read from the GSTN GSTR-3B utility
            # V5.8 (sheet rows 87-125): three arrays of {pos, txval, iamt}.
            #
            # comp_details and uin_details are always empty. A composition
            # dealer and a UIN holder both HOLD a registration number, so on
            # this platform's data they are indistinguishable from any other
            # registered recipient — nothing records that a customer is one.
            # Emitting an empty array says "none to report", which is the
            # accurate statement; inventing a split would not be.
            **inter_sup,
            **eco_dtls,
            # ── Table 4, in the shape the portal has used since 01-09-2022 ──
            # Notification 14/2022-Central Tax and Circular 170/02/2022-GST:
            #
            #   4(A)    ALL ITC availed, including credit that is then reversed.
            #           "Table 4(A) now gets auto-populated with the total
            #           figure from the GSTR-2B, including ineligible ITC" — so
            #           a 4(A) that omits blocked credit cannot tie to 2B, and
            #           the taxpayer is asked to explain a difference that is
            #           only a difference of definition.
            #   4(B)(1) reversals "absolute in nature and not reclaimable ...
            #           such as those on account of rule 38 ... rule 42 ...
            #           rule 43 ... and for reporting ineligible ITC under
            #           section 17(5)". "Such as" — the list illustrates the
            #           test, it does not exhaust it. See ITCReversal.
            #   4(B)(2) reversals "not permanent in nature" that "can be
            #           reclaimed in future" — Rule 37, §16(2)(b)/(c), and
            #           Rule 37A by the same test. See ITCReversal.
            #   4(C)    net ITC available = 4(A) - 4(B). "Table 4A captures
            #           gross ITC, Table 4B shows reversals, and Table 4C is
            #           the net ITC flowing to the credit ledger."
            #   4(D)(1) reclaims of amounts reversed earlier under 4(B)(2).
            #   4(D)(2) ineligible under §16(4) and the place-of-supply rules.
            #
            # This used to file 4(A) NET of §17(5), an empty 4(B), and §17(5)
            # under 4(D) — the pre-August-2022 layout. The tax payable came out
            # the same, but the face of the return was wrong in two ways: 4(A)
            # understated against 2B, and 4(B) said no credit had been reversed
            # in a period when the books had reversed some.
            "itc_elg": {
                # Five rows, always, in form order. See itc_avl_rows().
                "itc_avl": [
                    {"ty": ty, "iamt": r(i), "camt": r(c), "samt": r(sg),
                     "csamt": r(cs)}
                    for ty, i, c, sg, cs in self.itc_avl_rows()
                ],
                "itc_rev": [
                    # "RUL" is the GSTN type code for a reversal under the rules
                    # — 4(B)(1). §17(5) rides here with them.
                    {
                        "ty": "RUL",
                        "iamt": r(self.itc_ineligible_igst + self.itc_rev_perm_igst),
                        "camt": r(self.itc_ineligible_cgst + self.itc_rev_perm_cgst),
                        "samt": r(self.itc_ineligible_sgst + self.itc_rev_perm_sgst),
                        "csamt": r(self.itc_ineligible_cess + self.itc_rev_perm_cess),
                    },
                    # "OTH" — 4(B)(2), the reclaimable ones.
                    {
                        "ty": "OTH",
                        "iamt": r(self.itc_rev_temp_igst),
                        "camt": r(self.itc_rev_temp_cgst),
                        "samt": r(self.itc_rev_temp_sgst),
                        "csamt": r(self.itc_rev_temp_cess),
                    },
                ],
                "itc_net": {
                    "iamt": r(self.net_on_the_form("igst")),
                    "camt": r(self.net_on_the_form("cgst")),
                    "samt": r(self.net_on_the_form("sgst")),
                    "csamt": r(self.net_on_the_form("cess")),
                },
                # Table 4(D)(2) — ineligible under §16(4) and the PoS rules.
                # Zero because neither is tracked yet, and named for the CA in
                # gst_return_service._undeclarable_rows rather than left as a
                # bare 0.00 on a return about to be filed. §17(5) is NOT reported
                # here any more; it moved to 4(B)(1) above, and the circular
                # leaves no room: "The reversal of ITC of ineligible credit
                # under section 17(5) or any other provisions is required to be
                # made under Table 4(B) and not under Table 4(D) of FORM
                # GSTR-3B." Reporting it in both overstates the ineligible
                # credit the portal shows against the taxpayer.
                "itc_inelg": [
                    # 4(D)(1) — credit reversed under 4(B)(2) in an EARLIER
                    # period and reclaimed now, from the ITC reversal register.
                    # It does NOT reduce this period's 4(C): the credit comes
                    # back through 4(A)(5), and 4(D)(1) is the disclosure that
                    # says where it came from.
                    {"ty": "RUL",
                     "iamt": r(self.itc_reclaimed_igst),
                     "camt": r(self.itc_reclaimed_cgst),
                     "samt": r(self.itc_reclaimed_sgst),
                     "csamt": r(self.itc_reclaimed_cess)},
                    # 4(D)(2) — §16(4) time-bar and place-of-supply ineligibility, as the period's GSTR-2B marks them (POST-A-064). A month
                    # with no 2B reconciled is named in _undeclarable_rows. §17(5) is NOT here; it is declared in 4(B)(1) above.
                    {"ty": "OTH",
                     "iamt": r(self.itc_barred_igst), "camt": r(self.itc_barred_cgst),
                     "samt": r(self.itc_barred_sgst), "csamt": r(self.itc_barred_cess)},
                ],
            },
            # Table 5.1 — interest and late fee.
            #
            # PER HEAD, on the CASH figure for that head. Rule 88B(1) charges
            # interest only on tax "paid by debiting the electronic cash
            # ledger", so a head whose liability the credit ledger discharged
            # in full bears none however late the return is — and charging on
            # the gross output tax would demand several times what is due.
            # cash_payable_* is the same figure Table 6 pays the challan with.
            #
            # The fee stays nil in the file: the portal auto-calculates it
            # (GSTR-3B manual, 5.1), and domain/gst/late_filing works it out
            # for the screen.
            "intr_ltfee": {
                "intr_details": _interest_5_1(self, period, filed_on, interest_by_head),
                # `ltfee_details`, with the two heads s.47 charges: the utility's own block. It was written as `fee_details` with four heads,
                # a name the utility does not have (POST-A-803).
                "ltfee_details": {"camt": 0, "samt": 0},
            },
        }


# CGST Rule 36(4): eligible ITC capped at 100% of GSTR-2A/2B credit.
# Notification 40/2021-Central Tax (w.e.f. 1 Jan 2022) withdrew the prior 105%
# provisional buffer — ITC is now strictly matched, no additional grace.
_RULE_36_4_NUMERATOR = 100
_RULE_36_4_DENOMINATOR = 100


def _apply_rule_36_4_cap(book: int, gstr2a: int,
                        have_2b: bool = False) -> tuple[int, bool]:
    """Return (capped_itc, was_capped) using integer paise arithmetic.

    CGST Rule 36(4) (as amended w.e.f. 1 Jan 2022): ITC cannot exceed 100% of
    eligible GSTR-2A/2B credit — no provisional buffer.

    ZERO MEANS TWO DIFFERENT THINGS, and `have_2b` is what tells them apart.
    Until the 2B reconciliation was built nothing ever wrote `gstr2a_records`,
    so a zero could only mean "nobody uploaded anything" and leaving book ITC
    alone was the only honest answer. Now a 2B CAN be on file and show no
    eligible credit under this head — every document blocked by `itcavl`, or
    simply no IGST in the month — and for that the cap is genuinely NIL. Reading
    it as "no data" would let the return claim credit the portal has refused,
    which is the direction §16(2)(aa) exists to stop.

    Defaulted to False so every existing caller keeps the old behaviour: a
    caller that does not know whether a 2B is on file must not be treated as
    knowing there is none.
    """
    if gstr2a == 0 and not have_2b:
        # No GSTR-2A data — use book ITC; warn CA to upload GSTR-2A
        return book, False
    cap = (gstr2a * _RULE_36_4_NUMERATOR) // _RULE_36_4_DENOMINATOR
    if book > cap:
        return cap, True
    return book, False


#: The tax heads of a Table 3.1 row that carries a value and no tax.
_NO_TAX = {"iamt": 0, "camt": 0, "samt": 0, "csamt": 0}


def _inter_sup_rows(by_pos: dict, r) -> list[dict]:
    """Table 3.2 rows for one recipient class, sorted by place of supply.

    A place of supply that nets to nothing after credit notes is dropped: the
    utility writes a row only where the worksheet has a value, and declaring a
    nil inter-state supply to a state the client did not supply is noise on the
    face of the return.
    """
    return [
        {"pos": pos, "txval": r(v["txval"]), "iamt": r(v["iamt"])}
        for pos, v in sorted(by_pos.items())
        if v["txval"] or v["iamt"]
    ]


def _period_at_or_after(period: str, month: int, year: int) -> bool:
    """Is this MMYYYY return period on or after the given month and year?

    A string compare is wrong here — "012026" sorts below "122025" — so the
    period is split and compared as (year, month).

    An unparseable period is treated as being in range. The form has carried
    Table 3.1.1 since July 2022 and every period this product files is later
    than that, so including the block is the safe direction; omitting it on a
    malformed input would silently drop a section of a live return.
    """
    p = (period or "").strip()
    if len(p) != 6 or not p.isdigit():
        return True
    return (int(p[2:]), int(p[:2])) >= (year, month)


def _in_table_3_2(result: GSTR3BResult, s: SalesTransaction, sign: int) -> None:
    """Table 3.2, "of the supplies shown in 3.1(a) and 3.1.1(i)": a BREAKDOWN of what the caller has just added, never an addition to it, under the
    same sign, so a credit note reduces the 3.2 line it relates to as well."""
    bucket = {
        "unregistered": result.inter_sup_unreg,
        "composition": result.inter_sup_comp,
        "uin": result.inter_sup_uin,
    }.get(s.recipient_type)
    if s.is_interstate and bucket is not None and s.place_of_supply:
        row = bucket.setdefault(s.place_of_supply, {"txval": 0, "iamt": 0})
        row["txval"] += sign * s.taxable_amount_paise
        row["iamt"] += sign * s.igst_paise


def _outward_supplies(result: GSTR3BResult, sales: Sequence[SalesTransaction]) -> None:
    """Table 3.1: what the period supplied, net of its credit notes, and Table 3.2's inter-state rows."""
    # ── Table 3.1: Outward supplies ──────────────────────────────────────────
    # GSTR-3B instructions: report NET values — credit notes reduce output tax.
    # txval is the taxable VALUE (H7 fix — previously the payload summed tax heads).
    #
    # 3.1(a) is invoices PLUS Table 11 (GST-15) — see AdvanceTaxOnReceipts. The
    # advance part is applied after the loop, because it is not a transaction:
    # it is the period's own 11A less 11B, already netted.
    for s in sales:
        sign = -1 if s.transaction_type == "credit_note" else 1
        if s.ecommerce_supply == ecommerce_operator.PAYS_TAX:
            result.through_operator_value += sign * s.taxable_amount_paise
        elif s.ecommerce_supply == ecommerce_operator.CLIENT_IS_OPERATOR and s.supply_type == "taxable":
            # A supply to a Special Economic Zone through the operator is 3.1(b) (GSTN's GSTR-3B FAQs), so it falls through to it.
            result.operator_value += sign * s.taxable_amount_paise
            result.operator_igst += sign * s.igst_paise
            result.operator_cgst += sign * s.cgst_paise
            result.operator_sgst += sign * s.sgst_paise
            result.operator_cess += sign * s.cess_paise
            _in_table_3_2(result, s, sign)
        elif s.supply_type in ("nil_rated", "exempt"):
            result.outward_nil_exempt += sign * s.taxable_amount_paise
        elif s.supply_type == "non_gst":
            # 3.1(e), NOT 3.1(c). Outside the levy rather than relieved of it —
            # see the field's comment. Falling off the end of this chain is
            # what GST-06 was.
            result.outward_non_gst += sign * s.taxable_amount_paise
        elif s.supply_type == "zero_rated":
            result.outward_zero_rated += sign * s.taxable_amount_paise
            # IGST Act §16(4): an export or SEZ supply made ON PAYMENT of
            # integrated tax carries real IGST, refundable under CGST Act §54.
            # Only the taxable value used to be accumulated, so the tax on
            # every such supply vanished out of the return. Whatever the
            # transaction actually carries is carried here — an LUT/bond export
            # (§16(3)) has none, and correctly contributes nothing.
            result.outward_zero_rated_igst += sign * s.igst_paise
        elif s.supply_type == "taxable":
            if not s.is_reverse_charge:
                result.outward_taxable_value += sign * s.taxable_amount_paise
                result.outward_taxable_igst += sign * s.igst_paise
                result.outward_taxable_cgst += sign * s.cgst_paise
                result.outward_taxable_sgst += sign * s.sgst_paise
                result.outward_taxable_cess += sign * s.cess_paise

                _in_table_3_2(result, s, sign)
            else:
                # The recipient pays the tax: the VALUE is an outward taxable supply of 3.1(a) and no tax is the supplier's
                # (see `outward_reverse_charge_value`). Not in Table 3.2, which GSTN's FAQ fills from other GSTR-1 tables.
                result.outward_taxable_value += sign * s.taxable_amount_paise
                result.outward_reverse_charge_value += sign * s.taxable_amount_paise


def _advances_on_receipts(result: GSTR3BResult, advances: Optional[AdvanceTaxOnReceipts]) -> None:
    """3.1(a)'s share of GSTR-1 Table 11: the advances received less those adjusted (GST-15)."""
    # ── 3.1(a) also carries GSTR-1 Table 11 (GST-15) ─────────────────────────
    # 11A received less 11B adjusted, per head. Applied here rather than inside
    # the loop because it is not a transaction — it is the period's own netted
    # figure, computed by gst_advance_service from the same buckets that build
    # the GSTR-1 rows. See AdvanceTaxOnReceipts for why both halves are needed
    # and why the net is not clamped.
    #
    # NOT in Table 3.2. That table is "of the supplies shown in 3.1(a)" made
    # inter-state to unregistered persons, composition dealers and UIN holders
    # — a per-recipient-class breakdown. An advance has no recipient class
    # recorded (`receipts` holds an amount, a customer and a date), so putting
    # it in a 3.2 bucket would be asserting a fact the books do not hold.
    if advances is not None and not advances.is_empty:
        result.advance_taxable_value = advances.net("taxable_paise")
        result.advance_igst = advances.net("igst_paise")
        result.advance_cgst = advances.net("cgst_paise")
        result.advance_sgst = advances.net("sgst_paise")
        result.outward_taxable_value += result.advance_taxable_value
        result.outward_taxable_igst += result.advance_igst
        result.outward_taxable_cgst += result.advance_cgst
        result.outward_taxable_sgst += result.advance_sgst


def _reverse_charge_inward(result: GSTR3BResult, purchases: Sequence[PurchaseTransaction]) -> None:
    """Table 3.1(d): the tax the client self-assesses on its reverse-charge purchases, and the imported services among them."""
    # ── Table 3.2: Reverse charge INWARD supplies ────────────────────────────
    # C5 fix: RCM liability arises on INWARD supplies (purchases), not on sales.
    # The recipient self-assesses and pays this tax; the supplier never does.
    for p in purchases:
        if p.is_reverse_charge:
            result.rcm_taxable_value += p.taxable_amount_paise
            result.rcm_igst += p.igst_paise
            result.rcm_cgst += p.cgst_paise
            result.rcm_sgst += p.sgst_paise
            # Compensation cess follows the three heads onto 3.1(d). s.11(2)
            # of the Compensation Act applies the CGST Act to this levy
            # mutatis mutandis, s.9(3)/(4) included. Its credit is already in
            # `book_cess` below, which sums every purchase — the same
            # count-once rule the GST heads follow, and the reason this loop
            # only adds the LIABILITY.
            result.rcm_cess += p.cess_paise
            # A SUBSET of the four lines above, accumulated inside the same
            # branch so it can never count a supply the liability did not.
            # Splits Table 4(A) only; nothing about 3.1(d) or the challan
            # changes. IGST Act §2(11) with Notification 10/2017-IT(R) entry 1.
            if p.is_import_of_services:
                result.imps_igst += p.igst_paise
                result.imps_cgst += p.cgst_paise
                result.imps_sgst += p.sgst_paise
                result.imps_cess += p.cess_paise
            else:
                held = result.rcm_by_supplier.setdefault(p.supplier_registration, {"igst": 0, "cgst": 0, "sgst": 0, "cess": 0})
                for head, paise in (("igst", p.igst_paise), ("cgst", p.cgst_paise), ("sgst", p.sgst_paise), ("cess", p.cess_paise)):
                    held[head] += paise


def _credit_available(result: GSTR3BResult, purchases: Sequence[PurchaseTransaction],
                      gstr2a_records: Sequence[GSTR2ARecord], have_2b: Optional[bool],
                      imports_of_goods: Sequence[ImportOfGoods], two_b_by_document: Optional[dict]) -> None:
    """Table 4(A): the credit the period's purchases and bills of entry carry, after s.17(5) and Rule 36(4)."""
    # ── Table 4: ITC available ───────────────────────────────────────────────
    # C4 fix: each purchase's tax is counted ONCE. RCM ITC is already included in
    # the sum over all purchases (the recipient books the self-assessed tax as
    # input tax) — CGST Act Section 9(3)/(4) allows ITC on RCM paid, so it must NOT
    # be added a second time (the previous code double-counted every RCM purchase).
    #
    # CGST Act §17(5): blocked-credit lines are excluded from book ITC HERE —
    # before the Rule 36(4) 2A/2B cap below — because ineligibility is a hard
    # statutory bar, not a matching restriction; it must never be "restored"
    # by capping logic that only compares against supplier-filed records.
    book_igst = sum(p.igst_paise - p.ineligible_igst_paise for p in purchases)
    book_cgst = sum(p.cgst_paise - p.ineligible_cgst_paise for p in purchases)
    book_sgst = sum(p.sgst_paise - p.ineligible_sgst_paise for p in purchases)
    book_cess = sum(p.cess_paise - p.ineligible_cess_paise for p in purchases)

    # ── Table 4(A)(1): the Bill of Entry (PUR-18) ────────────────────────────
    # CGST Act s.2(62)(a) puts "the integrated goods and services tax charged
    # on import of goods" in input tax and Rule 36(1)(d) makes the bill of
    # entry the document it rests on, so this is book credit like any other —
    # added to the same totals and then capped with them. It creates NO Table
    # 3.1(d) liability: the tax was collected by customs, not self-assessed.
    #
    # Only integrated tax and cess. Customs duty and the social welfare
    # surcharge are recoverable from nobody, so AS-2 paragraph 6 makes them
    # cost and they never reach a return — `ImportOfGoods` has no field for
    # them, which is how that stays true.
    result.impg_igst = sum(b.igst_paise - b.ineligible_igst_paise
                           for b in imports_of_goods)
    result.impg_cess = sum(b.cess_paise - b.ineligible_cess_paise
                           for b in imports_of_goods)
    result.impg_ineligible_igst = sum(b.ineligible_igst_paise for b in imports_of_goods)
    result.impg_ineligible_cess = sum(b.ineligible_cess_paise for b in imports_of_goods)
    book_igst += result.impg_igst
    book_cess += result.impg_cess

    # RULE 36(4) REACHES ONLY WHAT A SUPPLIER FURNISHES UNDER §37, AND
    # REVERSE-CHARGE TAX IS NOT THAT.
    #
    # Rule 36(4) opens: "Input tax credit to be availed by a registered person
    # in respect of invoices or debit notes, THE DETAILS OF WHICH ARE REQUIRED
    # TO BE FURNISHED BY THE SUPPLIER UNDER SUB-SECTION (1) OF SECTION 37".
    # On a §9(3)/(4) supply the supplier charges no tax and furnishes none: the
    # recipient issues a self-invoice under §31(3)(f) and pays the tax in cash,
    # and Rule 36(1)(b) makes THAT the document the credit rests on, "subject
    # to the payment of tax". A document the recipient issued to itself has no
    # supplier to have furnished it, so the sub-rule cannot reach it.
    #
    # WHAT THIS WAS DOING. `book_*` above sums every purchase, reverse-charge
    # included, and GSTR-2B can only ever carry what suppliers filed — so the
    # cap compared a book figure that includes self-assessed tax against a
    # portal figure that structurally cannot. Measured at HEAD before this
    # change: one ordinary ₹1,00,000 bill with ₹18,000 IGST matched in 2B, plus
    # one RCM supply carrying ₹50,000 of self-assessed IGST, gave book ₹68,000
    # capped to ₹18,000 — ₹50,000 of credit withheld on tax the client had
    # already paid in cash.
    #
    # It has been latent since the cap was written and is LIVE now: the 2B
    # reconciliation writes `gstr2a_records` and `gst_return_service` feeds
    # them in with `have_2b` from the reconciliation header, so the cap fires
    # on the return of any client whose CA has run a reconciliation.
    #
    # An IMPORT is deliberately NOT carved out with it. IGST on a bill of entry
    # IS communicated — GSTR-2B carries it in `impg`/`impgsez`, which
    # domain/gst/gstr2b.py parses — so it belongs inside the cap like any
    # other matched credit.
    rcm_book_igst = sum(p.igst_paise - p.ineligible_igst_paise
                        for p in purchases if p.is_reverse_charge)
    rcm_book_cgst = sum(p.cgst_paise - p.ineligible_cgst_paise
                        for p in purchases if p.is_reverse_charge)
    rcm_book_sgst = sum(p.sgst_paise - p.ineligible_sgst_paise
                        for p in purchases if p.is_reverse_charge)

    result.itc_ineligible_igst = (
        sum(p.ineligible_igst_paise for p in purchases)
        + sum(b.ineligible_igst_paise for b in imports_of_goods))
    result.itc_ineligible_cgst = sum(p.ineligible_cgst_paise for p in purchases)
    result.itc_ineligible_sgst = sum(p.ineligible_sgst_paise for p in purchases)
    result.itc_ineligible_cess = (
        sum(p.ineligible_cess_paise for p in purchases)
        + sum(b.ineligible_cess_paise for b in imports_of_goods))

    gstr2a_igst = sum(r.igst_paise for r in gstr2a_records)
    gstr2a_cgst = sum(r.cgst_paise for r in gstr2a_records)
    gstr2a_sgst = sum(r.sgst_paise for r in gstr2a_records)

    # WHETHER A 2B IS ON FILE AT ALL — a different fact from its total being
    # zero, and one this function cannot work out for itself.
    #
    # Deriving it from `len(gstr2a_records)`, which is what the caller-less
    # default below does, is WRONG whenever a 2B exists and yields no rows: the
    # supplier filed nothing, or every document is itcavl = "N" and the caller
    # filtered them out. Both mean the cap is NIL, and both look identical to
    # "no 2B uploaded" from in here. A caller that knows — gst_return_service
    # asks the reconciliation header, migration 341 — passes it explicitly.
    #
    # The fallback is kept, and kept as a fallback rather than a required
    # argument, because the direct-compute path and the in-memory callers have
    # no header table to ask and their old behaviour is the safe one for them:
    # it never caps where it should not, it only fails to cap where it should.
    if have_2b is None:
        have_2b = len(gstr2a_records) > 0
    # Cap the §37 credit only, then add the self-assessed credit back whole.
    # Written as cap-then-add rather than by passing an inflated numerator,
    # because the cap must not be able to LEND the reverse-charge figure to the
    # matched credit either: a month with ₹50,000 of RCM and an unfiled ₹18,000
    # b2b bill owes exactly ₹50,000 of credit, not ₹68,000.
    itc_igst, capped_i = _apply_rule_36_4_cap(
        book_igst - rcm_book_igst, gstr2a_igst, have_2b)
    itc_cgst, capped_c = _apply_rule_36_4_cap(
        book_cgst - rcm_book_cgst, gstr2a_cgst, have_2b)
    itc_sgst, capped_s = _apply_rule_36_4_cap(
        book_sgst - rcm_book_sgst, gstr2a_sgst, have_2b)
    itc_igst += rcm_book_igst
    itc_cgst += rcm_book_cgst
    itc_sgst += rcm_book_sgst

    # §16(2)(aa) IS ASKED PER DOCUMENT, AND BOTH TESTS ARE CONDITIONS (GST-19).
    #
    # The cap above compares per-head SUMS, which is not what the section says:
    # the credit is available only where "the details of THE INVOICE or debit
    # note ... have been furnished by the supplier ... and such details have
    # been COMMUNICATED to the recipient of such invoice". So a month with one
    # ₹18,000 bill the supplier never filed and another where 2B carries
    # ₹18,000 more than the books nets to nil, the cap never fires, and the
    # return claims credit on an invoice nobody furnished.
    #
    # BOTH ARE APPLIED AND THE LOWER SURVIVES, which is the whole composition
    # and is not a fudge: §16(2)(aa) and Rule 36(4) are two conditions, and a
    # credit has to satisfy both. It also makes this change strictly
    # one-directional — the per-document pass can only ever withhold MORE than
    # the aggregate cap did, never less — so nothing that was capped stops
    # being capped and no figure moves in the generous direction.
    #
    # WHAT THE PASS DOES NOT REACH keeps exactly the treatment it had: an
    # import of goods, a note this product issued and a bank charge carrying
    # GST have no supplier invoice to key a 2B row on, so they are passed
    # through and named. Their credit is still inside the aggregate cap above,
    # as it was.
    result.rule_36_4 = rule_36_4.assess(
        [rule_36_4.BookDocument(
            document_id=p.document_id,
            label=p.document_label or "(unlabelled)",
            supplier=p.supplier_name or "",
            igst_paise=p.igst_paise - p.ineligible_igst_paise,
            cgst_paise=p.cgst_paise - p.ineligible_cgst_paise,
            sgst_paise=p.sgst_paise - p.ineligible_sgst_paise,
            cess_paise=p.cess_paise - p.ineligible_cess_paise,
            is_reverse_charge=p.is_reverse_charge,
            was_examined=p.was_examined,
         ) for p in purchases],
        two_b_by_document, bool(have_2b))
    if result.rule_36_4.applied:
        # The import figure is OUTSIDE the pass and has to be added back before
        # the comparison, or the per-document answer would always be the lower
        # of the two simply by being short of it.
        per_doc_igst = result.rule_36_4.allowed_igst_paise + result.impg_igst
        per_doc_cess = result.rule_36_4.allowed_cess_paise + result.impg_cess
        itc_igst = min(itc_igst, per_doc_igst)
        itc_cgst = min(itc_cgst, result.rule_36_4.allowed_cgst_paise)
        itc_sgst = min(itc_sgst, result.rule_36_4.allowed_sgst_paise)
        book_cess_after = min(book_cess, per_doc_cess)
    else:
        book_cess_after = book_cess

    result.itc_book_igst = book_igst
    result.itc_book_cgst = book_cgst
    result.itc_book_sgst = book_sgst
    result.itc_self_assessed_igst = rcm_book_igst
    result.itc_self_assessed_cgst = rcm_book_cgst
    result.itc_self_assessed_sgst = rcm_book_sgst
    result.itc_2a_igst = gstr2a_igst
    result.itc_2a_cgst = gstr2a_cgst
    result.itc_2a_sgst = gstr2a_sgst
    result.itc_igst = itc_igst
    result.itc_cgst = itc_cgst
    result.itc_sgst = itc_sgst
    result.itc_cess = book_cess_after
    result.itc_capped_by_2a = (
        capped_i or capped_c or capped_s
        or bool(result.rule_36_4.withheld_total_paise))


def _credit_from_distributors(result: GSTR3BResult, credit: "Optional[CreditFromDistributors]") -> None:
    """Table 4(A)(4), whole, with the part a distributor sent as ineligible taken out again in 4(B)(1), as a bill's blocked tax is (Circular 170/02/2022-GST, 4.3(A) and (B))."""
    if credit is None:
        return
    for head in ("igst", "cgst", "sgst", "cess"):
        whole, blocked = getattr(credit, f"{head}_paise"), getattr(credit, f"ineligible_{head}_paise")
        setattr(result, f"isd_{head}", whole)
        setattr(result, f"itc_{head}", getattr(result, f"itc_{head}") + whole - blocked)
        setattr(result, f"itc_ineligible_{head}", getattr(result, f"itc_ineligible_{head}") + blocked)


def _credit_taken_back_past_nil(result: GSTR3BResult) -> None:
    """Rule 39(1)(n)(ii): what a distributor takes back is "added to the output tax liability of the recipient where the amount so apportioned is in the negative". A negative 4(A)(4) comes off
    this return's other credit first, as the form nets it, and what that cannot bear is owed."""
    for head in ("igst", "cgst", "sgst", "cess"):
        short = getattr(result, f"itc_rev_total_{head}") - getattr(result, f"itc_avail_{head}")
        setattr(result, f"isd_owed_{head}", min(max(short, 0), max(-getattr(result, f"isd_{head}"), 0)))


def _credit_reversed(result: GSTR3BResult, reversals: Sequence[ITCReversal]) -> None:
    """Table 4(B): credit given back this period, permanent or reclaimable."""
    # ── Table 4(B): credit given back this period ────────────────────────────
    # Split by whether it can ever come back, which is the only question the
    # return asks: 4(B)(1) permanent, 4(B)(2) reclaimable. See ITCReversal.
    for rv in reversals:
        if rv.reclaimable:
            result.itc_rev_temp_igst += rv.igst_paise
            result.itc_rev_temp_cgst += rv.cgst_paise
            result.itc_rev_temp_sgst += rv.sgst_paise
            result.itc_rev_temp_cess += rv.cess_paise
        else:
            result.itc_rev_perm_igst += rv.igst_paise
            result.itc_rev_perm_cgst += rv.cgst_paise
            result.itc_rev_perm_sgst += rv.sgst_paise
            result.itc_rev_perm_cess += rv.cess_paise


def _credit_reclaimed(result: GSTR3BResult, reclaims: Sequence[ITCReversal]) -> None:
    """Table 4(D)(1): credit reversed in an earlier period and taken back now."""
    # ── Table 4(D)(1): credit reversed earlier and taken back now ────────────
    # Reported, never netted here. The credit itself re-enters through 4(A)(5)
    # — it is part of the period's availed ITC — and 4(D)(1) only discloses
    # that this much of it is a reclaim rather than a fresh purchase.
    for rc in reclaims:
        result.itc_reclaimed_igst += rc.igst_paise
        result.itc_reclaimed_cgst += rc.cgst_paise
        result.itc_reclaimed_sgst += rc.sgst_paise
        result.itc_reclaimed_cess += rc.cess_paise


def _set_off(result: GSTR3BResult, opening_credit: "Optional[CreditBalance]") -> None:
    """Table 6: the s.49 set-off of the liability against the credit ledger, and what the ledger is left holding."""
    # ── Table 6: Net tax payable ─────────────────────────────────────────────
    #
    # WHAT IS SET OFF. The credit spent here is Table 4(C) — what is left AFTER
    # the 4(B) reversals — not 4(A). CGST Act §49(4) permits payment only out
    # of credit "available in the electronic credit ledger", and credit
    # reversed in this very return is not available: reversing it and then
    # paying tax with it would use the same rupee twice. Before reversals
    # existed as an input this distinction could not arise and the set-off read
    # the gross figure; with a cancellation in the period, that understates the
    # tax payable by the whole reversed amount, and the taxpayer underpays.
    #
    # WHAT IS NOT SET OFF. The reverse-charge liability in Table 3.1(d). §49(4)
    # reaches "output tax", which §2(82) defines to EXCLUDE tax payable on
    # reverse charge basis, so §9(3)/(4) tax is paid in cash and never out of
    # credit. It is deliberately absent from every line below and surfaces
    # through rcm_cash_paise / cash_payable_* instead.
    #
    # THE ORDER OF UTILISATION — CGST Act §49(5) read with §49A, §49B and
    # Rule 88A. Each is a separate rule and the whole answer needs all of them:
    #
    #   §49A + Rule 88A   IGST credit is exhausted FIRST — against IGST, then
    #                     towards CGST or SGST "in any order" (the rule's own
    #                     words; it says nothing of proportion, POST-A-728
    #                     (5)) — before CGST or SGST credit may be used
    #                     towards any liability at all.
    #   §49(5)(b)         CGST credit: first towards CGST, THEN towards IGST.
    #   §49(5)(c)         SGST credit: first towards SGST, THEN towards IGST.
    #                     The proviso allows the second limb only "where the
    #                     balance of the input tax credit on account of central
    #                     tax is not available for payment of integrated tax",
    #                     so CGST credit reaches IGST before SGST credit does —
    #                     which is why step 3 runs before step 4.
    #   §49(5)(e)/(f)     CGST credit is NEVER usable towards SGST, nor SGST
    #                     credit towards CGST. There is no step doing either.
    #
    # The SECOND LIMBS of (b) and (c) were missing. IGST credit was carried
    # across to CGST and SGST, but CGST and SGST credit never went the other
    # way, so an exporter or any inter-state seller with local purchases was
    # shown the whole IGST liability as payable in cash while lakhs of central
    # and state credit sat unusable in the ledger. Nothing about it looked
    # wrong: the liability was right, the credit was right, only the bridge
    # between them was absent.
    #
    # THE POOL IS THE LEDGER, NOT JUST THIS RETURN'S 4(C) (gst-06). §49(4)
    # lets "the amount available in the electronic credit ledger" pay output
    # tax, and that is a running balance: what an earlier return left unspent
    # is still in it. So each head's pool is this return's 4(C) plus the
    # opening balance, and the §49(5) order below runs over the pool unchanged
    # — IGST first, under Rule 88A, whichever return it came from. 4(C)
    # itself is NOT touched: Table 4 declares what THIS return availed, and
    # adding an opening balance to it would put last month's credit on this
    # month's form.
    #
    # NO OPENING BALANCE, NO SET-OFF (POST-A-998). What the ledger held when the
    # period opened is a fact about the portal: where nobody has given it, every
    # figure of Table 6 is left None. It used to be taken as nil.
    if opening_credit is None:
        return
    opening = opening_credit
    result.opening_igst = opening.igst_paise
    result.opening_cgst = opening.cgst_paise
    result.opening_sgst = opening.sgst_paise
    result.opening_cess = opening.cess_paise
    avail_igst = result.itc_net_igst + opening.igst_paise
    avail_cgst = result.itc_net_cgst + opening.cgst_paise
    avail_sgst = result.itc_net_sgst + opening.sgst_paise
    liab_igst = result.liability_igst
    liab_cgst = result.liability_cgst
    liab_sgst = result.liability_sgst

    applied = {h: {"igst": 0, "cgst": 0, "sgst": 0, "cess": 0} for h in ("igst", "cgst", "sgst", "cess")}

    # 1. IGST credit -> IGST liability. §49(5)(a), first limb.
    used = min(avail_igst, liab_igst)
    liab_igst -= used
    avail_igst -= used
    applied["igst"]["igst"] = used

    # 2. IGST credit -> CGST and SGST liability. §49(5)(a) second limb with
    #    Rule 88A ("in any order"; the rule's text gives no proportion, so the
    #    even split is this engine's choice and not the rule's, POST-A-728
    #    (5)). Split as evenly as
    #    the two remaining liabilities allow — the long-standing behaviour —
    #    and then let whatever one head cannot absorb fall to the other. A
    #    half that exceeds one head's liability is not a reason to leave IGST
    #    credit idle while the other head is still payable, and §49A requires
    #    this credit to be exhausted before any CGST or SGST credit is touched.
    #
    #    The halving is pinned from outside this module:
    #    tests/test_filing_demo_gstr3b.py reads this source for
    #    "half_excess = excess_igst_itc // 2", because the Table 6.1 note in
    #    services/filing_demo/gstr3b.py tells a CA the split is whatever the
    #    saved working computed rather than a rule the demo re-derives. Change
    #    the apportionment and that note has to be revisited.
    excess_igst_itc = avail_igst
    half_excess = excess_igst_itc // 2
    from_igst_c = min(liab_cgst, half_excess)
    from_igst_s = min(liab_sgst, excess_igst_itc - half_excess)
    liab_cgst -= from_igst_c
    liab_sgst -= from_igst_s
    avail_igst -= from_igst_c + from_igst_s
    mop_c = min(liab_cgst, avail_igst)
    liab_cgst -= mop_c
    avail_igst -= mop_c
    mop_s = min(liab_sgst, avail_igst)
    liab_sgst -= mop_s
    avail_igst -= mop_s
    applied["igst"]["cgst"] = from_igst_c + mop_c
    applied["igst"]["sgst"] = from_igst_s + mop_s

    # 3. CGST credit -> CGST liability, then IGST liability. §49(5)(b).
    #    Never towards SGST — §49(5)(e).
    used = min(avail_cgst, liab_cgst)
    liab_cgst -= used
    avail_cgst -= used
    applied["cgst"]["cgst"] = used
    used = min(avail_cgst, liab_igst)
    liab_igst -= used
    avail_cgst -= used
    applied["cgst"]["igst"] = used

    # 4. SGST credit -> SGST liability, then IGST liability. §49(5)(c), after
    #    step 3 because of its proviso. Never towards CGST — §49(5)(f).
    used = min(avail_sgst, liab_sgst)
    liab_sgst -= used
    avail_sgst -= used
    applied["sgst"]["sgst"] = used
    used = min(avail_sgst, liab_igst)
    liab_igst -= used
    avail_sgst -= used
    applied["sgst"]["igst"] = used

    result.net_igst = liab_igst
    result.net_cgst = liab_cgst
    result.net_sgst = liab_sgst
    # What each head's pool has left once the four steps have run — the
    # ledger's closing balance, and the next return's opening.
    result.closing_igst = avail_igst
    result.closing_cgst = avail_cgst
    result.closing_sgst = avail_sgst

    # Compensation cess credit is usable only against compensation cess —
    # GST (Compensation to States) Act §11(2), which applies §49 to the cess
    # "as if it were tax", head for head. No cross-utilisation either way.
    pool_cess = result.itc_net_cess + opening.cess_paise
    result.net_cess = max(0, result.liability_cess - pool_cess)
    result.closing_cess = max(0, pool_cess - result.liability_cess)
    applied["cess"]["cess"] = result.liability_cess - result.net_cess
    result.credit_applied = applied



def compute_gstr3b(
    sales: Sequence[SalesTransaction],
    purchases: Sequence[PurchaseTransaction],
    gstr2a_records: Sequence[GSTR2ARecord],
    reversals: Sequence[ITCReversal] = (),
    reclaims: Sequence[ITCReversal] = (),
    have_2b: Optional[bool] = None,
    advances: Optional[AdvanceTaxOnReceipts] = None,
    imports_of_goods: Sequence[ImportOfGoods] = (),
    two_b_by_document: Optional[dict] = None,
    opening_credit: "Optional[CreditBalance]" = None,
    inward_untaxed: Optional[Table5] = None,
    itc_barred: Optional[dict[str, int]] = None,
    from_distributors: "Optional[CreditFromDistributors]" = None,
) -> GSTR3BResult:
    """Compute GSTR-3B figures from transaction data.

    Args:
        sales: Posted sales invoices and credit/debit notes for the period.
        purchases: Posted purchase invoices for the period.
        gstr2a_records: Supplier-filed records from GSTR-2A for the period.
        imports_of_goods: Bills of entry assessed in the period (PUR-18). IGST
            and cess paid at customs — Table 4(A)(1), and credit in its own
            right rather than a subset of any purchase. Defaulted empty so
            every existing caller is unaffected.
        advances: GSTR-1 Table 11's two figures for this period, in paise —
            what GSTR-1 declares on advances, which 3.1(a) has to pay. None,
            the default, is a client with no Table 11 at all, which is most of
            them (Notification 66/2017-CT). See AdvanceTaxOnReceipts.
        opening_credit: What the electronic credit ledger held per head when this
            return's window opened (gst-06) — spent FIRST, with this return's own
            4(C), under the s.49(5) order. None, the default, is NOT KNOWN, and
            then Table 6 is not worked out at all. An empty ledger is an answer
            like any other: `CreditBalance()` (domain/gst/credit_ledger).
        inward_untaxed: Table 5's purchases that bear no GST (POST-A-059).
        from_distributors: Table 4(A)(4), the credit Input Service Distributors sent this registration less what they took back (POST-B-102).
        itc_barred: the credit GSTR-2B marks as not available, per head (`igst`, `cgst`, `sgst`, `cess`), for Table 4(D)(2). Neither of the
            two touches a tax, a credit or the set-off.

    Returns:
        GSTR3BResult with all table values computed in paise.
    """
    result = GSTR3BResult()
    _outward_supplies(result, sales)
    _advances_on_receipts(result, advances)
    _reverse_charge_inward(result, purchases)
    _credit_available(result, purchases, gstr2a_records, have_2b, imports_of_goods, two_b_by_document)
    _credit_from_distributors(result, from_distributors)
    _credit_reversed(result, reversals)
    _credit_reclaimed(result, reclaims)
    _credit_taken_back_past_nil(result)
    _set_off(result, opening_credit)
    result.inward_untaxed = inward_untaxed or Table5()
    for head, paise in (itc_barred or {}).items():
        setattr(result, f"itc_barred_{head}", int(paise))
    return result
