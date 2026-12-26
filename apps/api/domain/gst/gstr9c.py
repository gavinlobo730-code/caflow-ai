"""GSTR-9C — the audited-books reconciliation statement (GST-25, part 4).

CGST Act s.44 with Rule 80(3): a registered person whose turnover crosses the
notified threshold reconciles the annual return (GSTR-9) against its own
AUDITED FINANCIAL STATEMENTS and files FORM GSTR-9C. GSTR-9 (GST-10) is
already built; this is the reconciliation on top of it.

WHY THIS MODULE COMPUTES SO LITTLE, ON PURPOSE
    Almost every figure GSTR-9C asks for is a fact ONLY the audited financial
    statements and the CA's own working papers carry — an unbilled-revenue
    movement, a SEZ-to-DTA adjustment, a foreign-exchange reconciling item —
    which this product's books do not model as distinguishable figures at
    all. So, the same posture `domain/gst/gstr8.py` takes for GSTR-8 Table 3:
    this module does not derive Tables 5, 7, 12A-12C, 14 or 16 from anything.
    It reads what a CA records (`gstr9c_reconciliations` and its two child
    tables, migration 423), computes the handful of figures that are a PLAIN
    SUM or a PLAIN SUBTRACTION of already-known numbers, and reads the
    "declared" side of every comparison from the GSTR-9 this product already
    built (`domain/gst/gstr9_builder.py`) rather than a second, independent
    read of the filed returns.

WHAT IS DERIVED, AND WHY EACH ONE IS SAFE
    - Table 9's own total payable, and Table 11's own total: a RATE-WISE ARRAY
      SUMMED WITH ITS OWN TAIL ROWS (interest/late fee/penalty/other) — the
      offline utility's VBA has no cross-table arithmetic anywhere (confirmed
      by a full grep of all five source files for "Sum"/"foot"/"must equal" —
      there is none), but a table's own total being the sum of its own rows
      is not an assumption about a SIGN, it is the definition of "total."
    - Table 12D ("ITC availed as per audited financial statements/books") is
      12A + 12B − 12C — the addition the row's OWN LABEL states (A+B−C is
      recorded in the offline utility's own row order, not invented here),
      carried with a caveat rather than treated as `[P]`-graded, since the
      exact formula is not literally present as VBA arithmetic (the workbook
      reads a cell value, which may itself be an Excel formula this
      extraction cannot see).
    - Table 12F / 14T / 9's "un-reconciled" rows: a PLAIN SUBTRACTION of two
      already-resolved figures (declared minus audited, or payable minus
      paid) — safe once both sides are known, which is a different claim
      from summing 5B-5O with an unconfirmed sign per line (5P, 7E — see
      below).

    - Table 5P ("turnover after adjustments") and Table 7E (its taxable-
      turnover twin), since 26-12-2026 (POST-A-853). FORM GSTR-9C as CBIC
      serves it, stored on 19-12-2026, prints a sign against every row of
      Table 5 (`TABLE5_SIGNS`) and gives 7E as "(A-B-C-D)", "(A-B-C-D-D1)"
      from Notification 13/2025-Central Tax, so both are plain sums once 5A
      is recorded. A row left blank adds nothing and is NAMED: the form lets
      5B to 5N be left unfilled and any adjustment go in 5O instead ("shall
      have an option to not fill this table"). A figure the CA typed for 5P
      or 7E still stands, and a difference from the working is said.

WHAT IS DELIBERATELY NEVER DERIVED, AND REFUSED RATHER THAN GUESSED
    - Table 14's per-expense-head figures: this product's chart of accounts
      classifies for Schedule III captions, not Table 14's expense heads
      (the form prints fifteen, Purchases to Capital goods, and "any other
      expense"), so nothing here maps a purchase bill or a ledger account
      onto "Power & Fuel" versus "Other Misc. Expenses." `expense_totals`
      sums only what a CA has typed — a safe sum of CA-entered numbers, never
      a classification this module invents.
    - Multi-GSTIN apportionment of PAN-level audited turnover: GST-20 already
      established that one client may hold several GSTINs, and the audited
      financial statements are prepared at the PAN level. No statutory
      formula apportions the one figure across several registrations' 5A —
      it is a CA judgement every time, named as a gap rather than split by an
      invented "reasonable basis."

THE TWO BINDINGS TO THE DECLARED SIDE, AND HOW FAR EACH IS READ
    - `itc_claim_paise` (Table 12E, "ITC claimed per Annual Return") reads
      GSTR-9's Table 7J ("Net ITC available for utilisation"), the row the
      form's own instruction names: "Net ITC available for utilization as
      declared in Table 7J of Annual Return (GSTR9) shall be declared here"
      (GSTR-9C instructions, CGST Rules Part B as consolidated to 18-05-2021),
      and GSTN's FAQ of 04-12-2025 for FY 2024-25 ("12E auto-populated from 7J
      of 9"). Read on 30-11-2026. Until then it read Table 6O ("Total ITC
      availed") as an [S]-graded guess and served 7J beside it for comparison,
      reading 7J's taxable-value column, which the builder leaves at zero, so
      the comparison was always nil. 6O is now the figure served beside it.
    - `declared_tax_paid_paise` (Table 9Q) reads GSTR-9's Table 9 row `9a`
      ("Tax payable"), because the form's instruction for 9Q says "The amount
      payable as declared in Table 9 of the Annual Return (GSTR9) shall be
      declared here. It should also contain any differential tax paid on
      Table 10 or 11" (same consolidation, read 30-11-2026). It read `9d`
      ("Paid in cash") until then, which left out tax paid through credit and
      made every 9P-to-9Q comparison show a false difference. The differential
      tax paid is GSTR-9's Table 14, the CA's own figure, and is added where
      it was stated (POST-A-853).
    Neither binding changes the underlying GSTR-9 figures; both are pinned
    exactly by tests so a future correction is a one-line diff. Both
    instructions are in the FORM GSTR-9C stored on 19-12-2026, where they
    were read again on 24-12-2026 (POST-A-732); the sentence a person is
    shown quotes that copy and no longer names the 2021 consolidation.

THE ONE THING THIS MODULE MUST NEVER DO: DECIDE ELIGIBILITY
    `THRESHOLD_TABLE` is reference data for display only, following exactly
    the posture `services/filing_demo/gstr9.py` already takes for the same
    figures — a CA reads it, this module never places a client in a band.
    CGST §2(6) aggregate turnover is PAN-level and all-India (migration 401),
    so no figure derivable from one registration's own returns could decide
    it safely, and getting eligibility wrong either direction is a mis-filed
    return, not a rounding.

    THE THRESHOLDS AND SELF-CERTIFICATION FROM FY 2020-21 ARE READ (18-12-2026):
    rule 80(3) and (3A) as consolidated to 26-12-2022, with Notification
    15/2025-CT for the two-crore exemption. `VERIFIED` stayed False until
    24-12-2026 because the signs of GSTR-9C's Table 5 and 7 adjustment rows
    were not in any stored text; they are read now (see above), so it is True
    and the screen no longer says the thresholds beside it are unchecked. What
    is still not read is named where it is used: the form's own direction for
    9R, 12F and 14T, and the fee for integrated tax. The self-certification reading is
    corroborated directly from the offline utility's own VBA — its
    `PARTB_RESTRICTED_FY` list omits `isauditor` and the whole Part B/Part V
    signature block from the JSON for exactly FY 2020-21 through 2024-25 —
    but the same workbook's FY list does not extend to FY 2025-26 onward
    either, and this module treats that as the workbook's own list being
    unmaintained rather than as evidence CA/CMA certification is returning
    (see the module's own test file for both readings).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Optional

from domain.money_sentence import rupee_text

if TYPE_CHECKING:
    from domain.gst.late_filing import LateFee

VERIFIED = True

#: Reference only; never used to place a client in a band. CGST §2(6) aggregate turnover, PAN-level and all-India, is
#: the figure that actually decides this. THE FIRST ROW IS READ (POST-A-630): Notification 15/2025-Central Tax of
#: 17-09-2025 (docs/compliance/sources/gst-notifications/15-2025-central-tax.txt), under the first proviso to §44(1),
#: exempts an aggregate turnover "up to two crore rupees" from filing the annual return "for the financial year
#: 2024-25 onwards", so the band stands from that year. THE ₹5 CRORE LINE IS READ TOO (18-12-2026, POST-A-732): rule
#: 80(3) as substituted by Notification 30/2021-CT (cgst-rules-consolidated-to-2022-12-26-part-1.txt) asks a person
#: "whose aggregate turnover during a financial year exceeds five crore rupees" to furnish "a self-certified
#: reconciliation statement ... in FORM GSTR-9C", and Circular 246/03/2025-GST restates it as the rule from
#: 01-08-2021 (before then: audited and certified above two crore rupees).
THRESHOLD_TABLE = (
    {"up_to_paise": 2_00_00_000_00, "gstr9_required": False, "gstr9c_required": False,
     "label": "Up to ₹2 crore — exempt from GSTR-9 from FY 2024-25 onwards (Notification 15/2025-CT), no GSTR-9C"},
    {"up_to_paise": 5_00_00_000_00, "gstr9_required": True, "gstr9c_required": False,
     "label": "Above ₹2 crore up to ₹5 crore — GSTR-9 mandatory, no GSTR-9C"},
    {"up_to_paise": None, "gstr9_required": True, "gstr9c_required": True,
     "label": "Above ₹5 crore — GSTR-9 and GSTR-9C, self-certified (rule 80(3))"},
)

#: Read 18-12-2026 (POST-A-732): rule 80(3A) applies "the said self-certified
#: reconciliation statement" to the financial year 2020-2021, and rule 80(3)
#: as substituted by Notification 30/2021-CT asks for a self-certified one for
#: every later year; the offline utility's VBA agrees (see the module
#: docstring). Circular 246/03/2025-GST says the same.
SELF_CERTIFICATION_FROM_FY = "2020-21"

#: Read from the form's instruction for 12E — see the module docstring's
#: "two bindings" section. Table 7, row 7J.
ITC_CLAIM_BINDING_ROW = "7J"          # "Net ITC available for utilisation" — Table 12E
#: Served beside it for comparison: Table 6, row 6O.
ITC_CLAIM_COMPARISON_ROW = "6O"       # "Total ITC availed"
#: Read in the stored form's instruction for 9Q — see the module docstring's "two bindings" section.
DECLARED_TAX_PAID_BINDING_ROW = "9a"  # "Tax payable" — the form's instruction for 9Q

GAP_5P_NOT_RECORDED = (
    "Turnover after adjustments (5P) cannot be worked out until the turnover in "
    "the audited accounts (5A) is recorded, so the un-reconciled turnover (5R) "
    "cannot be computed. On FORM GSTR-9C it is 5A plus 5B, 5C, 5D, 5F and 5J, less 5E, 5G, 5H, 5I, "
    "5K and 5L, with 5M, 5N and 5O taken by the sign entered.")
GAP_7E_NOT_RECORDED = (
    "Taxable turnover after adjustments (7E) cannot be worked out until 5P has "
    "a figure, so the un-reconciled taxable turnover (7G) cannot be computed. "
    "On FORM GSTR-9C it is 7A less 7B, 7C and 7D, and "
    "from FY 2024-25 less 7D1 too (Notification 13/2025-Central Tax).")
#: FORM GSTR-9C's instructions, read 24-12-2026 (POST-A-732): 5Q "may be derived from Sr. No. 5N, 10 and 11 of Annual
#: Return (GSTR 9)" and 7F is "Taxable turnover as declared in Table (4N – 4G) + (10-11) of the Annual Return (GSTR9)",
#: "(4N – 4G- 4G1)" from Notification 13/2025-Central Tax. Until then 7F read 4N alone, which left the client's own
#: reverse-charge inward supplies in its taxable turnover.
#: Tables 10 and 11 joined both on 26-12-2026 (POST-A-853).
GAP_DECLARED_TURNOVER_BINDING = (
    "The turnover declared in the Annual Return is read from GSTR-9 as the form's instructions say: 5Q is Table 5N, and 7F is Table 4N less 4G, each with "
    "Table 10 added and Table 11 taken off (this year's supplies declared or reduced in the next year's returns).")
GAP_NEXT_YEAR_NOT_COMPLETE = "GSTR-9 Tables 10 and 11 are not complete, so 5Q and 7F are not either. "
GAP_4G1_NOT_MODELLED = (
    "From FY 2024-25 the form also takes GSTR-9's 4G1 off 7F (Notification 13/2025-Central Tax). That row, the supplies an e-commerce operator pays the "
    "tax on, is not worked out here.")

#: The sign FORM GSTR-9C prints against each adjustment row of Table 5 (the stored copy of the form, read 24-12-2026):
#: +1 is "(+)", -1 is "(-)". 5M, 5N and 5O are "(+/-)" on the form and are taken with the sign the CA enters. 5G, turnover
#: from April to June 2017 "(-)", belongs to FY 2017-18 alone and is not recorded here.
TABLE5_SIGNS: tuple[tuple[str, str, int], ...] = (
    ("unbilled_revenue_begin_paise", "5B", +1),
    ("unadjusted_advances_end_paise", "5C", +1),
    ("deemed_supply_paise", "5D", +1),
    ("credit_notes_issued_post_fy_paise", "5E", -1),
    ("trade_discount_not_permissible_paise", "5F", +1),
    ("unbilled_revenue_end_paise", "5H", -1),
    ("unadjusted_advances_begin_paise", "5I", -1),
    ("credit_notes_in_fs_not_permissible_paise", "5J", +1),
    ("sez_dta_adjustment_paise", "5K", -1),
    ("composition_period_turnover_paise", "5L", -1),
    ("section_15_adjustment_paise", "5M", +1),
    ("forex_adjustment_paise", "5N", +1),
    ("other_turnover_adjustment_paise", "5O", +1),
)
GAP_ECOMMERCE_ROW = (
    "This financial year's schema (FY 2024-25 onward) adds an e-commerce "
    "operator row to Tables 7, 9 and 11 (CGST s.9(5)) that this product "
    "cannot compute: nothing here marks a supply as made through an "
    "e-commerce operator, the same gap already named for GSTR-3B Table "
    "3.1.1. Record it directly on the portal's own form.")
GAP_TABLE_14_NOT_BUILT = (
    "Table 14's per-expense-head ITC reconciliation has no auto-fill: this "
    "product's chart of accounts classifies for Schedule III captions, not "
    "Table 14's expense heads. Record each expense head "
    "directly; only the totals of what is recorded are summed here.")
GAP_MULTI_GSTIN_APPORTIONMENT = (
    "This client holds more than one GST registration. The audited "
    "financial statements are prepared at the PAN level, and no statutory "
    "formula apportions Table 5A's turnover across several GSTINs — record "
    "this registration's own share directly.")
GAP_ITC_CLAIM_BINDING = (
    f"ITC claimed per Annual Return (12E) is read from GSTR-9 Table "
    f"{ITC_CLAIM_BINDING_ROW} (\"Net ITC available for utilisation\"), as the "
    f"form's instruction for 12E says; Table {ITC_CLAIM_COMPARISON_ROW} "
    f"(\"Total ITC availed\") is served alongside for comparison. The "
    f"instruction: \"Net ITC available for utilization as declared in Table 7J "
    f"of Annual Return (GSTR9) shall be declared here.\"")
GAP_DECLARED_PAID_BINDING = (
    f"The amount payable as declared in the Annual Return (9Q) is read from "
    f"GSTR-9 Table 9 row {DECLARED_TAX_PAID_BINDING_ROW} (\"Tax payable\"), as "
    f"the form's instruction for 9Q says, with the differential tax paid on "
    f"Tables 10 and 11 added where it is stated in Table 14.")


@dataclass(frozen=True)
class RateWiseLine:
    """One row of Table 9, Table 11 or Part V's rate-wise array."""
    table_ref: str   # "9" | "11" | "partv"
    rate_description: str
    taxable_value_paise: int
    igst_paise: int
    cgst_paise: int
    sgst_paise: int
    cess_paise: int

    @property
    def tax_paise(self) -> int:
        return self.igst_paise + self.cgst_paise + self.sgst_paise + self.cess_paise


