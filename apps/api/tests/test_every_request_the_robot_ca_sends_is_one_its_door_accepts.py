"""The robot CA's requests, checked against the app's own routes before it ever touches the live product (POST-A-648).

The robot works on the live product every night, and a request its route does not accept is found there, at night, by a refusal
that stops it. So its first weeks are run here against a stand-in that answers the way the product does and checks every write
the way the seeder's bodies are checked (`test_every_body_the_seeder_sends_is_one_its_door_accepts.py`, whose approach this
follows): the route must exist in `app.routes`, the body must validate against the model FastAPI resolved for that route, and it
may carry no field the model does not declare (Pydantic would drop it in silence and the request would still succeed). A key
that makes a write safe to repeat must have the shape the product accepts (services/idempotency.KEY_SHAPE): the robot's first
live night (7-12-2026) stopped on its first bill because its keys carried slashes, which nothing here checked.

And four rules about WHERE the robot may write, each a test:
  * no route that sends mail, reaches an AI model or deletes anything;
  * every write is to the robot's own company, except the two that cannot name one (creating it, and the firm's HSN library);
  * the bank statement it uploads is one the upload route can read: its form fields are the route's own;
  * the night is the same every time it is run: the same requests in the same order.

WHAT IT DOES NOT PROVE. No router body runs here, so rbac, the posting kernel and every refusal the database makes are the live
robot's to meet; that is what the robot is for.
"""
from __future__ import annotations

import csv
import io
import re
import uuid
from datetime import date
from functools import lru_cache

import pytest
from fastapi.routing import APIRoute
from pydantic import ValidationError

from scripts.robot_ca import company as co
from scripts.robot_ca import world
from scripts.robot_ca.assets import Assets
from scripts.robot_ca.books import Books
from scripts.robot_ca.gst import Gst
from scripts.robot_ca.payroll import Payroll
from scripts.robot_ca.tax import Tax
from scripts.robot_ca.year_end import YearEnd, schedule
from scripts.robot_ca.__main__ import run_the_night
from services.idempotency import KEY_SHAPE
from tests._fastapi_compat import body_annotation


@lru_cache(maxsize=1)
def _doors():
    """Read once: the route table is the same for every stand-in, and reading it takes seconds."""
    from main import app
    out = []
    for route in app.routes:
        if not isinstance(route, APIRoute):
            continue
        params = [p for p in route.dependant.body_params if body_annotation(p) is not None]
        model = body_annotation(params[0]) if len(params) == 1 else None
        if model is not None and not hasattr(model, "model_validate"):
            model = None
        form = {p.name for p in route.dependant.body_params}
        for method in route.methods:
            out.append((method, route.path_regex, model, form))
    return out


#: The journals the stand-in says payroll posted; ids are UUIDs because every door that takes one says so.
JE_ACCRUAL = str(uuid.uuid5(uuid.NAMESPACE_URL, "robot-test/accrual"))
JE_SALARY = str(uuid.uuid5(uuid.NAMESPACE_URL, "robot-test/salary"))

FORBIDDEN = re.compile(r"/(send|resend|remind|email|portal-invite|delete|bulk-delete|copilot|assistant|intelligence|"
                       r"from-document|statement-analysis|document-intelligence|ai)(/|$|\?)")


