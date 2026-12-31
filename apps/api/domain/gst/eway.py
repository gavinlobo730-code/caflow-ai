"""Is an e-way bill required for this invoice? — CGST Rule 138.

THE THRESHOLD IS NOT MEASURED ON THE TAXABLE VALUE, and that was the defect
(SALES-17). Rule 138(1) requires an e-way bill for the movement of goods "of
consignment value exceeding fifty thousand rupees", and Explanation 2 to
Rule 138(1) defines consignment value as

    "the value, determined in accordance with the provisions of section 15,
     declared in an invoice, a bill of supply or a delivery challan, as the
     case may be, issued in respect of the said consignment and ALSO INCLUDES
     the central tax, State or Union territory tax, integrated tax and cess
     charged, if any, in the document, but shall exclude the value of exempt
     supply of goods where the invoice is issued in respect of both exempt and
     taxable supply of goods."

So the tax is part of the figure. A consignment of ₹48,000 taxable at 18% is
₹56,640 and needs an e-way bill; the browser compared ₹48,000 against ₹50,000
and told the CA one was "usually not required". Goods that move without one are
detained under §129 and the penalty is the tax plus an equal amount.

TWO MORE THINGS THE OLD TEST GOT WRONG, both in the same direction:

  * "EXCEEDING fifty thousand rupees" is a strict inequality. At exactly
    ₹50,000 no e-way bill is required, and `taxable < THRESHOLD` made the
    boundary itself "required".
  * Rule 138 governs the movement of GOODS. An invoice of pure services moves
    nothing, so the threshold never arises — it is not a small consignment.

WHAT THIS MODULE REFUSES TO DECIDE. Rule 138(14) lists fourteen cases where no
e-way bill is required whatever the value, including "goods specified in the
Annexure" — a schedule of some 150 entries this codebase does not hold and
which cannot be written from memory. A wholly exempt consignment is the one
that meets it often, so that case returns its value with a NAMED GAP rather
than a verdict. Naming it is the point: a silent "required" for goods the
Annexure exempts wastes the CA's time, and a silent "not required" for goods it
does not is a detention.

apps/web/lib/invoices/compliance.ts mirrors this, because the Compliance panel
recomputes on every keystroke and a round trip per keystroke is not a panel.
The two are pinned by shared/eway-parity-vectors.json, read by
tests/test_eway_parity.py here and scripts/eway-parity.test.ts there — the same
arrangement as the GST line maths, and for the same reason: two
implementations of a statutory rule drift.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from domain.money_sentence import rupee_text

#: Rule 138(1). In integer paise — ₹50,000.
EWAY_THRESHOLD_PAISE: int = 50_000_00


@dataclass
class EwayLine:
    """One invoice line, as the consignment-value rule needs to see it."""
    #: EVERY FIELD IS SPELLED AS THE INVOICE LINE SPELLS IT. The browser mirror
    #: takes `ServerInvoiceLine` rows straight through with no renaming, and a
    #: mapping step is one more place for a field to be dropped silently — which
    #: is how the panel came to measure the wrong number in the first place.
    hsn_sac: Optional[str] = None
    taxable_amount_paise: int = 0
    cgst_paise: int = 0
    sgst_paise: int = 0
    igst_paise: int = 0
    #: GST compensation cess. Explanation 2 includes it expressly. Live since
    #: migration 374 gave `client_sales_invoice_lines` a cess column
    #: (SALES-20); `services/sales_invoices/supply_treatment._eway_assessment` populates it, so a
    #: cess-bearing consignment is measured at what the document actually
    #: charges rather than short of the limit by the cess.
    cess_paise: int = 0
    #: Basis points, so 0 means a nil-rated line and 1800 means 18%.
    gst_rate_bps: int = 0


def is_service_code(hsn_sac: Optional[str]) -> bool:
    """A SAC — Chapter 99 of the tariff — is a service.

    Six digits beginning 99. The HSN of goods never starts 99, so this is the
    classification the invoice itself carries; nothing else on the line says
    goods or services.
    """
    code = (hsn_sac or "").strip()
    return len(code) >= 2 and code[:2] == "99" and code.isdigit()


def line_value_paise(line: EwayLine) -> int:
    """The line's share of the consignment value: §15 value plus the tax and
    cess charged in the document, per Explanation 2."""
    return (int(line.taxable_amount_paise) + int(line.cgst_paise) + int(line.sgst_paise)
            + int(line.igst_paise) + int(line.cess_paise))


@dataclass
class EwayAssessment:
    consignment_value_paise: int = 0
    threshold_paise: int = EWAY_THRESHOLD_PAISE
    exceeds_threshold: bool = False
    goods_lines: int = 0
    service_lines: int = 0
    unclassified_lines: int = 0
    #: What Explanation 2's closing limb took out, where it applied.
    excluded_exempt_paise: int = 0
    #: "required" | "not_required" | "undetermined"
    verdict: str = "undetermined"
    reason: str = ""
    gaps: list = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "consignment_value_paise": self.consignment_value_paise,
            "threshold_paise": self.threshold_paise,
            "exceeds_threshold": self.exceeds_threshold,
            "goods_lines": self.goods_lines,
            "service_lines": self.service_lines,
            "unclassified_lines": self.unclassified_lines,
            "excluded_exempt_paise": self.excluded_exempt_paise,
            "verdict": self.verdict,
            "reason": self.reason,
            "gaps": list(self.gaps),
        }


def assess(lines: list) -> EwayAssessment:
    """Rule 138(1) with Explanation 2, on one document's lines."""
    out = EwayAssessment()

    goods: list = []
    for raw in lines:
        line = raw if isinstance(raw, EwayLine) else EwayLine(**raw)
        if is_service_code(line.hsn_sac):
            out.service_lines += 1
            continue
        if not (line.hsn_sac or "").strip():
            # No code at all, so the document does not say whether this line is
            # goods or a service. Counted, then reported — never assumed either
            # way, because the two answers are "get an e-way bill" and "do not".
            out.unclassified_lines += 1
        else:
            out.goods_lines += 1
        goods.append(line)

    # Rule 138 is about the MOVEMENT OF GOODS. An invoice of pure services is
    # not a small consignment; the threshold never arises.
    if not goods:
        out.verdict = "not_required"
        out.reason = (
            "Every line is a service (SAC 99xxxx). Rule 138 governs the "
            "movement of goods, so no e-way bill arises."
        )
        return out

    taxable_goods = [ln for ln in goods if int(ln.gst_rate_bps) > 0]
    exempt_goods = [ln for ln in goods if int(ln.gst_rate_bps) <= 0]

    # Explanation 2's closing limb — "but shall exclude the value of exempt
    # supply of goods WHERE THE INVOICE IS ISSUED IN RESPECT OF BOTH exempt and
    # taxable supply of goods". The condition is part of the rule: on a wholly
    # exempt invoice the limb does not apply by its own terms, so the value is
    # the whole of it.
    mixed = bool(taxable_goods) and bool(exempt_goods)
    if mixed:
        out.excluded_exempt_paise = sum(line_value_paise(ln) for ln in exempt_goods)
        out.consignment_value_paise = sum(line_value_paise(ln) for ln in taxable_goods)
    else:
        out.consignment_value_paise = sum(line_value_paise(ln) for ln in goods)

    # "EXCEEDING fifty thousand rupees" — strict. At exactly ₹50,000 no e-way
    # bill is required, and the old `taxable < THRESHOLD` test made the
    # boundary itself required.
    out.exceeds_threshold = out.consignment_value_paise > EWAY_THRESHOLD_PAISE

    if out.unclassified_lines:
        out.gaps.append(
            f"{out.unclassified_lines} line(s) carry no HSN/SAC, so whether "
            f"they are goods cannot be read off the invoice. They are counted "
            f"in the consignment value, which is the direction that cannot "
            f"advise a missing e-way bill."
        )

    if exempt_goods and not taxable_goods:
        # The case Rule 138(14) most often reaches, and the one this module
        # will not decide.
        out.verdict = "undetermined"
        out.reason = (
            f"Every goods line is nil-rated or exempt. The consignment value "
            f"is {rupee_text(out.consignment_value_paise)}, but Rule 138(14) "
            f"lists cases where no e-way bill is required whatever the value."
        )
        out.gaps.append(
            "Rule 138(14) — including the goods specified in the Annexure to "
            "Rule 138 — is not modelled here. Check the Annexure before "
            "deciding a wholly exempt consignment."
        )
        return out

    if out.exceeds_threshold:
        out.verdict = "required"
        out.reason = (
            f"Consignment value {rupee_text(out.consignment_value_paise)} "
            f"exceeds the ₹50,000 limit in Rule 138(1). Explanation 2 to Rule "
            f"138(1) measures it INCLUDING the tax and cess charged in the "
            f"document, not on the taxable value alone."
        )
    else:
        out.verdict = "not_required"
        out.reason = (
            f"Consignment value {rupee_text(out.consignment_value_paise)} "
            f"does not exceed the ₹50,000 limit in Rule 138(1), measured "
            f"including the tax charged in the document (Explanation 2)."
        )
    return out


