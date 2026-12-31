"""The robot's year end: the section 32 blocks, the tax provision, the statements and the closing of each financial year; then the
AGM, its MCA forms and the return of income (POST-A-648, stage 5).

ON DAYS A CA WOULD CHOOSE, FROM THE PRODUCT'S OWN FIGURES. For a year that ended on 31 March:
  30 April  the income-tax blocks: each asset is put in its section 32 block at the rate Appendix I to the Income-tax Rules
            gives (read in the stored copy: III(1) machinery and plant, 15 per cent; III(5) computers, 40 per cent). A block opens
            at nil in the first year and at the last year's closing written-down value in every later one, read from the product's
            own section 32 working (section 43(6)(c): what is left of the block is what the next year begins with);
  29 May    the closing: the year-end engagement, the bridge from the books' profit to taxable income (the product's, which
            reads the section 32 working itself and says when it is incomplete), the gratuity the staff have earned (payroll's
            own figure, POST-B-163: a year is not finalised without it), the tax on the profit from the engine, both provided
            for by year-end adjustments dated 31 March, the statements, and the engagement taken through review and approval
            to locked, which closes the year;
  19 Sep    the Form 3CD register: every clause the product does not work out, answered (`tax_audit.py`);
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

AND LOOKS BACK AT THE END OF EACH NIGHT (`look_back`), at the last year that ended: the Form 3CD register if its day has gone by with
nothing saved, and whether the return of income on record still says what the product works out from the books today. Where it does
not, the robot does what a CA does until 31 December of the assessment year, while a revised return carries no fee: a revised
return under section 139(5) (section 263(5) of the 2025 Act) on today's figure, walked through and recorded like the first. It was
built for FY 2025-26, whose return of 15 October 2026 was wrong twice over: the product took the year's income tax off the profit
and never added it back (POST-A-890), and a recorded "no" about additional depreciation held the whole depreciation claim back
(POST-A-891). It revises a year ONCE, and never where more tax would have to be paid first: it says so, for a person.
"""
from __future__ import annotations

from datetime import date