@dataclass(frozen=True)
class ExpenseLine:
    """One row of Table 14's expense-head array."""
    expense_head: str
    value_paise: int
    total_itc_paise: int
    eligible_itc_availed_paise: int


@dataclass(frozen=True)
class Reconciliation:
    """The CA-recorded figures — one `gstr9c_reconciliations` row."""
    financial_year: str
    act_name: Optional[str]
    # Table 5
    turnover_per_audited_fs_paise: Optional[int]           # 5A
    unbilled_revenue_begin_paise: Optional[int]             # 5B
    unadjusted_advances_end_paise: Optional[int]             # 5C
    deemed_supply_paise: Optional[int]                       # 5D
    credit_notes_issued_post_fy_paise: Optional[int]         # 5E
    trade_discount_not_permissible_paise: Optional[int]      # 5F
    unbilled_revenue_end_paise: Optional[int]                # 5H
    unadjusted_advances_begin_paise: Optional[int]            # 5I
    credit_notes_in_fs_not_permissible_paise: Optional[int]  # 5J
    sez_dta_adjustment_paise: Optional[int]                  # 5K
    composition_period_turnover_paise: Optional[int]         # 5L
    section_15_adjustment_paise: Optional[int]               # 5M
    forex_adjustment_paise: Optional[int]                    # 5N
    other_turnover_adjustment_paise: Optional[int]           # 5O
    turnover_after_adjustments_paise: Optional[int]          # 5P — CA-typed
    turnover_reasons: list[str]
    # Table 7
    exempt_nil_nongst_turnover_paise: Optional[int]          # 7B
    zero_rated_no_tax_turnover_paise: Optional[int]          # 7C
    reverse_charge_turnover_paise: Optional[int]             # 7D
    ecommerce_9_5_turnover_paise: Optional[int]               # 7D(ecom)
    taxable_turnover_after_adjustments_paise: Optional[int]  # 7E — CA-typed
    taxable_turnover_reasons: list[str]
    # Table 12
    itc_per_audited_fs_paise: Optional[int]                        # 12A
    itc_booked_earlier_fy_claimed_this_fy_paise: Optional[int]     # 12B
    itc_booked_this_fy_claimed_later_fy_paise: Optional[int]       # 12C
    itc_reasons: list[str]
    # Table 16
    unreconciled_itc_tax_igst_paise: Optional[int]
    unreconciled_itc_tax_cgst_paise: Optional[int]
    unreconciled_itc_tax_sgst_paise: Optional[int]
    unreconciled_itc_tax_cess_paise: Optional[int]
    unreconciled_itc_interest_paise: Optional[int]
    unreconciled_itc_penalty_paise: Optional[int]
    itc_reasons_16: list[str]


