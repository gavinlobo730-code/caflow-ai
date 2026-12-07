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
from datetime import date

import pytest
from fastapi.routing import APIRoute
from pydantic import ValidationError

from scripts.robot_ca import company as co
from scripts.robot_ca import world
from scripts.robot_ca.books import Books
from scripts.robot_ca.gst import Gst
from services.idempotency import KEY_SHAPE
from tests._fastapi_compat import body_annotation


def _doors():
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
        self.catalogue: dict[str, str] = {}
        self.uploaded: list[dict] = []
        self.matched: set[str] = set()

    def _door(self, method: str, path: str):
        for m, rx, model, form in self.doors:
            if m == method and rx.fullmatch(path.split("?", 1)[0]):
                return True, model, form
        return False, None, set()

    def _new(self, **fields) -> dict:
        self._n += 1
        return {"id": f"id-{self._n:05d}", "status": "draft", **fields}

    def get(self, path: str, params=None):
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
            return {"obligations": out}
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
        if "/match-multi" in path or path.endswith("/post") and "/banking/transactions/" in path:
            self.matched.add(path.split("/")[4])
        if method == "POST" and path in ("/api/sales-invoices/", "/api/purchase-bills/"):
            return self._new(**body, total_paise=1_18_000_00, net_payable_paise=1_18_000_00)
        if method == "POST" and path.endswith("/from-books"):
            return {"period": body["period"], "gstin": co.CLIENT["gstin"], "payload": {}, "summary": {}, "working": {},
                    "taxable_total_paise": 1, "total_igst_paise": 0, "total_cgst_paise": 0, "total_sgst_paise": 0,
                    "total_cess_paise": 0, "tax_liability_paise": 0, "itc_claimed_paise": 0, "net_tax_paise": 0,
                    "rcm_cash_paise": 0, "cash_payable_paise": 0, "credit_ledger": {}, "validation_errors": []}
        if method == "POST" and path == "/api/production-runs":
            return self._new(**body)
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
    product = _Product()
    books, gst = Books(product, say=lambda *_: None), Gst(product, say=lambda *_: None)
    books.setup()
    gst.setup(books.ids.client, until)
    for d in world.days(co.START, until):
        books.day(d)
        gst.day(d)
    books.gst = gst
    return product, books


@pytest.fixture(scope="module")
def night():
    # Through 22 December 2025: October's and November's work, the Monday statements, the bank reconciliations, and both
    # months' GSTR-1 and GSTR-3B filed on their due dates.
    return _night(date(2025, 12, 22))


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
        if path in ("/api/clients", "/api/firm-hsn-library/"):
            continue
        named = body.get("client_id") or (re.search(r"client_id=([^&]+)", path) or [None, None])[1]
        if named is not None and named != own:
            elsewhere.append(f"{method} {path}")
        if named is None and not re.search(r"/(issue|receive|post|match-multi|reconcile|complete)$", path) \
                and "/api/banking/transactions/" not in path and not re.search(r"/api/gst-workspace/gstr(1|3b)/[^/]+/status$", path):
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
    assert books.gst.done == {"gstr1": 2, "gstr3b": 2}
    seq = [(m, p.rsplit("/", 2)[-2] if p.endswith("/status") else p, b) for m, p, b in product.writes
           if "gst" in p or "filing-demo" in p]
    kinds = [p for _, p, _ in seq]
    first = kinds.index("/api/gst/gstr1/from-books")
    assert kinds[first:first + 6] == ["/api/gst/gstr1/from-books", "/api/gst-workspace/gstr1", kinds[first + 2],
                                      kinds[first + 3], "/api/filing-demo/gstr1/preview", "/api/filing-demo/gstr1/record"]
    records = [b for m, p, b in product.writes if p.endswith("/record")]
    assert [r["filed_date"] for r in records] == ["2025-11-11", "2025-11-20", "2025-12-11", "2025-12-20"]
    statuses = [b["status"] for m, p, b in product.writes if p.endswith("/status")]
    assert statuses == ["validated", "ca_approved"] * 4
    assert all(m != "PATCH" or b.get("status") != "submitted" for m, p, b in product.writes), \
        "a return was marked submitted outside the walk-through's record step"


def test_the_company_is_registered_for_gst_from_the_day_it_began():
    """Its calendar then owes no return for a month before it began (POST-A-663)."""
    assert co.CLIENT["gst_registration_date"] == co.START.isoformat()