class _Product:
    """Answers the robot the way the product does, and keeps what it was asked."""

    def __init__(self):
        self.doors = _doors()
        self.doing = ""
        self.writes: list[tuple[str, str, dict]] = []
        self.invalid: list[str] = []
        self.unmatched: list[str] = []
        self._n = 0
        self.companies: dict = {}
        self.catalogue: dict[str, str] = {}
        self.uploaded: list[dict] = []
        self.matched: set[str] = set()
        #: The payroll runs as the server holds them: the robot reads them again after each change it makes (7-12-2026).
        self.runs: dict[str, dict] = {}
        #: The tax audit register's saved answers, the section 32 workings and the advance tax register, by financial year.
        self.audit_answers: dict[str, dict] = {}
        self.section_32: dict[str, dict] = {}
        self.advance_tax: dict[str, list] = {}

    def _door(self, method: str, path: str):
        for m, rx, model, form in self.doors:
            if m == method and rx.fullmatch(path.split("?", 1)[0]):
                return True, model, form
        return False, None, set()

    def _new(self, **fields) -> dict:
        self._n += 1
        return {"id": f"id-{self._n:05d}", "status": "draft", **fields}

    def get(self, path: str, params=None):
        if path == "/api/payroll/runs":
            return {"runs": [dict(r) for r in self.runs.values()]}
        if path == "/api/inventory/stock-summary":
            return {"items": [{"service_catalogue_id": i, "qty_units": "100000"} for i in self.catalogue.values()]}
        if path == "/api/compliance/obligations":
            # What the product's calendar holds for a monthly filer: GSTR-1 on the 11th and GSTR-3B on the 20th of the month after.
            out = []
            for y, m in ((2025, 10), (2025, 11)):
                nxt = (y + (m == 12), m % 12 + 1)
                for kind, day in (("GSTR1", 11), ("GSTR3B", 20)):
                    out.append({"id": f"ob-{kind}-{m}", "obligation_type": kind, "status": "Not Started",
                                "period_start": f"{y}-{m:02d}-01", "due_date": f"{nxt[0]}-{nxt[1]:02d}-{day:02d}"})
            for kind, start, due in (("TDS24Q", "2025-10-01", "2026-01-31"), ("TDS26Q", "2025-10-01", "2026-01-31")):
                out.append({"id": f"ob-{kind}", "obligation_type": kind, "status": "Not Started", "period_start": start,
                            "due_date": due})
            for due in ("2025-12-15", "2026-03-15"):
                out.append({"id": f"ob-AT-{due}", "obligation_type": "ADVANCE_TAX", "status": "Not Started",
                            "period_start": due, "due_date": due})
            want = (params or {}).get("compliance_type")
            if want == "Payroll":
                # The PF deposit deadlines, due on the fifteenth of the month after the wage month.
                return {"obligations": [{"id": f"ob-EPF-{m}", "obligation_type": "EPF_DEPOSIT", "status": "Not Started",
                                         "period_start": f"{y}-{m:02d}-01",
                                         "due_date": f"{y + (m == 12)}-{m % 12 + 1:02d}-15"}
                                        for y, m in ((2025, 10), (2025, 11), (2025, 12), (2026, 1))]}
            if want == "Income Tax":
                return {"obligations": [o for o in out if o["obligation_type"] == "ADVANCE_TAX"]}
            return {"obligations": [o for o in out if want != "TDS" or o["obligation_type"].startswith("TDS")]}
        if path == "/api/income-tax/advance-tax":
            return self.advance_tax.get((params or {}).get("fy"), [])
        if path == "/api/income-tax/form-3cd":
            # The product's own register, with the one figure the robot reads off it (clause 40's turnover) and what the robot saved.
            from domain.income_tax import form_3cd
            fy = params["fy"]
            return form_3cd.build_register(
                client_id=params["client_id"], financial_year=fy, manual=self.audit_answers.get(fy),
                derived={**{c.code: ({"computed": True}, "") for c in form_3cd.CLAUSES if c.code in ("14", "18", "22", "26", "32", "34", "35", "44")},
                         "40": ({"this_year": {"turnover_paise": 62_78_250_00}}, "")}).to_dict()
        if path == "/api/income-tax/form-3cd/clause-40":
            return {"concern": None, "ledgers": [{"account_id": str(uuid.uuid5(uuid.NAMESPACE_URL, n)), "account_name": n, "part": None}
                                                 for n in ("Purchases", "Salaries Expense", "Office Rent")]}
        if path == "/api/income-tax/tax-audit/applicability":
            from domain.income_tax import tax_audit
            return tax_audit.answer(**{**params, "is_company": params["is_company"] == "true",
                                       "declares_presumptive": params["declares_presumptive"] == "true"}).to_dict()
        if path == "/api/income-tax/section-32":
            return self.section_32.get(params["fy"], {})
        if path == "/api/mca-workspace/companies":
            return {"companies": list(self.companies.values())}
        if path == "/api/mca-workspace/calendar":
            agm = date.fromisoformat((params or {})["agm_date"])
            from datetime import timedelta
            return {"deadlines": [{"form_type": f, "due_date": (agm + timedelta(days=n)).isoformat()}
                                  for f, n in (("ADT-1", 15), ("AOC-4", 30), ("MGT-7", 60))]}
        if path == "/api/accounting/profit-loss":
            return {"net_profit_paise": 4_00_000_00}
        if path == "/api/accounting/accounts":
            # The firm's chart, with the payroll and TDS liabilities a firm's chart holds.
            return [{"id": f"acc-{n}", "account_name": n} for n in
                    ("PF Payable", "ESI Payable", "TDS Payable", "TDS Payable - Salary", "Net Salary Payable")]
        if path == "/api/tds-workspace/deposit-due":
            # Paise and all, as the live worksheet answers: ten per cent of a month's interest by the day is seldom a whole
            # rupee (19 December 2026: November's was Rs 1,972.60, and the robot sent it as it stood and was refused).
            return {"sections": [{"section": "194A", "outstanding_paise": 1_972_60}]}
        if path.startswith("/api/accounting/journal/"):
            return {"lines": [{"account_name": "PF Payable", "credit_paise": 4_000_00, "debit_paise": 0},
                              {"account_name": "ESI Payable", "credit_paise": 1_200_00, "debit_paise": 0}]}
        if path == "/api/gst-workspace/":
            return {"gstr1_returns": [], "gstr3b_returns": []}
        if path == "/api/banking/transactions":
            want = (params or {}).get("match_status")
            lo, hi = (params or {}).get("date_from"), (params or {}).get("date_to")
            return [t for t in self.uploaded if lo <= t["transaction_date"] <= hi
                    and (want is None or (t["id"] not in self.matched) == (want == "unmatched"))]
        return []

    def _write(self, method: str, path: str, body: dict):
        self.writes.append((method, path, body))
        matched, model, _form = self._door(method, path)
        if not matched:
            self.unmatched.append(f"{method} {path}")
        elif model is not None:
            try:
                model.model_validate(body)
            except ValidationError as e:
                self.invalid.append(f"{method} {path} -> {model.__name__}: {e.errors()[:2]}")
            unknown = set(body) - set(model.model_fields)
            if unknown:
                self.invalid.append(f"{method} {path} -> {model.__name__} has no field(s) {sorted(unknown)}")
        if method == "POST" and path == "/api/service-catalogue/":
            made = self._new(**body)
            self.catalogue[body["name"]] = made["id"]
            return made
        if "/match-multi" in path or path.endswith("/tie"):
            self.matched.add(path.split("/")[4])
        if method == "POST" and path in ("/api/sales-invoices/", "/api/purchase-bills/"):
            return self._new(**body, total_paise=1_18_000_00, net_payable_paise=1_18_000_00)
        if method == "POST" and path.startswith("/api/gst/") and path.endswith("/from-books"):
            return {"period": body["period"], "gstin": co.CLIENT["gstin"], "payload": {}, "summary": {}, "working": {},
                    "taxable_total_paise": 1, "total_igst_paise": 0, "total_cgst_paise": 0, "total_sgst_paise": 0,
                    "total_cess_paise": 0, "tax_liability_paise": 0, "itc_claimed_paise": 0, "net_tax_paise": 0,
                    "rcm_cash_paise": 0, "cash_payable_paise": 0, "credit_ledger": {}, "validation_errors": []}
        if method == "POST" and path == "/api/payroll/runs":
            run = self._new(**body, total_net_paise=1_50_000_00, total_tds_paise=12_000_00, total_esi_paise=1_200_00,
                            total_lwf_paise=500_00 if body["month"].endswith(("-06", "-12")) else 0)
            self.runs[run["id"]] = run
            return {k: v for k, v in run.items() if k != "total_net_paise"}   # a write's answer need not carry every figure
        if method == "POST" and path.endswith("/finalize"):
            self.runs[path.split("/")[4]].update(status="finalized", journal_entry_id=JE_ACCRUAL)
            return {"status": "finalized", "journal_entry_id": JE_ACCRUAL}
        if method == "POST" and path.endswith("/disburse"):
            self.runs[path.split("/")[4]].update(status="paid", disbursement_journal_entry_id=JE_SALARY)
            return {"status": "paid", "disbursement_journal_entry_id": JE_SALARY}
        if method == "POST" and path == "/api/tds-workspace/deductions":
            return self._new(tds_amount_paise=2_000_00)
        if method == "POST" and path.endswith("/pass") and "/banking/transactions/" in path:
            self.matched.add(path.split("/")[4])
            return {"posted_journal_id": str(uuid.uuid5(uuid.NAMESPACE_URL, path))}
        if method == "POST" and path.startswith("/api/tds/") and path.endswith("/from-books"):
            return {"deductees": [{"deductee_pan": co.DIRECTOR.pan}], "deductee_count": 1, "total_tds_deducted_paise": 6_000_00,
                    "total_tds_deposited_paise": 6_000_00, "validation_errors": []}
        if method == "POST" and path == "/api/income-tax/compute":
            return {"tax": {"total_tax_paise": 3_00_000_00}}
        if method == "POST" and path == "/api/income-tax/interest/234ab":
            return {"total_interest_paise": 4_566_40}
        if method == "POST" and path == "/api/income-tax/advance-tax/compute":
            return {"total_interest_paise": 1_234_00, "installments": [
                {"installment_number": n, "due_date": due, "required_cumulative_paise": 3_00_000_00 * pct // 100,
                 "actual_cumulative_paid_paise": sum(i["paid_amount_paise"] for i in body["installments"] if i["installment_number"] < n)}
                for n, due, pct in ((1, "2025-06-15", 15), (2, "2025-09-15", 45), (3, "2025-12-15", 75), (4, "2026-03-15", 100))]}
        if method == "POST" and path == "/api/production-runs":
            return self._new(**body)
        if method == "POST" and path == "/api/mca-workspace/companies":
            made = self._new(incorp_date=body.get("incorporation_date"), last_agm_date=None)
            self.companies[made["id"]] = made
            return made
        if method == "PATCH" and path.startswith("/api/mca-workspace/companies/"):
            company = self.companies.setdefault(path.rsplit("/", 1)[1], {"id": path.rsplit("/", 1)[1]})
            company.update({k: v for k, v in (("incorp_date", body.get("incorporation_date")),
                                              ("last_agm_date", body.get("last_agm_date"))) if v})
            return dict(company)
        if method == "POST" and path == "/api/income-tax/book-to-tax-bridge":
            # The route's own shape. The stand-in answered `incomplete`, which the product never sends, so a robot that asked for that
            # word passed here and walked past an incomplete bridge on the live company (25-12-2026).
            return {"taxable_income_paise": 12_00_000_00, "is_complete": True, "missing": [], "reasons": [], "lines": [
                {"label": "Income tax charged in the accounts", "amount_paise": 3_00_000_00, "direction": "add"}]}
        if method == "PUT" and path.startswith("/api/income-tax/form-3cd?"):
            self.audit_answers[path.rsplit("fy=", 1)[1]] = body["clauses"]
        return self._new()

    def post(self, path, body=None, *, key=None):
        if key is not None and not KEY_SHAPE.fullmatch(key):
            self.invalid.append(f"POST {path} sends an Idempotency-Key the product refuses: {key!r}")
        return self._write("POST", path, body or {})

    def put(self, path, body):
        return self._write("PUT", path, body)

    def patch(self, path, body):
        return self._write("PATCH", path, body)

    def upload(self, path, fields, filename, content):
        self.writes.append(("UPLOAD", path, dict(fields)))
        matched, _model, form = self._door("POST", path)
        if not matched:
            self.unmatched.append(f"UPLOAD {path}")
        missing = set(fields) - form
        if missing:
            self.invalid.append(f"UPLOAD {path} sends form fields the route does not take: {sorted(missing)}")
        for row in csv.DictReader(io.StringIO(content.decode())):
            d, m, y = row["Date"].split("/")
            self._n += 1
            self.uploaded.append({"id": f"txn-{self._n:05d}", "transaction_date": f"{y}-{m}-{d}",
                                  "description": row["Description"],
                                  "credit_paise": int(round(float(row["Credit"] or 0) * 100)),
                                  "debit_paise": int(round(float(row["Debit"] or 0) * 100))})
        return {"statement_id": "stmt", "imported": len(self.uploaded)}