from domain.money_sentence import rupee_text
from scripts.robot_ca import company as co
from scripts.robot_ca.api import free_account_code, id_of, rows
from scripts.robot_ca.payroll import BSR_CODE, challan_serial, on_or_before
from scripts.robot_ca.reference import honest_reference
from scripts.robot_ca.tax import fy_of
from scripts.robot_ca.tax_audit import TaxAudit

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
            "3cd": date(y, 9, 19), "sa_tax": date(y, 10, 12), "itr": date(y, 10, 15), "AOC-4": date(y, 10, 20), "MGT-7": date(y, 11, 20)}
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
        self.sa_challans: dict[str, list[dict]] = {}
        self._computed: tuple[dict, dict] = ({}, {})
        self.audit = TaxAudit(api, books, say)
        self.done = {"years_closed": 0, "agm": 0, "mca_forms": 0, "returns_of_income": 0, "revised_returns": 0}

    def setup(self, client_id: str, until: date) -> None:
        self.client = client_id
        self.audit.setup(client_id)
        self._additional_depreciation()
        for fy in self._years_ended_before(until):
            self.api.doing = f"reading the self-assessment tax paid for {fy}"
            self.sa_challans[fy] = rows(self.api.get("/api/income-tax/self-assessment", {"client_id": client_id, "fy": fy}), "challans")
            for c in self.sa_challans[fy]:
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
            if d == days["3cd"]:
                self.audit.prepare(fy, lambda year=fy: self.bridge(year))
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
    def _additional_depreciation(self) -> None:
        """The two facts section 32(1)(iia) turns on. The company makes goods, so the clause reaches it; and it claims nothing under
        it, on either asset, because it is taxed under section 115BAA, whose sub-section (2)(i) works its income out "without any
        deduction under the provisions of ... clause (iia) of sub-section (1) of section 32". Recorded where nobody has, so that the
        product can tell "none is claimed" from "nobody has said"."""
        if any((self.assets.register.get(a.name) or {}).get("additional_depreciation_eligible") is None
               for a in co.ASSETS if a.name in self.assets.register):
            self.api.doing = "recording that the company makes goods, for section 32(1)(iia)"
            self.api.put("/api/income-tax/section-32/business", {"client_id": self.client, "section_32_1_iia_business": True})
        for asset in co.ASSETS:
            row = self.assets.register.get(asset.name)
            if row and row.get("id") and row.get("additional_depreciation_eligible") is None:
                self.api.doing = f"recording that no additional depreciation is claimed on the {asset.name}"
                self.api.patch(f"/api/fixed-assets/{row['id']}", {"additional_depreciation_eligible": False})
                row["additional_depreciation_eligible"] = False

    def _openings(self, fy: str) -> list[tuple[str, int, int]]:
        """Each block of a year with its rate and its opening written-down value: (key, rate, paise)."""
        if fy == fy_of(co.START):
            return [(key, rate, 0) for key, rate in BLOCKS.values()]
        y = int(fy[:4])
        before = f"{y - 1}-{y % 100:02d}"
        self.api.doing = f"reading what was left of each block at the end of {before}"
        working = self.api.get("/api/income-tax/section-32", {"client_id": self.client, "fy": before}) or {}
        left = rows(working, "blocks")
        if working.get("is_complete") is not True or not left:
            raise SystemExit(f"robot: the product's section 32 working for {before} is not complete, so {fy} has no opening written-down "
                             f"values, and a CA would stop here: {'; '.join(str(g) for g in working.get('statutory_gaps') or [])[:300]}")
        return [(str(b["block_key"]), int(b["rate_percent"]), int(b["closing_wdv_paise"])) for b in left]

    def blocks(self, fy: str) -> None:
        self._additional_depreciation()
        for key, rate, opening in self._openings(fy):
            self.api.doing = f"recording the {key} block for {fy}"
            self.api.put("/api/income-tax/section-32/blocks", {
                "client_id": self.client, "financial_year": fy, "block_key": key, "rate_percent": rate,
                "opening_wdv_paise": opening, "assets_remain": True})
        for asset in co.ASSETS:
            row = self.assets.register.get(asset.name) or {}
            key = BLOCKS[asset.category][0]
            if row.get("id") and not row.get("it_block_key"):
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

    def bridge(self, fy: str) -> dict:
        """The product's bridge from the books' profit to taxable income. It says itself whether it is complete, and the robot takes
        nothing from one that is not (until 25-12-2026 it asked for a word the product never sends, so it never stopped)."""
        self.api.doing = f"bridging the books' profit for {fy} to taxable income"
        bridge = self.api.post("/api/income-tax/book-to-tax-bridge", {"client_id": self.client, "fy": fy}) or {}
        if bridge.get("is_complete") is not True:
            raise SystemExit(f"robot: the product's bridge to taxable income for {fy} is incomplete, and a CA would stop here: "
                             f"{'; '.join(str(w) for w in [*(bridge.get('missing') or []), *(bridge.get('reasons') or [])])[:400]}")
        return bridge

    def tax_for(self, fy: str) -> int:
        bridge = self.bridge(fy)
        self.api.doing = f"computing the tax for {fy}"
        computed = self.api.post("/api/income-tax/compute", {
            "entity_type": "Private Limited", "company_regime": co.TAX_REGIME, "fy": fy, "client_id": self.client,
            "business_income_paise": max(0, int(bridge.get("taxable_income_paise") or 0))}) or {}
        self._computed = (bridge, computed)
        return int(((computed.get("tax") or {}).get("total_tax_paise")) or 0)

    def _post(self, eid: str, adjustment: dict, what: str) -> None:
        """A year-end adjustment through its reviewer to the books, from wherever an earlier night left it."""
        aid = str(adjustment["id"])
        for step, done in (("submit", ("pending_review", "approved", "posted")), ("approve", ("approved", "posted")),
                           ("post", ("posted",))):
            if adjustment.get("status") not in done:
                self.api.doing = f"{step} {what}"
                adjustment = {**adjustment, **(self.api.post(f"/api/year-end/{eid}/adjustments/{aid}/{step}", {}) or {})}

    def gratuity(self, fy: str, eid: str) -> None:
        """Payroll's own figure for the gratuity the staff have earned, and the entry it asks for, posted (POST-B-163)."""
        self.api.doing = f"asking what gratuity the staff had earned by the end of {fy}"
        at = self.api.get(f"/api/year-end/{eid}/gratuity-provision") or {}
        if at.get("state") == "open":
            self.api.doing = f"recording the gratuity earned by the end of {fy}"
            answer = self.api.put(f"/api/year-end/{eid}/gratuity-provision", {"basis": "formula"}) or {}
        elif at.get("state") == "prepared":
            answer = at.get("answer") or {}
        else:
            return
        if answer.get("adjustment_id"):
            self.api.doing = f"finding the gratuity entry of {fy}"
            found = [a for a in rows(self.api.get(f"/api/year-end/{eid}/adjustments"), "adjustments") if str(a.get("id")) == str(answer["adjustment_id"])]
            self._post(eid, found[0] if found else {"id": answer["adjustment_id"]}, f"the gratuity entry of {fy}")

    def close(self, fy: str) -> None:
        engagement = self._engagement(fy)
        eid = str(engagement["id"])
        if engagement.get("status") == "locked":
            return
        if engagement.get("status") in (None, "draft"):
            self.gratuity(fy, eid)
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
            self._post(eid, adjustment, f"the tax provision of {fy}")
            self.api.doing = f"drawing the statements of {fy}"
            snapshot = self.api.post(f"/api/year-end/{eid}/financial-statements/snapshot", {}) or {}
            if any(v is False for v in _deep(snapshot, "is_balanced")):
                raise SystemExit(f"robot: the statements of {fy} do not balance, and a CA would stop here")
        order = ("draft", "in_review", "approved", "locked")
        for status, step in (("in_review", "submit-for-review"), ("approved", "approve"), ("locked", "final-approve")):
            if order.index(engagement.get("status") or "draft") < order.index(status):
                self.api.doing = f"moving the year end of {fy} to {status.replace('_', ' ')}"
                self.api.post(f"/api/year-end/engagements/{eid}/reviews/{step}", {"comment": "Year end prepared by the robot CA"})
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
        self.api.patch(f"/api/mca-workspace/filings/{fid}/status", {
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
        self.sa_challans.setdefault(fy, []).append({"tax_paise": owed})

    def _returns(self, fy: str, kind: str) -> list[dict]:
        self.api.doing = f"looking for the {'' if kind == 'original' else kind + ' '}return of income for {fy}"
        return [f for f in rows(self.api.get("/api/itr/filings", {"client_id": self.client}))
                if f.get("financial_year") == fy and (f.get("return_type") or "original") == kind]

    def return_of_income(self, fy: str, d: date) -> None:
        filings = self._returns(fy, "original")
        filing = filings[0] if filings else None
        if filing and filing.get("status") == "filed":
            self._signed(filing)
            return
        self._furnish(fy, d, filing)
        self.done["returns_of_income"] += 1

    def _furnish(self, fy: str, d: date, filing, original=None) -> None:
        """A return computed, reviewed, prepared, walked through and recorded: the year's first, or with `original` the one that revises it."""
        ay = f"{int(fy[:4]) + 1}-{(int(fy[:4]) + 2) % 100:02d}"
        kind = "revised return" if original else "return"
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
            self.api.doing = f"preparing the {kind} of income for {fy}"
            filing = self.api.post("/api/itr/filings", {
                "client_id": self.client, "financial_year": fy, "assessment_year": ay, "itr_form": "ITR-6",
                "computation_snapshot_id": sid,
                **({"return_type": "revised", "original_filing_id": str(original["id"])} if original else {})}) or {}
        fid = str(filing["id"])
        for status in ("review", "partner_review", "ready_for_filing"):
            order = ("draft", "review", "partner_review", "ready_for_filing")
            if order.index(filing.get("status") or "draft") < order.index(status):
                self.api.doing = f"moving the {kind} of income for {fy} to {status.replace('_', ' ')}"
                self.api.post(f"/api/itr/filings/{fid}/transition", {"new_status": status})
                filing["status"] = status
        ref = {"client_id": self.client, "ref": {"filing_id": fid}}
        self.api.doing = f"walking the {kind} of income through the income-tax portal's steps"
        self.api.post("/api/filing-demo/itr/preview", ref)
        self.api.doing = f"recording the {kind} of income for {fy} as filed (a simulation) on {d}"
        self.api.post("/api/filing-demo/itr/record", {**ref, "filed_date": d.isoformat()})
        self._signed({**filing, "filing_date": d.isoformat()})

    def _signed(self, filing: dict) -> None:
        """A company's return goes up under a digital signature, so it is verified the day it is filed: said on the return, which also
        closes its countdown (POST-A-908). A simulation like the filing itself."""
        if filing.get("verified_on") or not filing.get("filing_date"):
            return
        self.api.doing = f"recording the return filed on {str(filing['filing_date'])[:10]} as signed"
        self.api.post(f"/api/itr/filings/{filing['id']}/verification",
                      {"how": "digital_signature", "verified_on": str(filing["filing_date"])[:10]})

    # ── the end of a night ────────────────────────────────────────────────────────────────────────────────────────────────
    def look_back(self, last: date) -> None:
        """The last year that ended, looked at again when a night's days are done (the module's header)."""
        ended = self._years_ended_before(last)
        if not ended:
            return
        fy = ended[-1]
        for filed in [f for kind in ("original", "revised") for f in self._returns(fy, kind) if f.get("status") == "filed"]:
            self._signed(filed)
        if last > schedule(fy)["3cd"]:
            self.audit.prepare(fy, lambda: self.bridge(fy))
        if schedule(fy)["itr"] < last <= date(int(fy[:4]) + 1, 12, 31):
            self._keep_the_return_right(fy, last)

    def _keep_the_return_right(self, fy: str, d: date) -> None:
        filed = next((f for f in self._returns(fy, "original") if f.get("status") == "filed"), None)
        if filed is None:
            return
        revised = self._returns(fy, "revised")
        if any(f.get("status") != "filed" for f in revised):          # a night that stopped part way through it
            self._revise(fy, d, next(f for f in revised if f.get("status") != "filed"), filed)
            return
        standing = revised[-1] if revised else filed
        self.api.doing = f"reading the computation the return of income for {fy} was made on"
        made_on = next((s for s in rows(self.api.get("/api/itr/snapshots", {"client_id": self.client, "financial_year": fy}))
                        if str(s.get("id")) == str(standing.get("computation_snapshot_id"))), None)
        if made_on is None:
            self.say(f"robot: the return of income for {fy} names no computation the product still holds; left for a person")
            return
        declared, due = int(made_on.get("business_income_paise") or 0), self.tax_for(fy)
        today = int(self._computed[0].get("taxable_income_paise") or 0)
        if declared == today:
            return
        said = f"robot: the return of income for {fy} declared {rupee_text(declared)} and the books now give {rupee_text(today)}"
        paid = self._paid(fy) + sum(int(c.get("tax_paise") or 0) for c in self.sa_challans.get(fy, []))
        if revised:
            self.say(f"{said}; it was revised once already, so this is left for a person")
        elif due > paid:
            self.say(f"{said}; {rupee_text(due - paid)} more tax has to be paid before a revised return, so this is left for a person")
        else:
            self.say(f"{said}; a revised return is made")
            self._revise(fy, d, None, filed)

    def _revise(self, fy: str, d: date, filing, original: dict) -> None:
        self._furnish(fy, d, filing, original)
        self.done["revised_returns"] += 1

    # The self-assessment challan comes back on the bank statement, and is posted as tax paid.
    def lines(self, until: date) -> list:
        return [(date.fromisoformat(p["paid_date"]), f"SELF ASSESSMENT TAX CHALLAN {p['challan_number']}", -int(p["paid_amount_paise"]))
                for p in self.sa_paid if date.fromisoformat(p["paid_date"]) <= until]

    def settle(self, t: dict, words: list) -> bool:
        if " ".join(words[:4]) != "SELF ASSESSMENT TAX CHALLAN":
            return False
        self.tax.payroll._post_to(str(t["id"]), self.tax.account)
        return True

