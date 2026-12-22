"""GSTR-3B Table 5: the value of purchases that bear no GST, and why each bears none (POST-A-059).

THE FORM
    FORM GSTR-3B, Table 5 ("Values of exempt, nil-rated and non-GST inward supplies"), as CBIC serves it, has two rows, each split
    inter-State and intra-State:
        "From a supplier under composition scheme, Exempt and Nil rated supply"
        "Non-GST supply"
    GSTN's own Excel utility writes them as `isup_details` entries `GST` and `NONGST` with `inter` and `intra`. No tax turns on either.

WHAT IS COUNTED
    A bill's lines at 0% say which of four they are (`purchase_bill_lines.untaxed_kind`, migration 859). A line that says nothing is
    never guessed into a row: a blank rate on a bill can be an exempt supply, a composition supplier or a bill somebody has not
    finished, so its value and its bill are NAMED instead.

WHAT IS NOT AN UNTAXED SUPPLY
    A reverse-charge bill (the recipient owes its tax: Table 3.1(d)) and a purchase from a supplier abroad (goods bear IGST at
    customs, on the bill of entry; a service bears it under reverse charge). Both are left out by the caller and neither is a gap.

A PURCHASE RETURN takes back the value its bill put here. A note's line carries no kind of its own: it takes its bill's where every
untaxed line of that bill is of one kind, and is named where they differ or the note names no bill.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Optional

COMPOSITION = "composition"
EXEMPT = "exempt"
NIL_RATED = "nil_rated"
NON_GST = "non_gst"

#: kind -> how a person reads it on a bill's line, in the order the screen offers them.
LABELS: dict[str, str] = {
    EXEMPT: "Exempt",
    NIL_RATED: "Nil-rated",
    COMPOSITION: "Supplier under the composition scheme",
    NON_GST: "Outside GST",
}
KINDS = frozenset(LABELS)


def problem(kind: Optional[str], *, gst_rate_percent: float) -> Optional[str]:
    """What is wrong with `kind` on a line of this rate, in words, or None."""
    if kind is None:
        return None
    if kind not in KINDS:
        return f"Why a line bears no GST is one of: {', '.join(LABELS.values())}."
    if gst_rate_percent:
        return "This line charges GST, so it cannot also say why it bears none. Clear one of the two."
    return None


@dataclass(frozen=True)
class UntaxedLine:
    value_paise: int                # negative on a purchase return
    kind: Optional[str]
    is_interstate: bool
    document: str


@dataclass
class Table5:
    gst_inter_paise: int = 0
    gst_intra_paise: int = 0
    non_gst_inter_paise: int = 0
    non_gst_intra_paise: int = 0
    #: The untaxed value nobody has given a reason for, and the documents it is on, first ones first.
    unsaid_paise: int = 0
    unsaid_documents: list[str] = field(default_factory=list)

    @property
    def total_paise(self) -> int:
        return self.gst_inter_paise + self.gst_intra_paise + self.non_gst_inter_paise + self.non_gst_intra_paise

    def as_dict(self) -> dict:
        return {
            "composition_exempt_nil_inter_paise": self.gst_inter_paise,
            "composition_exempt_nil_intra_paise": self.gst_intra_paise,
            "non_gst_inter_paise": self.non_gst_inter_paise,
            "non_gst_intra_paise": self.non_gst_intra_paise,
            "unsaid_paise": self.unsaid_paise,
            "unsaid_documents": list(self.unsaid_documents),
        }


def table_5(lines: Iterable[UntaxedLine]) -> Table5:
    out = Table5()
    for ln in lines:
        if ln.kind not in KINDS:
            out.unsaid_paise += ln.value_paise
            if ln.document and ln.document not in out.unsaid_documents:
                out.unsaid_documents.append(ln.document)
        elif ln.kind == NON_GST:
            if ln.is_interstate:
                out.non_gst_inter_paise += ln.value_paise
            else:
                out.non_gst_intra_paise += ln.value_paise
        elif ln.is_interstate:
            out.gst_inter_paise += ln.value_paise
        else:
            out.gst_intra_paise += ln.value_paise
    return out


def kind_of_a_note(bill_kinds: Iterable[Optional[str]]) -> Optional[str]:
    """The kind a purchase note's untaxed line takes from its bill: the one kind all the bill's untaxed lines carry, else None."""
    kinds = set(bill_kinds)
    return kinds.pop() if len(kinds) == 1 else None
