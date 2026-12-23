"""GSTR-1 Table 13: the documents a client issued that are not its invoices and notes, and what the build says about the rest (POST-A-415).

THE FORM, READ
    Table 13 is headed "Documents issued during the tax period" and lists twelve natures (FORM GSTR-1 as CBIC serves it, stored in
    `docs/compliance/sources/gst-notifications/`). It carries no instruction of its own, and the portal's manual and the offline tool say only how
    to type a range. So what decides is the form's own words, and they are plain for these eight:

      * 2, "Invoices for inward supply from unregistered person": the invoice s.31(3)(f) makes a reverse-charge recipient issue where "the
        supplier ... is not registered";
      * 7, "Payment Voucher": s.31(3)(g);
      * 6 and 8, "Receipt Voucher" and "Refund Voucher": s.31(3)(d) and (e), the two documents an advance from a customer carries
        (`advance_vouchers`, POST-A-770);
      * 9, 10 and 11, delivery challans "for job work", "for supply on approval" and "in case of liquid gas": Rule 55(1)(b), s.31(7) and
        Rule 55(1)(a), which are three of the reasons a challan here is issued for;
      * 12, a challan "in case other than by way of supply (excluding at S no. 9 to 11)": Rule 55(1)(c).

WHAT THE FORM LEAVES OPEN, AND WHO IT IS SHOWN TO
    A Rule 55(4) challan (the tax invoice follows delivery) and a Rule 55(5) one (goods sent in lots) are issued FOR a supply, so row 12's own words
    leave them out and rows 9 to 11 name other reasons. No row names them. They are not put in one: they are counted, with their reasons, and
    the CA is asked. Nor is a challan that was cancelled with no record of having gone out: `delivery_challans.issued_at` (migration 585) says when
    one did, and an older one may have none.

WHAT IS NOT HELD
    The product issues no revised invoice, so it has no numbers of them to declare. The sentence says that.

IT IS NOT A GAP, AND THAT IS A DECISION
    `payload_gaps` is read by three things that mean something specific by it: the screen's "validated" status (a return with any gap is saved as
    a draft), the GSTR-3B tie-out (which lists every withheld gap as a document held out of the GSTR-1 that explains a difference in taxable value)
    and the red "not declared" count. A sentence that is true of EVERY return would make every return a draft for ever, and a challan carries no
    taxable value to explain a difference in. So this is its own field on the result, `table_13_coverage`.

AN UNKNOWN IS NEVER A COUNT
    A read that failed is `read: False` with `count: None` and a sentence saying so, never `count: 0`: "none were issued" and "we could not look" are
    different facts and the second is the one a CA has to act on.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Mapping, Optional, Sequence

from . import advance_vouchers as av
from . import delivery_challan as dc
from . import rcm_documents as rd
from .document_series import IssuedDocument

#: Which of the form's challan rows names each reason, in the form's own words. A reason with no entry is one no row names.
CHALLAN_NATURE: dict[str, str] = {
    dc.REASON_JOB_WORK: "Delivery Challan for job work",
    dc.REASON_ON_APPROVAL: "Delivery Challan for supply on approval",
    dc.REASON_LIQUID_GAS: "Delivery Challan in case of liquid gas",
    dc.REASON_NOT_A_SUPPLY: "Delivery Challan in case other than by way of supply (excluding at S no. 9 to 11)",
}

VOUCHER_NATURE: dict[str, str] = {
    rd.KIND_SELF_INVOICE: "Invoices for inward supply from unregistered person",
    av.KIND_RECEIPT: "Receipt Voucher",
    rd.KIND_PAYMENT_VOUCHER: "Payment Voucher",
    av.KIND_REFUND: "Refund Voucher",
}

#: Every nature this module gives a home, whatever the period holds: "looked for" is a statement about the build and not about the books.
NATURES = tuple(CHALLAN_NATURE.values()) + tuple(VOUCHER_NATURE.values())


@dataclass(frozen=True)
class Challan:
    """One delivery challan of the window that is not a draft."""
    number: str
    reason: str
    is_cancelled: bool = False
    #: False only for a cancelled challan with no stored moment of issue: whether its goods ever left is not known.
    went_out: bool = True


@dataclass(frozen=True)
class Voucher:
    """One self-invoice, payment voucher, receipt voucher or refund voucher of the window (s.31(3)(d) to (g))."""
    number: str
    kind: str
    #: A receipt voucher or refund voucher whose receipt was reversed: the number was used and no payment stands behind it.
    is_cancelled: bool = False


@dataclass(frozen=True)
class OtherDocuments:
    """What the books hold beside the invoices and notes. None is a read that failed, which is not an empty list."""
    challans: Optional[Sequence[Challan]] = ()
    vouchers: Optional[Sequence[Voucher]] = ()

    def by_nature(self) -> dict[str, list[IssuedDocument]]:
        """The documents one of the form's rows names, for `document_series.ranges_for`."""
        out: dict[str, list[IssuedDocument]] = {}
        for c in self.challans or ():
            nature = CHALLAN_NATURE.get(c.reason)
            if nature and c.went_out:
                out.setdefault(nature, []).append(IssuedDocument(number=c.number, is_cancelled=c.is_cancelled))
        for v in self.vouchers or ():
            nature = VOUCHER_NATURE.get(v.kind)
            if nature:
                out.setdefault(nature, []).append(IssuedDocument(number=v.number, is_cancelled=v.is_cancelled))
        return out