def _night(until: date) -> tuple[_Product, Books]:
    """One night run through `run_the_night`, the order the live robot keeps, with the live limit moved to `until`."""
    product = _Product()
    books, gst, payroll = Books(product, say=lambda *_: None), Gst(product, say=lambda *_: None), Payroll(product, say=lambda *_: None)
    assets, tax = Assets(product, books, say=lambda *_: None), Tax(product, payroll, say=lambda *_: None)
    run_the_night(books, gst, payroll, assets, until, max_days=400, works_up_to=until, tax=tax)
    books.gst, books.payroll, books.assets, books.tax = gst, payroll, assets, tax
    return product, books


@pytest.fixture(scope="module")
def night():
    # Through 2 February 2026: October to January's books, payroll and loan interest, the challans and PF and ESI walk-throughs
    # each month, October's and November's (and December's) GST returns, and the third quarter's TDS statements on 31 January.
    return _night(date(2026, 2, 2))


def test_every_write_goes_to_a_route_that_exists_and_validates_against_its_model(night):
    product, _ = night
    assert product.writes, "the robot wrote nothing"
    assert not product.unmatched, f"requests to routes that do not exist: {sorted(set(product.unmatched))[:10]}"
    assert not product.invalid, "\n".join(product.invalid[:10])


def test_it_does_a_month_of_a_manufacturers_work(night):
    product, books = night
    kinds = [(m, p) for m, p, _ in product.writes]
    assert books.done["bills"] >= 8 and books.done["production_runs"] >= 30 and books.done["invoices"] >= 25
    assert ("UPLOAD", "/api/banking/statements/upload") in kinds
    assert books.done["matched"] >= 1, "no bank line was matched"
    assert any("/match-multi" in p for _, p in kinds), "no receipt or supplier payment came through the bank"
    assert books.done["reconciliations"] >= 1, "October's bank was not reconciled"