# ── A movement on a delivery challan (POST-A-439) ─────────────────────────────────────────────────────────────────────────────

#: The third proviso to Rule 138(1): goods a principal sends to a job worker in another State or Union territory.
JOB_WORK_INTER_STATE = (
    "Goods sent to a job worker in another State or Union territory need an e-way bill whatever their value (the third proviso to "
    "Rule 138(1)). The principal generates it, or the job worker if registered.")
EXEMPT_GOODS_NOT_SAID = (
    "A challan for a movement that is not a supply charges no tax, so it does not say whether the goods are exempt. Rule 138(14) needs no "
    "e-way bill for goods listed in the Annexure to Rule 138, or for goods, other than de-oiled cake, specified in the Schedule to "
    "Notification 2/2017-Central Tax (Rate), whatever the value.")
WEIGHBRIDGE = ("A movement of up to 20 km from the consignor's place of business to a weighbridge, or back, on a delivery challan needs "
               "none (Rule 138(14)(n)).")
STATE_AREAS = ("A State may notify areas within which a movement needs none (Rule 138(14)(d)). Those notifications are not held here.")


def assess_challan(lines: list, *, is_a_supply: bool, is_job_work: bool, is_inter_state: bool) -> EwayAssessment:
    """Rule 138(1) for goods that leave on a Rule 55 delivery challan.

    The rule reaches a movement "in relation to a supply" and one "for reasons other than supply" alike, and its second Explanation
    values the consignment on what the challan declares. A challan for a supply is asked the invoice's own question (`assess`). One
    that is not a supply carries no tax on any line, which `assess` would read as exempt goods, so it is valued here: by what it
    declares, with the exemption said as something the challan does not tell.

    `lines` carry the challan's own column names. Never a flat no where the paper cannot say: a challan with no value on its goods is
    undetermined, not small."""
    named = [{"hsn_sac": ln.get("hsn_sac"), "taxable_amount_paise": ln.get("taxable_amount_paise") or 0,
              "cgst_paise": ln.get("cgst_paise") or 0, "sgst_paise": ln.get("sgst_paise") or 0, "igst_paise": ln.get("igst_paise") or 0,
              "cess_paise": ln.get("line_cess_paise") or 0, "gst_rate_bps": round(float(ln.get("gst_rate_percent") or 0) * 100)}
             for ln in lines if not ln.get("is_service")]
    services = len(lines) - len(named)
    if is_a_supply:
        out = assess(named)
        out.reason = out.reason.replace("invoice", "challan")
        out.gaps = [g.replace("off the invoice", "off the challan") for g in out.gaps]
    else:
        out = _not_a_supply(named)
    out.service_lines += services
    if is_job_work and is_inter_state and out.goods_lines + out.unclassified_lines:
        out.verdict, out.reason = "required", JOB_WORK_INTER_STATE
    if out.verdict == "required":
        out.gaps += ([] if is_a_supply else [EXEMPT_GOODS_NOT_SAID] + ([] if is_job_work else [WEIGHBRIDGE]))
        out.gaps += [] if is_inter_state else [STATE_AREAS]
    provisional = sum(1 for ln in lines if ln.get("quantity_is_provisional"))
    if provisional:
        out.gaps.append(f"The quantity on {provisional} line(s) is provisional, so the value may change when it is known.")
    return out