def not_read(all_natures: Sequence[str], declared: Iterable[str]) -> list[str]:
    """The natures the form lists that the builder does not declare, in the form's own order."""
    done = set(declared)
    return [n for n in all_natures if n not in done]


def natures_note(all_natures: Sequence[str], declared: Iterable[str]) -> str:
    """One sentence about the whole table: the natures looked for, the natures not, and why there is no number for those."""
    done = set(declared)
    carried = [n for n in all_natures if n in done]
    left = not_read(all_natures, done)
    if not left:
        return ""
    n = len(left)
    return (
        "This build looks for " + str(len(carried)) + " "
        + ("nature" if len(carried) == 1 else "natures") + " of document for "
        "Table 13: " + "; ".join(carried) + ". It does not look for the other "
        + str(n) + " " + ("nature" if n == 1 else "natures") + " the form lists: "
        + "; ".join(left) + ". The product issues "
        + ("no such document" if n == 1 else "none of them") + ", so it holds no numbers for "
        + ("it" if n == 1 else "them") + ". Any this client issued in the period "
        + ("is" if n == 1 else "are") + " not in this return and "
        + ("is" if n == 1 else "are") + " for the CA to add on the portal."
    )


#: Said when the challans could not be read, so a missing count is not a nil.
CHALLANS_NOT_READ = (
    "The delivery challans issued in this period could not be read, so whether "
    "any of them is missing from Table 13 is not known."
)

#: Said when the read worked and found none: a genuine zero is a reading.
NO_CHALLANS = "The books record no delivery challan issued in this period. Drafts are not counted."

VOUCHERS_NOT_READ = (
    "The self-invoices and vouchers issued in this period could not be read, so whether "
    "any of them is missing from Table 13 is not known."
)

NO_VOUCHERS = "The books record no self-invoice, payment voucher, receipt voucher or refund voucher issued in this period."


def _label(reason: str) -> str:
    return dc.REASON_LABELS.get(reason, reason)


def by_reason(counts: Mapping[str, int]) -> list[dict]:
    """The counts as rows in the order `delivery_challan.REASONS` fixes, then any reason outside it, each with the reason's own words."""
    rows = [{"reason": r, "label": _label(r), "count": int(counts[r])}
            for r in dc.REASONS if int(counts.get(r, 0)) > 0]
    rows += [{"reason": r, "label": _label(r), "count": int(n)}
             for r, n in sorted(counts.items()) if r not in dc.REASONS and int(n) > 0]
    return rows