@dataclass(frozen=True)
class Table5:
    audited_turnover_paise: Optional[int]      # 5A
    #: Whichever of 5B-5O the CA has recorded so far, each with the sign the form prints (`TABLE5_SIGNS`), or None where nothing at all is recorded.
    adjustments_total_paise: Optional[int]
    turnover_after_adjustments_paise: Optional[int]  # 5P: the CA's own figure where one is typed, else the working's
    declared_turnover_paise: int                # 5Q, from GSTR-9's 5N with Tables 10 and 11
    unreconciled_paise: Optional[int]           # 5R = 5Q - 5P as the form prints it, only if 5P is known
    #: 5P as 5A and the recorded rows give it, by the form's signs. None until 5A is recorded.
    worked_paise: Optional[int] = None


@dataclass(frozen=True)
class Table7:
    taxable_turnover_after_adjustments_paise: Optional[int]  # 7E: the CA's own figure where one is typed, else the working's
    declared_taxable_turnover_paise: int         # 7F, GSTR-9's 4N less 4G, with Tables 10 and 11
    unreconciled_paise: Optional[int]            # 7G = 7F - 7E as the form prints it
    #: 7E as 7A (5P) and the recorded rows give it. None until 5P has a figure.
    worked_paise: Optional[int] = None


@dataclass(frozen=True)
class Table9:
    lines: list[RateWiseLine]
    total_payable_paise: dict[str, int]         # summed igst/cgst/sgst/cess + taxable
    declared: dict[str, int]                    # GSTR-9's own 9a-9d, txval each
    declared_tax_paid_paise: int                # [S]-graded binding — see docstring


