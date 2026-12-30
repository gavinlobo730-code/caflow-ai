"""The refund of unused credit a client may claim, worked from its books and its saved returns (POST-C-039). Prepare only: the application is made on the portal.

WHERE EACH FIGURE COMES FROM
  * Turnover: the documents that build GSTR-3B Table 3.1, through the same computer, so this working and the returns cannot disagree about what was supplied.
    Zero-rated goods and services are told apart line by line (the line's own answer, else its HSN or SAC code).
  * Zero-rated services count when they are both invoiced and paid for (Rule 89(4)(D)): each payment matched to its invoice, at the rupees it brought in.
  * Net ITC: Table 4(C) of the GSTR-3B saved for each month, less the credit on capital goods. The form's own instruction makes 4(C) the ceiling. A month with no
    saved return is named and nothing is worked out, because a missing return is not a month without credit.
  * What the books do not hold, the CA says: how much to take off the goods where the shipping bill's FOB value is lower (89(4), Explanation), the credit on
    capital goods and on services availed before 1 November 2026 (both suggested from the bills, `services/gst_refund_credit`), and for an inverted claim, which
    rates of tax are inverted.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. A working and its list of invoices. It stores nothing, posts nothing and files nothing.
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Mapping, Optional, Sequence

from core.db_paging import fetch_all, fetch_all_in
from core.db_provider import privileged_for
from domain.currency.lines_in_rupees import in_rupees
from domain.day_text import day_text
from domain.gst import goods_or_services, refund_rule_89 as rule, return_period
from domain.gst.gstr3b_computer import compute_gstr3b
from domain.money_sentence import rupee_text
from services import carried_over_voucher_service, gst_registration_scope, gst_return_service as grs
from services.gst_refund_credit import CreditInTheBills

EXPORTS, SEZ, INVERTED = "exports", "sez", "inverted"
CLAIMS = {EXPORTS: "Exports made without paying tax", SEZ: "Supplies to a SEZ made without paying tax", INVERTED: "Inputs taxed at a higher rate than the sales"}
#: A claim covers whole return periods. A year at once is as long as the screen offers.
LONGEST_MONTHS = 12
_SEZ_TYPES = frozenset({"SEZ_with_payment", "SEZ_without_payment"})
_HEAD_KEYS = (("igst", "iamt"), ("cgst", "camt"), ("sgst", "samt"), ("cess", "csamt"))


def working(db, firm_id: str, client_id: str, *, claim: str, from_month: str, to_month: str, gstin: Optional[str] = None, take_off_goods_paise: int = 0, not_claimed_goods_paise: int = 0,
            capital_goods: Optional[Mapping[str, int]] = None, services_before_november_2026: Optional[Mapping[str, int]] = None,
            capital_goods_share: Optional[Mapping[str, int]] = None, inverted_rates_bps: Sequence[int] = ()) -> dict:
    """The working for one claim over whole months ('MMYYYY' to 'MMYYYY'), or `RefundRefused` with the reason in words. Each of the three credit figures
    left out is what the books suggest."""
    if claim not in CLAIMS:
        raise rule.RefundRefused("Choose what the refund is for.")
    with gst_registration_scope.for_gstin(db, firm_id, client_id, gstin) as registration:
        frequency = registration.filing_frequency if registration else return_period.MONTHLY
        months, start, end = _window(from_month, to_month, frequency)
        books = _Books(db, firm_id, client_id, start, end)
        returns = _returns(db, firm_id, client_id, months, frequency, registration)
        window = {"from_month": from_month, "to_month": to_month, "months": months, "start": start, "end": end, "frequency": frequency,
                  "gstin": registration.gstin if registration else gstin}
        credit = _Credit(db, firm_id, client_id, claim, returns["credit"], window,
                         {"capital_goods": capital_goods, "services": services_before_november_2026, "capital_share": capital_goods_share})
        return _answer(books, claim, returns, credit, take_off_goods_paise, not_claimed_goods_paise, inverted_rates_bps, window)


def _window(from_month: str, to_month: str, frequency: str) -> tuple[list[str], str, str]:
    try:
        (m1, y1), (m2, y2) = return_period.parse_month(from_month), return_period.parse_month(to_month)
    except ValueError as e:
        raise rule.RefundRefused("Choose the first and the last month of the claim.") from e
    count = (y2 - y1) * 12 + (m2 - m1) + 1
    if count < 1:
        raise rule.RefundRefused("The last month is before the first.")
    if count > LONGEST_MONTHS:
        raise rule.RefundRefused(f"Choose at most {LONGEST_MONTHS} months at a time.")
    months = [f"{(m1 - 1 + i) % 12 + 1:02d}{y1 + (m1 - 1 + i) // 12}" for i in range(count)]
    start, end = return_period.month_bounds(months[0])[0], return_period.month_bounds(months[-1])[1]
    if frequency == return_period.QUARTERLY and (return_period.bounds(months[0], frequency)[0] != start or return_period.bounds(months[-1], frequency)[1] != end):
        raise rule.RefundRefused("This registration files its GSTR-3B by the quarter, so choose whole quarters.")
    return months, start, end


class _Books:
    """The period's outward supplies, read once: Table 3.1's totals, and each zero-rated document's goods and services."""

    def __init__(self, db, firm_id: str, client_id: str, start: str, end: str):
        self.db, self.firm_id, self.client_id, self.start, self.end = db, firm_id, client_id, start, end
        r = compute_gstr3b(grs._outward_transactions(db, firm_id, client_id, start, end), [], [], [], [])
        self.other_supplies = r.outward_taxable_value + r.through_operator_value
        self.zero_rated_in_3_1b = r.outward_zero_rated
        self.documents: list[dict] = []
        self.by_rate: dict[int, dict[str, int]] = {}
        self._read()

    def _read(self) -> None:
        invoices = grs._posted_sales(self.db, self.firm_id, self.client_id, self.start, self.end)
        credits = grs._issued_credit_notes(self.db, self.firm_id, self.client_id, self.start, self.end)
        debits = grs._issued_sales_debit_notes(self.db, self.firm_id, self.client_id, self.start, self.end)
        parents = grs._classification_by_parent_invoice(self.db, self.firm_id, self.client_id, credits + debits)
        for table, fk, docs, sign, kind, number, day in (
                ("client_sales_invoice_lines", "sales_invoice_id", invoices, 1, "Invoice", "invoice_no", "invoice_date"),
                ("credit_note_lines", "credit_note_id", credits, -1, "Credit note", "credit_note_no", "credit_note_date"),
                ("sales_debit_note_lines", "debit_note_id", debits, 1, "Debit note", "debit_note_no", "debit_note_date")):
            lines: dict[str, list] = {}
            for ln in grs._cmp08_lines(self.db, table, fk, [d["id"] for d in docs if d.get("id")]) or []:
                lines.setdefault(str(ln.get(fk)), []).append(ln)
            for d in docs:
                said = {"supply_type": d.get("supply_type"), "invoice_type": d.get("invoice_type"), "place_of_supply": d.get("supply_state_code")} \
                    if sign == 1 and kind == "Invoice" else grs._note_classification(d, parents)
                row = grs._supply_type_on_the_gstr3b(said["supply_type"], said["invoice_type"], said["place_of_supply"], cgst_paise=d.get("cgst_paise"),
                                                      sgst_paise=d.get("sgst_paise"), cess_paise=d.get("cess_paise"))
                held = in_rupees(d, lines.get(str(d.get("id"))) or [])
                if row == "zero_rated":
                    self.documents.append(self._zero_rated(d, held, said, sign, kind, number, day))
                elif row == "taxable":
                    self._rates(held, sign)

    @staticmethod
    def _zero_rated(d: dict, lines: list, said: dict, sign: int, kind: str, number: str, day: str) -> dict:
        amounts = {"goods": 0, "services": 0, "unknown": 0}
        for ln in lines or [{"taxable_amount_paise": d.get("taxable_amount_paise")}]:
            service, _source = goods_or_services.resolve(recorded=ln.get("is_service"), hsn_sac_code=ln.get("hsn_sac"))
            amounts["unknown" if service is None else "services" if service else "goods"] += sign * int(ln.get("taxable_amount_paise") or 0)
        return {"id": str(d.get("id")), "kind": kind, "number": d.get(number) or "", "date": str(d.get(day) or "")[:10], "sez": said["invoice_type"] in _SEZ_TYPES,
                "tax_paid": int(d.get("igst_paise") or 0) > 0, "value_paise": sign * int(d.get("taxable_amount_paise") or 0), **{f"{k}_paise": v for k, v in amounts.items()},
                "codes": sorted({str(ln.get("hsn_sac")) for ln in lines if ln.get("hsn_sac")}), "port_code": d.get("port_code"),
                "shipping_bill_no": d.get("shipping_bill_no"), "shipping_bill_date": d.get("shipping_bill_date")}

    def _rates(self, lines: list, sign: int) -> None:
        for ln in lines:
            at = self.by_rate.setdefault(int(ln.get("gst_rate_bps") or 0), {"taxable_paise": 0, "tax_paise": 0, "cess_paise": 0})
            at["taxable_paise"] += sign * int(ln.get("taxable_amount_paise") or 0)
            at["tax_paise"] += sign * sum(int(ln.get(k) or 0) for k in ("cgst_paise", "sgst_paise", "igst_paise"))
            at["cess_paise"] += sign * int(ln.get("cess_paise") or 0)

    def services_paid(self) -> list[dict]:
        """Rule 89(4)(D)'s turnover of services, payment by payment, for services supplied without paying tax: exports and SEZ supplies alike, each marked."""
        invoices = self._zero_rated_invoices_to_date()
        shares = self._service_share(invoices)
        if not shares:
            return []
        taken = fetch_all_in(lambda: self.db.table("receipt_allocations").select("id, receipt_id, sales_invoice_id, allocated_paise, allocated_txn, is_voided"),
                             "sales_invoice_id", sorted(shares), label="gst_refund.allocations")
        receipts = {str(r["id"]): r for r in fetch_all_in(
            lambda: self.db.table("receipts").select("id, receipt_no, receipt_date, amount_paise, tds_paise, writeoff_paise, txn_amount, txn_currency, is_reversed, reference_no")
            .eq("firm_id", self.firm_id), "id", sorted({str(a["receipt_id"]) for a in taken}), label="gst_refund.receipts")}
        out = []
        for a in taken:
            receipt = receipts.get(str(a["receipt_id"]))
            if a.get("is_voided") or not receipt or receipt.get("is_reversed"):
                continue
            inv = invoices[str(a["sales_invoice_id"])]
            received, invoiced = str(receipt["receipt_date"])[:10], str(inv["invoice_date"])[:10]
            part, whole = shares[str(inv["id"])]
            paise = rule.services_turnover([(received, invoiced, _money_received(a, receipt) * part // whole)], self.start, self.end)
            if paise:
                out.append({"invoice_id": str(inv["id"]), "invoice_no": inv.get("invoice_no") or "", "invoice_date": invoiced, "received_on": received, "sez": inv.get("invoice_type") in _SEZ_TYPES,
                            "receipt_no": receipt.get("receipt_no") or "", "reference_no": receipt.get("reference_no"), "counted_paise": paise,
                            "tax_withheld": int(receipt.get("tds_paise") or 0) > 0})
        return sorted(out, key=lambda p: (p["received_on"], p["invoice_no"]))

    def _zero_rated_invoices_to_date(self) -> dict[str, dict]:
        """Every invoice up to the period's end that is zero-rated without payment of tax: a payment in the period may be against one of an earlier month."""
        rows = fetch_all(lambda: self.db.table("client_sales_invoices").select("id, invoice_no, invoice_date, invoice_type, supply_type, supply_state_code, status, is_opening, "
                                                                               "igst_paise, cgst_paise, sgst_paise, cess_paise, registration_gstin")
                         .eq("firm_id", self.firm_id).eq("client_id", self.client_id).in_("status", list(grs._SALES_POSTED))
                         .or_("supply_type.eq.zero_rated,invoice_type.eq.SEZ_without_payment,supply_state_code.eq.96").lte("invoice_date", self.end),
                         label="gst_refund.zero_rated")
        return {str(inv["id"]): inv for inv in gst_registration_scope.keep(rows)
                if not inv.get("is_opening") and not int(inv.get("igst_paise") or 0) and grs._supply_type_on_the_gstr3b(
                    inv.get("supply_type"), inv.get("invoice_type"), inv.get("supply_state_code"), cgst_paise=inv.get("cgst_paise"),
                    sgst_paise=inv.get("sgst_paise"), cess_paise=inv.get("cess_paise")) == "zero_rated"}

    def _service_share(self, invoices: dict[str, dict]) -> dict[str, tuple[int, int]]:
        """{invoice id: (its services, its whole taxable value)}, for the invoices that supply a service. A payment is shared by it where goods are on the page too."""
        out: dict[str, list[int]] = {}
        for ln in grs._cmp08_lines(self.db, "client_sales_invoice_lines", "sales_invoice_id", sorted(invoices)) or []:
            value = int(ln.get("taxable_amount_paise") or 0)
            at = out.setdefault(str(ln["sales_invoice_id"]), [0, 0])
            at[1] += value
            if goods_or_services.resolve(recorded=ln.get("is_service"), hsn_sac_code=ln.get("hsn_sac"))[0]:
                at[0] += value
        return {i: (part, whole) for i, (part, whole) in out.items() if part > 0 and whole > 0}


def _money_received(allocation: dict, receipt: dict) -> int:
    """The money, in rupees, behind one payment set against one invoice.

    Money only: what the customer withheld as tax or was let off settles the invoice and was not received. A foreign payment is taken at the rupees it brought
    in, not at the invoice's own rate, so the share is by its own currency."""
    money = int(receipt.get("amount_paise") or 0)
    if str(receipt.get("txn_currency") or "INR").upper() != "INR" and allocation.get("allocated_txn") is not None:
        settled, part = int(receipt.get("txn_amount") or 0), int(allocation["allocated_txn"])
    else:
        settled = money + int(receipt.get("tds_paise") or 0) + int(receipt.get("writeoff_paise") or 0)
        part = int(allocation.get("allocated_paise") or 0)
    return money * part // settled if settled > 0 else 0


def _returns(db, firm_id: str, client_id: str, months: list[str], frequency: str, registration) -> dict:
    """The saved GSTR-3Bs of the period: Table 4(C) by head, Table 3.1(b)'s value, and which are not yet recorded as filed. A month with none is refused."""
    wanted = list(dict.fromkeys(return_period.resolve(m, frequency).key for m in months))
    rows = [r for r in fetch_all(lambda: db.table("gstr3b_returns").select("id, period, gstin, status, payload_json").eq("firm_id", firm_id)
                                 .eq("client_id", client_id).in_("period", wanted), label="gst_refund.returns")
            if registration is None or r.get("gstin") in (None, "", registration.gstin)]
    by_period = {r["period"]: r for r in rows}
    missing = [p for p in wanted if not ((by_period.get(p) or {}).get("payload_json") or {}).get("itc_elg")]
    if missing:
        raise rule.RefundRefused("The credit of the claim is Table 4(C) of each GSTR-3B, and none is saved here for " + ", ".join(_month_words(p) for p in missing)
                                 + ". Prepare and save it first.")
    credit, zero_rated = dict.fromkeys(rule.HEADS, 0), 0
    for p in wanted:
        payload = by_period[p]["payload_json"]
        net = (payload.get("itc_elg") or {}).get("itc_net") or {}
        for head, key in _HEAD_KEYS:
            credit[head] += _paise(net.get(key))
        zero_rated += _paise(((payload.get("sup_details") or {}).get("osup_zero") or {}).get("txval"))
    passed = _handed_to_a_distributor(db, firm_id, client_id, months, registration)
    for head in credit:
        credit[head] -= passed[head]
    return {"credit": credit, "zero_rated_declared_paise": zero_rated, "not_filed": [p for p in wanted if by_period[p].get("status") != "submitted"]}


def _handed_to_a_distributor(db, firm_id: str, client_id: str, months: Sequence[str], registration) -> dict[str, int]:
    """Credit of reverse-charge services this registration passed to an Input Service Distributor (Rule 54(1A)), by the month its GSTR-3B took it. It "does not qualify as "NET ITC" for
    the computation of refund amount under rule 89(4) and rule 89(5)" (CBIC Circular 260/06/2026-GST, Sr. 6)."""
    out = dict.fromkeys(rule.HEADS, 0)
    if registration is None:
        return out
    bounds = [return_period.month_bounds(m) for m in months]
    for r in fetch_all(lambda: privileged_for(db).table("isd_transfers").select("id, kind, igst_paise, cgst_paise, sgst_paise, cess_paise").eq("firm_id", firm_id).eq(
            "client_id", client_id).eq("from_gstin", registration.gstin).is_("cancelled_at", "null").gte("source_date", min(b[0] for b in bounds)).lte(
            "source_date", max(b[1] for b in bounds)), label="gst_refund.passed_to_a_distributor"):
        for head in out:
            out[head] += (-1 if r["kind"] == "credit_note" else 1) * int(r[f"{head}_paise"] or 0)
    return out


def _paise(rupees) -> int:
    """A figure of the return's own file, which is in rupees, as paise."""
    return int((Decimal(str(rupees or 0)) * 100).to_integral_value())


def _month_words(period: str) -> str:
    return date.fromisoformat(return_period.month_bounds(period)[0]).strftime("%b %Y")


class _Credit:
    """The credit of the claim, piece by piece: what the returns gave, what comes off it and what joins it, each with what the books suggest beside it."""

    def __init__(self, db, firm_id: str, client_id: str, claim: str, returned: dict, window: dict, said: Mapping[str, Optional[Mapping[str, int]]]):
        first, last = window["start"][:7], window["end"][:7]
        joins = rule.first_month_of_capital_goods(last)
        bills = CreditInTheBills(db, firm_id, client_id, min(window["start"], f"{joins}-01") if joins else window["start"], window["end"])
        self.returned = returned
        self.suggested = {"capital_goods": bills.capital_goods(window["start"], window["end"]),
                          "capital_share": rule.capital_goods_share(bills.capital_goods_by_month(), first, last) if joins else dict.fromkeys(rule.HEADS, 0)}
        self.said = {k: v is not None for k, v in said.items()}
        self.services_apply = claim == INVERTED and date.fromisoformat(window["start"]) < rule.CHANGED_ON
        self.capital_goods_count = joins is not None
        if self.services_apply:
            until = min(date.fromisoformat(window["end"]), rule.CHANGED_ON - timedelta(days=1)).isoformat()
            self.suggested["services"], unknown = bills.services(window["start"], until)
            if unknown and not self.said["services"]:
                raise rule.RefundRefused(
                    "Credit on services from before 1 November 2026 does not count in this claim, and these documents have a line with no HSN or SAC code to tell goods from "
                    "services: " + ", ".join(unknown[:5]) + (f" and {len(unknown) - 5} more" if len(unknown) > 5 else "") + ". Put the code on the line, or enter the credit on "
                    "services yourself.")
        else:
            self.suggested["services"] = dict.fromkeys(rule.HEADS, 0)

        def counted(piece: str, applies: bool) -> dict[str, int]:
            own = said[piece] if applies else None
            given = self.suggested[piece] if own is None else own
            return {h: int(given.get(h) or 0) for h in rule.HEADS}

        self.capital_goods = counted("capital_goods", True)
        self.services = counted("services", self.services_apply)
        self.capital_share = counted("capital_share", self.capital_goods_count)
        self.on_inputs = rule.net_itc(returned, self.capital_goods, self.services)
        self.on_inputs_and_services = rule.net_itc(returned, self.capital_goods)
        self.net, self.held_to_the_returns = rule.with_capital_goods(self.on_inputs, self.capital_share, None if claim == INVERTED else returned)

    def figures(self) -> dict:
        return {"credit_4c": self.returned, "capital_goods": self.capital_goods, "capital_goods_suggested": self.suggested["capital_goods"],
                "capital_goods_said": self.said["capital_goods"], "services": self.services, "services_suggested": self.suggested["services"],
                "services_said": self.said["services"] and self.services_apply, "services_apply": self.services_apply, "capital_share": self.capital_share,
                "capital_share_suggested": self.suggested["capital_share"], "capital_share_said": self.said["capital_share"] and self.capital_goods_count,
                "capital_goods_count": self.capital_goods_count}


def _answer(books: _Books, claim: str, returns: dict, credit: _Credit, take_off: int, not_claimed: int, rates: Sequence[int], window: dict) -> dict:
    docs = books.documents
    mine = [d for d in docs if d["sez"] == (claim == SEZ) and not d["tax_paid"]] if claim != INVERTED else []
    unknown = [d for d in docs if d["unknown_paise"]]
    if unknown:
        raise rule.RefundRefused("Goods and services are measured differently, and these zero-rated documents have a line with no HSN or SAC code and no answer: "
                                 + ", ".join(d["number"] for d in unknown[:5]) + (f" and {len(unknown) - 5} more" if len(unknown) > 5 else "") + ".")
    paid = books.services_paid()
    paid_for_this_claim = [p for p in paid if p["sez"] == (claim == SEZ)] if claim != INVERTED else []
    goods = sum(d["goods_paise"] for d in mine)
    if take_off < 0 or not_claimed < 0 or take_off + not_claimed > max(goods, 0):
        raise rule.RefundRefused("What is taken off the goods, and the goods not claimed for, cannot come to more than the goods supplied without paying tax.")
    turnover = rule.Turnover(
        claimed_goods_paise=goods - take_off - not_claimed, claimed_services_paise=sum(p["counted_paise"] for p in paid_for_this_claim),
        other_supplies_paise=books.other_supplies, zero_rated_goods_paise=sum(d["goods_paise"] for d in docs) - take_off,
        zero_rated_services_paise=sum(p["counted_paise"] for p in paid))
    by_rate = [{"rate_bps": bps, **amounts, "inverted": bps in set(rates)} for bps, amounts in sorted(books.by_rate.items()) if amounts["taxable_paise"]]
    if claim == INVERTED:
        chosen = [r for r in by_rate if r["inverted"]]
        if not chosen:
            return {**_head(claim, window, by_rate), "result": None, "asks_for_rates": True}
        turnover = rule.Turnover(claimed_goods_paise=sum(r["taxable_paise"] for r in chosen), claimed_services_paise=0, other_supplies_paise=turnover.other_supplies_paise,
                                 zero_rated_goods_paise=turnover.zero_rated_goods_paise, zero_rated_services_paise=turnover.zero_rated_services_paise)
        tax = sum(r["tax_paise"] for r in chosen)
        refund = rule.inverted(turnover, {**credit.net, "cess": 0}, tax)
        cess_left_out = bool(credit.net["cess"] or any(r["cess_paise"] for r in chosen))
        older = _under_the_older_formula(turnover, credit, tax, refund.total_paise, window)
    else:
        refund, cess_left_out, older = rule.zero_rated(turnover, credit.net), False, []
    return {**_head(claim, window, by_rate), "asks_for_rates": False, "result": {
        "claimed_goods_paise": turnover.claimed_goods_paise, "claimed_services_paise": turnover.claimed_services_paise,
        "goods_before_take_off_paise": goods, "take_off_goods_paise": take_off, "not_claimed_goods_paise": not_claimed,
        "other_supplies_paise": turnover.other_supplies_paise, "zero_rated_goods_paise": turnover.zero_rated_goods_paise,
        "zero_rated_services_paise": turnover.zero_rated_services_paise, "adjusted_total_paise": turnover.adjusted_total_paise,
        **credit.figures(),
        "net_itc": dict(refund.net_itc), "net_itc_total_paise": refund.net_itc_total_paise, "refund_by_head": dict(refund.by_head),
        "before_tax_payable_paise": refund.before_tax_payable_paise, "tax_payable_paise": refund.tax_payable_paise, "refund_paise": refund.total_paise},
        "goods": [d for d in mine if d["goods_paise"]], "payments": paid_for_this_claim, "apply_by": _apply_by(claim, mine, paid_for_this_claim, window),
        "to_check": older + _credit_to_check(credit, window) + _to_check(books, claim, mine, paid_for_this_claim, returns, window, refund.total_paise)
        + (["Compensation cess is left out of this working: its credit pays cess and nothing else. Work a refund of cess separately."] if cess_left_out else [])}


def _head(claim: str, window: dict, by_rate: list[dict]) -> dict:
    return {"claim": claim, "claim_words": CLAIMS[claim], "from_month": window["from_month"], "to_month": window["to_month"], "gstin": window["gstin"],
            "period_words": _month_words(window["from_month"]) + ("" if window["from_month"] == window["to_month"] else f" to {_month_words(window['to_month'])}"),
            "rates": by_rate, "ca_review_required": True}


def _apply_by(claim: str, mine: list[dict], paid: list[dict], window: dict) -> dict:
    """The last safe day to apply (s.54(1) and Explanation (2)), taken from the EARLIEST day the claim could be counted from, and how it was reached."""
    if claim == EXPORTS:
        days = [str(d["shipping_bill_date"] or d["date"])[:10] for d in mine if d["goods_paise"] > 0 and d["date"]] + [
            max(p["received_on"], p["invoice_date"]) for p in paid]
        if not days:
            return {"day": None, "why": "No day in the claim to count from."}
        first = min(days)
        return {"day": rule.two_years_after(date.fromisoformat(first)).isoformat(), "why": (
            f"Two years from {day_text(first)}, the earliest day in the claim. For goods the law counts from the day they left India, which is on or after the "
            "shipping bill's date; for services, from the payment, or from the invoice where the payment came first.")}
    from domain.compliance import dates_in_force
    from services.compliance_engine import MONTHLY, QUARTERLY
    m, y = return_period.parse_month(window["from_month"])
    quarterly = window["frequency"] == return_period.QUARTERLY
    if quarterly:
        m, y = return_period.parse_month(return_period.resolve(window["from_month"], window["frequency"]).payload_period)
    due = dates_in_force.gstr3b(y, m, QUARTERLY if quarterly else MONTHLY, str(window["gstin"] or "")[:2] or None)
    return {"day": rule.two_years_after(due).isoformat(), "why": f"Two years from {day_text(due.isoformat())}, when the first return of the claim was due."}


def _under_the_older_formula(turnover: "rule.Turnover", credit: _Credit, tax: int, refund_paise: int, window: dict) -> list[str]:
    """For a claim of months before 1 November 2026: which rule it is worked under, and what the one before it would give."""
    if not credit.services_apply or window["end"] >= rule.CHANGED_ON.isoformat() or window["start"] < rule.OLDER_FORMULA_FROM.isoformat():
        return []
    total = [sum(v for h, v in of.items() if h != "cess") for of in (credit.on_inputs, credit.on_inputs_and_services)]
    before = rule.inverted_before_the_change(turnover, total[0], total[1], tax)
    if before == refund_paise:
        return []
    return ["This is worked under Rule 89(5) as it stands for a claim applied for from 1 November 2026: credit on services from before that day does not count, and the whole tax "
            f"on the sales comes off. The rule before it took off only a part of that tax, which would give {rupee_text(before)}. The notification does not say in so many words which "
            "one an older month is under, so settle it before you file."]


def _credit_to_check(credit: _Credit, window: dict) -> list[str]:
    said = []
    suggested = sum(credit.suggested["capital_goods"].values())
    if not credit.said["capital_goods"] and suggested:
        said.append(f"The credit on capital goods, {rupee_text(suggested)}, is what the bills booked to an asset or a capital good carry. Correct it if any is missing.")
    elif not credit.said["capital_goods"]:
        said.append("No bill in these months is booked to an asset or a capital good. If the credit includes any, enter it: "
                    + ("only a sixtieth of it counts for each month." if credit.capital_goods_count else "it does not count for a refund yet."))
    if credit.services_apply and not credit.said["services"]:
        said.append(f"The credit on services before 1 November 2026, {rupee_text(sum(credit.services.values()))}, is what the bills with a SAC code, returns to suppliers and bank charges "
                    "carry. Correct it where the returns claimed more, or where some of it was reversed.")
    if credit.capital_goods_count:
        said.append(f"From April 2027 a sixtieth of the credit on capital goods counts for each month, for sixty months from the one it was claimed in: {rupee_text(sum(credit.capital_share.values()))} "
                    "here. Leave out goods since sold, disposed of or taken out of the business: the claim carries a declaration that there are none. Credit already reversed on them is off "
                    "Table 4(C), so it is not taken off twice.")
    if credit.held_to_the_returns:
        said.append("The net credit is held to Table 4(C) of the returns: the form does not let it be more.")
    return said


def _to_check(books: _Books, claim: str, mine: list[dict], paid: list[dict], returns: dict, window: dict, refund_paise: int) -> list[str]:
    said = []
    old = carried_over_voucher_service.of_the_period(books.db, books.firm_id, books.client_id, window["start"], window["end"], ("Sales", "Purchase"))
    if old:
        said.append(f"{carried_over_voucher_service.counted(old, 'sales or purchase voucher')} of these months came from the client's old books and "
                    f"{carried_over_voucher_service.is_are(old)} not in this working: add what belongs in the claim from there.")
    if returns["not_filed"]:
        said.append("A claim is made after the returns are filed, and these are not recorded as filed here: " + ", ".join(_month_words(p) for p in returns["not_filed"]) + ".")
    gap = books.zero_rated_in_3_1b - returns["zero_rated_declared_paise"]
    if abs(gap) >= 100:
        said.append(f"The books hold {rupee_text(books.zero_rated_in_3_1b)} of zero-rated supplies in these months and the saved returns declare "
                    f"{rupee_text(returns['zero_rated_declared_paise'])}. The portal goes by the returns, so settle the difference first.")
    if claim == EXPORTS and any(d["goods_paise"] for d in mine):
        said.append("Exported goods count at the lower of the invoice value and the FOB value on the shipping bill. The books hold only the invoice value: where a shipping "
                    "bill is lower, enter the difference to take off.")
        if window["start"] < rule.CHANGED_ON.isoformat():
            said.append("For goods sent before 1 November 2026 the value is also limited to 1.5 times what like goods sell for in India. Take off anything above that too.")
        without = [d["number"] for d in mine if d["goods_paise"] > 0 and not (d["shipping_bill_no"] and d["shipping_bill_date"])]
        if without:
            said.append(f"{len(without)} export {'invoice has' if len(without) == 1 else 'invoices have'} no shipping bill recorded, and the statement needs one for each: "
                        + ", ".join(without[:5]) + ("" if len(without) <= 5 else f" and {len(without) - 5} more") + ".")
    if any(d["goods_paise"] for d in mine):
        said.append("No refund is given on goods that bear export duty, or where drawback of central tax is taken. The books do not mark them: enter their value as goods not "
                    "claimed for. They stay in the total turnover.")
    waiting = sorted({d["number"] for d in mine if d["services_paise"] > 0 and d["kind"] == "Invoice" and d["id"] not in {p["invoice_id"] for p in paid}})
    if waiting:
        said.append("No payment is set against these service invoices in these months, so they wait for the claim of the month they are paid in: "
                    + ", ".join(waiting[:5]) + ("" if len(waiting) <= 5 else f" and {len(waiting) - 5} more") + ".")
    if any(p["tax_withheld"] for p in paid):
        said.append("A customer withheld tax from a payment counted here. Only the money received is counted.")
    if paid:
        said.append("A service counts when it is both invoiced and paid for, the invoice's date standing for the day the service was completed. A payment not set against an "
                    "invoice does not count. The statement needs the bank's realisation or remittance certificate for each.")
    if claim == INVERTED:
        said.append("Only a rate of sale lower than the rate on the inputs is inverted. Some goods and services are kept out of this refund by notification, and that list is not "
                    "held here: check it before claiming.")
    if refund_paise < rule.LEAST_PAID_PAISE:
        said.append("A refund of less than Rs. 1,000 is not paid.")
    said.append("The amount claimed is taken out of the electronic credit ledger when you apply, so it cannot be more than the balance there on that day.")
    return said