def _not_a_supply(named: list) -> EwayAssessment:
    out = EwayAssessment()
    goods = [EwayLine(**ln) for ln in named if not is_service_code(ln["hsn_sac"])]
    out.service_lines = len(named) - len(goods)
    out.unclassified_lines = sum(1 for g in goods if not (g.hsn_sac or "").strip())
    out.goods_lines = len(goods) - out.unclassified_lines
    if not goods:
        out.verdict, out.reason = "not_required", "No line is goods. Rule 138 governs the movement of goods, so no e-way bill arises."
        return out
    out.consignment_value_paise = sum(line_value_paise(g) for g in goods)
    out.exceeds_threshold = out.consignment_value_paise > EWAY_THRESHOLD_PAISE
    if not out.consignment_value_paise:
        out.verdict = "undetermined"
        out.reason = ("The challan declares no value for its goods, so it cannot be measured against the ₹50,000 limit in Rule 138(1). "
                      "Record what the goods are worth on its lines.")
    elif out.exceeds_threshold:
        out.verdict = "required"
        out.reason = (f"The challan declares goods worth {rupee_text(out.consignment_value_paise)}, which exceeds the ₹50,000 limit in Rule "
                      f"138(1). The rule reaches a movement for reasons other than supply.")
    else:
        out.verdict = "not_required"
        out.reason = (f"The challan declares goods worth {rupee_text(out.consignment_value_paise)}, which does not exceed the ₹50,000 limit in "
                      f"Rule 138(1).")
    return out
