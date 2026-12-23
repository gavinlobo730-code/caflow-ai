"""CGST Rule 37A — the supplier did not file their GSTR-3B, so the credit goes back.

WHY THIS IS NOT RULE 37 (GST-28, second half)
    Rule 37 is about what the RECIPIENT did: the consideration went unpaid for
    180 days, so the credit is reversed. `domain/gst/itc_reversal.py` is that
    rule and `services/itc_reversal_service.py` reports it.

    Rule 37A is about what the SUPPLIER did. Inserted by Notification
    26/2022-Central Tax (26-12-2022): where a supplier has furnished the
    details of an invoice in GSTR-1 but has NOT furnished the return in FORM
    GSTR-3B for that period by the **30th of September** following the end of
    the financial year in which the credit was availed, the recipient shall
    reverse that credit on or before the **30th of November** following the
    end of that financial year — and where it is not reversed, it is payable
    with interest under s.50.

    The two rules share a reason code in `itc_reversal_register` and a box on
    GSTR-3B (Table 4(B)(2), reclaimable), and they are otherwise unrelated:
    one is measured from the bill's own date, the other from a financial year;
    one the client can fix by paying, the other only the supplier can fix.

THE ONE FACT NO FILE CARRIES, WHICH A CA RECORDS AND THE PRODUCT WILL NOT GUESS
    Whether the supplier furnished their GSTR-3B. GSTR-2B is generated FROM
    filed GSTR-1s, so a document appearing in it proves the GSTR-1 and says
    nothing about the 3B — `domain/gst/gstr2b.py` parses the whole envelope
    and there is no such field in it. GSTR-2A's `cfs` carries a counter-party
    filing status; this product reconciles against 2B, which is what
    s.16(2)(aa) makes decisive.

    So a CA looks on the portal and records what they found, for a supplier
    and a month (POST-B-100, the owner's decision of 1-12-2026; migration 873,
    `supplier_return_checks`). A month nobody has checked stays unknown: no
    credit is reported as reversible on it. Guessing "filed" would leave a
    reversal undone with s.50 interest running; guessing "not filed" would
    reverse credit the client is entitled to.

WHAT IS NARROWED, AND HOW
    The population is NOT every bill. Rule 37A reaches a supply whose invoice
    the supplier DID declare in GSTR-1 — that is its opening words — so the
    bills at risk are exactly the ones the GSTR-2B reconciliation MATCHED. A
    bill missing from 2B is a different problem entirely (s.16(2)(aa): the
    credit is not available at all), and reporting it here would tell the CA
    to chase the wrong thing.

GRADING. The rule's text, both dates and the re-availment limb are read: the CGST Rules as consolidated, Rule 37A
(`docs/compliance/sources/gst-notifications/`, part-1.txt lines 1606 to 1620), with Notification 12/2024-Central Tax adding ", as
amended in FORM GSTR-1A if any," after "FORM GSTR-1" (readings of 15-12-2026, POST-C-060). Each is pinned by a test.

THE INTEREST (POST-A-726 (10))
    The proviso: where the credit "is not reversed ... on or before the 30th day of November ..., such amount shall be payable by the
    said person along with interest thereon under section 50". So a reversal made by 30 November carries no interest. When the
    reversal is late the rule does not state the day interest runs from; the GST Council's Law Committee recorded the intent, "the
    interest liability arises only if reversal is done after that" (agenda of the 48th meeting, Volume 1, para 3.2(iv), approved in
    the minutes, para 8.6.6). That is persuasive, not a notification or a circular, and it is named on the report. The figure is
    section 50(1)'s 18% from 1 December, the reasoning `late_filing.interest_on_rule_37_reversal` gives for Rule 37: the credit was
    validly availed, and section 50(3) charges credit wrongly availed AND utilised.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Mapping, Optional

from domain.gst.late_filing import interest_on_rule_37a_unreversed

#: Notification 26/2022-CT. The supplier's own deadline: file the GSTR-3B for
#: the period by 30 September following the end of the FY in which the
#: recipient availed the credit.
SUPPLIER_DEADLINE_MONTH_DAY = (9, 30)
#: And the recipient's: reverse by 30 November following the end of that FY.
RECIPIENT_DEADLINE_MONTH_DAY = (11, 30)

RULE = "CGST Rule 37A (Notification 26/2022-Central Tax, 26-12-2022)"

#: Said once, here, so no screen paraphrases the one thing the product cannot
#: answer.
SUPPLIER_FILING_NOT_HELD = (
    "Whether a supplier furnished their GSTR-3B cannot be read from any file: "
    "GSTR-2B is generated FROM filed GSTR-1s, so a document appearing in it "
    "proves the GSTR-1 and says nothing about the 3B. Check each supplier on "
    "the portal (Search Taxpayer, then Returns filed) and record what you find "
    "here, month by month. A month nobody has recorded is not known, and it is "
    "never counted as filed or as not filed."
)

#: What a recorded month does and does not say (POST-B-100). The rule turns on 30 September; the record holds no filing date.
RECORDED_AS_FILED_IS_NOT_WHEN = (
    "A month recorded as filed says the return is filed, not the day it was. Where the supplier filed after 30 September, the rule "
    "still asks for the reversal by 30 November, and lets the credit be taken again in a return for a tax period after that."
)

#: The other half of the rule, which is why a reversal here is RECLAIMABLE and
#: sits in GSTR-3B Table 4(B)(2) rather than 4(B)(1).
RE_AVAILMENT = (
    "Where the supplier subsequently furnishes the GSTR-3B for that period, "
    "the credit may be re-availed. That is why a Rule 37A reversal is "
    "RECLAIMABLE — GSTR-3B Table 4(B)(2), released into 4(D)(1) when it comes "
    "back — and not an absolute reversal under 4(B)(1)."
)

#: How the interest each supplier's row shows is worked out, and on what authority (POST-A-726 (10)).
INTEREST_FROM_1_DECEMBER = (
    "Where the credit is not reversed by 30 November, the rule makes it \"payable by the said person along with interest thereon "
    "under section 50\"; a reversal made by 30 November carries none. The rule does not state the day interest runs from. The "
    "figure shown for each supplier once 30 November has passed is section 50(1) at 18% a year (Notification 13/2017-Central "
    "Tax) from 1 December to the date of this report, as the GST Council's Law Committee recorded the intent: \"the interest "
    "liability arises only if reversal is done after that\" (agenda of the 48th meeting, para 3.2(iv), approved in the minutes, "
    "para 8.6.6). That is persuasive, not a notification or a circular. The figure is owed only if the supplier did not file and "
    "the credit is still not reversed."
)


#: The report posts nothing. `services/itc_reversal_entry_service` prepares the journal for the months recorded as not filed, the CA
#: checks it and posts it, and it is registered with ground `rule_37a` (POST-B-101).
POSTS_NOTHING = (
    "This report posts nothing. For a supplier recorded as not having filed, "
    "the reversal can be prepared from here; the CA checks the journal and "
    "posts it, and it goes into the ITC reversal register with ground 'rule_37a'."
)

_HEADS = ("igst", "cgst", "sgst", "cess")


def _fy_end_year(financial_year: str) -> int:
    """'2025-26' -> 2026. The year the FY ENDS in, which both dates hang off."""
    parts = str(financial_year or "").split("-")
    if len(parts) != 2 or len(parts[0]) != 4 or not parts[0].isdigit():
        raise ValueError(
            f"Financial year {financial_year!r} is not in the '2025-26' form.")
    return int(parts[0]) + 1


def supplier_deadline(financial_year: str) -> date:
    """30 September following the end of the FY the credit was availed in."""
    return date(_fy_end_year(financial_year), *SUPPLIER_DEADLINE_MONTH_DAY)


def recipient_deadline(financial_year: str) -> date:
    """30 November following the end of that same FY.

    NOT "sixty days after the supplier's date" and not "the FY's own 30
    November". Both are easy misreadings and both are wrong by a year or by
    two months: the FY in which the credit was AVAILED ends on 31 March, so
    for FY 2025-26 the supplier's date is 30 September 2026 and the
    recipient's is 30 November 2026.
    """
    return date(_fy_end_year(financial_year), *RECIPIENT_DEADLINE_MONTH_DAY)


@dataclass(frozen=True)
class SupplierExposure:
    """One supplier's credit at risk under this rule, for one financial year."""
    vendor_id: Optional[str]
    vendor_name: str
    vendor_gstin: Optional[str]
    bill_count: int
    igst_paise: int
    cgst_paise: int
    sgst_paise: int
    cess_paise: int
    #: Section 50(1) from 1 December to the report's date, once 30 November has passed; None before (INTEREST_FROM_1_DECEMBER).
    interest_if_unreversed_paise: Optional[int] = None
    #: One entry for each month of the year the supplier's documents are in, with what the CA recorded of its GSTR-3B.
    months: tuple = ()
    #: Per head: the credit of the months recorded as not filed, less what the register already carries for this supplier and year.
    to_reverse: tuple = (0, 0, 0, 0)
    reversed_paise: int = 0

    @property
    def total_paise(self) -> int:
        return (self.igst_paise + self.cgst_paise + self.sgst_paise
                + self.cess_paise)

    @property
    def at_risk_paise(self) -> int:
        """The credit of every month NOT recorded as filed, unknown ones included."""
        return sum(m["total_paise"] for m in self.months if m["gstr3b_filed"] is not True)

    @property
    def filed(self) -> Optional[bool]:
        """False when any month is recorded as not filed, True when every month is recorded as filed, None otherwise."""
        said = [m["gstr3b_filed"] for m in self.months]
        if False in said:
            return False
        return True if said and all(s is True for s in said) else None

    def as_dict(self) -> dict:
        return {
            "vendor_id": self.vendor_id,
            "vendor_name": self.vendor_name,
            "vendor_gstin": self.vendor_gstin,
            "bill_count": self.bill_count,
            "igst_paise": self.igst_paise,
            "cgst_paise": self.cgst_paise,
            "sgst_paise": self.sgst_paise,
            "cess_paise": self.cess_paise,
            "total_paise": self.total_paise,
            "interest_if_unreversed_paise": self.interest_if_unreversed_paise,
            "months": [dict(m) for m in self.months],
            "at_risk_paise": self.at_risk_paise,
            "to_reverse": {**{f"{h}_paise": v for h, v in zip(_HEADS, self.to_reverse, strict=True)}, "total_paise": sum(self.to_reverse)},
            "reversed_paise": self.reversed_paise,
            # What a CA RECORDED, never a verdict of the product's: None while any month of theirs is unknown and none is "not filed".
            "supplier_filed_gstr3b": self.filed,
        }