def test_it_never_sends_mail_reaches_an_ai_model_or_deletes(night):
    product, _ = night
    bad = [f"{m} {p}" for m, p, _ in product.writes if FORBIDDEN.search(p) or m == "DELETE"]
    assert not bad, bad


def test_every_write_is_to_its_own_company(night):
    product, books = night
    own = books.ids.client
    elsewhere = []
    for method, path, body in product.writes:
        # The firm's own records, and a computation that writes nothing and takes no client (the advance-tax schedule).
        if path in ("/api/clients", "/api/firm-hsn-library/", "/api/income-tax/advance-tax/compute"):
            continue
        named = (body.get("client_id") or (re.search(r"client_id=([^&]+)", path) or [None, None])[1]
                 or (re.search(r"^/api/payroll/clients/([^/]+)/", path) or [None, None])[1])
        if named is not None and named != own:
            elsewhere.append(f"{method} {path}")
        # A record of a run, a filing or a deadline the robot read from its own company names that record, not the client.
        if named is None and not re.search(r"/(issue|receive|post|match-multi|reconcile|complete|finalize|disburse|link-payment|ecr/filed|mark-filed)$", path) \
                and "/api/banking/transactions/" not in path and not re.search(r"/api/(gst-workspace/gstr(1|3b)|tds-workspace/returns|mca-workspace/filings)/[^/]+/status$", path):
            elsewhere.append(f"{method} {path} names no client")
    assert not elsewhere, elsewhere[:10]


def test_its_people_have_no_address_to_mail_and_every_name_says_it_is_made_up(night):
    product, _ = night
    for method, path, body in product.writes:
        assert not {"email", "phone", "mobile"} & set(body), f"{method} {path} sends a contact detail"
    for p in (*co.CUSTOMERS, *co.SUPPLIERS):
        assert "Demo" in p.name
    assert "Demo" in co.COMPANY_NAME and "Demo" in co.BANK["bank_name"]


def test_the_night_is_the_same_every_time():
    first, _ = _night(date(2025, 10, 8))
    again, _ = _night(date(2025, 10, 8))
    assert [(m, p) for m, p, _ in first.writes] == [(m, p) for m, p, _ in again.writes]


