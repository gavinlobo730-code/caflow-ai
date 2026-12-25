"""The robot's advance tax: each instalment paid on its due date, from an estimate the product's own engine computes (POST-A-648).

BY THE PRODUCT'S OWN CALENDAR. The company's "Advance Tax" engagement gives it the instalments the calendar holds (none for a
date before the company was incorporated, POST-A-663). On each instalment's due date, or the working day before it, the robot
estimates the year's tax and pays what the instalment still requires.

THE ESTIMATE IS A CA'S, AND EVERY FIGURE IN IT IS THE PRODUCT'S. The year's profit is the profit and loss account to the end
of the last month, scaled to the months the company trades in that year; the tax on it is the product's engine
(`/api/income-tax/compute`, a company under the regime in `company.TAX_REGIME`); what the instalment requires is the product's
advance-tax schedule (`/api/income-tax/advance-tax/compute`). The robot holds no rate and no percentage of its own.

THE MONEY. The challan is paid from the bank, so the bank statement brings a line for it, which the robot posts to the Advance
Income Tax account; the payment is recorded in the advance-tax register with the challan's serial, which closes the
instalment's deadline (the register's own door does that).

LOOKS BEFORE IT WRITES. The register is read once a night; an instalment already paid is not paid again.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Optional

from domain.practice.compliance_overdue import is_settled
from scripts.robot_ca import company as co
from scripts.robot_ca.api import free_account_code, id_of, rows
from scripts.robot_ca.payroll import challan_serial, on_or_before

ADVANCE_TAX_ACCOUNT = "Advance Income Tax"


def _day(value) -> Optional[date]:
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def fy_of(d: date) -> str:
    start = d.year if d.month >= 4 else d.year - 1
    return f"{start}-{(start + 1) % 100:02d}"


def trading_months(fy: str, through: Optional[date] = None) -> int:
    """The months of a financial year the company trades in, from its first month (or April) to March, or to `through`."""
    start_year = int(fy[:4])
    first = max(date(start_year, 4, 1), date(co.START.year, co.START.month, 1))
    last = through or date(start_year + 1, 3, 1)
    return max(0, (last.year - first.year) * 12 + last.month - first.month + 1)


class Tax:
    """Advance tax. `setup(client_id, bank_account_id)` once a night, then `read_deadlines()`, then `day(d)` each day."""

    def __init__(self, api, payroll, say=print):
        self.api, self.payroll, self.say = api, payroll, say
        self.client = ""
        self.deadlines: list[dict] = []
        self.paid: dict[str, list[dict]] = {}
        self.account = ""
        self.done = {"advance_tax_paid": 0}

    def setup(self, client_id: str) -> None:
        self.client = client_id
        self.api.doing = "setting up the advance tax account"
        chart = rows(self.api.get("/api/accounting/accounts", {"client_id": client_id}), "accounts")
        found = next((str(a["id"]) for a in chart if (a.get("account_name") or a.get("name")) == ADVANCE_TAX_ACCOUNT), None)
        self.account = found or id_of(self.api.post(f"/api/accounting/accounts?client_id={client_id}", {
            "name": ADVANCE_TAX_ACCOUNT, "code": free_account_code(self.api, "1401"), "account_type": "Asset",
            "account_subtype": "Short-term Loans and Advances"}))

    def read_deadlines(self, until: date) -> None:
        self.api.doing = "reading the advance tax deadlines"
        self.deadlines = [o for o in rows(self.api.get("/api/compliance/obligations", {
            "client_id": self.client, "compliance_type": "Income Tax"}), "obligations")
            if o.get("obligation_type") == "ADVANCE_TAX" and not is_settled(o.get("status"))]
        # EVERY YEAR THE COMPANY HAS TRADED IN, not only a year with a deadline still open: a settled year's payments are still on its bank and
        # still paid towards its tax. Until 25-12-2026 the robot forgot them once the last instalment was paid, so in October 2026 it paid the
        # whole of FY 2025-26's tax a second time and sent bank statements whose balance was too high by those instalments.
        years = {fy_of(_day(o["due_date"])) for o in self.deadlines if _day(o.get("due_date"))}
        years |= {f"{y}-{(y + 1) % 100:02d}" for y in range(int(fy_of(co.START)[:4]), int(fy_of(until)[:4]) + 1)}
        for fy in sorted(years):
            self.api.doing = f"reading the advance tax paid for {fy}"
            self.paid[fy] = [r for r in rows(self.api.get("/api/income-tax/advance-tax", {"client_id": self.client, "fy": fy}))
                             if int(r.get("paid_amount_paise") or 0) > 0]

    def day(self, d: date) -> None:
        for o in sorted(self.deadlines, key=lambda o: str(o.get("due_date"))):
            due = _day(o.get("due_date"))
            if due is None or on_or_before(due) != d or is_settled(o.get("status")):
                continue
            self.pay(fy_of(due), due, d)
            o["status"] = "Filed"

    def pay(self, fy: str, due: date, d: date) -> None:
        month_end = date(d.year, d.month, 1) - timedelta(days=1)
        months = trading_months(fy, date(month_end.year, month_end.month, 1))
        self.api.doing = f"reading the profit to date for the {due} instalment"
        pl = self.api.get("/api/accounting/profit-loss", {
            "client_id": self.client, "start_date": f"{fy[:4]}-04-01", "end_date": month_end.isoformat()}) or {}
        to_date = int(pl.get("net_profit_paise") or 0)
        projected = max(0, to_date * trading_months(fy) // months) if months else 0
        self.api.doing = f"estimating the year's tax for the {due} instalment"
        computed = self.api.post("/api/income-tax/compute", {
            "entity_type": "Private Limited", "company_regime": co.TAX_REGIME, "fy": fy, "client_id": self.client,
            "business_income_paise": projected}) or {}
        tax = int(((computed.get("tax") or {}).get("total_tax_paise")) or 0)
        installments = [{"installment_number": int(r["installment_number"]), "paid_amount_paise": int(r["paid_amount_paise"]),
                         "paid_date": str(r["paid_date"])[:10], "challan_number": r.get("challan_number")}
                        for r in self.paid.get(fy, [])]
        self.api.doing = f"working out what the {due} instalment requires"
        schedule = self.api.post("/api/income-tax/advance-tax/compute", {
            "fy": fy, "estimated_tax_paise": tax,
            "installments": [{k: v for k, v in i.items() if k != "challan_number"} for i in installments]}) or {}
        row = next((i for i in schedule.get("installments") or [] if str(i.get("due_date")) == due.isoformat()), None)
        if row is None:
            raise SystemExit(f"robot: the product's advance-tax schedule for {fy} has no instalment due on {due}; stopping")
        owed = int(row.get("required_cumulative_paise") or 0) - int(row.get("actual_cumulative_paid_paise") or 0)
        owed = -(-owed // 100) * 100 if owed > 0 else 0   # a challan is paid in whole rupees, never less than owed
        if owed:
            serial = challan_serial("advance-tax", fy, due.isoformat())
            installments.append({"installment_number": int(row["installment_number"]), "paid_amount_paise": owed,
                                 "paid_date": d.isoformat(), "challan_number": serial})
            self.paid.setdefault(fy, []).append(installments[-1])
        self.api.doing = f"recording the advance tax paid for the {due} instalment"
        self.api.post("/api/income-tax/advance-tax", {"client_id": self.client, "fy": fy, "estimated_tax_paise": tax,
                                                      "installments": installments})
        self.done["advance_tax_paid"] += 1 if owed else 0

    def lines(self, until: date) -> list[tuple[date, str, int]]:
        out = []
        for payments in self.paid.values():
            for p in payments:
                on = _day(p.get("paid_date"))
                if on and on <= until and int(p.get("paid_amount_paise") or 0) > 0:
                    out.append((on, f"ADVANCE TAX CHALLAN {p.get('challan_number')}", -int(p["paid_amount_paise"])))
        return out

    def settle(self, t: dict, words: list[str]) -> bool:
        if " ".join(words[:3]) != "ADVANCE TAX CHALLAN":
            return False
        self.payroll._post_to(str(t["id"]), self.account)
        return True