@dataclass
class Rule37AReport:
    financial_year: str
    as_of: str
    rule: str = RULE
    supplier_deadline: str = ""
    recipient_deadline: str = ""
    #: True once the supplier's own date has passed — which is when the
    #: recipient has something to check rather than something to do.
    supplier_deadline_passed: bool = False
    #: True once the recipient's date has passed. An unreversed credit is then
    #: payable with s.50 interest.
    recipient_deadline_passed: bool = False
    suppliers: list = field(default_factory=list)
    totals: dict = field(default_factory=dict)
    gaps: list = field(default_factory=list)
    caveats: list = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "financial_year": self.financial_year,
            "as_of": self.as_of,
            "rule": self.rule,
            "supplier_deadline": self.supplier_deadline,
            "recipient_deadline": self.recipient_deadline,
            "supplier_deadline_passed": self.supplier_deadline_passed,
            "recipient_deadline_passed": self.recipient_deadline_passed,
            "suppliers": [s.as_dict() if isinstance(s, SupplierExposure) else s
                          for s in self.suppliers],
            "totals": dict(self.totals),
            "gaps": list(self.gaps),
            "caveats": list(self.caveats),
            # CA REVIEW REQUIRED — this reports. It posts nothing and files
            # nothing.
            "ca_review_required": True,
        }