def _count(items: Iterable[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    for i in items:
        out[i] = out.get(i, 0) + 1
    return out


def _challans(n: int, verb: tuple[str, str]) -> str:
    return f"1 delivery challan {verb[0]}" if n == 1 else f"{n} delivery challans {verb[1]}"


def challans_block(challans: Optional[Sequence[Challan]]) -> dict:
    """The answer about the delivery challans of the window: which are in the table, which no row names, and which cannot be told."""
    if challans is None:
        return {"read": False, "count": None, "by_reason": [], "not_declared": None, "needs_answer": True, "note": CHALLANS_NOT_READ}
    placed = [c for c in challans if c.went_out and c.reason in CHALLAN_NATURE]
    unnamed = [c for c in challans if c.went_out and c.reason not in CHALLAN_NATURE]
    untold = [c for c in challans if not c.went_out]
    parts: list[str] = []
    if placed:
        natures = _count(CHALLAN_NATURE[c.reason] for c in placed)
        parts.append(_challans(len(placed), ("issued in this period is", "issued in this period are")) + " in Table 13: "
                     + "; ".join(f"{natures[n]} under \"{n}\"" for n in CHALLAN_NATURE.values() if natures.get(n)) + ".")
        gone = sum(1 for c in placed if c.is_cancelled)
        if gone:
            parts.append(f"{gone} of them {'was' if gone == 1 else 'were'} cancelled after going out and {'is' if gone == 1 else 'are'} "
                         "in the table's cancelled count.")
    if unnamed:
        parts.append(_challans(len(unnamed), ("issued in this period is", "issued in this period are")) + " not in Table 13: "
                     + "; ".join(f"{r['count']} for {r['label']}" for r in by_reason(_count(c.reason for c in unnamed)))
                     + ". The form's four challan rows are for job work, supply on approval, liquid gas and movement other than by way of supply, "
                       "and none of them names this. Which row it goes in, if any, is for the CA to settle against the form.")
    if not placed and not unnamed:
        parts.append(NO_CHALLANS)
    if untold:
        n = len(untold)
        parts.append(f"{n} cancelled {'challan has' if n == 1 else 'challans have'} no record of having gone out and "
                     f"{'is' if n == 1 else 'are'} not counted.")
    counted = placed + unnamed
    return {
        "read": True,
        "count": len(counted),
        "by_reason": by_reason(_count(c.reason for c in counted)),
        "not_declared": len(unnamed),
        "needs_answer": bool(unnamed),
        "note": " ".join(parts),
    }


def vouchers_block(vouchers: Optional[Sequence[Voucher]]) -> dict:
    """The same for the two documents a reverse-charge purchase owes and the two an advance from a customer carries."""
    if vouchers is None:
        return {"read": False, "count": None, "needs_answer": True, "note": VOUCHERS_NOT_READ}
    counts = _count(v.kind for v in vouchers)
    words = {rd.KIND_SELF_INVOICE: ("self-invoice", "self-invoices"), rd.KIND_PAYMENT_VOUCHER: ("payment voucher", "payment vouchers"),
             av.KIND_RECEIPT: ("receipt voucher", "receipt vouchers"), av.KIND_REFUND: ("refund voucher", "refund vouchers")}
    said = [f"{counts[k]} {words[k][0] if counts[k] == 1 else words[k][1]} under \"{VOUCHER_NATURE[k]}\"" for k in VOUCHER_NATURE if counts.get(k)]
    total = sum(counts.get(k, 0) for k in VOUCHER_NATURE)
    note = f"Also in Table 13: {', '.join(said[:-1]) + ' and ' + said[-1] if len(said) > 1 else said[0]}." if said else NO_VOUCHERS
    gone = sum(1 for v in vouchers if v.is_cancelled)
    if gone:
        note += (f" {gone} {'voucher belongs to a receipt that was' if gone == 1 else 'vouchers belong to receipts that were'} reversed and "
                 f"{'is' if gone == 1 else 'are'} in the table's cancelled count.")
    return {"read": True, "count": total, "needs_answer": False, "note": note}


#: Neither document records which of several GST registrations it was issued under.
NAMES_NO_REGISTRATION = ("Delivery challans and payment vouchers do not record a GST registration, so they are declared in the return of the "
                         "client's main registration only.")


def coverage(all_natures: Sequence[str], declared: Iterable[str], documents: OtherDocuments, *, several_registrations: bool = False) -> dict:
    """The whole answer the result carries as `table_13_coverage`."""
    done = set(declared)
    note = natures_note(all_natures, done)
    if several_registrations:
        note = f"{note} {NAMES_NO_REGISTRATION}".strip()
    return {
        "declared_natures": [n for n in all_natures if n in done],
        "not_read_natures": not_read(all_natures, done),
        "note": note,
        # NOT named for the table: `tests/test_a_challan_amendment_cannot_stop_the_clock...` reads the string "delivery_challans" anywhere in
        # the API as a use of the table, and this is an answer about challans, not a use of it.
        "challans": challans_block(documents.challans),
        "vouchers": vouchers_block(documents.vouchers),
    }
