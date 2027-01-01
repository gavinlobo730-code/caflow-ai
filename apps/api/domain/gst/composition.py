"""CMP-08 — the composition dealer's quarterly self-assessed statement.

CGST Act s.10 lets an eligible small taxpayer pay tax as a flat PERCENTAGE of
turnover instead of the ordinary rate-per-line GST this product computes for
every other client, in exchange for giving up input tax credit and outward
inter-State supply (s.10(2)(c)) entirely. Rule 62 requires the statement
quarterly, on FORM GST CMP-08 — a payment challan-cum-statement, not a return
GSTR-1/GSTR-3B build anything: `domain/gst/registrations.FILES_GSTR1_AND_3B`
has excluded `COMPOSITION` since GST-20 for exactly this reason.

THE FOUR LINES ARE THE OFFLINE UTILITY'S OWN SHAPE, not this module's
invention. `docs/compliance/sources/gst-offline-utilities/gstr4-annual/
CMP08Mod.bas.txt` — the GSTR-4 Annual Offline Utility's own VBA, which loads a
filed CMP-08 back onto its worksheet — names the JSON exactly:
`cmpsmry.out_sup` / `in_sup` / `tax_pay` / `intr_pay`, each carrying
`tax_val`/`iamt`/`camt`/`samt`/`csamt`. This module computes the first two and
row 3 is their sum by construction; row 4 (interest) is not computed here —
see the note on `CmpStatement.interest_paise` below.

WHICH RATE APPLIES IS A FACT ABOUT THE DEALER, NEVER DERIVED FROM THE FIGURES.
s.10(1) charges a manufacturer or "any other supplier eligible for
composition" (the trader limb) at one rate; its first proviso charges a
supplier of food or drink for human consumption (not serving alcohol) at a
higher one; s.10(2A) charges a supplier of SERVICES (who cannot use s.10(1) at
all) at a third, capped at the ₹50 lakh turnover Notification 2/2019-Central
Tax introduced. Guessing a manufacturer from a trader would misprice the
turnover by the same amount whichever way the guess falls, so
`migration 420`'s `composition_category` is nullable with no default and this
module REFUSES rather than assumes — the `vendors.msme_status` discipline.

BOTH HALVES OF EACH RATE ARE READ, AND NEITHER IS TAKEN FROM THE OTHER (POST-A-732, POST-A-882, POST-A-997).
The CENTRAL half is Rule 7 of the CGST Rules, as substituted by Notification 50/2020-Central Tax from 1 April 2020, read on
17-12-2026 in `docs/compliance/sources/gst-notifications/cgst-rules-consolidated-to-2022-12-26-part-1.txt` (and no later stored
notification amends it): half per cent of the turnover in the State for a manufacturer, two and a half per cent for a supplier
under paragraph 6(b) of Schedule II (a restaurant), half per cent of the turnover of TAXABLE supplies for any other supplier
under s.10(1) and (2), and three per cent of the turnover of supplies under s.10(2A).

The STATE half is levied under each State's own GST Act and Rules, and until 1 January 2027 this module took it at the central rate for
every State but Maharashtra, whose rule 7 is held, and said so. It is now read in three Government texts that speak for every State, each
stored: the Board's FAQ on GST of 31 March 2017 ("These rates are under one Act, and same rate would be applicable in the other Act also",
with the combined rates), the GST Council's own minutes of 10 November 2017 (paragraph 66(i): "a uniform rate of tax at the rate of 1%" for
manufacturers and traders, no change for restaurants) and its decision of 10 January 2019 ("6% (3% CGST +3% SGST)" for s.10(2A)), all in
`docs/compliance/sources/gst-council/`; and GSTN's own GSTR-4 annual tool, which every State's dealer files with: it sends ONE combined rate and
the value for each outward row (`createOutwardDataJson`) and refuses a row whose two taxes differ ("Central and State/UT tax should be
equal.", `validateInoutsup`). `rate_note` names them on every statement, and says whether the State's own Rules are held besides.

A MANUFACTURER AND ANY OTHER SUPPLIER ARE TWO CATEGORIES, ONE RATE ON TWO BASES (POST-A-742, migration 846). Rule 7 row 1
charges "Manufacturers, other than manufacturers of such goods as may be notified" half per cent "of the turnover in the State";
row 3 charges "Any other supplier eligible for composition levy under sub-sections (1) and (2) of section 10" half per cent "of the
turnover of taxable supplies of goods and services in the State". So `OTHER_SUPPLIER` (a trader, typically) pays nothing on its
exempt supplies, which row 1 of the statement still carries ("including exempt supplies"), and `MANUFACTURER` pays on all of it.
FORM GST CMP-02 and CMP-04 as substituted by Notification 05/2026-Central Tax list them as B(i) and B(iii). Migration 420 held one
value, `MANUFACTURER_TRADER`, for both; it is still read (charged on the whole turnover, as before) and no longer offered, and every
statement for it says to choose (`TRADER_BASE_GAP`).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from domain.money_sentence import rupee_text
from domain.sales.line_tax import compute_line_gst

MANUFACTURER = "manufacturer"          # Rule 7 row 1
OTHER_SUPPLIER = "other_supplier"      # Rule 7 row 3: any other supplier under s.10(1) and (2), a trader typically
RESTAURANT = "restaurant"              # Rule 7 row 2
OTHER_SERVICES = "other_services"      # Rule 7 row 4: s.10(2A)
#: Migration 420's single value for rows 1 and 3. Read, never offered (migration 846).
MANUFACTURER_TRADER = "manufacturer_trader"

#: What a registration screen offers, in Rule 7's own order of rows (1, 3, 2, 4 read as CMP-02's B(i), B(iii), B(ii), C).
OFFERED_CATEGORIES = (MANUFACTURER, OTHER_SUPPLIER, RESTAURANT, OTHER_SERVICES)
#: What a stored row may hold: the four, and the old single value so a row holding it is read and not refused.
COMPOSITION_CATEGORIES = OFFERED_CATEGORIES + (MANUFACTURER_TRADER,)

#: The categories Rule 7 charges on the turnover of TAXABLE supplies only, so exempt supplies bear none.
TAXABLE_SUPPLIES_ONLY = frozenset({OTHER_SUPPLIER})

#: How a screen names each, with its row of Rule 7.
CATEGORY_LABELS = {
    MANUFACTURER: "Manufacturer (Rule 7 row 1: on the whole turnover in the State)",
    OTHER_SUPPLIER: "Any other supplier, such as a trader (row 3: on taxable supplies only)",
    RESTAURANT: "Restaurant, Schedule II para 6(b) (row 2)",
    OTHER_SERVICES: "Under section 10(2A) (row 4)",
    MANUFACTURER_TRADER: "Manufacturer or trader (the old single category: choose one)",
}

#: category -> total rate in basis points (CGST + SGST combined; s.10 always
#: splits a composition levy evenly between the two, there being no IGST limb
#: at all on the OUTWARD side — s.10(2)(c) bars inter-State outward supply
#: outright, so nothing here ever produces an IGST rupee on turnover).
#: Each half is read: Rule 7 for the central one, the module docstring for the State one.
COMPOSITION_RATE_BPS = {
    MANUFACTURER: 100,          # 1%: Rule 7 row 1, half per cent central tax, and half per cent State tax
    OTHER_SUPPLIER: 100,        # 1%: Rule 7 row 3, the same, on taxable supplies only
    MANUFACTURER_TRADER: 100,   # 1%: rows 1 and 3 held as one (migration 420), charged on the whole turnover as before
    RESTAURANT: 500,            # 5%: Rule 7 row 2, two and a half per cent central tax, and the same State tax
    OTHER_SERVICES: 600,        # 6%: Rule 7 row 4 (s.10(2A)), three per cent central tax, and three per cent State tax
}

#: The States whose own rule 7 is held and gives the same half: docs/compliance/sources/state-gst/maharashtra-gst-rules-2017-as-on-2026-07-31.txt.
STATES_OWN_RULE = {"27": "rule 7 of the Maharashtra GST Rules 2017 as on 31 July 2026"}

#: Where the two halves are read. Shown with every statement and on the registration screen.
RATE_NOTE = (
    "Where this rate is read: the central half in Rule 7 of the CGST Rules (from 1 April 2020), half per cent for a manufacturer or a "
    "trader, two and a half per cent for a restaurant, three per cent under section 10(2A). The State half is the same in every State: the "
    "GST Council fixed one rate for the Centre and the States together (1 per cent on 10 November 2017, and 6 per cent as 3 and 3 on "
    "10 January 2019), the Board's FAQ says the rate under one Act applies under the other, and the GST portal's GSTR-4 tool refuses a "
    "return whose State tax is not equal to its central tax."
)
STATE_RULE_NOT_HELD = " This State's own GST Rules are not held here."


def rate_note(gstin: Optional[str]) -> str:
    """Where this registration's rate is read, in words, and whether its State's own Rules are held besides."""
    own = STATES_OWN_RULE.get((gstin or "")[:2])
    return RATE_NOTE + (f" It is also in {own}." if own else STATE_RULE_NOT_HELD if gstin else "")


#: Named on every statement for the manufacturer-or-trader category. See the module docstring.
TRADER_BASE_GAP = (
    "Rule 7 charges a manufacturer on its whole turnover in the State and any other supplier (a trader) on its turnover of "
    "taxable supplies only. This registration still holds the old single category for both, so the levy here is on the whole "
    "turnover: for a trader with exempt sales it is too high by the levy on them. Choose Manufacturer or Any other supplier on "
    "the registration."
)

#: Said on an `OTHER_SUPPLIER` statement whose row 1 carries exempt supplies (Rule 7 row 3).
EXEMPT_NOT_CHARGED = (
    "Row 1 carries {exempt} of exempt supplies, which bear no composition tax: Rule 7 charges any other supplier on its "
    "turnover of taxable supplies only. The tax is worked out on {taxable}."
)

#: s.10(2A)'s own turnover ceiling, "fifty lakh rupees" in the preceding financial year (the CGST Act as consolidated to
#: 28-09-2022, read 17-12-2026). Not enforced here: this module computes what a statement DOES say, not whether the dealer is
#: still eligible to file one, but named so a caller can raise it as a separate warning.
S10_2A_TURNOVER_LIMIT_PAISE = 50_00_000_00


#: FORM GST CMP-08's Table 3 as substituted by Notification 05/2026-Central Tax (para 27, stored, read 18-12-2026), in force from
#: 1 November 2026 by the notification's rule 1(2): row 1 "Outward supplies of Goods (including exempt supplies)", row 1(a)
#: "Outward supplies of Services (including exempt supplies) but (excluding supplies of Services made through an ECO, where the ECO
#: is liable to pay tax under section 9(5)", row 1(b) "Outward supplies of Services made through an ECO, where the ECO is liable to
#: pay tax under section 9(5)", and "Tax payable (1+1(a)+2)"; instruction 3C: composition taxpayers do not discharge tax on 1(b),
#: which still counts in aggregate turnover (POST-A-748).
THREE_OUTWARD_ROWS_FROM = "2026-11-01"

#: What `_cmp08_outward_classified` gives in place of goods or services for a document on which the operator pays the tax: row 1(b).
THROUGH_AN_OPERATOR = "through_an_operator"

#: Said where row 1(b) is nil. The row is read off the invoices (POST-B-094), so a nil is only as good as their marks.
ECO_ROW_NIL = (
    "Row 1(b), services supplied through an e-commerce operator who pays the tax under section 9(5), is nil because no invoice of the quarter "
    "says so. If the client sells through such an operator (a food-delivery or cab app, for example), say it on those invoices.")

#: Said on a statement from 1 November 2026 whose row 1(b) carries something.
OPERATOR_NOT_CHARGED = (
    "{amount} of services were supplied through an e-commerce operator who pays the tax under section 9(5). They are in row 1(b) and bear no "
    "composition tax (instruction 3C of FORM GST CMP-08), and still count in aggregate turnover.")

#: Said on a statement of a quarter whose form has no row 1(b).
OPERATOR_BEFORE_THE_ROW = (
    "Row 1 carries {amount} of services supplied through an e-commerce operator who pays the tax under section 9(5), so composition tax is worked "
    "out on them too. The form took them out of the tax only from 1 November 2026, and nothing we have read says whether composition tax was due "
    "on them before. Decide it, and take them out of row 1 by hand if it is not due.")

UNCLASSIFIED_OUTWARD = (
    "{amount} of outward supplies cannot be told goods or services (no line says so and no HSN or SAC code answers, or the supply "
    "has no lines, such as a bank line declaring GST or the sale of an asset): it is in neither row 1 nor 1(a). Place it by hand.")


@dataclass(frozen=True)
class OutwardRows:
    """CMP-08 Table 3's outward rows from 1 November 2026, by value (POST-A-748). Tax stays on the whole of row 1's figure as before."""
    goods_paise: int
    services_paise: int
    unclassified_paise: int
    gaps: tuple
    through_operator_paise: int = 0


def outward_rows(classified: list) -> OutwardRows:
    """`classified` is [(is_service: True | False | None, or `THROUGH_AN_OPERATOR`, signed taxable value in paise), ...], one per line or
    document."""
    goods = sum(v for kind, v in classified if kind is False)
    services = sum(v for kind, v in classified if kind is True)
    unknown = sum(v for kind, v in classified if kind is None)
    operator = sum(v for kind, v in classified if kind == THROUGH_AN_OPERATOR)
    gaps = [] if operator else [ECO_ROW_NIL]
    if unknown:
        gaps.append(UNCLASSIFIED_OUTWARD.format(amount=rupee_text(unknown)))
    return OutwardRows(goods_paise=goods, services_paise=services, unclassified_paise=unknown, gaps=tuple(gaps),
                       through_operator_paise=operator)


def rate_bps_for(category: Optional[str]) -> tuple[Optional[int], Optional[str]]:
    """The composition rate for a category, or a refusal naming why there is
    none. Never guessed — see the module docstring."""
    if not category:
        return None, ("No composition category is recorded for this "
                       "registration. Record whether it is a manufacturer, "
                       "any other supplier (such as a trader), a restaurant "
                       "or a supplier under section 10(2A) before a CMP-08 "
                       "figure can be computed: Rule 7 charges them at "
                       "different rates or on different turnover.")
    if category not in COMPOSITION_CATEGORIES:
        return None, (f"{category!r} is not a composition category. One of: "
                      f"{', '.join(COMPOSITION_CATEGORIES)}.")
    return COMPOSITION_RATE_BPS[category], None


@dataclass(frozen=True)
class CmpLine:
    """One row of the four — taxable value plus the four tax heads, in
    integer paise. Matches the offline utility's own `tax_val`/`iamt`/`camt`/
    `samt`/`csamt` keys exactly (see the module docstring)."""
    taxable_value_paise: int
    igst_paise: int
    cgst_paise: int
    sgst_paise: int
    cess_paise: int

    @property
    def tax_paise(self) -> int:
        return self.igst_paise + self.cgst_paise + self.sgst_paise + self.cess_paise

    def add(self, other: "CmpLine") -> "CmpLine":
        return CmpLine(
            taxable_value_paise=self.taxable_value_paise + other.taxable_value_paise,
            igst_paise=self.igst_paise + other.igst_paise,
            cgst_paise=self.cgst_paise + other.cgst_paise,
            sgst_paise=self.sgst_paise + other.sgst_paise,
            cess_paise=self.cess_paise + other.cess_paise,
        )


_ZERO_LINE = CmpLine(0, 0, 0, 0, 0)


@dataclass(frozen=True)
class CmpStatement:
    """The four rows CMP-08 files, plus what could not be computed."""
    financial_year: str
    quarter: str
    category: Optional[str]
    rate_bps: Optional[int]
    outward_supplies: CmpLine   # row 1 — s.10 tax on the dealer's own turnover
    inward_rcm_supplies: CmpLine  # row 2 — s.9(3)/(4) RCM, including import of services
    tax_paid: CmpLine          # row 3 — rows 1 + 2, by construction (Rule 7)
    #: row 4. NOT COMPUTED: s.50(1) interest on a CMP-08 paid past its due
    #: date is a function of how late the payment actually was, which this
    #: module has no visibility into (it computes the STATEMENT, not the
    #: payment) — named zero rather than guessed, matching every other
    #: interest-bearing statement in this product that takes the figure from
    #: its caller (`domain/tds/interest.py`'s callers, `late_filing.py`'s).
    interest_paise: int
    gaps: list[str]
    #: The part of row 1's value that bears no composition tax.
    outward_not_charged_paise: int = 0


def compute_cmp08(*, financial_year: str, quarter: str,
                  category: Optional[str],
                  outward_taxable_paise: int,
                  inward_rcm_taxable_paise: int = 0,
                  inward_rcm_igst_paise: int = 0,
                  inward_rcm_cgst_paise: int = 0,
                  inward_rcm_sgst_paise: int = 0,
                  inward_rcm_cess_paise: int = 0,
                  interest_paise: int = 0,
                  outward_exempt_paise: int = 0,
                  outward_operator_pays_paise: int = 0,
                  operator_row_on_the_form: bool = False) -> CmpStatement:
    """The quarterly statement for one composition registration.

    `outward_taxable_paise` IS THE WHOLE OF THE DEALER'S TURNOVER FOR THE
    QUARTER, taxable and exempt alike ("Outward supplies (including exempt
    supplies)" is the offline utility's own row 1 label) — s.10 charges the
    percentage on aggregate turnover, not on a taxable slice of it, which is
    the one thing that most tells a composition statement apart from an
    ordinary GSTR-3B. It is ALWAYS intra-State by construction (s.10(2)(c)
    bars inter-State outward supply outright — a composition dealer who makes
    one has left the scheme, which this module does not detect), so
    `compute_line_gst` is called with `is_interstate=False` unconditionally.

    `outward_exempt_paise` is the part of that turnover that is exempt
    (nil-rated, exempt and non-GST, as `outward_turnover` reads them). Row 1
    carries it either way; for `OTHER_SUPPLIER` it bears no tax (Rule 7 row 3,
    "turnover of taxable supplies"), so the levy is on the rest and the
    statement says so. For every other category it changes nothing.

    `outward_operator_pays_paise` is the part an e-commerce operator pays the
    tax on (CGST s.9(5)). From 1 November 2026 the form has a row for it and
    takes no composition tax on it (`operator_row_on_the_form`, instruction
    3C); before that the levy is on the whole of row 1 and the statement names
    the point.

    The inward reverse-charge figures are the CALLER's — already summed and
    already split by head — because which of those bills are inter-State is a
    fact about each bill's own place of supply, a service-layer question this
    domain module has no database handle to answer (the same reason
    `resolve_tds` takes its FY-aggregate figures from its caller rather than
    reading the ledger itself).
    """
    rate_bps, gap = rate_bps_for(category)
    gaps = [gap] if gap else []
    if category == MANUFACTURER_TRADER:
        gaps.append(TRADER_BASE_GAP)

    base = outward_taxable_paise
    if category in TAXABLE_SUPPLIES_ONLY and outward_exempt_paise:
        base = outward_taxable_paise - outward_exempt_paise
        gaps.append(EXEMPT_NOT_CHARGED.format(exempt=rupee_text(outward_exempt_paise),
                                              taxable=rupee_text(base)))
    if outward_operator_pays_paise and operator_row_on_the_form:
        base -= outward_operator_pays_paise
        gaps.append(OPERATOR_NOT_CHARGED.format(amount=rupee_text(outward_operator_pays_paise)))
    elif outward_operator_pays_paise:
        gaps.append(OPERATOR_BEFORE_THE_ROW.format(amount=rupee_text(outward_operator_pays_paise)))

    if rate_bps is None:
        outward = CmpLine(outward_taxable_paise, 0, 0, 0, 0)
    else:
        cgst, sgst, igst = compute_line_gst(base, rate_bps, is_interstate=False)
        outward = CmpLine(outward_taxable_paise, igst, cgst, sgst, 0)

    inward = CmpLine(
        taxable_value_paise=inward_rcm_taxable_paise,
        igst_paise=inward_rcm_igst_paise,
        cgst_paise=inward_rcm_cgst_paise,
        sgst_paise=inward_rcm_sgst_paise,
        cess_paise=inward_rcm_cess_paise,
    )

    return CmpStatement(
        financial_year=financial_year,
        quarter=quarter,
        category=category,
        rate_bps=rate_bps,
        outward_supplies=outward,
        inward_rcm_supplies=inward,
        tax_paid=outward.add(inward),
        interest_paise=interest_paise,
        gaps=gaps,
        outward_not_charged_paise=outward_taxable_paise - base,
    )