def _months_of(months: dict, gstin: Optional[str], filings: Mapping) -> tuple:
    """The supplier's months in time order, each with its credit and what was recorded of its GSTR-3B."""
    out = []
    for period in sorted(months, key=lambda p: (p[2:], p[:2])):
        m = months[period]
        said = filings.get((gstin or "", period)) or {}
        out.append({
            "return_period": period, "bill_count": m["bill_count"],
            **{f"{h}_paise": m[h] for h in _HEADS}, "total_paise": sum(m[h] for h in _HEADS),
            "gstr3b_filed": said.get("gstr3b_filed"), "checked_on": said.get("checked_on")})
    return tuple(out)


def build(*, financial_year: str, as_of: date, matched_bills: list,
          vendors: Optional[dict] = None, filings: Optional[Mapping] = None,
          reversed_by_supplier: Optional[Mapping] = None) -> Rule37AReport:
    """The credit at risk under Rule 37A, by supplier, for one financial year.

    `matched_bills` are the bills the GSTR-2B reconciliation MATCHED — the
    population the rule's own opening words describe, because it reaches a
    supply whose invoice the supplier DID declare in GSTR-1. A bill missing
    from 2B is a s.16(2)(aa) problem and belongs in the reconciliation, not
    here.

    `filings` is `{(supplier GSTIN, MMYYYY): {"gstr3b_filed": bool, "checked_on": day}}`, what the CA recorded, and
    `reversed_by_supplier` `{supplier GSTIN: {head: paise}}`, what the register already carries for this year.
    """
    filings, already = filings or {}, reversed_by_supplier or {}
    out = Rule37AReport(financial_year=financial_year, as_of=as_of.isoformat())
    sup = supplier_deadline(financial_year)
    rec = recipient_deadline(financial_year)
    out.supplier_deadline = sup.isoformat()
    out.recipient_deadline = rec.isoformat()
    out.supplier_deadline_passed = as_of > sup
    out.recipient_deadline_passed = as_of > rec
    out.caveats = [SUPPLIER_FILING_NOT_HELD, RECORDED_AS_FILED_IS_NOT_WHEN, RE_AVAILMENT, INTEREST_FROM_1_DECEMBER,
                   POSTS_NOTHING]

    by_vendor: dict = {}
    for b in matched_bills or []:
        vid = b.get("vendor_id")
        key = str(vid) if vid else ""
        acc = by_vendor.setdefault(key, {
            "vendor_id": vid, "bill_count": 0, "months": {},
            "igst": 0, "cgst": 0, "sgst": 0, "cess": 0})
        month = acc["months"].setdefault(str(b.get("return_period") or ""),
                                         {"bill_count": 0, "igst": 0, "cgst": 0, "sgst": 0, "cess": 0})
        for held in (acc, month):
            held["bill_count"] += 1
            for h in _HEADS:
                held[h] += int(b.get(f"{h}_paise") or 0)

    names = vendors or {}
    rows: list = []
    for key, acc in by_vendor.items():
        v = names.get(key) or {}
        months = _months_of(acc["months"], v.get("gstin"), filings)
        done = already.get(v.get("gstin") or "") or {}
        reversed_paise = sum(int(done.get(f"{h}_paise") or 0) for h in _HEADS)
        to_reverse = tuple(max(0, sum(m[f"{h}_paise"] for m in months if m["gstr3b_filed"] is False) - int(done.get(f"{h}_paise") or 0))
                           for h in _HEADS)
        unreversed = max(0, sum(m["total_paise"] for m in months if m["gstr3b_filed"] is not True) - reversed_paise)
        rows.append(SupplierExposure(
            vendor_id=acc["vendor_id"],
            vendor_name=str(v.get("name") or acc["vendor_id"] or "—"),
            vendor_gstin=v.get("gstin"),
            bill_count=acc["bill_count"],
            igst_paise=acc["igst"], cgst_paise=acc["cgst"],
            sgst_paise=acc["sgst"], cess_paise=acc["cess"], months=months, to_reverse=to_reverse, reversed_paise=reversed_paise,
            interest_if_unreversed_paise=(
                interest_on_rule_37a_unreversed(credit_paise=unreversed, deadline=rec, to_date=as_of).interest_paise
                if out.recipient_deadline_passed else None)))
        if not v.get("gstin"):
            out.gaps.append(
                f"{rows[-1].vendor_name}: no GSTIN recorded, so the supplier's "
                f"return filing cannot be looked up on the portal.")

    # Largest exposure first: that is the supplier worth checking without
    # scrolling.
    rows.sort(key=lambda r: (-r.at_risk_paise, r.vendor_name))
    out.suppliers = rows
    out.totals = {
        "igst_paise": sum(r.igst_paise for r in rows),
        "cgst_paise": sum(r.cgst_paise for r in rows),
        "sgst_paise": sum(r.sgst_paise for r in rows),
        "cess_paise": sum(r.cess_paise for r in rows),
        "total_paise": sum(r.total_paise for r in rows),
        "at_risk_paise": sum(r.at_risk_paise for r in rows),
        "to_reverse_paise": sum(sum(r.to_reverse) for r in rows),
        "not_checked_months": sum(1 for r in rows for m in r.months if m["gstr3b_filed"] is None),
        "interest_if_unreversed_paise": (sum(r.interest_if_unreversed_paise or 0 for r in rows)
                                         if out.recipient_deadline_passed else None),
        "supplier_count": len(rows),
        "bill_count": sum(r.bill_count for r in rows),
    }
    if not rows:
        out.gaps.append(
            "No purchase bill for this year has been matched to a GSTR-2B, so "
            "there is nothing Rule 37A reaches. Run the GSTR-2B reconciliation "
            "first — the rule applies to a supply whose invoice the supplier "
            "DID declare in GSTR-1.")
    return out