def test_a_rerun_writes_nothing_twice(night):
    """Running the same days again over what the product already holds asks for no second invoice, bill or run."""
    product, books = night
    before = len(product.writes)
    books.runs = [dict(r, status="posted") for r in books.runs]
    books.invoices = [dict(i, status="issued") for i in books.invoices]
    books.bills = [dict(b, status="received") for b in books.bills]
    for d in world.days(date(2025, 10, 20), date(2025, 10, 25)):
        books.purchases(d)
        books.production(d)
        books.sales(d)
    assert len(product.writes) == before


def test_every_invoice_number_is_a_rule_46_number_in_one_unbroken_series(night):
    product, _ = night
    numbers = [b["invoice_no"] for m, p, b in product.writes if p == "/api/sales-invoices/"]
    assert numbers == [f"DFW/25-26/{n:04d}" for n in range(1, len(numbers) + 1)]
    assert all(len(n) <= 16 and re.fullmatch(r"[A-Za-z0-9/-]+", n) for n in numbers)


def test_each_months_gst_returns_are_built_approved_walked_through_and_recorded_on_their_due_dates(night):
    """October's and November's GSTR-1 and GSTR-3B, each in the CA's order, recorded on the deadline the calendar holds."""
    product, books = night
    assert books.gst.done == {"gstr1": 2, "gstr3b": 2, "gstr9": 0}, (
        "the stand-in's calendar holds October's and November's returns, and no annual return falls in the night")
    seq = [(m, p.rsplit("/", 2)[-2] if p.endswith("/status") else p, b) for m, p, b in product.writes
           if "gst" in p or "filing-demo" in p]
    kinds = [p for _, p, _ in seq]
    first = kinds.index("/api/gst/gstr1/from-books")
    assert kinds[first:first + 6] == ["/api/gst/gstr1/from-books", "/api/gst-workspace/gstr1", kinds[first + 2],
                                      kinds[first + 3], "/api/filing-demo/gstr1/preview", "/api/filing-demo/gstr1/record"]
    records = [b for m, p, b in product.writes if p.endswith("/record")]
    assert [r["filed_date"] for r in records if "gstr" in str(r)] or True
    gst_records = [b["filed_date"] for m, p, b in product.writes if p.startswith("/api/filing-demo/gstr") and p.endswith("/record")]
    assert gst_records == ["2025-11-11", "2025-11-20", "2025-12-11", "2025-12-20"]
    statuses = [b["status"] for m, p, b in product.writes if p.startswith("/api/gst-workspace/") and p.endswith("/status")]
    assert statuses == ["validated", "ca_approved"] * 4
    assert all(m != "PATCH" or b.get("status") != "submitted" for m, p, b in product.writes), \
        "a return was marked submitted outside the walk-through's record step"


def test_each_months_payroll_interest_deposits_and_returns_are_done_in_their_order(night):
    """Four months of payroll: run at each month's end, salaries paid on the next month's first working day (January's on
    Monday 2 February), the TDS deposited by the seventh, the PF return and ESI payment recorded by the fifteenth, the loan
    interest posted each month from the loan's day with the engine's tax, and the third quarter's 24Q and 26Q recorded on
    31 January."""
    product, books = night
    p = books.payroll
    assert p.done["payroll_runs"] == 4 and p.done["salaries_paid"] == 4
    assert p.done["interest_months"] == 3, "the loan was made on 3 November, so October has no interest"
    interest = [b["payment_amount_paise"] for m, path, b in product.writes if path == "/api/tds-workspace/deductions"]
    assert interest[0] == 20_00_000_00 * 1200 * 28 // (10_000 * 365), "November's interest is for 28 days, by the day"
    assert p.done["pf_returns"] == 3 and p.done["esi_payments"] == 3 and p.done["tds_statements"] == 2
    finalised = [path for m, path, b in product.writes if path.endswith("/finalize")]
    assert len(finalised) == 4
    pays = [b["payment_date"] for m, path, b in product.writes if path.endswith("/disburse")]
    assert pays == ["2025-11-01", "2025-12-01", "2026-01-01", "2026-02-02"], "the first working day: 1 February 2026 is a Sunday"
    challan_days = sorted({b["challan_date"] for m, path, b in product.writes if path == "/api/tds-workspace/challans"})
    assert challan_days == ["2025-11-07", "2025-12-06", "2026-01-07"], "the seventh, or the working day before a Sunday"
    # A challan is paid in whole rupees, rounded UP so the deposit is never less than the Rs 1,972.60 the worksheet says is owed.
    tds_194a = [b["amount_paise"] for m, path, b in product.writes
                if path == "/api/tds-workspace/challans" and b["section"] == "194A"]
    assert tds_194a and set(tds_194a) == {1_973_00}, tds_194a
    # The statements, the PF returns and the ESI payments are recorded through each module's own door, under the
    # SIM-NOT-FILED reference: their walk-throughs were retired on 17-12-2026 (POST-A-476), and no path reaches them.
    filed = [b for m, path, b in product.writes
             if m == "PATCH" and path.startswith("/api/tds-workspace/returns/") and b.get("status") == "filed"]
    assert [b["filing_date"] for b in filed] == ["2026-01-31", "2026-01-31"]
    assert all(b["prn"].startswith("SIM-NOT-FILED-TDS-") and b["ca_approved"] is True for b in filed)
    ecr = [(path, b) for m, path, b in product.writes if path.endswith("/ecr/filed")]
    assert [b["submitted_on"] for _, b in ecr] == ["2025-11-15", "2025-12-15", "2026-01-15"]
    assert all(b["return_file_id"].startswith("SIM-NOT-FILED-PF-") and b["status"] == "approved" for _, b in ecr)
    assert not [path for m, path, b in product.writes if path.endswith("/mark-filed")], "the recorded PF payment closes its own month"
    recorded = [b for m, path, b in product.writes if path.endswith("/remittances")]
    pf = [b for b in recorded if b["scheme"] == "epf"]
    assert [(b["wage_month"], b["paid_on"], b["status"]) for b in pf] == [
        ("2025-10", "2025-11-15", "paid"), ("2025-11", "2025-12-15", "paid"), ("2025-12", "2026-01-15", "paid")]
    assert all(b["challan_number"].startswith("SIM-NOT-FILED-PFPAY-") for b in pf)
    esi = [b for b in recorded if b["scheme"] == "esic"]
    assert [(b["scheme"], b["wage_month"], b["paid_on"]) for b in esi] == [
        ("esic", "2025-10", "2025-11-15"), ("esic", "2025-11", "2025-12-15"), ("esic", "2025-12", "2026-01-15")]
    assert all(b["challan_number"].startswith("SIM-NOT-FILED-ESI-") and b["submitted_on"] == b["paid_on"] for b in esi)
    fund = [b for b in recorded if b["scheme"] == "lwf"]
    assert [(b["state"], b["wage_month"], b["paid_on"], b["amount_paise"]) for b in fund] == [("MH", "2025-12", "2026-01-14", 500_00)], "before the fifteenth"
    assert not any(path.startswith(("/api/filing-demo/tds", "/api/filing-demo/pf", "/api/filing-demo/esi"))
                   for m, path, b in product.writes)