@dataclass(frozen=True)
class Table11:
    lines: list[RateWiseLine]
    total_paise: dict[str, int]


@dataclass(frozen=True)
class Table12:
    itc_per_audited_fs_paise: Optional[int]     # 12A
    booked_earlier_claimed_this_fy_paise: Optional[int]  # 12B
    booked_this_fy_claimed_later_fy_paise: Optional[int]  # 12C
    audited_adjusted_paise: Optional[int]       # 12D = 12A + 12B - 12C
    itc_claim_paise: int                        # 12E, [S]-graded binding
    itc_claim_alternate_paise: int              # Table 7J, for comparison
    unreconciled_paise: Optional[int]           # 12F = 12D - 12E


@dataclass(frozen=True)
class Table14:
    lines: list[ExpenseLine]
    total_value_paise: int
    total_itc_paise: int
    total_eligible_itc_availed_paise: int       # 14R
    itc_claim_paise: int                        # 14S, same binding as 12E
    unreconciled_paise: int                     # 14T = 14R - 14S


@dataclass(frozen=True)
class Table16:
    tax_igst_paise: Optional[int]
    tax_cgst_paise: Optional[int]
    tax_sgst_paise: Optional[int]
    tax_cess_paise: Optional[int]
    interest_paise: Optional[int]
    penalty_paise: Optional[int]


