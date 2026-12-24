"""The robot's bookkeeping: the company set up once, then each day's work through the product's own doors (POST-A-648, stage 1).

EVERY STEP LOOKS BEFORE IT WRITES. A night can stop at any request (the rule is to stop at the first refusal), and the next night
runs the same day again, so every document carries the robot's own key (an invoice its reference, a bill its supplier number, a
production run its note) and is looked for first: found and finished, it is skipped; found as a draft, it is finished; not found,
it is made. Receipts and supplier payments have no key of their own and need none: they are made only by matching a bank line,
and a line the bank already sent is not imported twice (the product drops a repeated statement line) nor matched twice (only a
line still unmatched is matched).

THE CA'S ORDER OF WORK ON A DAY, as a small manufacturer's accountant keeps it:
  1. On a Monday, the bank statement for the week before: upload it, and match each line to the invoice or bill it settles (the
     product then records the receipt or the supplier payment and posts it, once). After the statement that closes a month, the
     month's bank reconciliation.
  2. The day's purchase bills, received (stock in).
  3. The day's production, posted (materials out, finished goods in at their cost), cut down to what the materials on hand allow.
  4. The day's sales invoices, issued (stock out), cut down to the finished goods on hand.

THE BANK IS THE WORLD'S. The statement holds what the world did: the promoters' capital on the first day, each customer paying an
invoice when that customer usually pays (`world.customer_pays_on`), and the company paying each supplier's bill on its due date.
It is built from the documents the product holds, with the amounts the product computed, so it agrees with the books to the
paisa, and its running balance is checked by the product on import.

WHAT IT NEVER CALLS: a route that sends mail (an invoice's send, resend or remind; a statement email; a payment link; a portal
invitation), a route that reaches an AI model, a delete, or any route for a client other than its own. Its test holds that.
"""
from __future__ import annotations

import calendar
import hashlib
import io
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Optional

from scripts.robot_ca import company as co
from scripts.robot_ca import world
from scripts.robot_ca.api import Refused, free_account_code, id_of, rows
from scripts.robot_ca.share import Share


@dataclass
class Ids:
    client: str = ""
    bank_account: str = ""
    share_capital: str = ""
    items: dict = field(default_factory=dict)       # item key -> catalogue id
    customers: dict = field(default_factory=dict)   # party key -> customer id
    suppliers: dict = field(default_factory=dict)   # party key -> vendor id
    recipes: dict = field(default_factory=dict)     # product key -> bill of materials id


def safe_key(*parts) -> str:
    """The robot's key for a document, in the shape the product accepts for an Idempotency-Key (services/idempotency.KEY_SHAPE:
    8 to 100 letters, digits, hyphens or underscores). The robot's own words for the document go through a hash, because they
    carry slashes and the product refuses those: the first live night stopped on exactly that (7-12-2026, IST)."""
    return "robot-ca-" + hashlib.sha256(":".join(str(p) for p in parts).encode()).hexdigest()[:40]


def _rupees(paise: int) -> str:
    """A statement amount as a bank prints it: rupees with two decimals, no grouping (the normaliser reads it either way)."""
    sign = "-" if paise < 0 else ""
    paise = abs(paise)
    return f"{sign}{paise // 100}.{paise % 100:02d}"


def _day(value) -> Optional[date]:
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def _qty(value) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