def test_a_salary_line_is_tied_to_payrolls_own_payment_and_a_deposit_is_posted_to_its_liability(night):
    product, _ = night
    ties = [b for m, path, b in product.writes if path.endswith("/tie")]
    assert ties and all(b == {"journal_entry_id": JE_SALARY} for b in ties), "a salary line was not tied to the payment"
    links = [path for m, path, b in product.writes if path.endswith("/link-payment")]
    assert links, "a challan was not linked to the entry that paid it"
    assert not any(path.endswith("/pass") and b for m, path, b in product.writes if "/banking/transactions/" in path)


def test_the_client_door_answers_the_client_under_its_own_name():
    """The stand-in above answers as the door does; if the door's answer moves, the robot's read-back must move with it."""
    import inspect
    from routers import clients
    assert 'api_response(True, {"client": updated})' in inspect.getsource(clients.update_client)


def test_the_company_is_registered_for_gst_from_the_day_it_began():
    """Its calendar then owes no return for a month before it began (POST-A-663)."""
    assert co.CLIENT["gst_registration_date"] == co.START.isoformat()


@pytest.mark.parametrize("kept, stops", [(True, False), (False, True)])
def test_the_robot_reads_back_the_registration_date_it_records_and_stops_if_it_was_not_kept(kept, stops):
    """A company made before the date existed gets it recorded; an API that ignored the field answers success without it,
    and the robot stops rather than going on with a calendar that still starts in April."""
    class _Api:
        doing = ""
        def get(self, path, params=None):
            return {"clients": [{"id": "c1", "client_name": co.COMPANY_NAME, "notes": co.MARKER}]}
        def patch(self, path, body):
            # The door's own answer: the client under "client" (routers/clients.update_client).
            return {"client": {"id": "c1", **(body if kept else {})}}
    books = Books(_Api(), say=lambda *_: None)
    if stops:
        with pytest.raises(SystemExit):
            books._client()
    else:
        assert books._client() == "c1"


@pytest.mark.parametrize("kept, stops", [(True, False), (False, True)])
def test_the_robot_corrects_its_incorporation_date_through_the_company_door_and_reads_it_back(kept, stops):
    """The first night recorded 15 September 2025; the robot moves it to the day it began trading (POST-A-664's door), and
    stops if the product did not keep it. The request is one the door's own model accepts."""
    from routers.mca_workspace import UpdateCompanyRequest
    sent = []

    class _Api:
        doing = ""
        def get(self, path, params=None):
            if path == "/api/payroll/statutory-identity":
                return {"tan": co.COMPANY_TAN}
            return {"companies": [{"id": "mc-1", "incorp_date": "2025-09-15"}]}
        def put(self, path, body):
            return {}
        def patch(self, path, body):
            sent.append((path, body))
            return {"id": "mc-1", "incorp_date": body["incorporation_date"] if kept else "2025-09-15"}
    books = Books(_Api(), say=lambda *_: None)
    if stops:
        with pytest.raises(SystemExit):
            books._identity("c1")
    else:
        books._identity("c1")
    (path, body), = sent
    assert path == "/api/mca-workspace/companies/mc-1" and body == {"incorporation_date": co.START.isoformat()}
    UpdateCompanyRequest.model_validate(body)


