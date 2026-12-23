"""The robot's year end: the section 32 blocks, the tax provision, the statements and the closing of each financial year; then the
AGM, its MCA forms and the return of income (POST-A-648, stage 5).

ON DAYS A CA WOULD CHOOSE, FROM THE PRODUCT'S OWN FIGURES. For a year that ended on 31 March:
  30 April  the income-tax blocks: each asset is put in its section 32 block at the rate Appendix I to the Income-tax Rules
            gives (read in the stored copy: III(1) machinery and plant, 15 per cent; III(5) computers, 40 per cent);
  29 May    the closing: the year-end engagement, the bridge from the books' profit to taxable income (the product's, which
            reads the section 32 working itself and says when it is incomplete), the tax on it from the engine, the provision
            for it posted as a year-end adjustment dated 31 March, the statements, and the engagement taken through review and
            approval to locked, which closes the year;
  25 Sep    the AGM, recorded on the company (POST-A-664), which dates its AOC-4 and MGT-7;
  ADT-1 on 5 October, AOC-4 on 20 October and MGT-7 on 20 November, each created and recorded as filed through the MCA
            tracker's own completion, under the SIM-NOT-FILED reference (the MCA walk-through that recorded them was retired on
            17-12-2026, POST-A-476: no software can file an MCA form), with the due dates the product's own MCA calendar gives
            for the AGM;
  12 Oct    the self-assessment tax: the engine's tax less the advance tax paid, with the interest under sections 234A, 234B
            and 234C the product computes for the instalments as paid and the return's day (POST-A-648), by challan, recorded
            and posted from the bank;
  15 Oct    the return of income (ITR-6): the computation saved and marked reviewed, the return created, taken through its
            reviews, walked through and recorded.
A day that falls on a Sunday moves to the working day before it.

LOOKS BEFORE IT WRITES. Every step reads what is there first, so a night that stopped resumes without a duplicate.

WHAT IT DOES NOT DO YET: the second year's opening written-down values are read when that year comes.
"""
from __future__ import annotations

from datetime import date
from scripts.robot_ca import company as co
from scripts.robot_ca.api import free_account_code, id_of, rows
from scripts.robot_ca.payroll import BSR_CODE, challan_serial, on_or_before
from scripts.robot_ca.reference import honest_reference
from scripts.robot_ca.tax import fy_of

CURRENT_TAX = "Current Tax"
PROVISION = "Provision for Income Tax"

#: Appendix I to the Income-tax Rules 1962 (Part A, III), read in docs/compliance/sources/income-tax/: the block each of the
#: product's categories is in, under the name the product records it by (`block_names`), and its rate.
BLOCKS = {
    "Plant & Machinery": ("Plant and machinery 15%", 15),
    "Computer & IT Equipment": ("Plant and machinery 40%", 40),
}


def year_end(fy: str) -> date:
    return date(int(fy[:4]) + 1, 3, 31)


def schedule(fy: str) -> dict[str, date]:
    """The days of a year's year end, each moved to the working day before a Sunday."""
    y = int(fy[:4]) + 1
    days = {"blocks": date(y, 4, 30), "close": date(y, 5, 29), "agm": date(y, 9, 25), "ADT-1": date(y, 10, 5),
            "sa_tax": date(y, 10, 12), "itr": date(y, 10, 15), "AOC-4": date(y, 10, 20), "MGT-7": date(y, 11, 20)}
    return {k: on_or_before(v) for k, v in days.items()}


def _deep(value, key: str):
    """Every value of `key` anywhere in a nested answer."""
    if isinstance(value, dict):
        for k, v in value.items():
            if k == key:
                yield v
            yield from _deep(v, key)
    elif isinstance(value, list):
        for v in value:
            yield from _deep(v, key)