@dataclass(frozen=True)
class PartV:
    lines: list[RateWiseLine]
    total_paise: dict[str, int]


@dataclass(frozen=True)
class Gstr9cStatement:
    financial_year: str
    gstin: str
    table5: Table5
    table7: Table7
    table9: Table9
    table11: Table11
    table12: Table12
    table14: Table14
    table16: Table16
    part_v: PartV
    gaps: list[str]



# ── Table 17 — "Late fee payable and paid" (POST-A-600) ───────────────────────────────────────────────────────────────────────
#
# Inserted after Part V by Notification 13/2025-Central Tax (17-09-2025), read from its official copy (stored at
# docs/compliance/sources/gst-notifications/13-2025-central-tax.txt): three rows, A Integrated Tax, B Central Tax and C State
# Tax/UT Tax, each with a Payable and a Paid column, and the instruction "Late fee will be payable as per section 47(2)."
#
# THE PAYABLE COLUMN IS THE ANNUAL-RETURN FEE, SPLIT BY ACT. `domain/gst/late_filing.late_fee(return_type="gstr9", ...)` is the
# one place the s.47(2) fee is worked out (Notification 7/2023's bands, Circular 246/03/2025-GST para 3.3 on a 9C furnished
# after the GSTR-9, Notification 08/2025's waiver), and every figure there is the COMBINED one, the central figure doubled for
# the State mirror. So row B is half and row C is half; nothing here re-derives a rate.
#
# ROW A IS NOT WORKED OUT. Section 47(2) is charged under the CGST Act and under each State's Act; whether a fee is charged for
# integrated tax is a reading this product does not hold, so the row is left for the CA with the reason, never shown as nil.
#
# THE PAID COLUMN IS THE CA'S, row by row (migration 837). NULL is "not recorded", never a nil payment.

TABLE17_SOURCE = ("Notification 13/2025-Central Tax (17-09-2025): FORM GSTR-9C Table 17, \"Late fee payable and paid\", "
                  "and its instruction that the fee is payable as per section 47(2).")

GAP_TABLE17_IGST_NOT_WORKED_OUT = (
    "Table 17A (integrated tax) is not worked out: section 47(2) is charged under the CGST Act and under each State's Act, "
    "and the IGST Act applies the CGST Act's provisions on returns \"other than late fee\" (section 20(viii)), so no fee is "
    "worked out here for integrated tax. Record what the portal shows."
)
GAP_TABLE17_GSTR9_NOT_FURNISHED = (
    "Table 17's payable fee is not worked out: the GSTR-9 for this registration and year is not recorded as furnished, so "
    "the fee is still running and has no figure yet."
)