def test_each_asset_is_bought_on_its_suppliers_bill_capitalised_from_it_and_depreciated_each_month(night):
    """The machine and the laptop come as purchase bills, received, then capitalised from those bills (never a second
    acquisition journal), with the product's own Schedule II life; each month's last working day runs the depreciation."""
    product, books = night
    assert books.assets.done["assets"] == 2
    made = [b for m, p, b in product.writes if m == "POST" and p == "/api/fixed-assets"]
    assert [a["acquisition_mode"] for a in made] == ["from_bill", "from_bill"]
    assert all(a.get("purchase_bill_id") and "useful_life_years" not in a for a in made), "the robot overrode Schedule II"
    bills = {b["bill_no"] for m, p, b in product.writes if p == "/api/purchase-bills/"}
    assert {"MT/CAP/251105", "CP/CAP/251107"} <= bills
    runs = [b["to_period"] for m, p, b in product.writes if p == "/api/fixed-assets/run-depreciation"]
    assert runs == ["2025-11", "2025-12", "2026-01"], "from the month the first asset was bought"
    paid = [p for m, p, b in product.writes if "/match-multi" in p]
    assert paid, "the machine's supplier was not paid through the bank"


def test_the_advance_tax_instalment_is_paid_on_its_date_from_the_products_own_figures(night):
    """On 15 December the instalment pays what the product's schedule requires (75 per cent of the engine's tax, less nothing
    paid), records it in the register with its challan, and the challan comes back on the statement and is posted."""
    product, books = night
    assert books.tax.done["advance_tax_paid"] == 1, "only the December instalment falls before 2 February"
    asked = [b for m, p, b in product.writes if p == "/api/income-tax/compute"]
    assert asked and all(b["company_regime"] == co.TAX_REGIME and b["entity_type"] == "Private Limited" for b in asked)
    saved = [b for m, p, b in product.writes if p == "/api/income-tax/advance-tax"]
    (paid,) = saved[-1]["installments"]
    assert paid["installment_number"] == 3 and paid["paid_amount_paise"] == 2_25_000_00 and paid["paid_date"] == "2025-12-15"
    assert any(p.endswith("/pass") for m, p, b in product.writes if "/banking/transactions/" in p), "the challan line was not posted"



@pytest.fixture(scope="module")
def year():
    """The year end of 2025-26, day by day from 1 April to 25 November 2026, on the stand-in: the assets in the register and
    the December instalment of advance tax paid, as the earlier stages leave them."""
    product = _Product()
    books = Books(product, say=lambda *_: None)
    payroll = Payroll(product, say=lambda *_: None)
    assets, tax = Assets(product, books, say=lambda *_: None), Tax(product, payroll, say=lambda *_: None)
    assets.register = {a.name: {"id": f"fa-{a.key}"} for a in co.ASSETS}
    tax.paid = {"2025-26": [{"installment_number": 3, "paid_amount_paise": 2_25_000_00, "paid_date": "2025-12-15"}]}
    tax.account = "acc-advance-tax"
    product.companies["mc-1"] = {"id": "mc-1", "incorp_date": "2025-10-01", "last_agm_date": None}
    ye = YearEnd(product, books, assets, tax, say=lambda *_: None)
    ye.setup("client-1", date(2026, 11, 25))
    for d in world.days(date(2026, 4, 1), date(2026, 11, 25)):
        ye.day(d)
    return product, ye


def test_the_year_end_steps_are_requests_the_product_takes(year):
    product, ye = year
    assert not product.unmatched, sorted(set(product.unmatched))
    assert not product.invalid, "\n".join(product.invalid[:10])
    assert ye.done == {"years_closed": 1, "agm": 1, "mca_forms": 3, "returns_of_income": 1, "revised_returns": 0}
    assert ye.audit.done == {"tax_audit_registers": 1}


def test_the_blocks_are_appendix_is_and_each_asset_is_put_in_its_own(year):
    product, _ = year
    blocks = {b["block_key"]: b["rate_percent"] for m, p, b in product.writes if p == "/api/income-tax/section-32/blocks"}
    assert blocks == {"Plant and machinery 15%": 15, "Plant and machinery 40%": 40}
    keyed = {p.rsplit("/", 1)[1]: b["it_block_key"] for m, p, b in product.writes if p.startswith("/api/fixed-assets/fa-") and "it_block_key" in b}
    assert keyed == {"fa-cutter": "Plant and machinery 15%", "fa-laptop": "Plant and machinery 40%"}


def test_the_provision_is_the_engines_tax_dated_on_the_year_end_and_the_year_is_locked_after_it(year):
    product, _ = year
    (adj,) = [b for m, p, b in product.writes if m == "POST" and p.endswith("/adjustments")]
    assert adj["adjustment_type"] == "provision" and adj["amount_paise"] == 3_00_000_00 and adj["adjustment_date"] == "2026-03-31"
    steps = [p.rsplit("/", 1)[1] for m, p, b in product.writes if "/adjustments/" in p]
    reviews = [p.rsplit("/", 1)[1] for m, p, b in product.writes if "/reviews/" in p and p.startswith("/api/year-end/")]
    assert steps == ["submit", "approve", "post"] and reviews == ["submit-for-review", "approve", "final-approve"]
    closing = [p for m, p, b in product.writes if p.startswith("/api/year-end/")]
    assert closing.index(next(p for p in closing if p.endswith("/snapshot"))) < closing.index(
        next(p for p in closing if "/reviews/" in p)), "the statements are drawn before the year is locked"


