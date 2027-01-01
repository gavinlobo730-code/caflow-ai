"""What each late filing on a member's clients cost in fee and interest (POST-B-344, its last measure).

The filings are the ones `public.team_performance` counts, listed by `public.team_late_filings` (migration 961). For each, the facts are read from the return the CA
saved here and the figure is worked by the engine the product already has for that return. Nothing is worked from the books again: a return that was filed late was
filed on the figures saved then. Where no filed return is saved, or a fact is missing, there is no figure and the answer says which.

A READ HERE IS BATCHED by the kinds of return that were late, so a firm's year is a handful of reads whatever the number of filings; an LLP's form alone is worked
one at a time, from its own papers.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from types import SimpleNamespace
from typing import Any, Callable, Optional

from fastapi import HTTPException

from core.db_paging import fetch_all_in
from core.exceptions import refusal_sentence
from core.ist_clock import ist_fy_label
from domain.compliance import dates_in_force
from domain.compliance.due_date_extensions import CLOCK_LATE_FEE
from domain.compliance_engine import MONTHLY, QUARTERLY
from domain.compliance_names import name_of
from domain.gst import hsn_digits, late_filing
from domain.income_tax import late_return_fee, statutory_rates
from domain.income_tax.advance_tax_interest_engine import compute_234a_interest
from domain.income_tax.assessee import assessee_kind_for_entity_type, is_entity
from domain.mca.annual_filing_pack import ADDITIONAL_FEE_A_DAY_PAISE
from domain.practice.late_cost import LateCost, no_figure
from domain.tds.interest import fee_234e

_SEVERAL = "This client files for more than one registration, and which of them was late is not kept with the filing."
_NOT_SAVED = "No filed return is saved here for this period, so there is nothing to work it from."
_CAP_ASSUMED = "No turnover is recorded for the year before, so the lowest limit on the fee was taken. It may be more."


def _day(value: Any) -> date:
    return date.fromisoformat(str(value)[:10])


def _months(row: dict) -> list[str]:
    """The MMYYYY keys a return for this period can be saved under: a quarter's is kept under one of its months."""
    y, m = _day(row["period_start"]).year, _day(row["period_start"]).month
    end = _day(row["period_end"])
    out = []
    while (y, m) <= (end.year, end.month):
        out.append(f"{m:02d}{y}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


class Facts:
    """The saved returns, challans and turnovers the late filings need, each table read once and only where a filing asks for it."""

    def __init__(self, db: Any, firm_id: str, rows: list[dict]) -> None:
        self.db, self.firm_id = db, firm_id
        self._clients: dict[str, set[str]] = defaultdict(set)
        for r in rows:
            self._clients[r["obligation_type"]].add(r["client_id"])
        self._challans = sorted({str(i) for r in rows for i in r.get("closing_tds_challan_ids") or []})
        self._held: dict[str, list[dict]] = {}

    def _of(self, *kinds: str) -> list[str]:
        return sorted(set().union(*(self._clients.get(k, set()) for k in kinds)))

    def _once(self, name: str, read: Callable[[], list[dict]]) -> list[dict]:
        if name not in self._held:
            self._held[name] = read()
        return self._held[name]

    def gst_returns(self, row: dict, return_type: str) -> list[dict]:
        rows = self._once("gstr1_returns", lambda: fetch_all_in(
            lambda: self.db.table("gstr1_returns").select("id, client_id, gstin, period, return_type, financial_year, total_taxable_paise, total_tax_paise")
            .eq("firm_id", self.firm_id).eq("status", "submitted"), "client_id", self._of("GSTR1", "GSTR9", "GSTR9C"), label="late_filing_cost.gstr1_returns"))
        return [r for r in rows if r["client_id"] == row["client_id"] and (r.get("return_type") or "gstr1") == return_type]

    def gstr3b(self, row: dict) -> list[dict]:
        rows = self._once("gstr3b_returns", lambda: fetch_all_in(
            lambda: self.db.table("gstr3b_returns").select("id, client_id, gstin, period, summary_json, cash_payable_paise").eq("firm_id", self.firm_id).eq("status", "submitted"),
            "client_id", self._of("GSTR3B"), label="late_filing_cost.gstr3b_returns"))
        return [r for r in rows if r["client_id"] == row["client_id"] and r.get("period") in _months(row)]

    def turnover_before(self, client_id: str, period_start: date) -> Optional[int]:
        """The turnover of the year before the period's, which sets the limit on the fee; the same store the return itself reads."""
        fy = hsn_digits.governing_financial_year(period_start.isoformat())
        rows = self._once("client_gst_turnover", lambda: fetch_all_in(
            lambda: self.db.table("client_gst_turnover").select("id, client_id, financial_year, aggregate_turnover_paise").eq("firm_id", self.firm_id),
            "client_id", self._of("GSTR1", "GSTR3B"), label="late_filing_cost.turnover"))
        return next((int(r["aggregate_turnover_paise"]) for r in rows if r["client_id"] == client_id and r["financial_year"] == fy), None)

    def tds_statements(self, row: dict) -> list[dict]:
        kinds = ("TDS24Q", "TDS26Q", "TDS27Q", "TDS27EQ")
        rows = self._once("tds_returns", lambda: fetch_all_in(
            lambda: self.db.table("tds_returns").select("id, client_id, return_type, financial_year, quarter, total_deductions_paise").eq("firm_id", self.firm_id).eq("status", "filed"),
            "client_id", self._of(*kinds), label="late_filing_cost.tds_returns"))
        fy, quarter = _fy_and_quarter(row)
        return [r for r in rows if r["client_id"] == row["client_id"] and r["return_type"] == row["obligation_type"][3:]
                and r["financial_year"] == fy and r["quarter"] == quarter]

    def challans(self, ids: list) -> list[dict]:
        rows = self._once("tds_challans", lambda: fetch_all_in(
            lambda: self.db.table("tds_challans").select("id, interest_paise").eq("firm_id", self.firm_id), "id", self._challans, label="late_filing_cost.tds_challans"))
        return [r for r in rows if str(r["id"]) in {str(i) for i in ids}]

    def payers_own_statements(self, row: dict) -> list[dict]:
        """The statements of the month this obligation is for (POST-A-592), each with the figures kept when it was recorded as filed."""
        rows = self._once("tds_challan_statements", lambda: fetch_all_in(
            lambda: self.db.table("tds_challan_statements").select("id, client_id, event_on, deducted_on, figures").eq("firm_id", self.firm_id).eq("status", "filed"),
            "client_id", self._of("TDS_CHALLAN_STATEMENT"), label="late_filing_cost.tds_challan_statements"))
        return [r for r in rows if r["client_id"] == row["client_id"] and str(r.get("deducted_on") or r["event_on"])[:7] == str(row["period_start"])[:7]]

    def itr(self, row: dict) -> tuple[Optional[dict], Optional[dict]]:
        """The original return filed for the year, and the computation it was filed on."""
        filings = self._once("itr_filings", lambda: fetch_all_in(
            lambda: self.db.table("itr_filings").select("id, client_id, financial_year, return_type, status, computation_snapshot_id").eq("firm_id", self.firm_id).eq("status", "filed"),
            "client_id", self._of("ITR"), label="late_filing_cost.itr_filings"))
        filing = next((f for f in filings if f["client_id"] == row["client_id"] and f["financial_year"] == _fy(row) and (f.get("return_type") or "original") == "original"), None)
        snapshots = self._once("tax_computation_snapshots", lambda: fetch_all_in(
            lambda: self.db.table("tax_computation_snapshots").select("id, taxable_income_paise, tax_liability_paise, tds_deducted_paise, advance_tax_paid_paise, computation_json")
            .eq("firm_id", self.firm_id), "id", [f["computation_snapshot_id"] for f in filings if f.get("computation_snapshot_id")], label="late_filing_cost.snapshots"))
        return filing, next((s for s in snapshots if filing and s["id"] == filing.get("computation_snapshot_id")), None)

    def gstr9c(self, client_id: str, gstin: str, fy: str) -> dict:
        rows = self._once("the 9C papers", lambda: fetch_all_in(
            lambda: self.db.table("gstr9c_reconciliations").select("id, client_id, gstin, financial_year, gstr9c_required, turnover_in_state_paise")
            .eq("firm_id", self.firm_id).is_("deleted_at", "null"), "client_id", self._of("GSTR9", "GSTR9C"), label="late_filing_cost.gstr9c"))
        return next((r for r in rows if r["client_id"] == client_id and r["gstin"] == gstin and r["financial_year"] == fy), {})


def _fy(row: dict) -> str:
    """The financial year the filing is FOR, from its period and never from the day it fell due."""
    return ist_fy_label(str(row["period_end"])[:10])


def _fy_and_quarter(row: dict) -> tuple[str, str]:
    return _fy(row), f"Q{((_day(row['period_end']).month - 4) % 12) // 3 + 1}"


def _one(returns: list[dict]) -> tuple[Optional[dict], Optional[LateCost]]:
    """The one saved return, or why there is not one to work from."""
    if not returns:
        return None, LateCost(why=_NOT_SAVED)
    if len({r.get("gstin") for r in returns}) > 1:
        return None, LateCost(why=_SEVERAL)
    return returns[0], None


def _frequency(row: dict) -> str:
    return QUARTERLY if len(_months(row)) > 1 else MONTHLY


def _gst_fee(fee: Any) -> tuple[Optional[int], Optional[str]]:
    """(the fee, what is not certain about it), from the engine's answer: a refusal is a dict, in its own words."""
    if isinstance(fee, dict):
        return None, fee.get("reason") or fee.get("refused") or "The late fee of this year is not held here."
    if fee.cap_gap and not fee.fee_paise:
        return None, "The limit on this fee goes by the turnover in the State, which is not recorded."
    return fee.fee_paise, _CAP_ASSUMED if fee.turnover_band_assumed and fee.capped else None


def _gstr1(facts: Facts, row: dict) -> LateCost:
    saved, why = _one([r for r in facts.gst_returns(row, "gstr1") if r.get("period") in _months(row)])
    if saved is None:
        return why or no_figure("GSTR1")
    start, end, state = _day(row["period_start"]), _day(row["period_end"]), str(saved.get("gstin") or "")[:2] or None
    freq = _frequency(row)
    fee, doubt = _gst_fee(late_filing.late_fee(
        return_type="gstr1", financial_year=ist_fy_label(start.isoformat()), due_date=dates_in_force.gstr1(end.year, end.month, freq, state, clock=CLOCK_LATE_FEE),
        filed_on=_day(row["filed_date"]), is_nil_return=not (saved.get("total_taxable_paise") or saved.get("total_tax_paise")),
        tax_period_start=start, quarterly=freq == QUARTERLY, aggregate_turnover_paise=facts.turnover_before(row["client_id"], start), state_code=state))
    return LateCost(fee_paise=fee, basis="Late fee under CGST Act section 47, central and State.", why=doubt)


def _gstr3b(facts: Facts, row: dict) -> LateCost:
    from services.gst_return_service import late_filing_block
    saved, why = _one(facts.gstr3b(row))
    if saved is None:
        return why or no_figure("GSTR3B")
    by_head = (saved.get("summary_json") or {}).get("payment_by_head") or {}
    if not by_head:
        return LateCost(why="The saved return does not hold what was paid in cash under each head, which the interest is worked on.")
    cash, payable = by_head.get("cash") or {}, by_head.get("payable") or {}
    figures = SimpleNamespace(cash_payable_igst=int(cash.get("igst") or 0), cash_payable_cgst=int(cash.get("cgst") or 0), cash_payable_sgst=int(cash.get("sgst") or 0),
                              cash_payable_cess=int(cash.get("cess") or 0), outward_taxable_cgst=int(payable.get("cgst") or 0), rcm_cgst=0, operator_cash_cgst=0)
    end, state = _day(row["period_end"]), str(saved.get("gstin") or "")[:2] or None
    block = late_filing_block(figures, f"{end.month:02d}{end.year}", _day(row["filed_date"]), frequency=_frequency(row), state_code=state,
                              aggregate_turnover_paise=facts.turnover_before(row["client_id"], _day(row["period_start"])))
    fee = block["late_fee"]
    refused = "fee_paise" not in fee
    doubt = (fee.get("reason") or fee.get("refused")) if refused else _CAP_ASSUMED if fee["turnover_band_assumed"] and fee["capped"] else None
    return LateCost(fee_paise=None if refused else fee["fee_paise"], interest_paise=block["interest_total_paise"], why=doubt,
                    basis="Late fee under CGST Act section 47 and interest under section 50(1) on the tax paid in cash.")


def _annual_gst(facts: Facts, row: dict) -> LateCost:
    """The GSTR-9's own days, or for a GSTR-9C the days it came after the GSTR-9: one fee, for the complete annual return (Circular 246/03/2025-GST)."""
    from services.gstr9c_service import annual_fee, gstr9_furnished_on
    fy = _fy(row)
    saved, why = _one([r for r in facts.gst_returns(row, "gstr9") if r.get("financial_year") == fy])
    if saved is None:
        return why or no_figure("GSTR9")
    recon = facts.gstr9c(row["client_id"], saved["gstin"], fy)
    filed, nine_c = _day(row["filed_date"]), row["obligation_type"] == "GSTR9C"
    first = (gstr9_furnished_on(facts.db, facts.firm_id, row["client_id"], saved["gstin"], fy) or filed) if nine_c else filed

    def to(required: bool, on: Optional[date]) -> tuple[Optional[int], Optional[str]]:
        return _gst_fee(annual_fee(facts.db, facts.firm_id, row["client_id"], saved["gstin"], fy, first, turnover_in_state_paise=recon.get("turnover_in_state_paise"),
                                   gstr9c_required=required, gstr9c_furnished_on=on)[0])
    fee, doubt = to(False, None)
    if nine_c:
        whole, doubt = to(True, filed)
        fee = None if whole is None or fee is None else whole - fee
    basis = "Late fee under CGST Act section 47(2)" + (", for the days the GSTR-9C came after the GSTR-9." if nine_c else ".")
    return LateCost(fee_paise=fee, basis=basis, why=doubt)


def _tds_statement(facts: Facts, row: dict) -> LateCost:
    saved = facts.tds_statements(row)
    if not saved:
        return LateCost(why=_NOT_SAVED)
    fy, quarter = _fy_and_quarter(row)
    fee = fee_234e(due_date=dates_in_force.tds_return(quarter, int(fy[:4]) + 1, row["obligation_type"], clock=CLOCK_LATE_FEE), filed_on=_day(row["filed_date"]),
                   tax_deductible_paise=sum(int(r.get("total_deductions_paise") or 0) for r in saved), financial_year=fy)
    return LateCost(fee_paise=fee.fee_paise, basis="The fee for a late statement: ₹200 a day, up to the tax in it.")


def _tds_deposit(facts: Facts, row: dict) -> LateCost:
    ids = row.get("closing_tds_challan_ids") or []
    paid = sum(int(c.get("interest_paise") or 0) for c in facts.challans(ids)) if ids else 0
    if paid:
        return LateCost(interest_paise=paid, basis="The interest recorded on the challans that paid it.")
    return LateCost(why="No interest is recorded on the challans that paid this month late, though interest is charged for it.")


def _own_statement(facts: Facts, row: dict) -> LateCost:
    late = [((r.get("figures") or {}).get("prepared") or {}).get("late") or {} for r in facts.payers_own_statements(row)]
    if not late:
        return LateCost(why=_NOT_SAVED)
    return LateCost(fee_paise=sum(int(x.get("fee_paise") or 0) for x in late), interest_paise=sum(int(x.get("interest_paise") or 0) for x in late),
                    basis="The fee and interest worked on each of the month's statements when it was recorded as filed.")


def _relief_for_tax_paid_abroad(computed: dict) -> int:
    """The credit the computation took off the tax: section 234A(1)(iii) and (iv) charge interest on what is left after it."""
    payable = (computed.get("computation_json") or {}).get("payable") or {}
    return int(payable.get("relief_90_90a_paise") or 0) + int(payable.get("relief_91_paise") or 0)


def _itr(facts: Facts, row: dict) -> LateCost:
    _filing, computed = facts.itr(row)
    fy, filed, due = _fy(row), _day(row["filed_date"]), _day(row["due_date"])
    kind, _refusal = assessee_kind_for_entity_type(row.get("entity_type"))
    income = None if computed is None else int(computed.get("taxable_income_paise") or 0)
    # A society's record does not say which of the two it is; the computation does. A co-operative society has no exemption limit, so any income has to be returned.
    computed_as = (((computed or {}).get("computation_json") or {}).get("assessee") or {}).get("kind")
    exempt = 0 if computed_as == "cooperative_society" else statutory_rates.rates_for(fy).new_regime_slabs[0].upto_paise or 0
    fee, said = late_return_fee.late_return_fee(fy, income, always_files=bool(kind and is_entity(kind)), exempt_up_to_paise=exempt)
    interest = None if computed is None else compute_234a_interest(
        tax_on_total_income_paise=int(computed.get("tax_liability_paise") or 0), tds_tcs_paise=int(computed.get("tds_deducted_paise") or 0),
        advance_tax_paid_paise=int(computed.get("advance_tax_paid_paise") or 0), relief_paise=_relief_for_tax_paid_abroad(computed),
        due_date=due, return_furnished_on=filed).interest_paise
    return LateCost(fee_paise=fee, interest_paise=interest, why=None if fee is not None else said,
                    basis="The fee for a late return, and interest on the tax still unpaid when it was due." if fee is not None or interest is not None else None)


def _audit(_facts: Facts, row: dict) -> LateCost:
    fee, said = late_return_fee.late_audit_report_fee(_fy(row), _day(row["due_date"]), _day(row["filed_date"]))
    return LateCost(fee_paise=fee, basis=None if fee is None else f"The fee for a late audit report under {said}.", why=said if fee is None else None)


def _company_form(_facts: Facts, row: dict) -> LateCost:
    days = (_day(row["filed_date"]) - _day(row["due_date"])).days
    return LateCost(fee_paise=days * ADDITIONAL_FEE_A_DAY_PAISE, basis="The Registrar's additional fee: ₹100 for each day. A scheme that gave up part of it is not read here.")


def _llp_form(facts: Facts, row: dict) -> LateCost:
    from services import llp_annual_service
    build = llp_annual_service.form_8 if row["obligation_type"] == "LLP_FORM_8" else llp_annual_service.form_11
    try:
        cost = build(facts.db, facts.firm_id, row["client_id"], _fy(row), _day(row["filed_date"]))["cost"]
    except HTTPException as refused:
        # The form cannot be prepared (a balance sheet that does not balance, say), and its reason is why there is no figure.
        return LateCost(why=refusal_sentence(refused))
    return LateCost(fee_paise=cost["late_fee_paise"], basis="The Registrar's additional fee, by the partners' contribution and the days late.", why=cost["why"])


_ENGINES: dict[str, Callable[[Facts, dict], LateCost]] = {
    "GSTR1": _gstr1, "GSTR3B": _gstr3b, "GSTR9": _annual_gst, "GSTR9C": _annual_gst,
    "TDS24Q": _tds_statement, "TDS26Q": _tds_statement, "TDS27Q": _tds_statement, "TDS27EQ": _tds_statement,
    "TDS_SALARY_DEPOSIT": _tds_deposit, "TDS_NON_SALARY_DEPOSIT": _tds_deposit, "TCS_DEPOSIT": _tds_deposit, "TDS_CHALLAN_STATEMENT": _own_statement,
    "ITR": _itr, "TAX_AUDIT": _audit, "MCA_AOC4": _company_form, "MCA_MGT7": _company_form, "LLP_FORM_8": _llp_form, "LLP_FORM_11": _llp_form,
}


def late_filings(db: Any, firm_id: str, start: str, end: str, client_ids: Optional[list[str]]) -> list[dict]:
    """The filings counted as late, each with what it cost."""
    rows = db.rpc("team_late_filings", {"p_firm_id": firm_id, "p_from": start, "p_to": end, "p_client_ids": client_ids}).execute().data
    rows = rows if isinstance(rows, list) else []
    facts = Facts(db, firm_id, rows)
    out = []
    for r in rows:
        engine = _ENGINES.get(r["obligation_type"])
        cost = engine(facts, r) if engine and r.get("period_start") and r.get("period_end") else no_figure(r["obligation_type"])
        out.append({k: r.get(k) for k in ("id", "client_id", "client_name", "obligation_type", "due_date", "filed_date", "members")}
                   | {"what": r.get("period_label") or name_of(r["obligation_type"]), "days_late": (_day(r["filed_date"]) - _day(r["due_date"])).days, "cost": cost.as_dict()})
    return out