@dataclass(frozen=True)
class Table17Row:
    code: str                       # "A", "B" or "C", the form's own row letters
    head: str
    payable_paise: Optional[int]    # None: not worked out (the reason is in Table17.gaps)
    paid_paise: Optional[int]       # None: not recorded by the CA


@dataclass(frozen=True)
class Table17:
    rows: list[Table17Row]
    days_late: Optional[int]
    notes: list[str]
    gaps: list[str]
    source: str = TABLE17_SOURCE


def annual_fee_turnover(this_fy_paise: Optional[int], preceding_fy_paise: Optional[int] = None) -> tuple[Optional[int], Optional[str]]:
    """The aggregate turnover to hand the s.47(2) fee: the turnover of the year the return is FOR.

    Notification 7/2023-Central Tax waives the fee "in respect of the return to be furnished under section 44 ... for the
    financial year 2022-23 onwards" and bands it by "an aggregate turnover of up to five crore rupees in the relevant
    financial year" (read 24-12-2026, POST-A-732). The only financial year the notification speaks of is the return's own,
    so that year's turnover sets the band. Until then this was treated as unread: a band was used only where this year and
    the preceding one fell in the same one, and otherwise the lowest band was assumed with a warning, which understated the
    fee for a client that had grown past a band. The preceding year's figure is no longer asked; where this year's is not
    recorded the fee takes the lowest band and its own sentence says so.
    """
    return this_fy_paise, None


def table17(*, fee: "LateFee | dict | None", paid_igst_paise: Optional[int], paid_cgst_paise: Optional[int],
            paid_sgst_paise: Optional[int], extra_gaps: Optional[list[str]] = None) -> Table17:
    """GSTR-9C Table 17 from the annual-return fee (a `late_filing.LateFee`, a refusal dict, or None where the GSTR-9 is not
    furnished) and the CA's recorded payments. CGST Act s.47(2); Notification 13/2025-Central Tax for the table."""
    gaps: list[str] = [GAP_TABLE17_IGST_NOT_WORKED_OUT, *(extra_gaps or [])]
    notes: list[str] = []
    central: Optional[int] = None
    state: Optional[int] = None
    days: Optional[int] = None
    if fee is None:
        gaps.append(GAP_TABLE17_GSTR9_NOT_FURNISHED)
    elif isinstance(fee, dict):
        days = fee.get("days")
        gaps.append(str(fee.get("reason") or "The annual-return fee for this year is not held."))
        notes.extend(str(n) for n in (fee.get("notes") or []))
    else:
        combined = int(fee.fee_paise)
        days = int(fee.days)
        # Half under each Act. The combined figure is the central one doubled, so it is even wherever no State-turnover cap
        # cut it; where one did, the odd paisa sits with the central row and the two still add up to the combined fee.
        state = combined // 2
        central = combined - state
        notes.extend(str(n) for n in (fee.caveats or ()))
    rows = [
        Table17Row(code="A", head="Integrated Tax", payable_paise=None, paid_paise=paid_igst_paise),
        Table17Row(code="B", head="Central Tax", payable_paise=central, paid_paise=paid_cgst_paise),
        Table17Row(code="C", head="State Tax/UT Tax", payable_paise=state, paid_paise=paid_sgst_paise),
    ]
    return Table17(rows=rows, days_late=days, notes=notes, gaps=gaps)


def _rate_wise_total(lines: list[RateWiseLine]) -> dict[str, int]:
    total = {"taxable_value_paise": 0, "igst_paise": 0, "cgst_paise": 0,
             "sgst_paise": 0, "cess_paise": 0}
    for line in lines:
        total["taxable_value_paise"] += line.taxable_value_paise
        total["igst_paise"] += line.igst_paise
        total["cgst_paise"] += line.cgst_paise
        total["sgst_paise"] += line.sgst_paise
        total["cess_paise"] += line.cess_paise
    return total


def _row(tables: dict, table_no: str, code: str) -> dict:
    for row in tables.get(table_no) or []:
        if row.get("code") == code:
            return row
    return {}


#: Table 7's rows, taken off 7A. 7D1 is Notification 13/2025-Central Tax's, from FY 2024-25.
TABLE7_ROWS: tuple[tuple[str, str], ...] = (("exempt_nil_nongst_turnover_paise", "7B"), ("zero_rated_no_tax_turnover_paise", "7C"),
                                            ("reverse_charge_turnover_paise", "7D"))
_SEVEN_D1 = ("ecommerce_9_5_turnover_paise", "7D1")