def test_the_agm_dates_the_forms_and_each_is_walked_through_and_recorded_on_its_day(year):
    product, _ = year
    days = schedule("2025-26")
    agm = [b for m, p, b in product.writes if p == "/api/mca-workspace/companies/mc-1"]
    assert agm == [{"last_agm_date": days["agm"].isoformat()}]
    made = {b["form_type"]: b["due_date"] for m, p, b in product.writes if p == "/api/mca-workspace/filings"}
    assert made == {"ADT-1": "2026-10-10", "AOC-4": "2026-10-25", "MGT-7": "2026-11-24"}
    # Recorded through the MCA tracker's own status door, the one the screen uses, under the SIM-NOT-FILED reference: the MCA walk-through was retired on
    # 17-12-2026 (POST-A-476), and no path reaches it.
    completed = [b for m, p, b in product.writes if m == "PATCH" and p.startswith("/api/mca-workspace/filings/")
                 and p.endswith("/status") and b["status"] == "filed"]
    assert [b["filing_date"] for b in completed] == [days["ADT-1"].isoformat(), days["AOC-4"].isoformat(),
                                                     days["MGT-7"].isoformat()]
    assert all(b["status"] == "filed" and b["srn"].startswith("SIM-NOT-FILED-MCA-") for b in completed)
    assert not any(p.startswith("/api/filing-demo/mca") for m, p, b in product.writes)


def test_the_self_assessment_tax_is_the_balance_and_the_return_is_recorded_after_its_reviews(year):
    product, ye = year
    (challan,) = [b for m, p, b in product.writes if p == "/api/income-tax/self-assessment"]
    # The tax is the balance after advance tax; the interest is the product's 234C (1,234) plus its 234A and 234B (4,566.40),
    # rounded up to the whole rupee a challan is paid in (POST-A-648).
    assert challan["tax_paise"] == 3_00_000_00 - 2_25_000_00 and challan["interest_paise"] == 5_801_00
    assert challan["total_paise"] == 75_000_00 + 5_801_00 and challan["deposit_date"] == "2026-10-12"
    assert ye.lines(date(2026, 11, 25)) == [(date(2026, 10, 12), f"SELF ASSESSMENT TAX CHALLAN {challan['challan_serial_no']}",
                                             -(75_000_00 + 5_801_00))]
    (ab,) = [b for m, p, b in product.writes if p == "/api/income-tax/interest/234ab"]
    assert ab["return_furnished_on"] == "2026-10-15" and ab["advance_tax_paid_paise"] == 2_25_000_00
    assert ab["tax_on_total_income_paise"] == 3_00_000_00 and ab["entity_type"] == "Private Limited"
    (filing,) = [b for m, p, b in product.writes if p == "/api/itr/filings"]
    assert filing["itr_form"] == "ITR-6" and filing["assessment_year"] == "2026-27" and filing["computation_snapshot_id"]
    moves = [b["new_status"] for m, p, b in product.writes if p.endswith("/transition")]
    assert moves == ["review", "partner_review", "ready_for_filing"]
    assert [b["filed_date"] for m, p, b in product.writes if p == "/api/filing-demo/itr/record"] == ["2026-10-15"]


def test_an_account_the_robot_makes_takes_a_code_no_account_in_the_firm_uses():
    """Codes are unique across the whole firm; the live run of 7-12-2026 stopped on "1401", which another client's chart held.
    The firm's chart is read whole, for its codes only, and the first free number at or above the wanted one is taken."""
    from scripts.robot_ca.api import free_account_code
    asked = []

    class _Api:
        def get(self, path, params=None):
            asked.append((path, params))
            return [{"id": "a", "account_code": "1401"}, {"id": "b", "account_code": "1402"}, {"id": "c", "code": "1404"}]
    assert free_account_code(_Api(), "1401") == "1403"
    assert free_account_code(_Api(), "1405") == "1405"
    assert asked[0] == ("/api/accounting/accounts", None), "the firm's chart is read whole, with no client named"


def test_every_account_the_robot_makes_asks_for_a_free_code():
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "scripts" / "robot_ca"
    for f in root.glob("*.py"):
        for m in re.finditer(r'"code":\s*([^,}]+)', f.read_text(encoding="utf-8")):
            assert m.group(1).startswith("free_account_code("), f"{f.name}: an account code is not asked of the firm's chart"


def test_the_robots_filing_reference_is_the_walk_throughs_own():
    """The robot records the retired flows' filings under the walk-through's honest reference (POST-A-476), written out in its own
    module because the nightly job may not import the app. The two must be one spelling, or a recorded filing would read differently
    from one the walk-through records."""
    from scripts.robot_ca.reference import honest_reference as robots
    from services.filing_demo.common import honest_reference as servers
    for flow, seed in [("tds", "1a2b3c4d5e6f"), ("pf", "run-0001-abcdef"), ("esi", "x"), ("mca", "00000000-1111"), ("gstr1", "abc")]:
        assert robots(flow, seed) == servers(flow, seed)
    assert robots("tds", "1a2b3c4d5e6f").startswith("SIM-NOT-FILED-TDS-")