class Books:
    """Stage 1: the company's books. `setup()` once a night, then `day(d)` for each day in order."""

    def __init__(self, api, say=print):
        self.api, self.say = api, say
        self.ids = Ids()
        self.invoices: list[dict] = []
        self.bills: list[dict] = []
        self.runs: list[dict] = []
        self.done = {"invoices": 0, "bills": 0, "production_runs": 0, "statement_lines": 0, "matched": 0,
                     "reconciliations": 0}
        #: Later stages that put lines on the bank statement and say which entry each is (`lines(until)`, `settle(t, words)`).
        self.others: list = []
        #: What the browser robot does by clicking instead (share.py): nothing, unless the night says so.
        self.share = Share()

    # ── once a night ──────────────────────────────────────────────────────────────────────────────────────────────────
    def setup(self) -> None:
        self.ids.client = self._client()
        cid = self.ids.client
        self._identity(cid)
        self._board(cid)
        self._costing_policy(cid)
        self._hsn_library()
        self._items(cid)
        self._parties(cid)
        self._bank(cid)
        self._share_capital_account(cid)
        self._recipes(cid)
        self._load(cid)

    def _client(self) -> str:
        self.api.doing = "finding the robot's company among the firm's clients"
        for c in rows(self.api.get("/api/clients"), "clients"):
            if (c.get("client_name") or c.get("name")) == co.COMPANY_NAME:
                if co.MARKER not in (c.get("notes") or ""):
                    raise SystemExit(f"robot: a client called {co.COMPANY_NAME} exists and is not the robot's (its notes do "
                                     "not carry the robot's marker), so the robot will not touch it")
                if not c.get("gst_registration_date"):
                    # Recorded from 7-12-2026 (POST-A-663): before it, the calendar owed GST returns from April 2025.
                    self.api.doing = "recording the day the company's GST registration took effect"
                    answer = self.api.patch(f"/api/clients/{c['id']}", {"gst_registration_date": co.START.isoformat()}) or {}
                    # Read the answer back: an API that does not take the field ignores it and still answers success, which is
                    # what happened on 7-12-2026 when the robot ran a minute before the deploy that added it. The door answers
                    # the client under "client" (routers/clients.update_client); the robot read the top level until the live
                    # run of 7-12-2026 stopped on it.
                    kept = answer.get("client") if isinstance(answer.get("client"), dict) else answer
                    if str(kept.get("gst_registration_date") or "")[:10] != co.START.isoformat():
                        raise SystemExit("robot: the product did not keep the company's GST registration date; stopping")
                return str(c["id"])
        self.api.doing = "creating the robot's company"
        made = id_of(self.api.post("/api/clients", co.CLIENT))
        self.say(f"created the company {co.COMPANY_NAME}")
        return made

    def _identity(self, cid: str) -> None:
        self.api.doing = "recording the company's TAN"
        current = self.api.get("/api/payroll/statutory-identity", {"client_id": cid}) or {}
        if (current.get("tan") if isinstance(current, dict) else None) != co.COMPANY_TAN:
            self.api.put("/api/payroll/statutory-identity", {"client_id": cid, "tan": co.COMPANY_TAN})
        self.api.doing = "recording the company's CIN"
        companies = rows(self.api.get("/api/mca-workspace/companies", {"client_id": cid}), "companies")
        if not companies:
            self.api.post("/api/mca-workspace/companies", {
                "client_id": cid, "cin": co.COMPANY_CIN, "company_name": co.COMPANY_NAME, "company_type": "PVT",
                "incorporation_date": co.START.isoformat(), "registered_address": "Unit 7, Demo Industrial Estate, Pune 411019",
                "authorized_capital_paise": 1_00_00_000_00, "paid_up_capital_paise": co.SHARE_CAPITAL_PAISE})
        for company in companies:
            if str(company.get("incorp_date") or "")[:10] != co.START.isoformat():
                # Incorporated the day it began trading. The first night recorded 15 September 2025, which put on its calendar
                # the TDS statements and the advance tax of a fortnight in which it did nothing (POST-A-663, POST-A-664).
                self.api.doing = "correcting the company's incorporation date"
                kept = self.api.patch(f"/api/mca-workspace/companies/{company['id']}",
                                      {"incorporation_date": co.START.isoformat()}) or {}
                if str(kept.get("incorp_date") or "")[:10] != co.START.isoformat():
                    raise SystemExit("robot: the product did not keep the company's incorporation date; stopping")

    def _board(self, cid: str) -> None:
        """The company's directors, each once, by DIN (the MCA forms are signed by one)."""
        self.api.doing = "recording the company's directors"
        companies = rows(self.api.get("/api/mca-workspace/companies", {"client_id": cid}), "companies")
        held = {str(d.get("din")) for d in rows(self.api.get("/api/mca-workspace/directors", {"client_id": cid}), "directors")}
        for name, din, pan in co.DIRECTORS:
            if din in held:
                continue
            self.api.doing = f"recording {name} as a director"
            self.api.post("/api/mca-workspace/directors", {
                "client_id": cid, "company_id": str(companies[0]["id"]) if companies else None, "din": din, "name": name,
                "designation": "Director", "date_of_appointment": co.START.isoformat(), "pan": pan, "kyc_status": "active"})
            self.say(f"robot: recorded {name} (DIN {din}) as a director of the company")

    def _costing_policy(self, cid: str) -> None:
        """Weighted average from the first day, recorded before any stock moves (the product refuses a formula dated after stock
        has moved, AS 2 paragraph 16 making the formula a policy chosen in advance)."""
        self.api.doing = "recording the cost formula"
        # Asked of `is_recorded`: the read always answers the formula in force (the weighted average when nothing is recorded), so
        # asking whether it answered at all never recorded one, and the demo company showed "Not recorded" (POST-A-691).
        if not (self.api.get("/api/inventory/costing-policy", {"client_id": cid}) or {}).get("is_recorded"):
            self.api.put("/api/inventory/costing-policy", {
                "client_id": cid, "method": "moving_average", "effective_from": co.START.isoformat()})

    def _hsn_library(self) -> None:
        """The firm's HSN library must hold a code before an item may carry it. The library is the FIRM's, shared by its
        clients, so the robot adds only a code that is missing and changes none that is there."""
        self.api.doing = "adding the company's HSN codes to the firm's library"
        held = {str(r.get("hsn_code")) for r in rows(self.api.get("/api/firm-hsn-library/"), "entries", "codes")}
        codes = [(i.hsn, i.hsn_description, i.unit) for i in co.ITEMS] + [(a.hsn, a.hsn_description, "NOS") for a in co.ASSETS]
        for hsn, description, unit in codes:
            if hsn not in held:
                self.api.post("/api/firm-hsn-library/", {
                    "hsn_code": hsn, "description": description, "hsn_type": "goods",
                    "gst_rate_pct": co.GST_RATE_PERCENT, "uqc": unit})
                held.add(hsn)

    def _items(self, cid: str) -> None:
        self.api.doing = "setting up the company's products and materials"
        have = {r.get("name"): str(r["id"]) for r in
                rows(self.api.get("/api/service-catalogue/", {"client_id": cid, "limit": 500}), "services", "items")}
        for item in co.ITEMS:
            if item.name not in have:
                have[item.name] = id_of(self.api.post("/api/service-catalogue/", {
                    "client_id": cid, "name": item.name, "kind": "good", "hsn_sac": item.hsn, "unit": item.unit,
                    "gst_rate_bps": int(co.GST_RATE_PERCENT * 100),
                    ("default_rate_paise" if item.made_here else "purchase_price_paise"): item.price_paise,
                    "category": "Finished goods" if item.made_here else "Raw materials"}))
            self.ids.items[item.key] = have[item.name]

    def _parties(self, cid: str) -> None:
        self.api.doing = "setting up the company's customers and suppliers"
        have = {r.get("name"): str(r["id"]) for r in rows(self.api.get("/api/customers/", {"client_id": cid}), "customers")}
        for p in co.CUSTOMERS:
            if p.name not in have:
                have[p.name] = id_of(self.api.post("/api/customers/", {
                    "client_id": cid, "name": p.name, "gstin": p.gstin, "pan": p.pan, "state_code": p.state,
                    "credit_days": p.credit_days}))
            self.ids.customers[p.key] = have[p.name]
        have = {r.get("name"): str(r["id"]) for r in rows(self.api.get("/api/vendors/", {"client_id": cid}), "vendors")}
        for p in co.SUPPLIERS:
            if p.name not in have:
                have[p.name] = id_of(self.api.post("/api/vendors/", {
                    "client_id": cid, "name": p.name, "gstin": p.gstin, "pan": p.pan, "state_code": p.state,
                    "credit_days": p.credit_days, "residential_status": "resident",
                    "gst_registration_status": "registered"}))
            self.ids.suppliers[p.key] = have[p.name]

    def _bank(self, cid: str) -> None:
        self.api.doing = "setting up the company's bank account"
        for a in rows(self.api.get("/api/banking/accounts", {"client_id": cid}), "accounts"):
            if str(a.get("account_no") or a.get("account_number") or "") == co.BANK["account_no"]:
                self.ids.bank_account = str(a["id"])
                return
        self.ids.bank_account = id_of(self.api.post("/api/banking/accounts", {"client_id": cid, **co.BANK}))

    def _share_capital_account(self, cid: str) -> None:
        self.api.doing = "setting up the share capital account"
        for a in rows(self.api.get("/api/accounting/accounts", {"client_id": cid}), "accounts"):
            if (a.get("account_name") or a.get("name")) == co.SHARE_CAPITAL_ACCOUNT and a.get("client_id") == cid:
                self.ids.share_capital = str(a["id"])
                return
        self.ids.share_capital = id_of(self.api.post(f"/api/accounting/accounts?client_id={cid}", {
            "name": co.SHARE_CAPITAL_ACCOUNT, "code": free_account_code(self.api, "3101"), "account_type": "Equity",
            "account_subtype": "Share Capital",
            "description": "Equity shares of the made-up company, paid up in cash by its promoters on the first day"}))

    def _recipes(self, cid: str) -> None:
        self.api.doing = "setting up the bills of materials"
        have = {r.get("name"): str(r["id"]) for r in
                rows(self.api.get("/api/bills-of-materials", {"client_id": cid}), "bills_of_materials", "recipes")}
        for product, recipe in co.RECIPES.items():
            if recipe["name"] not in have:
                have[recipe["name"]] = id_of(self.api.post("/api/bills-of-materials", {
                    "client_id": cid, "finished_item_id": self.ids.items[product], "name": recipe["name"],
                    "output_quantity": recipe["output"],
                    "components": [{"component_item_id": self.ids.items[m], "quantity": q}
                                   for m, q in recipe["components"].items()]}))
            self.ids.recipes[product] = have[recipe["name"]]

    def _all(self, path: str, params: dict, *keys: str) -> list:
        out, offset = [], 0
        while True:
            page = rows(self.api.get(path, {**params, "limit": 500, "offset": offset}), *keys)
            out.extend(page)
            if len(page) < 500:
                return out
            offset += 500

    def _load(self, cid: str) -> None:
        self.api.doing = "reading the company's documents so far"
        self.invoices = self._all("/api/sales-invoices/", {"client_id": cid}, "invoices")
        self.bills = self._all("/api/purchase-bills/", {"client_id": cid}, "bills", "purchase_bills")
        self.runs = self._all("/api/production-runs", {"client_id": cid}, "runs", "production_runs")

    def last_day_worked(self) -> Optional[date]:
        """The latest day any of the robot's documents is dated: the night starts again from there."""
        stamps = [_day(i.get("invoice_date")) for i in self.invoices] + [_day(b.get("bill_date")) for b in self.bills]
        stamps += [_day(r.get("production_date")) for r in self.runs]
        stamps = [s for s in stamps if s]
        return max(stamps) if stamps else None

    # ── each day ──────────────────────────────────────────────────────────────────────────────────────────────────────
    def day(self, d: date) -> None:
        if world.uploads_statement(d):
            self.statement(d)
        self.purchases(d)
        self.production(d)
        self.sales(d)

    def _stock(self, d: date) -> dict[str, float]:
        data = self.api.get("/api/inventory/stock-summary", {"client_id": self.ids.client, "as_of": d.isoformat()})
        by_id = {str(r.get("service_catalogue_id")): _qty(r.get("qty_units")) for r in rows(data, "items")}
        return {key: by_id.get(item_id, 0.0) for key, item_id in self.ids.items.items()}

    def purchases(self, d: date) -> None:
        for supplier_key, materials in world.purchases(d).items():
            self.api.doing = f"recording the {supplier_key} bill of {d}"
            number = world.bill_number(supplier_key, d)
            vendor_id = self.ids.suppliers[supplier_key]
            found = next((b for b in self.bills if b.get("bill_no") == number and str(b.get("vendor_id")) == vendor_id), None)
            if found is None:
                found = self.api.post("/api/purchase-bills/", {
                    "client_id": self.ids.client, "vendor_id": vendor_id, "bill_no": number, "bill_date": d.isoformat(),
                    "lines": [{
                        "service_catalogue_id": self.ids.items[m], "description": co.ITEM[m].name,
                        "hsn_sac": co.ITEM[m].hsn, "quantity": q, "unit": co.ITEM[m].unit,
                        "rate_paise": co.ITEM[m].price_paise, "gst_rate_percent": co.GST_RATE_PERCENT,
                    } for m, q in sorted(materials.items())],
                }, key=safe_key("bill", vendor_id, number))
                self.bills.append(found)
            if found.get("status") in (None, "draft"):
                self.api.post(f"/api/purchase-bills/{found['id']}/receive", {})
                found["status"] = "received"
                self.done["bills"] += 1

    def production(self, d: date) -> None:
        plan = world.production(d)
        if not plan:
            return
        stock = self._stock(d)
        for product, wanted in plan.items():
            if wanted <= 0:
                continue
            note = world.production_note(d, product)
            found = next((r for r in self.runs if r.get("notes") == note), None)
            if found is None:
                qty = self._makeable(product, wanted, stock)
                if qty <= 0:
                    self.say(f"{d}: no {product} made, the materials on hand do not cover one batch")
                    continue
                self.api.doing = f"recording the {product} production of {d}"
                found = self.api.post("/api/production-runs", self._run_body(d, product, qty, note))
                self.runs.append(found)
            if found.get("status") in (None, "draft", "posting"):
                self.api.doing = f"posting the {product} production of {d}"
                self.api.post(f"/api/production-runs/{found['id']}/post", {"client_id": self.ids.client})
                found["status"] = "posted"
                self.done["production_runs"] += 1
                for m, q in self._components(product, int(_qty(found.get("quantity_produced")) or 0) or wanted).items():
                    stock[m] = stock.get(m, 0.0) - q

    def _components(self, product: str, qty: int) -> dict[str, float]:
        recipe = co.RECIPES[product]
        return {m: round(per * qty / recipe["output"], 3) for m, per in recipe["components"].items()}

    def _makeable(self, product: str, wanted: int, stock: dict[str, float]) -> int:
        recipe = co.RECIPES[product]
        step = recipe["output"]
        qty = wanted
        while qty > 0 and any(stock.get(m, 0.0) < need for m, need in self._components(product, qty).items()):
            qty -= step
        return qty

    def _run_body(self, d: date, product: str, qty: int, note: str) -> dict:
        return {
            "client_id": self.ids.client, "production_date": d.isoformat(), "finished_item_id": self.ids.items[product],
            "quantity_produced": qty, "bill_of_materials_id": self.ids.recipes[product], "notes": note,
            "components": [{"component_item_id": self.ids.items[m], "quantity": q}
                           for m, q in self._components(product, qty).items()],
        }

    def sales(self, d: date) -> None:
        orders = world.sales(d)
        if not orders:
            return
        on_hand = self._stock(d)
        for order in orders:
            ref = world.sale_reference(d, order.n)
            found = next((i for i in self.invoices if i.get("reference_no") == ref), None)
            if found is None:
                lines = self._sale_lines(order, on_hand)
                if not lines:
                    self.say(f"{d}: {order.customer}'s order not invoiced, nothing on hand to send")
                    continue
                invoice = {"invoice_no": self._next_invoice_no(d), "invoice_date": d.isoformat(), "reference_no": ref,
                           "place_of_supply": co.customer(order.customer).state, "lines": lines}
                if self.share.takes_the_sale(d, order.n, len(orders)):
                    self.share.leave("invoice", customer=co.customer(order.customer).name, **invoice)
                    self.say(f"{d}: the invoice {ref} is left for the browser robot")
                    continue
                self.api.doing = f"raising the invoice {ref} of {d}"
                found = self.api.post("/api/sales-invoices/", {
                    "client_id": self.ids.client, "customer_id": self.ids.customers[order.customer], **invoice,
                }, key=safe_key("invoice", ref))
                self.invoices.append(found)
            if found.get("status") in (None, "draft"):
                self.api.doing = f"issuing the invoice {ref} of {d}"
                self.api.post(f"/api/sales-invoices/{found['id']}/issue", {})
                found["status"] = "issued"
                self.done["invoices"] += 1

    def _sale_lines(self, order, on_hand: dict[str, float]) -> list[dict]:
        lines = []
        for product, wanted in sorted(order.wants.items()):
            qty = min(wanted, int(on_hand.get(product, 0.0)))
            if qty <= 0:
                continue
            on_hand[product] = on_hand.get(product, 0.0) - qty
            item = co.ITEM[product]
            lines.append({"service_catalogue_id": self.ids.items[product], "description": item.name, "hsn_sac": item.hsn,
                          "quantity": qty, "unit": item.unit, "rate_paise": item.price_paise,
                          "gst_rate_percent": co.GST_RATE_PERCENT})
        return lines

    def _next_invoice_no(self, d: date) -> str:
        """The next number in the company's own series for the financial year: DFW/25-26/0001, consecutive (Rule 46(b))."""
        start_year = d.year if d.month >= 4 else d.year - 1
        head = f"DFW/{start_year % 100:02d}-{(start_year + 1) % 100:02d}/"
        used = [int(i["invoice_no"][len(head):]) for i in self.invoices
                if str(i.get("invoice_no") or "").startswith(head) and i["invoice_no"][len(head):].isdigit()]
        return f"{head}{(max(used) if used else 0) + 1:04d}"

    # ── the bank ──────────────────────────────────────────────────────────────────────────────────────────────────────
    def bank_lines(self, until: date) -> list[tuple[date, str, int]]:
        """Every line the bank has sent up to a day: (date, narration, signed paise), in date order. Built from the documents."""
        lines: list[tuple[date, str, int]] = [(co.START, "SHARE CAPITAL RECEIVED FROM PROMOTERS", co.SHARE_CAPITAL_PAISE)]
        names = {v: k for k, v in self.ids.customers.items()}
        for inv in self.invoices:
            issued_on = _day(inv.get("invoice_date"))
            if inv.get("status") not in ("issued", "partially_paid", "paid") or issued_on is None:
                continue
            party = co.customer(names.get(str(inv.get("customer_id")), co.CUSTOMERS[0].key))
            on = world.customer_pays_on(inv["invoice_no"], issued_on, party.credit_days, party.pays_late_by)
            if on <= until:
                lines.append((on, f"NEFT CR {party.name.upper()} {inv['invoice_no']}", int(inv["total_paise"])))
        suppliers = {v: k for k, v in self.ids.suppliers.items()}
        for bill in self.bills:
            billed_on = _day(bill.get("bill_date"))
            if bill.get("status") in (None, "draft") or billed_on is None:
                continue
            party = co.supplier(suppliers.get(str(bill.get("vendor_id")), "")) or co.SUPPLIERS[0]
            on = world.company_pays_on(billed_on, party.credit_days)
            owed = int(bill.get("net_payable_paise") or (int(bill["total_paise"]) - int(bill.get("tds_paise") or 0)))
            if on <= until:
                lines.append((on, f"NEFT DR {party.name.upper()} {bill['bill_no']}", -owed))
        for other in self.others:
            lines.extend(other.lines(until))
        return sorted(lines, key=lambda x: (x[0], x[1]))

    def _on_the_bank(self, start: date, end: date) -> list[dict]:
        return rows(self.api.get("/api/banking/transactions", {
            "client_id": self.ids.client, "date_from": start.isoformat(), "date_to": end.isoformat()}), "transactions")

    def _upload(self, lines: list[tuple[date, str, int]], opening: int, name: str) -> None:
        """One statement file of these lines, the running balance from `opening`. A line of nothing is the robot's own error
        (a document it holds without its amount) and stops the night: a bank never sends one, and the import drops it."""
        blank = [n for _, n, p in lines if p == 0]
        if blank:
            raise Refused("POST", "/api/banking/statements/upload", None,
                          f"the robot built a bank line of nothing for {blank[0]}: its own copy of that document has no amount",
                          self.api.doing)
        balance = opening
        out = io.StringIO()
        out.write("Date,Description,Debit,Credit,Balance\n")
        for on, narration, paise in lines:
            balance += paise
            out.write(f"{on:%d/%m/%Y},{narration},{_rupees(-paise) if paise < 0 else ''},"
                      f"{_rupees(paise) if paise > 0 else ''},{_rupees(balance)}\n")
        self.api.upload("/api/banking/statements/upload", {
            "client_id": self.ids.client, "bank_account_id": self.ids.bank_account, "bank_name": co.BANK["bank_name"],
            "opening_balance_paise": opening, "closing_balance_paise": balance,
        }, name, out.getvalue().encode())
        self.done["statement_lines"] += len(lines)

    def statement(self, monday: date) -> None:
        start, end = world.statement_week(monday)
        everything = self.bank_lines(end)
        opening = sum(p for on, _, p in everything if on < start)
        week = [x for x in everything if start <= x[0] <= end]
        # A week is sent once. A night that stopped after uploading it starts again on the same Monday, and sending it again
        # put every line on the bank twice (7 December 2026, the week of 12 January).
        if week and not self._on_the_bank(start, end):
            self.api.doing = f"uploading the bank statement for {start} to {end}"
            self._upload(week, opening, f"demo-bank-{start:%Y%m%d}-{end:%Y%m%d}.csv")
        self.match(start, end)
        for month_end in (start + timedelta(days=i) for i in range((end - start).days + 1)):
            if month_end.day == calendar.monthrange(month_end.year, month_end.month)[1]:
                self.reconcile_month(month_end, everything)

    def make_the_bank_agree(self, before: date) -> None:
        """Before the night's first day: the bank holds each line the company's documents put on it, once, for every week whose
        statement has been sent (the weeks are sent whole, so up to the Sunday of the latest line on the bank).

        Two things the robot itself got wrong on 7 December 2026 are put right here, and anything like them later. A line the
        documents owe and the bank does not hold at all (November's and December's salary transfers, which the robot built
        without their amount and the import dropped) is sent as a supplementary statement, then matched like any other. A line
        the bank holds more often than the documents owe (the week of 12 January, sent twice after a night stopped) is IGNORED,
        the product's own reversible step, never deleted: the robot deletes nothing. A line on the bank whose amount differs
        from what the documents owe is only said, for a person: which of the two is wrong is not the robot's to decide."""
        sent = self._on_the_bank(co.START, before)
        if not sent:
            return
        last = max(date.fromisoformat(str(t.get("transaction_date"))[:10]) for t in sent)
        until = last + timedelta(days=6 - last.weekday())
        owed = [x for x in self.bank_lines(until) if x[0] <= until]
        expected: dict[tuple, int] = {}
        for on, narration, paise in owed:
            expected[(on.isoformat(), narration, paise)] = expected.get((on.isoformat(), narration, paise), 0) + 1
        held: dict[tuple, list] = {}
        for t in self._on_the_bank(co.START, until):
            if t.get("match_status") == "ignored":
                continue
            signed = int(t.get("credit_paise") or 0) - int(t.get("debit_paise") or 0)
            held.setdefault((str(t.get("transaction_date"))[:10], str(t.get("description") or ""), signed), []).append(t)
        for key, txns in sorted(held.items()):
            surplus = len(txns) - expected.get(key, 0)
            if key not in expected or surplus <= 0:
                continue
            spare = [t for t in txns if t.get("match_status") == "unmatched" and not t.get("posted_journal_id")][:surplus]
            for t in spare:
                self.api.doing = f"ignoring a bank line sent twice, {key[1][:50]} of {key[0]}"
                self.api.post(f"/api/banking/transactions/{t['id']}/ignore", {})
            if spare:
                self.say(f"robot: {key[1]} of {key[0]} was on the bank {len(txns)} times; {len(spare)} ignored")
        named = {(k[0], k[1]) for k in held}
        missing, differ = [], []
        for (on, narration, paise), n in sorted(expected.items()):
            if (on, narration) not in named:
                missing += [(date.fromisoformat(on), narration, paise)] * n
            elif (on, narration, paise) not in held:
                differ.append(f"{narration} of {on}")
        for what in differ:
            self.say(f"robot: the bank holds {what} for an amount the documents do not owe; left for a person to look at")
        if missing:
            first = missing[0][0]
            opening = sum(p for on, _, p in owed if on < first)
            self.api.doing = f"sending the {len(missing)} bank line(s) the statements left out"
            self._upload(missing, opening, f"demo-bank-supplementary-{first:%Y%m%d}-{missing[-1][0]:%Y%m%d}.csv")
            for on, narration, _ in missing:
                self.say(f"robot: {narration} of {on} was missing from its week's statement; sent now")
            self.match(first, missing[-1][0])

    def match(self, start: date, end: date) -> None:
        """Each unmatched line of the period matched to what it settles: an invoice, a bill, or the share capital."""
        self.api.doing = f"reading the bank lines of {start} to {end}"
        txns = rows(self.api.get("/api/banking/transactions", {
            "client_id": self.ids.client, "match_status": "unmatched", "date_from": start.isoformat(),
            "date_to": end.isoformat()}), "transactions")
        by_invoice = {str(i.get("invoice_no")): i for i in self.invoices}
        by_bill = {str(b.get("bill_no")): b for b in self.bills}
        for t in txns:
            words = str(t.get("description") or t.get("narration") or "").split()
            amount = int(t.get("credit_paise") or 0) or int(t.get("debit_paise") or 0)
            self.api.doing = f"matching the bank line {' '.join(words)[:60]}"
            last = words[-1] if words else ""
            if last in by_invoice:
                if self.share.takes_a_receipt(start, end):
                    self.share.leave("receipt", narration=" ".join(words), date=str(t.get("transaction_date"))[:10], amount_paise=amount,
                                     invoice_no=last, customer=" ".join(words[2:-1]))
                    self.say(f"the bank line {' '.join(words)[:60]} is left for the browser robot")
                    continue
                self.api.post(f"/api/banking/transactions/{t['id']}/match-multi", {
                    "entity_type": "sales_invoice", "allocations": [{"entity_id": str(by_invoice[last]["id"]),
                                                                     "allocated_paise": amount}]})
            elif last in by_bill:
                self.api.post(f"/api/banking/transactions/{t['id']}/match-multi", {
                    "entity_type": "purchase_bill", "allocations": [{"entity_id": str(by_bill[last]["id"]),
                                                                     "allocated_paise": amount}]})
            elif "SHARE CAPITAL" in " ".join(words):
                self.api.patch(f"/api/banking/transactions/{t['id']}", {"account_id": self.ids.share_capital,
                                                                   "derive_category": True})
                self.api.post(f"/api/banking/transactions/{t['id']}/post", {})
            elif not any(other.settle(t, words) for other in self.others):
                raise SystemExit(f"robot: a bank line it did not write is on the statement ({' '.join(words)[:60]}); stopping")
            self.done["matched"] += 1

    def reconcile_month(self, month_end: date, everything: list) -> None:
        first = month_end.replace(day=1)
        self.api.doing = f"reconciling the bank for {first:%B %Y}"
        for r in rows(self.api.get("/api/banking/reconciliations", {
                "client_id": self.ids.client, "bank_account_id": self.ids.bank_account}), "reconciliations"):
            if str(r.get("statement_end_date"))[:10] == month_end.isoformat() and r.get("status") == "completed":
                return
        opening = sum(p for on, _, p in everything if on < first)
        closing = sum(p for on, _, p in everything if on <= month_end)
        made = id_of(self.api.post("/api/banking/reconciliations", {
            "client_id": self.ids.client, "bank_account_id": self.ids.bank_account,
            "statement_start_date": max(first, co.START).isoformat(), "statement_end_date": month_end.isoformat(),
            "opening_balance_paise": opening, "closing_balance_paise": closing}))
        posted = [str(t["id"]) for t in rows(self.api.get("/api/banking/transactions", {
            "client_id": self.ids.client, "date_from": first.isoformat(), "date_to": month_end.isoformat()}), "transactions")
            if t.get("match_status") in ("posted", "matched") or t.get("posted_journal_id")]
        if posted:
            self.api.post(f"/api/banking/reconciliations/{made}/reconcile", {"transaction_ids": posted})
        self.api.post(f"/api/banking/reconciliations/{made}/complete", {})
        self.done["reconciliations"] += 1