def _settled(row: str, typed: Optional[int], worked: Optional[int], blank_rows: list[str], gaps: list[str]) -> Optional[int]:
    """The figure a total row carries: the CA's where one is typed, else the working's, saying what the working rests on."""
    if typed is not None:
        if worked is not None and worked != typed:
            gaps.append(f"{row} is entered as {rupee_text(typed)}, and the rows above it come to {rupee_text(worked)} by the form's signs. The entered figure "
                        f"is used. Clear it to use the working.")
        return typed
    if worked is not None and blank_rows:
        gaps.append(f"{row} is worked out from the rows entered. {', '.join(blank_rows)} {'is' if len(blank_rows) == 1 else 'are'} blank and add nothing"
                    + (": the form lets 5B to 5N be left out and any adjustment go in 5O." if row == "5P" else "."))
    return worked


def compute_gstr9c(*, financial_year: str, gstin: str,
                   reconciliation: Reconciliation,
                   rate_wise_lines: list[RateWiseLine],
                   expense_lines: list[ExpenseLine],
                   gstr9_tables: dict,
                   multi_gstin_client: bool = False,
                   is_ecommerce_year: bool = False) -> Gstr9cStatement:
    """The reconciliation statement for one registration, one financial year.

    `gstr9_tables` is `GSTR9.as_dict()["tables"]` (or `gstr9_service.build()`'s
    own `"tables"` key) for the SAME financial_year/gstin — the declared side
    of every comparison below is read from it, never re-derived.

    `multi_gstin_client` names GAP_MULTI_GSTIN_APPORTIONMENT when the client
    holds more than one registration (GST-20) — the caller resolves this from
    `client_gst_registration_service.listing`, not this module, which has no
    database handle.

    `is_ecommerce_year` gates GAP_ECOMMERCE_ROW — true from FY 2024-25 onward
    per the offline utility's own schema fork (`rev_sup_ecom`/`oth_ecom`).
    """
    gaps: list[str] = []
    if multi_gstin_client:
        gaps.append(GAP_MULTI_GSTIN_APPORTIONMENT)
    if is_ecommerce_year:
        gaps.append(GAP_ECOMMERCE_ROW)
    gaps.append(GAP_DECLARED_TURNOVER_BINDING)
    incomplete = _row(gstr9_tables, "10", "10").get("note")
    if incomplete:
        gaps.append(GAP_NEXT_YEAR_NOT_COMPLETE + incomplete)
    if is_ecommerce_year:
        gaps.append(GAP_4G1_NOT_MODELLED)
    gaps.append(GAP_ITC_CLAIM_BINDING)
    gaps.append(GAP_DECLARED_PAID_BINDING)
    gaps.append(GAP_TABLE_14_NOT_BUILT)

    r = reconciliation

    # ── Table 5 ──────────────────────────────────────────────────────────
    recorded = [(sign, getattr(r, name)) for name, _row_code, sign in TABLE5_SIGNS if getattr(r, name) is not None]
    adjustments_total = sum(sign * amount for sign, amount in recorded) if recorded else None
    next_year = (int(_row(gstr9_tables, "10", "10").get("txval_paise") or 0)
                 - int(_row(gstr9_tables, "10", "11").get("txval_paise") or 0))
    declared_turnover = int(_row(gstr9_tables, "5", "5N").get("txval_paise") or 0) + next_year
    five_p_worked = (None if r.turnover_per_audited_fs_paise is None
                     else r.turnover_per_audited_fs_paise + (adjustments_total or 0))
    five_p = _settled("5P", r.turnover_after_adjustments_paise, five_p_worked,
                      [code for name, code, _sign in TABLE5_SIGNS if getattr(r, name) is None], gaps)
    # The form prints 5R as "Un-Reconciled turnover (Q - P)": the return less the books. It was P - Q here until 24-12-2026.
    table5_unrec = None if five_p is None else declared_turnover - five_p
    if five_p is None:
        gaps.append(GAP_5P_NOT_RECORDED)
    table5 = Table5(
        audited_turnover_paise=r.turnover_per_audited_fs_paise,
        adjustments_total_paise=adjustments_total,
        turnover_after_adjustments_paise=five_p,
        declared_turnover_paise=declared_turnover,
        unreconciled_paise=table5_unrec,
        worked_paise=five_p_worked,
    )

    # ── Table 7 ──────────────────────────────────────────────────────────
    declared_taxable_turnover = (int(_row(gstr9_tables, "4", "4N").get("txval_paise") or 0)
                                 - int(_row(gstr9_tables, "4", "4G").get("txval_paise") or 0) + next_year)
    # 7A is "Annual turnover after adjustments (from 5P above)".
    off = [*TABLE7_ROWS, *([_SEVEN_D1] if is_ecommerce_year else [])]
    seven_e_worked = None if five_p is None else five_p - sum(getattr(r, name) or 0 for name, _code in off)
    seven_e = _settled("7E", r.taxable_turnover_after_adjustments_paise, seven_e_worked, [code for name, code in off if getattr(r, name) is None], gaps)
    # The form prints 7G as "Unreconciled taxable turnover (F-E)". It was E - F here until 24-12-2026.
    table7_unrec = None if seven_e is None else declared_taxable_turnover - seven_e
    if seven_e is None:
        gaps.append(GAP_7E_NOT_RECORDED)
    table7 = Table7(
        taxable_turnover_after_adjustments_paise=seven_e,
        declared_taxable_turnover_paise=declared_taxable_turnover,
        unreconciled_paise=table7_unrec,
        worked_paise=seven_e_worked,
    )

    # ── Table 9 ──────────────────────────────────────────────────────────
    table9_lines = [l for l in rate_wise_lines if l.table_ref == "9"]
    table9_total = _rate_wise_total(table9_lines)
    declared_9 = {row.get("code"): int(row.get("txval_paise") or 0)
                 for row in (gstr9_tables.get("9") or [])}
    differential = _row(gstr9_tables, "14", "14 (paid)")
    declared_paid = (int(_row(gstr9_tables, "9", DECLARED_TAX_PAID_BINDING_ROW).get("txval_paise") or 0)
                     + sum(int(differential.get(k) or 0) for k in ("igst_paise", "cgst_paise", "sgst_paise", "cess_paise")))
    table9 = Table9(lines=table9_lines, total_payable_paise=table9_total,
                    declared=declared_9, declared_tax_paid_paise=declared_paid)

    # ── Table 11 ─────────────────────────────────────────────────────────
    table11_lines = [l for l in rate_wise_lines if l.table_ref == "11"]
    table11 = Table11(lines=table11_lines, total_paise=_rate_wise_total(table11_lines))

    # ── Table 12 ─────────────────────────────────────────────────────────
    # 12D = 12A + 12B - 12C, and ALL THREE are required together: a formula
    # with one leg missing is not a smaller formula, it is an unanswered one.
    if None in (r.itc_per_audited_fs_paise, r.itc_booked_earlier_fy_claimed_this_fy_paise,
               r.itc_booked_this_fy_claimed_later_fy_paise):
        audited_adjusted = None
    else:
        audited_adjusted = (r.itc_per_audited_fs_paise
                            + r.itc_booked_earlier_fy_claimed_this_fy_paise
                            - r.itc_booked_this_fy_claimed_later_fy_paise)
    heads = ("igst_paise", "cgst_paise", "sgst_paise", "cess_paise")
    itc_claim = sum(int(_row(gstr9_tables, "7", ITC_CLAIM_BINDING_ROW).get(k) or 0)
                    for k in heads)
    itc_claim_alt = sum(int(_row(gstr9_tables, "6", ITC_CLAIM_COMPARISON_ROW).get(k) or 0)
                        for k in heads)
    table12_unrec = (None if audited_adjusted is None else audited_adjusted - itc_claim)
    table12 = Table12(
        itc_per_audited_fs_paise=r.itc_per_audited_fs_paise,
        booked_earlier_claimed_this_fy_paise=r.itc_booked_earlier_fy_claimed_this_fy_paise,
        booked_this_fy_claimed_later_fy_paise=r.itc_booked_this_fy_claimed_later_fy_paise,
        audited_adjusted_paise=audited_adjusted,
        itc_claim_paise=itc_claim,
        itc_claim_alternate_paise=itc_claim_alt,
        unreconciled_paise=table12_unrec,
    )

    # ── Table 14 ─────────────────────────────────────────────────────────
    total_value = sum(l.value_paise for l in expense_lines)
    total_itc = sum(l.total_itc_paise for l in expense_lines)
    total_eligible = sum(l.eligible_itc_availed_paise for l in expense_lines)
    table14 = Table14(
        lines=expense_lines, total_value_paise=total_value,
        total_itc_paise=total_itc, total_eligible_itc_availed_paise=total_eligible,
        itc_claim_paise=itc_claim, unreconciled_paise=total_eligible - itc_claim,
    )

    # ── Table 16 ─────────────────────────────────────────────────────────
    table16 = Table16(
        tax_igst_paise=r.unreconciled_itc_tax_igst_paise,
        tax_cgst_paise=r.unreconciled_itc_tax_cgst_paise,
        tax_sgst_paise=r.unreconciled_itc_tax_sgst_paise,
        tax_cess_paise=r.unreconciled_itc_tax_cess_paise,
        interest_paise=r.unreconciled_itc_interest_paise,
        penalty_paise=r.unreconciled_itc_penalty_paise,
    )

    # ── Part V ───────────────────────────────────────────────────────────
    partv_lines = [l for l in rate_wise_lines if l.table_ref == "partv"]
    part_v = PartV(lines=partv_lines, total_paise=_rate_wise_total(partv_lines))

    return Gstr9cStatement(
        financial_year=financial_year, gstin=gstin,
        table5=table5, table7=table7, table9=table9, table11=table11,
        table12=table12, table14=table14, table16=table16, part_v=part_v,
        gaps=gaps,
    )