class YearEnd:
    """Stage 5. `setup(client_id)` once a night, then `day(d)` after the other stages' day."""

    def __init__(self, api, books, assets, tax, say=print):
        self.api, self.books, self.assets, self.tax, self.say = api, books, assets, tax, say
        self.client = ""
        self.accounts: dict[str, str] = {}
        self.sa_paid: list[dict] = []
        self._computed: tuple[dict, dict] = ({}, {})
        self.done = {"years_closed": 0, "agm": 0, "mca_forms": 0, "returns_of_income": 0}

    def setup(self, client_id: str, until: date) -> None:
        self.client = client_id
        for fy in self._years_ended_before(until):
            self.api.doing = f"reading the self-assessment tax paid for {fy}"
            for c in rows(self.api.get("/api/income-tax/self-assessment", {"client_id": client_id, "fy": fy}),
                          "challans"):
                self.sa_paid.append({"paid_date": str(c.get("deposit_date"))[:10], "challan_number": c.get("challan_serial_no"),
                                     "paid_amount_paise": int(c.get("total_paise") or 0)})
        self.api.doing = "setting up the tax accounts"
        chart = rows(self.api.get("/api/accounting/accounts", {"client_id": client_id}), "accounts")
        have = {(a.get("account_name") or a.get("name")): str(a["id"]) for a in chart}
        for name, code, kind, subtype in ((CURRENT_TAX, "6301", "Expense", "Tax Expense"),
                                          (PROVISION, "2701", "Liability", "Short-term Provisions")):
            if name not in have:
                have[name] = id_of(self.api.post(f"/api/accounting/accounts?client_id={client_id}", {
                    "name": name, "code": free_account_code(self.api, code), "account_type": kind, "account_subtype": subtype}))
        self.accounts = have

    def day(self, d: date) -> None:
        for fy in self._years_ended_before(d):
            days = schedule(fy)
            if d == days["blocks"]:
                self.blocks(fy)
            if d == days["close"]:
                self.close(fy)
            if d == days["agm"]:
                self.agm(fy, days["agm"])
            for form in ("ADT-1", "AOC-4", "MGT-7"):
                if d == days[form]:
                    self.mca_form(fy, form, days["agm"], d)
            if d == days["sa_tax"]:
                self.self_assessment(fy, d)
            if d == days["itr"]:
                self.return_of_income(fy, d)

    def _years_ended_before(self, d: date) -> list[str]:
        first = fy_of(co.START)
        out, fy = [], first
        while year_end(fy) < d:
            out.append(fy)
            y = int(fy[:4]) + 1
            fy = f"{y}-{(y + 1) % 100:02d}"
        return out

    # ── the income-tax blocks ─────────────────────────────────────────────────────────────────────────────────────────────
    def blocks(self, fy: str) -> None:
        if fy != fy_of(co.START):
            raise SystemExit(f"robot: the blocks of {fy} need the last year's closing written-down values, which this stage "
                             "does not read yet; stopping")
        for key, rate in BLOCKS.values():
            self.api.doing = f"recording the {key} block for {fy}"
            self.api.put("/api/income-tax/section-32/blocks", {
                "client_id": self.client, "financial_year": fy, "block_key": key, "rate_percent": rate,
                "opening_wdv_paise": 0, "assets_remain": True})
        for asset in co.ASSETS:
            row = self.assets.register.get(asset.name) or {}
            key = BLOCKS[asset.category][0]
            if row.get("id") and row.get("it_block_key") != key:
                self.api.doing = f"putting the {asset.name} in its block"
                self.api.patch(f"/api/fixed-assets/{row['id']}", {"it_block_key": key})
                row["it_block_key"] = key

    # ── the closing ───────────────────────────────────────────────────────────────────────────────────────────────────────
    def _engagement(self, fy: str) -> dict:
        self.api.doing = f"finding the year end of {fy}"
        found = [e for e in rows(self.api.get("/api/year-end/engagements", {"client_id": self.client}), "engagements")
                 if e.get("financial_year") == fy]
        if found:
            return found[0]
        self.api.doing = f"opening the year end of {fy}"
        return self.api.post("/api/year-end/engagements", {"client_id": self.client, "financial_year": fy}) or {}

    def tax_for(self, fy: str) -> int:
        self.api.doing = f"bridging the books' profit for {fy} to taxable income"
        bridge = self.api.post("/api/income-tax/book-to-tax-bridge", {"client_id": self.client, "fy": fy}) or {}
        if bridge.get("incomplete"):
            raise SystemExit(f"robot: the product's bridge to taxable income for {fy} is incomplete, and a CA would stop here: "
                             f"{str(bridge.get('gaps') or bridge.get('why_incomplete') or '')[:300]}")
        self.api.doing = f"computing the tax for {fy}"
        computed = self.api.post("/api/income-tax/compute", {
            "entity_type": "Private Limited", "company_regime": co.TAX_REGIME, "fy": fy, "client_id": self.client,
            "business_income_paise": max(0, int(bridge.get("taxable_income_paise") or 0))}) or {}
        self._computed = (bridge, computed)
        return int(((computed.get("tax") or {}).get("total_tax_paise")) or 0)

    def close(self, fy: str) -> None:
        engagement = self._engagement(fy)
        eid = str(engagement["id"])
        if engagement.get("status") == "locked":
            return
        if engagement.get("status") in (None, "draft"):
            ref = f"TAX/{fy}"
            self.api.doing = f"looking for the tax provision of {fy}"
            found = [a for a in rows(self.api.get(f"/api/year-end/{eid}/adjustments"), "adjustments")
                     if a.get("reference_no") == ref]
            adjustment = found[0] if found else None
            if adjustment is None:
                tax = self.tax_for(fy)
                self.api.doing = f"providing for the tax of {fy}"
                adjustment = self.api.post(f"/api/year-end/{eid}/adjustments", {
                    "adjustment_type": "provision", "amount_paise": tax, "reference_no": ref,
                    "description": f"Provision for income tax for {fy}, at the engine's figure",
                    "debit_account_id": self.accounts[CURRENT_TAX], "credit_account_id": self.accounts[PROVISION],
                    "adjustment_date": year_end(fy).isoformat()}) or {}
            aid = str(adjustment["id"])
            for step, done in (("submit", ("pending_review", "approved", "posted")), ("approve", ("approved", "posted")),
                               ("post", ("posted",))):
                if adjustment.get("status") not in done:
                    self.api.doing = f"{step} the tax provision of {fy}"
                    adjustment = {**adjustment, **(self.api.post(f"/api/year-end/{eid}/adjustments/{aid}/{step}", {}) or {})}
            self.api.doing = f"drawing the statements of {fy}"
            snapshot = self.api.post(f"/api/year-end/{eid}/financial-statements/snapshot", {}) or {}
            if any(v is False for v in _deep(snapshot, "is_balanced")):
                raise SystemExit(f"robot: the statements of {fy} do not balance, and a CA would stop here")
        order = ("draft", "in_review", "approved", "locked")
        for status in order[1:]:
            if order.index(engagement.get("status") or "draft") < order.index(status):
                self.api.doing = f"moving the year end of {fy} to {status.replace('_', ' ')}"
                self.api.patch(f"/api/year-end/engagements/{eid}/status", {"status": status, "comment": "Year end prepared by the robot CA"})
                engagement["status"] = status
        self.done["years_closed"] += 1

    # ── the AGM and its forms ─────────────────────────────────────────────────────────────────────────────────────────────
    def _company(self) -> dict:
        found = rows(self.api.get("/api/mca-workspace/companies", {"client_id": self.client}), "companies")
        if not found:
            raise SystemExit("robot: the company has no MCA record to hold its AGM; stopping")
        return found[0]

    def agm(self, fy: str, held_on: date) -> None:
        company = self._company()
        if str(company.get("last_agm_date") or "")[:10] == held_on.isoformat():
            return
        self.api.doing = f"recording the AGM of {held_on} that adopted the accounts of {fy}"
        kept = self.api.patch(f"/api/mca-workspace/companies/{company['id']}", {"last_agm_date": held_on.isoformat()}) or {}
        if str(kept.get("last_agm_date") or "")[:10] != held_on.isoformat():
            raise SystemExit("robot: the product did not keep the AGM date; stopping")
        self.done["agm"] += 1

    def mca_form(self, fy: str, form: str, agm_on: date, d: date) -> None:
        company = self._company()
        self.api.doing = f"looking for the {form} of {fy}"
        filings = [f for f in rows(self.api.get("/api/mca-workspace/filings", {"client_id": self.client}))
                   if f.get("form_type") == form and f.get("financial_year") == fy]
        filing = filings[0] if filings else None
        if filing and filing.get("status") == "filed":
            return
        if filing is None:
            calendar = self.api.get("/api/mca-workspace/calendar", {"client_id": self.client, "agm_date": agm_on.isoformat()})
            due = next((c.get("due_date") for c in rows(calendar, "deadlines", "calendar") if c.get("form_type") == form), None)
            if not due:
                raise SystemExit(f"robot: the product's MCA calendar gives no due date for {form}; stopping")
            self.api.doing = f"preparing the {form} of {fy}"
            filing = self.api.post("/api/mca-workspace/filings", {
                "client_id": self.client, "company_id": str(company["id"]), "form_type": form, "financial_year": fy,
                "due_date": str(due)[:10]}) or {}
        fid = str(filing["id"])
        if filing.get("status") != "in_progress":
            self.api.patch(f"/api/mca-workspace/filings/{fid}/status", {"status": "in_progress"})
        self.api.doing = f"recording the {form} as filed (nothing is sent to the MCA portal) on {d}"
        self.api.put(f"/api/mca-workspace/filings/{fid}/complete", {
            "status": "filed", "ca_approved": True, "srn": honest_reference("mca", fid), "filing_date": d.isoformat()})
        self.done["mca_forms"] += 1

    # ── the tax and the return ────────────────────────────────────────────────────────────────────────────────────────────
    def _paid(self, fy: str) -> int:
        return sum(int(p.get("paid_amount_paise") or 0) for p in self.tax.paid.get(fy, []))

    def interest(self, fy: str, tax: int) -> int:
        """Interest under sections 234A, 234B and 234C, as the product computes it: 234C on the instalments as they were paid,
        against the year's tax; 234A and 234B against the same tax, the advance tax paid and the day the return is furnished.
        The robot adds nothing of its own to either figure (POST-A-648)."""
        paid = [{"installment_number": int(p["installment_number"]), "paid_amount_paise": int(p.get("paid_amount_paise") or 0),
                 "paid_date": str(p.get("paid_date"))[:10]} for p in self.tax.paid.get(fy, [])]
        self.api.doing = f"computing the interest under section 234C for {fy}"
        c = self.api.post("/api/income-tax/advance-tax/compute", {"fy": fy, "estimated_tax_paise": tax, "installments": paid}) or {}
        self.api.doing = f"computing the interest under sections 234A and 234B for {fy}"
        ab = self.api.post("/api/income-tax/interest/234ab", {
            "fy": fy, "tax_on_total_income_paise": tax, "advance_tax_paid_paise": self._paid(fy),
            "return_furnished_on": schedule(fy)["itr"].isoformat(), "entity_type": "Private Limited"}) or {}
        return int(c.get("total_interest_paise") or 0) + int(ab.get("total_interest_paise") or 0)

    def self_assessment(self, fy: str, d: date) -> None:
        self.api.doing = f"looking for the self-assessment tax of {fy}"
        found = rows(self.api.get("/api/income-tax/self-assessment", {"client_id": self.client, "fy": fy}),
                     "challans")
        if found:
            return
        tax = self.tax_for(fy)
        owed = max(0, tax - self._paid(fy))
        interest = self.interest(fy, tax)
        if owed <= 0 and interest <= 0:
            return
        owed = -(-owed // 100) * 100          # a challan is paid in whole rupees, never less than owed
        interest = -(-interest // 100) * 100
        serial = challan_serial("self-assessment", fy)
        self.api.doing = f"paying the self-assessment tax of {fy}"
        self.api.post("/api/income-tax/self-assessment", {
            "client_id": self.client, "financial_year": fy, "bsr_code": BSR_CODE, "deposit_date": d.isoformat(),
            "challan_serial_no": serial, "tax_paise": owed, "interest_paise": interest, "total_paise": owed + interest})
        self.sa_paid.append({"paid_date": d.isoformat(), "paid_amount_paise": owed + interest, "challan_number": serial})

    def return_of_income(self, fy: str, d: date) -> None:
        ay = f"{int(fy[:4]) + 1}-{(int(fy[:4]) + 2) % 100:02d}"
        self.api.doing = f"looking for the return of income for {fy}"
        filings = [f for f in rows(self.api.get("/api/itr/filings", {"client_id": self.client}))
                   if f.get("financial_year") == fy]
        filing = filings[0] if filings else None
        if filing and filing.get("status") == "filed":
            return
        if filing is None:
            self.tax_for(fy)
            bridge, computed = self._computed
            self.api.doing = f"saving the computation for {fy}"
            snapshot = self.api.post("/api/itr/snapshots", {
                "client_id": self.client, "financial_year": fy, "assessment_year": ay, "regime": co.TAX_REGIME,
                "income": {"business_income_paise": int(bridge.get("taxable_income_paise") or 0)},
                "computation_result": computed}) or {}
            sid = id_of(snapshot)
            self.api.post(f"/api/itr/snapshots/{sid}/review", {})
            self.api.doing = f"preparing the return of income for {fy}"
            filing = self.api.post("/api/itr/filings", {
                "client_id": self.client, "financial_year": fy, "assessment_year": ay, "itr_form": "ITR-6",
                "computation_snapshot_id": sid}) or {}
        fid = str(filing["id"])
        for status in ("review", "partner_review", "ready_for_filing"):
            order = ("draft", "review", "partner_review", "ready_for_filing")
            if order.index(filing.get("status") or "draft") < order.index(status):
                self.api.doing = f"moving the return of income for {fy} to {status.replace('_', ' ')}"
                self.api.post(f"/api/itr/filings/{fid}/transition", {"new_status": status})
                filing["status"] = status
        ref = {"client_id": self.client, "ref": {"filing_id": fid}}
        self.api.doing = "walking the return of income through the income-tax portal's steps"
        self.api.post("/api/filing-demo/itr/preview", ref)
        self.api.doing = f"recording the return of income for {fy} as filed (a simulation) on {d}"
        self.api.post("/api/filing-demo/itr/record", {**ref, "filed_date": d.isoformat()})
        self.done["returns_of_income"] += 1

    # The self-assessment challan comes back on the bank statement, and is posted as tax paid.
    def lines(self, until: date) -> list:
        return [(date.fromisoformat(p["paid_date"]), f"SELF ASSESSMENT TAX CHALLAN {p['challan_number']}", -int(p["paid_amount_paise"]))
                for p in self.sa_paid if date.fromisoformat(p["paid_date"]) <= until]

    def settle(self, t: dict, words: list) -> bool:
        if " ".join(words[:4]) != "SELF ASSESSMENT TAX CHALLAN":
            return False
        self.tax.payroll._post_to(str(t["id"]), self.tax.account)
        return True

