"""Run the seeder against the app's OWN ROUTE TABLE and validate every body.

── WHAT THIS CATCHES THAT NOTHING ELSE DOES ─────────────────────────────────
`scripts/seed_demo_firm.py` sent a payroll employee as

    {"date_of_joining": ..., "hra_paise": ...}

and `models.payroll.EmployeeIn` declares `joining_date` and `hra_percent`.
Pydantic ignores an unknown field, so the request was accepted, the employee
was stored with NO joining date and NO house rent allowance, and nothing
anywhere said so. Two fields, silently dropped, on the master data a §192
withholding is computed from.

A test that reads the seeder cannot see that, and `test_the_seeder_actually_
seeds.py` — which really does POST through the routers — cannot either,
because payroll's mock branches answer `{"id": "mock-id"}` and
`{"id": "mock-run"}` CONSTANTS. Twelve months of a roster cannot be walked
there: the second attendance row collides with the first on the same id.

So this module runs `seed()` against a recorder that answers plausibly and
checks each body against **the request model FastAPI itself resolved for that
path**. No hand-written path→model map: the map is `app.routes`, so a door
added tomorrow is covered the day it is written, and a body sent to a path
that does not exist is a failure rather than a 404 nobody ran.

⚠️ WHAT IT DOES NOT PROVE. Nothing here executes a router body, so it says
nothing about rbac, the catalogue gate, the invoice-series rule or the order
the doors must be called in — that is exactly what the TestClient module next
to it is for. The two are complementary and neither replaces the other.
"""
import importlib.util
import inspect
import re
from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from pydantic import ValidationError

from domain.demo import fixture
from tests._fastapi_compat import body_annotation

_API_ROOT = Path(__file__).resolve().parents[1]


def _seeder():
    """The script, imported by path — it lives in `scripts/`, which is not a
    package, and copying its logic here would test the copy."""
    spec = importlib.util.spec_from_file_location(
        "seed_demo_firm", _API_ROOT / "scripts" / "seed_demo_firm.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _doors(app) -> list[tuple[str, re.Pattern, type | None]]:
    """(method, path regex, request model or None) for every route in the app.

    Read off `route.dependant.body_params` rather than a list written here.
    THAT is the rule: the app decides what a path accepts, and a map in a test
    is one rename away from asserting nothing.

    ⚠️ EVERY route is listed, model or not, and the two are told apart by the
    THIRD element. The first draft listed only the doors that take a body, so
    a path with no validated body — `POST /runs/{id}/finalize`, whose
    `Optional[ReleaseIn] = None` FastAPI resolves to no body param at all —
    came back as *this path does not exist*, which is a different and much
    more alarming claim than the truth."""
    out = []
    for route in app.routes:
        if not isinstance(route, APIRoute):
            continue
        params = [p for p in route.dependant.body_params if body_annotation(p) is not None]
        model = body_annotation(params[0]) if len(params) == 1 else None
        if model is not None and not hasattr(model, "model_validate"):
            model = None                   # a scalar body, nothing to check
        for method in route.methods:
            out.append((method, route.path_regex, model))
    return out


class _Recorder:
    """The seeder's `Api` surface. Answers plausibly; validates on the way in.

    The answers are deliberately GENEROUS — a unique id and a `total_paise` on
    every response — because the point is to walk every branch of the seeder,
    including the ones a real refusal would cut short. What is STRICT is the
    request."""

    def __init__(self, models):
        self.models = models
        self.calls: list[tuple[str, str]] = []
        #: The same writes WITH their bodies, in order -- what the tests that
        #: assert on a field's value (a date, a flag, a PAN) read.
        self.requests: list[tuple[str, str, dict]] = []
        self.unmatched: list[tuple[str, str]] = []
        self.invalid: list[str] = []
        #: Each bank statement sent, as the product's own reader reads it.
        self.statements: list[list] = []
        self._n = 0
        #: The cost rate the seeded member already has when the seeder asks, None for a member nobody has priced.
        self.existing_cost_rate = None

    def _door_for(self, method: str, path: str):
        """(matched, model). `matched` False means no route serves this path
        at all; a model of None means the route exists and declares no body
        this test can check."""
        for m, rx, model in self.models:
            # A route is matched on its PATH: `generate-obligations` takes the
            # financial year as a query parameter, which no route regex holds.
            if m == method and rx.fullmatch(path.split("?", 1)[0]):
                return True, model
        return False, None

    def get(self, path: str) -> dict:
        self.calls.append(("GET", path))
        if path.startswith("/api/accounting/accounts"):
            # A chart carrying every ledger the fixture's bank rules name, so
            # the rules are WRITTEN (an empty chart skips them all, which is
            # the seeder's correct answer and would leave their bodies
            # unchecked).
            # And the Capital Account the capital introductions credit (POST-A-269).
            # And the TDS Payable a partner's remuneration credits with the tax withheld from it (PRE-A-004).
            names = sorted({r.ledger for c in fixture.build().clients for r in c.bank_rules} | {"Capital Account", "TDS Payable"})
            return {"success": True, "error": None,
                    "data": [{"id": f"ledger-{i}", "account_name": n}
                             for i, n in enumerate(names)]}
        if path.startswith("/api/billing/staff-cost-rates"):
            # The firm's staff with the rate each has: the seeded member has none yet (POST-A-427), unless a test says otherwise.
            return {"success": True, "error": None, "data": [
                {"id": "seeded-member", "full_name": "Seeded Partner", "role": "Partner", "is_active": True,
                 "cost_rate_paise": self.existing_cost_rate}]}
        if path.startswith("/api/income-tax/assessee-kind"):
            return {"success": True, "error": None, "data": {"kind": "individual", "refusal": None}}
        if path.startswith("/api/tds-workspace/deposit-due"):
            # One section owed in every month, so a challan body is built for each posted month.
            return {"success": True, "error": None, "data": {
                "due_date": "2025-08-07", "sections": [{"section": "194C", "outstanding_paise": 6_027_66}]}}
        if path.startswith("/api/payroll/runs"):
            return {"success": True, "error": None, "data": [
                {"month": "2025-05", "status": "paid", "total_tds_paise": 15_010_66}]}
        if path.startswith("/api/accounting/profit-loss"):
            # The turnover a section 44AD return is computed on.
            return {"success": True, "error": None, "data": {"revenue": {"total_paise": 99_278_400}}}
        if path == "/api/practice":
            # The practice's own books, provisioned (POST-B-193): its fees are billed from them.
            return {"success": True, "error": None, "data": {"internal_client_id": "practice-1", "identity": {"state_code": "27", "gstin": None}, "provisioned": True,
                                                             "can_provision": False}}
        return {"success": True, "data": [], "error": None}

    def post(self, path: str, body: dict) -> dict:
        return self._write("POST", path, body)

    def put(self, path: str, body: dict) -> dict:
        return self._write("PUT", path, body)

    def patch(self, path: str, body: dict) -> dict:
        return self._write("PATCH", path, body)

    def upload(self, path: str, fields: dict, filename: str, content: bytes) -> dict:
        """A form with a file: its fields are the route's own form parameters, and the file is one the route's reader can read."""
        from domain.banking.normalizer import parse_statement_detailed
        from routers.banking import upload_statement

        self.calls.append(("POST", path))
        self.requests.append(("POST", path, fields))
        self._n += 1
        if not self._door_for("POST", path)[0]:
            self.unmatched.append(("POST", path))
        unknown = set(fields) - set(inspect.signature(upload_statement).parameters)
        if unknown:
            self.invalid.append(f"POST {path} takes no field(s) {sorted(unknown)}")
        read = parse_statement_detailed(filename, content)
        moved = sum(t.credit_paise - t.debit_paise for t in read.transactions)
        if read.unread_rows or fields["opening_balance_paise"] + moved != fields["closing_balance_paise"]:
            self.invalid.append(f"POST {path}: the statement does not read back to its own closing balance")
        self.statements.append(read.transactions)
        return {"success": True, "error": None, "data": {"imported": len(read.transactions)}}

    def _write(self, method: str, path: str, body: dict) -> dict:
        self.calls.append((method, path))
        self.requests.append((method, path, body))
        matched, model = self._door_for(method, path)
        if not matched:
            self.unmatched.append((method, path))
        elif model is not None:
            try:
                model.model_validate(body)
            except ValidationError as e:
                self.invalid.append(
                    f"{method} {path} -> {model.__name__}: {e.errors()[:3]}")
            # A field the MODEL does not declare is dropped in silence by
            # Pydantic, which is the whole defect this module exists for.
            unknown = set(body) - set(model.model_fields)
            if unknown:
                self.invalid.append(
                    f"{method} {path} -> {model.__name__} has no field(s) "
                    f"{sorted(unknown)}; Pydantic would DROP them and the "
                    f"request would still succeed.")
        self._n += 1
        if path in ("/api/gst/gstr1/from-books", "/api/gst/gstr3b/from-books"):
            return {"success": True, "error": None, "data": _computed_return(body)}
        answered = _income_tax_answer(path, body)
        if answered is not None:
            return {"success": True, "error": None, "data": answered}
        if path.startswith("/api/tds/") and path.endswith("/from-books"):
            # A statement with a deductee in it, tied out, so it is saved and walked to filed and every body is checked.
            return {"success": True, "error": None, "data": {
                "deductee_count": 2, "deductees": [{"deductee_pan": "ABCCE1234F"}] * 2,
                "total_tds_deducted_paise": 1000_00, "total_tds_deposited_paise": 1000_00, "validation_errors": [],
                "challan_gaps": [], "reconciliation": {"matched": True}}}
        if method == "POST" and path == "/api/time-entries":
            # A time entry is answered under `entry`, with the member it was recorded for (`routers/time_tracking`): the seeder reads
            # who it is signed in as off it, to say what an hour of that member costs (POST-A-427).
            return {"success": True, "error": None, "data": {"entry": {"id": f"entry-{self._n:05d}", "user_id": "seeded-member"},
                                                             "rate": {"source": None, "notes": []}}}
        if path.startswith("/api/billing/schedules/") and path.endswith("/generate"):
            # The billing run's draft, answered under `invoice` (`billing_service.generate_for_schedule`), with the id it is numbered,
            # issued and receipted against, the total the receipt is a fraction of, and the client's customer in the practice's books.
            return {"success": True, "error": None, "data": {"invoice": {
                "id": f"fee-invoice-{self._n:05d}", "total_paise": 11_800_00, "status": "draft",
                "customer_id": "practice-customer"}, "created": True}}
        if path == "/api/tds-workspace/deductions":
            # The engine's tax on a typed deduction. A plain figure, not a tax claim: the journal that follows is checked to carry it.
            return {"success": True, "error": None, "data": {"id": f"deduction-{self._n:05d}", "tds_paise": 3_000_00}}
        if path.startswith("/api/tds-workspace/returns/") and path.endswith("/status") and body.get("status") == "filed":
            return {"success": True, "error": None, "data": {
                "status": "filed", "compliance_obligation": {"state": "closed", "closed": True}}}
        return {"success": True, "error": None, "data": {
            "id": f"seeded-{self._n:05d}",
            # Every figure the seeder reads back off a response. Plausible
            # rather than computed — nothing here is an accounting claim.
            "total_paise": 118_000_00,
            "taxable_amount_paise": 100_000_00,
            "months_posted": 1, "remaining_months": 0,
            # The ledger a bank account is given, which the capital introductions debit.
            "coa_account_id": "ledger-bank",
            "imported": 1, "drafted": 1, "remaining": 0,
        }}


def _income_tax_answer(path: str, body: dict):
    """What the income-tax engine answers, with every key the seeder's income-tax stage reads back, so the writes that
    follow are built and their bodies are checked. The figures are not a tax claim; None means this path is not one."""
    if path.startswith("/api/income-tax/worksheets/"):
        # The worksheet is worked out by the service the door calls, so the figure the seeder checks is the domain's own.
        from services.income_tax_worksheet_service import work_out
        kind = path.rsplit("/", 1)[-1]
        return {"kind": kind, "saved": True, "payload": body["payload"],
                "result": work_out(kind, body["payload"], fy=body["financial_year"], use_new_regime=body["use_new_regime"])}
    if path.startswith("/api/income-tax/book-to-tax-bridge"):
        return {"is_complete": True, "taxable_income_paise": 62_971_766, "missing": [], "reasons": []}
    if path.startswith("/api/income-tax/presumptive/44ad"):
        return {"eligible": True, "presumptive_income_paise": 7_942_272, "reasons": []}
    if path.startswith("/api/income-tax/capital-gains"):
        return {"section_ref": "Section 112A", "gain_type": "LTCG", "gain_paise": 22_000_000}
    if path.startswith("/api/income-tax/advance-tax/compute"):
        est = body["estimated_tax_paise"]
        return {"installments": [
            {"installment_number": n, "due_date": due, "required_cumulative_paise": est * pct // 100}
            for n, due, pct in ((1, "2025-06-15", 15), (2, "2025-09-15", 45), (3, "2025-12-15", 75),
                                (4, "2026-03-15", 100))]}
    if path.startswith("/api/income-tax/compute"):
        return {"regime": "new" if body["use_new_regime"] else "old", "rates_verified": True, "validation_errors": [],
                "income": {"taxable_income_paise": 26_59_717_00}, "tax": {"total_tax_paise": 5_00_000_00},
                "payable": {"net_payable_paise": 0}}
    if path.endswith("/acknowledge"):
        return {"status": "filed", "compliance_obligation": {"state": "closed", "closed": True}}
    return None


def _computed_return(body: dict) -> dict:
    """What the engine answers for a GSTR-1 or GSTR-3B built from the books: every key the seeder reads back off it, so
    the save that follows is built and its body is checked. The figures are not an accounting claim."""
    return {
        "period": body["period"], "gstin": "27AAAAA0000A1Z5", "payload": {"gstin": "27AAAAA0000A1Z5"},
        "summary": {}, "working": {}, "validation_errors": [],
        "taxable_total_paise": 100_000_00, "total_igst_paise": 0, "total_cgst_paise": 9_000_00,
        "total_sgst_paise": 9_000_00, "total_cess_paise": 0,
        "tax_liability_paise": 18_000_00, "itc_claimed_paise": 5_000_00, "net_tax_paise": 13_000_00,
        "rcm_cash_paise": 0, "cash_payable_paise": 13_000_00, "credit_ledger": {},
    }


@pytest.fixture(scope="module")
def _run():
    from main import app
    seeder = _seeder()
    rec = _Recorder(_doors(app))
    rec.written = seeder.seed(rec, fixture.build(), add_to_existing=False)
    return rec


def test_every_path_the_seeder_posts_to_exists(_run):
    assert not _run.unmatched, (
        "the seeder writes to paths this app does not serve:\n  "
        + "\n  ".join(f"{m} {p}" for m, p in sorted(set(_run.unmatched))))


def test_every_body_satisfies_the_model_its_door_declares(_run):
    assert not _run.invalid, "\n  ".join([""] + sorted(set(_run.invalid)))


#: The doors this tranche added. Named because the previous run of the seeder
#: never reached any of them — a body-shape check that silently walked past
#: the payroll leg would be exactly as vacuous as the fixture tests were.
_DOORS_THIS_SEEDER_MUST_WALK = [
    ("POST", "/api/banking/accounts"),
    ("POST", "/api/banking/statements/upload"),
    ("POST", "/api/banking/entries/redraft"),
    ("POST", "/api/fixed-assets"),
    ("POST", "/api/fixed-assets/run-depreciation"),
    ("PUT", "/api/payroll/enablement"),
    # The services the practice provides -- and the obligations they imply.
    ("POST", "/api/engagements"),
    # The practice's own work (PRE-A-004, slice 3d): the to-do list and the pipeline are written in mock mode as well; the hours and
    # the fee invoices cannot be (the time-entry repository has no mock store), so this is where their bodies are checked.
    ("POST", "/api/tasks"),
    ("POST", "/api/time-entries"),
    ("POST", "/api/lifecycle/leads"),
    # The deductor's TAN -- without it no TDS statement can be built.
    ("PUT", "/api/payroll/statutory-identity"),
    ("POST", "/api/payroll/employees"),
    ("PUT", "/api/payroll/attendance"),
    ("POST", "/api/payroll/runs"),
    # Not new, but newly REACHED: `msme_status` is not a field of `VendorIn`
    # and was being dropped, so every vendor was unclassified. It is recorded
    # through the ageing screen's own door, which answers 503 with no
    # database — so this is the only place it can be checked at all.
    ("POST", "/api/accounting/schedule-iii/ageing/classify"),
    # The returns a CA has filed: built from the books, saved, then taken through the three steps the screen offers.
    ("POST", "/api/gst/gstr1/from-books"),
    ("POST", "/api/gst/gstr3b/from-books"),
    ("POST", "/api/gst-workspace/gstr1"),
    ("POST", "/api/gst-workspace/gstr3b"),
]


#: The income-tax stage's doors, by path prefix (the scan carries a query string). Named for the same reason as the list
#: above: with the engine's answers missing, the stage used to stop at "the bridge is incomplete" and check four doors.
_INCOME_TAX_DOORS = [
    "/api/itr/disallowances/auto-detect-40a3", "/api/itr/bf-losses", "/api/income-tax/book-to-tax-bridge",
    "/api/income-tax/presumptive/44ad", "/api/income-tax/capital-gains", "/api/itr/deductions",
    "/api/income-tax/compute", "/api/income-tax/advance-tax/compute", "/api/income-tax/advance-tax",
    "/api/itr/snapshots", "/api/itr/filings", "PUT /api/income-tax/worksheets/salary",
]


@pytest.mark.parametrize("prefix", _INCOME_TAX_DOORS)
def test_the_income_tax_stage_reaches_the_door(_run, prefix):
    method, _, prefix = prefix.rpartition(" ")
    method = method or "POST"
    assert any(m == method and p.startswith(prefix) for m, p in _run.calls), f"{method} {prefix} was never called"


#: The practice stage's doors that carry an id in the path (a task's moves, a fee invoice's issue and receipt), by method and prefix.
_PRACTICE_DOORS = [
    ("PATCH", "/api/tasks/"), ("POST", "/api/billing/schedules/"), ("PATCH", "/api/sales-invoices/fee-invoice-"),
    ("POST", "/api/sales-invoices/fee-invoice-"), ("PUT", "/api/billing/staff-cost-rates/"),
]


@pytest.mark.parametrize("method,prefix", _PRACTICE_DOORS)
def test_the_practice_stage_reaches_the_door(_run, method, prefix):
    assert any(m == method and p.startswith(prefix) for m, p in _run.calls), f"{method} {prefix} was never called"


def test_the_member_whose_hours_these_are_is_given_a_cost_rate_once_at_the_fixtures_seed_figure(_run):
    """Profitability prices an hour at the member's cost rate and reads a member with none as UNKNOWN, so a seeded firm with no
    rate would show every client as "hours with no cost rate" (POST-A-427). One PUT for the run, to the member the first time
    entry came back for, with the figure the fixture names as a seed's; the body is checked against its door like every other."""
    puts = [(p, b) for m, p, b in _run.requests if m == "PUT" and p.startswith("/api/billing/staff-cost-rates/")]
    assert puts == [("/api/billing/staff-cost-rates/seeded-member", {"cost_rate_paise": fixture.DEMO_COST_RATE_PAISE})]
    first_entry = next(i for i, (m, p, b) in enumerate(_run.requests) if m == "POST" and p == "/api/time-entries")
    rate_at = next(i for i, (m, p, b) in enumerate(_run.requests) if m == "PUT" and p.startswith("/api/billing/staff-cost-rates/"))
    assert rate_at > first_entry, "the member is only known once an entry has come back for them"


def test_a_rate_somebody_already_set_is_left_alone(_run):
    """A re-run with `--add-to-existing` must not put the seed's figure over the cost rate a Partner typed on the screen."""
    import scripts.seed_demo_firm as seeder
    rec = _Recorder(_run.models)
    rec.existing_cost_rate = 45_000_00
    seeder._price_the_members_hour(rec, "seeded-member", {"cost_rates": 0})
    assert [c for c in rec.calls if c[0] == "PUT"] == [], "a rate that was already there was written over"
    rec = _Recorder(_run.models)
    written = {"cost_rates": 0}
    seeder._price_the_members_hour(rec, "seeded-member", written)
    assert [c for c in rec.calls if c[0] == "PUT"] == [("PUT", "/api/billing/staff-cost-rates/seeded-member")] and written["cost_rates"] == 1
    seeder._price_the_members_hour(rec, "seeded-member", written)
    assert len([c for c in rec.calls if c[0] == "PUT"]) == 1, "the member was priced twice in one run"
    rec = _Recorder(_run.models)
    seeder._price_the_members_hour(rec, "somebody-else", {"cost_rates": 0})
    assert [c for c in rec.calls if c[0] == "PUT"] == [], "a member the staff list does not show was written to"


def _practice_receipts(run) -> list[tuple[int, str, dict]]:
    """(position, invoice id, body) of every receipt the practice stage recorded: the practice's own receipts allocate to its fee
    invoices, which the recorder names `fee-invoice-...`."""
    out = []
    for i, (m, p, b) in enumerate(run.requests):
        if m == "POST" and p == "/api/receipts/":
            ids = [a["sales_invoice_id"] for a in b.get("allocations") or [] if str(a.get("sales_invoice_id")).startswith("fee-invoice-")]
            if ids:
                out.append((i, ids[0], b))
    return out


def test_a_fee_invoice_is_numbered_and_issued_before_it_is_receipted(_run):
    """The ORDER is asserted as an order (POST-B-193): the billing run's draft carries a placeholder number, so it is given the
    practice's number and its date first, then issued, and only then receipted. A receipt against a draft would be money received
    against a document that was never issued."""
    seen = _run.requests
    receipts = _practice_receipts(_run)
    for i, invoice_id, body in receipts:
        numbered = [j for j, (m2, p2, b2) in enumerate(seen[:i])
                    if m2 == "PATCH" and p2 == f"/api/sales-invoices/{invoice_id}" and str(b2.get("invoice_no", "")).startswith("FEE/")]
        issued = [j for j, (m2, p2, _b2) in enumerate(seen[:i]) if m2 == "POST" and p2 == f"/api/sales-invoices/{invoice_id}/issue"]
        assert numbered and issued and numbered[0] < issued[0], f"{invoice_id} was receipted before it was numbered and issued"
        assert body["client_id"] == "practice-1" and body["customer_id"] == "practice-customer", "a fee is received in the practice's books"
    assert receipts, "no fee receipt was recorded, so the order above was checked on nothing"


def test_the_practice_bills_from_its_own_books_and_never_writes_the_old_fee_tables(_run):
    """POST-B-193: the old fee doors are not called; the practice's catalogue item and bank are its own; a schedule per engagement."""
    old = [(m, p) for m, p in _run.calls if p.startswith(("/api/invoices", "/api/billing/fee-invoices"))]
    assert old == [], f"the seeder still writes the old fee tables: {old[:3]}"
    practice_writes = [(p, b) for m, p, b in _run.requests if m == "POST" and isinstance(b, dict) and b.get("client_id") == "practice-1"]
    paths = {p for p, _b in practice_writes}
    assert {"/api/service-catalogue/", "/api/banking/accounts", "/api/receipts/"} <= paths, paths
    catalogue = next(b for p, b in practice_writes if p == "/api/service-catalogue/")
    assert catalogue.get("hsn_sac") is None, "the shared catalogue item carries no code: each schedule carries its own (POST-A-606)"
    schedules = [b for m, p, b in _run.requests if m == "POST" and p == "/api/billing/schedules"]
    engagements = {(c.name, e.service_type) for c in fixture.build().clients for e in c.engagements
                   if any(f.service_type == e.service_type for f in fixture.fee_invoices_for(c, "2025-26"))}
    assert len(schedules) == len(engagements) > 0
    assert {b["cadence"] for b in schedules} <= set(fixture.PRACTICE_FEE_CADENCE.values())


def test_each_schedule_carries_a_code_the_product_offers_and_an_engagement_with_none_is_said_not_billed(_run):
    """POST-A-606: the billing run puts the schedule's own code on its lines and refuses a schedule with none, so every schedule the
    seeder makes names one of the codes the product offers, and the engagement the fixture chose no code for is reported unbilled
    rather than billed under a code nobody chose."""
    from domain.billing.practice_sac import PRACTICE_SAC_CODES
    schedules = [b for m, p, b in _run.requests if m == "POST" and p == "/api/billing/schedules"]
    assert schedules and all(b.get("sac_code") in PRACTICE_SAC_CODES for b in schedules), schedules[:2]
    clients = fixture.build().clients
    unbilled = [(c.name, s) for c in clients for s in fixture.fees_not_billed(c)]
    assert unbilled, "the fixture's company has an ROC engagement no offered code describes, so something is reported unbilled"
    assert all(s == "ROC and MCA Annual Filings" for _n, s in unbilled), unbilled
    reported = " ".join(_run.written.get("fees_not_billed") or [])
    assert all(n in reported for n, _s in unbilled), reported


#: What each status costs in moves, written HERE (the seeder's own table is what is being checked).
_MOVES = {"todo": (), "in_progress": ("in_progress",), "waiting_client": ("waiting_client",),
          "review_required": ("in_progress", "review_required"), "completed": ("in_progress", "completed")}


def test_every_task_is_walked_to_the_status_the_fixture_gives_it_and_by_the_moves_that_status_costs(_run):
    """Per TASK and not per total: the machine refuses todo -> completed, so a completed task has been in progress first, and the
    number of tasks left at each status is the fixture's. A total can be right while a task is skipped."""
    created = [(i, b) for i, (m, p, b) in enumerate(_run.requests) if m == "POST" and p == "/api/tasks"]
    walked: dict[str, list[str]] = {}
    for m, p, b in _run.requests:
        if m == "PATCH" and p.startswith("/api/tasks/"):
            walked.setdefault(p.rsplit("/", 1)[1], []).append(b["status"])
    got = []
    for i, body in created:
        task_id = f"seeded-{i + 1:05d}"           # the recorder answers a create with `seeded-<count after the write>`
        got.append((body["title"], tuple(walked.get(task_id, ()))))
    expected = sorted((t.title, _MOVES[t.status]) for c in fixture.build().clients for t in fixture.tasks_for(c, "2025-26"))
    assert sorted(got) == expected, "a task was created with different moves than its status costs"
    assert any(moves == ("in_progress", "completed") for _title, moves in got), "no task was completed, so nothing here was held"


def test_every_time_entry_has_an_end_that_is_its_start_plus_its_duration_and_is_not_a_billable_hour(_run):
    """An entry with no end is how a RUNNING timer is stored, and a person may run one: 37 of them made Start Timer fail for the
    Partner who seeds. A billable hour with no rate is listed on the Billing screen as work with no rate, and the fee is fixed."""
    from datetime import datetime, timedelta
    bodies = [b for m, p, b in _run.requests if m == "POST" and p == "/api/time-entries"]
    assert len(bodies) == fixture.summary(fixture.build())["time_entries"] > 0
    for b in bodies:
        started, ended = datetime.fromisoformat(b["started_at"]), datetime.fromisoformat(b["ended_at"])
        assert started.utcoffset() is not None and ended.utcoffset() is not None, "a timestamp with no offset is read as the server's"
        assert ended - started == timedelta(minutes=b["duration_minutes"]) and b["duration_minutes"] > 0, b
        assert b["is_billable"] is False, b


def test_the_fee_invoices_are_raised_in_date_order_across_all_the_clients_and_every_receipt_is_a_part_of_one_after_it(_run):
    """One series for the practice, so the invoices are dated, and numbered, in date order across the clients."""
    dated = [(p.rsplit("/", 1)[1], b) for m, p, b in _run.requests
             if m == "PATCH" and p.startswith("/api/sales-invoices/fee-invoice-") and "invoice_no" in b]
    assert len(dated) > 20
    dates = [b["invoice_date"] for _i, b in dated]
    numbers = [b["invoice_no"] for _i, b in dated]
    assert dates == sorted(dates), "fee invoices were dated out of order"
    assert numbers == sorted(numbers) and len(set(numbers)) == len(numbers), "the practice's series is not consecutive"
    assert all(len(n) <= 16 for n in numbers), "Rule 46(b): at most sixteen characters"
    month_of = {i: b["invoice_date"] for i, b in dated}
    receipts = _practice_receipts(_run)
    assert receipts
    for _pos, invoice_id, body in receipts:
        assert 0 < body["amount_paise"] <= 11_800_00, "a receipt is a part of the invoice's total, never more (the recorder's total is 11,800)"
        assert body["receipt_date"] >= month_of[invoice_id], f"{invoice_id} was paid on {body['receipt_date']}, before it was raised"


def test_every_lead_is_at_the_first_stage_has_no_telephone_and_carries_the_screens_own_card_facts(_run):
    """The Pipeline screen keeps a card's entity type and its two contact days in a JSON blob in `notes`; a plain-text note made every
    card a Proprietorship contacted today. The key names and the entity words are read FROM THE SCREEN, so a rename there fails here."""
    import json
    import re
    from pathlib import Path
    page = (Path(__file__).resolve().parents[3] / "apps" / "web" / "app" / "pipeline" / "page.tsx").read_text(encoding="utf-8")
    words = set(re.findall(r'"([^"]+)"', re.search(r"type EntityType =((?:\s*\|\s*\"[^\"]+\")+)", page).group(1)))
    assert {"Proprietorship", "LLP", "Private Limited", "Partnership"} <= words
    leads = [b for m, p, b in _run.requests if m == "POST" and p == "/api/lifecycle/leads"]
    assert len(leads) == 5
    for b in leads:
        assert b["stage"] == "Lead" and "phone" not in b, b
        assert 1_000_00 <= b["estimated_value_paise"] <= 50_000_00, "a lead's value is a MONTHLY fee, which the screen prints per month and adds up"
        meta = json.loads(b["notes"])
        assert meta["__caflow_meta__"] is True and meta["entityType"] in words
        assert meta["lastContactDate"] < meta["nextFollowUpDate"] <= b["expected_close_date"], meta
        for key in ("__caflow_meta__", "entityType", "lastContactDate", "nextFollowUpDate", "userNotes"):
            assert key in page, f"the Pipeline screen no longer reads {key!r} from a lead's notes"


#: The TDS stage's doors. The challan and the statement's four writes are checked against the models their doors declare,
#: with the worksheet, the payroll runs and the built statements answered, because without them the stage writes nothing.
_TDS_DOORS = [
    ("GET", "/api/tds-workspace/deposit-due"), ("GET", "/api/payroll/runs"),
    ("POST", "/api/tds/26q/from-books"), ("POST", "/api/tds/24q/from-books"),
    ("POST", "/api/tds-workspace/challans"), ("POST", "/api/tds-workspace/returns"),
]


@pytest.mark.parametrize("method,prefix", _TDS_DOORS)
def test_the_tds_stage_reaches_the_door(_run, method, prefix):
    assert any(m == method and p.startswith(prefix) for m, p in _run.calls), f"{method} {prefix} was never called"


def test_the_tds_stage_walks_a_statement_through_prepared_approval_and_filing(_run):
    steps = [b["status"] for m, p, b in _run.requests
             if m == "PATCH" and p.startswith("/api/tds-workspace/returns/") and p.endswith("/status")]
    assert steps and steps.count("filed") == steps.count("ca_approved") and steps.count("prepared") >= steps.count("filed")
    assert [s for s in steps[:3]] == ["prepared", "ca_approved", "filed"]


def test_the_individuals_return_is_filed_through_the_acknowledgement_and_the_proprietors_waits_for_a_partner(_run):
    posted = [p for m, p in _run.calls if m == "POST"]
    assert sum(1 for p in posted if p.endswith("/acknowledge")) == 1
    assert sum(1 for p in posted if p.endswith("/transition")) == 5, "Priya: review, partner review, ready; Meher: review, partner review"
    assert sum(1 for p in posted if p.endswith("/review") and "/snapshots/" in p) == 2, "one reviewed computation per return"


@pytest.mark.parametrize("method,path", _DOORS_THIS_SEEDER_MUST_WALK)
def test_the_seeder_reaches_the_door(_run, method, path):
    assert (method, path) in _run.calls, f"{method} {path} was never called"


def test_a_run_is_finalized_and_disbursed(_run):
    """The two run-scoped doors, matched on SHAPE rather than on an id.

    A payroll month is only worth seeding if it is taken somewhere: a book of
    twelve drafts has posted no journal, paid nobody and left Salaries
    Expense nil."""
    finalized = [p for m, p in _run.calls
                 if m == "POST" and p.endswith("/finalize")]
    disbursed = [p for m, p in _run.calls
                 if m == "POST" and p.endswith("/disburse")]
    assert finalized, "no payroll run was finalized"
    assert disbursed, "no payroll run was disbursed"
    # One month is left a DRAFT and one finalized-but-unpaid, deliberately —
    # see fixture.DemoPayrollMonth. So neither count may equal the number of
    # runs created.
    runs = [p for m, p in _run.calls if m == "POST" and p == "/api/payroll/runs"]
    assert len(finalized) < len(runs), "every run was finalized; no draft is left to show"
    assert len(disbursed) < len(finalized), "every finalized run was paid"


def test_the_bank_statement_carries_no_line_for_money_already_recorded():
    """The decision in `fixture.DemoBankLine`, asserted rather than trusted.

    Passing a statement line CREATES a voucher, so a line for a receipt the
    ledger already holds invites the CA to record the same rupees twice. Every
    generated line is an OUTFLOW the books do not have; the only credits are
    added by the seeder, against invoices nobody paid.
    """
    firm = fixture.build()
    assert any(c.bank_lines for c in firm.clients), "no statement lines at all"
    assert not [ln for c in firm.clients for ln in c.bank_lines if ln.is_credit], (
        "a generated statement line is a CREDIT — every receipt in this "
        "fixture is already posted, so a credit here would be the same money "
        "twice")


_STATUS_PATH = re.compile(r"^/api/gst-workspace/(gstr1|gstr3b)/([^/]+)/status$")


def test_a_filed_return_walks_the_three_steps_in_order_and_states_the_date_it_was_filed(_run):
    """The seeded filing history is the same three presses a CA makes, and the date is the CA's statement and not a
    default: PRE-A-007 refuses a filing with no date, so a seeder that left it out would file nothing."""
    steps: dict[str, list[dict]] = {}
    for method, path, body in _run.requests:
        m = _STATUS_PATH.match(path) if method == "PATCH" else None
        if m:
            steps.setdefault(f"{m.group(1)}:{m.group(2)}", []).append(body)
    assert steps, "no return was taken through the status door at all"
    for key, bodies in steps.items():
        assert [b["status"] for b in bodies] == ["validated", "ca_approved", "submitted"], key
        assert all(b.get("ca_approved") is True for b in bodies), key
        last = bodies[-1]
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", last.get("filed_date", "")), (key, last)
        assert last.get("arn", "").startswith("SEED-"), "a demo firm must not carry a number that looks like a portal's"
    kinds = [k.split(":")[0] for k in steps]
    assert kinds.count("gstr1") == kinds.count("gstr3b") > 0, "a month was filed for one return and not the other"


def test_every_gst_client_files_the_returns_its_calendar_says_and_nothing_after_the_year_ends(_run):
    """The stage is wired for EVERY client with a GSTIN: the number of builds is the sum of each client's own windows
    (eleven months, or three quarters for a QRMP client), so a client the stage skipped, or a quarter filed that
    contains the draft month, changes the count. Which keys and dates those windows hold is checked against the
    engine in test_the_seeders_return_stage_tells_a_finding_from_a_dead_run.py."""
    firm = fixture.build()
    seeder = _seeder()
    draft = fixture.draft_month(firm.financial_year)
    expected = sum(len(seeder._return_windows(firm.financial_year, c.gst_filing_frequency == "quarterly", draft,
                                              c.gstin[:2]))
                   for c in firm.clients if c.gstin)
    assert expected > 20, "the fixture has too few GST returns for this count to mean anything"
    for door in ("/api/gst/gstr1/from-books", "/api/gst/gstr3b/from-books",
                 "/api/gst-workspace/gstr1", "/api/gst-workspace/gstr3b"):
        n = len([1 for m, p, b in _run.requests if m == "POST" and p == door])
        assert n == expected, (door, n, expected)
    year_end = f"{2000 + int(firm.financial_year[-2:])}-03-31"
    dates = [b["filed_date"] for m, p, b in _run.requests
             if m == "PATCH" and _STATUS_PATH.match(p) and b["status"] == "submitted"]
    assert len(dates) == 2 * expected and max(dates) <= year_end, (len(dates), max(dates), year_end)


def test_only_the_bank_charge_declares_gst():
    """BANK-24: a RECORDED ZERO declares nothing, so a line that carries no
    GST must leave the field unset rather than send 0."""
    firm = fixture.build()
    with_gst = {ln.description for c in firm.clients for ln in c.bank_lines
                if ln.gst_rate_bps is not None}
    assert with_gst, "no bank line carries GST — BANK-24 has nothing to show"
    assert all("Bank charges" in d for d in with_gst), sorted(with_gst)
    assert not [ln for c in firm.clients for ln in c.bank_lines
                if ln.gst_rate_bps == 0], (
        "a line records a GST rate of ZERO, which declares nothing and is "
        "indistinguishable from an unmarked line")


# ── the negative controls ────────────────────────────────────────────────────
#
# A guard that asserts an ABSENCE has to be shown catching its own positive
# case, or it passes for the wrong reason for ever. Both of these are the real
# defects this module found on its first run, reduced to one call each.

def test_the_guard_notices_a_field_the_model_does_not_declare():
    """`msme_status` on `POST /api/vendors/` — the live one. `VendorIn` has no
    such field, Pydantic dropped it in silence, and every seeded vendor went
    in unclassified."""
    from main import app

    rec = _Recorder(_doors(app))
    rec.post("/api/vendors/", {"client_id": "c", "name": "Probe",
                               "msme_status": "micro"})
    assert any("msme_status" in m for m in rec.invalid), rec.invalid


def test_the_guard_notices_a_path_the_app_does_not_serve():
    from main import app

    rec = _Recorder(_doors(app))
    rec.post("/api/vendors/mistyped", {"client_id": "c", "name": "Probe"})
    assert rec.unmatched == [("POST", "/api/vendors/mistyped")]


def test_the_guard_notices_a_body_the_model_refuses():
    """A field present and WRONG, as against a field absent — a different
    failure with a different message, and neither implies the other."""
    from main import app

    rec = _Recorder(_doors(app))
    rec.post("/api/banking/accounts", {"client_id": "c", "bank_name": "B",
                                       "account_no": "1", "account_type": "Piggy"})
    assert any("BankAccountIn" in m for m in rec.invalid), rec.invalid


def test_no_statement_is_imported_for_a_credit_card():
    """`import_statement` is the flag, and it has to be CHECKABLE.

    `account_kind.mirror_imported_statement` turns the signs of a card's
    statement round, and the seeder writes its file as a BANK prints one, so a
    card sent that file would carry every sign inverted. The seeder imports for
    `banks[0]`, so two things must hold and
    both are asserted: the flag is off on every card, and a card is never a
    client's FIRST account — otherwise the flag is decided by an ordering
    accident rather than by itself.
    """
    firm = fixture.build()
    cards = [(c.name, b) for c in firm.clients for b in c.banks
             if b.account_type == "Credit Card"]
    assert cards, "no credit card at all — BANK-21's liability ledger is unshown"
    for name, card in cards:
        assert not card.import_statement, f"{name}: {card.bank_name}"
    for c in firm.clients:
        if c.banks:
            assert c.banks[0].account_type != "Credit Card", c.name
            assert c.banks[0].import_statement, c.name


def test_the_guard_notices_the_payroll_payload_this_seeder_used_to_send():
    """The other live one, kept as the payload it actually was.

    `EmployeeIn` declares `joining_date` and `hra_percent`; the seeder sent
    `date_of_joining` and `hra_paise`. Both were dropped in silence, so every
    seeded employee had no joining date and a house rent allowance of ZERO in
    a §192 working built to show exactly that. Pinned here rather than
    described, because a defect a guard only *would have* caught is a claim
    and not a control.
    """
    from main import app

    rec = _Recorder(_doors(app))
    rec.post("/api/payroll/employees", {
        "client_id": "c", "name": "Probe", "pan": "AAAPK1234A",
        "date_of_joining": "2025-04-01",
        "basic_paise": 32_000_00, "hra_paise": 12_800_00,
    })
    assert len(rec.invalid) == 1, rec.invalid
    assert "date_of_joining" in rec.invalid[0]
    assert "hra_paise" in rec.invalid[0]


def test_every_document_is_issued_or_received_except_the_last_month(_run):
    """A DRAFT DOES NOTHING, and the seeder used to write nothing else.

    `POST /api/sales-invoices/` and `POST /api/purchase-bills/` both insert
    with `status: "draft"`; the journal is posted by the separate transition.
    So before this, 315 invoices and 200 bills posted no journal, raised no
    receivable or payable, moved no stock and reached NO RETURN — a GSTR-1 and
    a GSTR-3B structurally empty on a book of 515 documents, with every count
    looking right.

    Asserted on the RATIO rather than an exact number: one month of twelve is
    left in draft deliberately, so the transitions must be most of the
    documents and must not be all of them.
    """
    created = [p for m, p in _run.calls if m == "POST" and p == "/api/sales-invoices/"]
    # The practice's own fee invoices are made by its billing run and issued too (POST-B-193); they are not the clients' documents
    # and are not counted here (the recorder names them `fee-invoice-...`).
    issued = [p for m, p in _run.calls if m == "POST" and p.endswith("/issue") and "/fee-invoice-" not in p]
    bills = [p for m, p in _run.calls if m == "POST" and p == "/api/purchase-bills/"]
    received = [p for m, p in _run.calls if m == "POST" and p.endswith("/receive")]

    assert issued, "no invoice was issued — nothing posts, nothing reaches a return"
    assert received, "no bill was received — no payable, no input credit, no stock"
    assert len(issued) < len(created), "every invoice was issued; no draft is left to show"
    assert len(received) < len(bills), "every bill was received; no draft is left to show"
    # Eleven months of twelve, give or take the month's own document count.
    assert len(issued) > len(created) * 0.7, (
        f"only {len(issued)} of {len(created)} invoices were issued")
    assert len(received) > len(bills) * 0.7, (
        f"only {len(received)} of {len(bills)} bills were received")


def test_the_goods_catalogue_opens_with_stock_and_the_services_do_not():
    """Opening stock reaches only goods, and its COST is not its price.

    `routers/service_catalogue` gates the opening balance on `kind == "good"`,
    so a service carrying one is ignored rather than refused — which is
    exactly the silence that hides a mistake. Asserted here instead.

    AS-2 paragraph 6 values stock at COST. Opening it at the selling rate
    would put the whole year's margin into the balance sheet on day one.
    """
    firm = fixture.build()
    items = [i for c in firm.clients for i in c.catalogue]
    goods = [i for i in items if i.kind == "good"]
    services = [i for i in items if i.kind == "service"]
    assert goods and services, "the fixture no longer has both kinds"

    assert all(i.opening_qty_units > 0 for i in goods), (
        "a stocked item opens at nil, so its first sale of the year drives "
        "the position negative")
    assert all(i.opening_cost_paise > 0 for i in goods)
    assert all(i.opening_cost_paise < i.rate_paise * i.opening_qty_units
               for i in goods), "opening stock is valued at or above its price"
    assert not [i for i in services
                if i.opening_qty_units or i.opening_cost_paise], (
        "a SERVICE carries opening stock; the catalogue door ignores it "
        "silently, so nothing downstream would say so")


def test_a_reorder_level_of_none_is_a_real_state():
    """INV-09: zero is a real answer — 'tell me when it runs out' — so an
    absent level must stay absent. A fixture where every item has one cannot
    show the reorder report NAMING the items nobody set a level for."""
    firm = fixture.build()
    goods = [i for c in firm.clients for i in c.catalogue if i.kind == "good"]
    assert [i for i in goods if i.reorder_level_units is None], (
        "every stocked item has a reorder level; the unset state is unshown")
    assert [i for i in goods if i.reorder_level_units], "none has one at all"
    assert not [i for i in goods if i.reorder_level_units == 0], (
        "a reorder level of ZERO stands in for 'not set', which is the exact "
        "conflation INV-09 exists to prevent")


# ── What the recorded bodies SAY, not only whether the door accepts them ────
#
# A body can satisfy its model and still be wrong about the books it writes:
# every one below was true of the seeder as shipped and was only visible by
# running it over a real database (PRE-A-004).

def _sent(run, method, path):
    return [b for m, p, b in run.requests if (m, p) == (method, path)]


def test_every_catalogue_item_that_opens_stock_is_dated_to_the_books_first_day(_run):
    """Left out, the router dates an opening balance to the financial year the
    CLOCK is in -- 2026-27 for books that begin 1 April 2025 -- which put thirty
    opening-stock journals a year after the sales they were meant to
    cover."""
    firm = fixture.build()
    first_day = f"{firm.financial_year[:4]}-04-01"
    items = _sent(_run, "POST", "/api/service-catalogue/")
    stocked = [b for b in items if b.get("opening_qty_units")]
    assert stocked, "no catalogue item opens stock"
    assert {b.get("opening_balance_date") for b in stocked} == {first_day}
    assert not [b for b in items
                if not b.get("opening_qty_units") and b.get("opening_balance_date")], (
        "a date was sent for an item that opens no stock")


def test_documents_are_written_in_date_order_sales_and_purchases_together(_run):
    """A stock ledger is a chain in the order it is WRITTEN. All sales before
    any purchase put the running quantity below nil however the year nets."""
    per_client: list[list[tuple[str, str]]] = []
    for method, path, body in _run.requests:
        if (method, path) == ("POST", "/api/clients"):
            per_client.append([])
        elif (method, path) == ("POST", "/api/sales-invoices/"):
            per_client[-1].append((body["invoice_date"], "sale"))
        elif (method, path) == ("POST", "/api/purchase-bills/"):
            per_client[-1].append((body["bill_date"], "purchase"))
    assert len(per_client) == len(fixture.build().clients)
    for docs in per_client:
        dates = [d for d, _ in docs]
        assert dates == sorted(dates), "a client's documents were not written in date order"
        kinds = [k for _, k in docs]
        if "sale" in kinds and "purchase" in kinds:
            assert kinds.index("purchase") < len(kinds) - 1 - kinds[::-1].index("sale"), (
                "every purchase was written after the last sale")


def test_a_vendor_is_withheld_from_only_when_it_has_a_section_and_its_client_deducts(_run):
    """`vendors.tds_section` alone withholds nothing; the purchase-bill engine
    asks `tds_applicable` first. And a payee's PAN is its GSTIN's characters 3
    to 12, with none for an unregistered one (s.206AA)."""
    firm = fixture.build()
    bodies = _sent(_run, "POST", "/api/vendors/")
    assert len(bodies) == sum(len(c.vendors) for c in firm.clients)
    for b in bodies:
        assert isinstance(b["tds_applicable"], bool), b
        if b["tds_applicable"]:
            assert b["tds_section"], f"withheld with no section: {b}"
        assert b["pan"] == (b["gstin"][2:12] if b["gstin"] else None), b
    expected = sum(1 for c in firm.clients if c.deducts_tax
                   for v in c.vendors if v.withholds_tds)
    assert expected > 0, "the fixture withholds from nobody: the TDS screens are empty"
    assert sum(1 for b in bodies if b["tds_applicable"]) == expected
    assert [b for b in bodies if b["tds_section"] and not b["tds_applicable"]], (
        "no vendor carries a section without being withheld from, so the "
        "natural-person client's case is unshown")


def test_a_tan_is_recorded_for_every_client_that_deducts_and_for_no_other(_run):
    firm = fixture.build()
    # The payroll registrations go through the same door in a body of their own, which carries no TAN.
    sent = [b for b in _sent(_run, "PUT", "/api/payroll/statutory-identity") if "tan" in b]
    assert sorted(b["tan"] for b in sent) == sorted(c.tan for c in firm.clients if c.tan)
    assert sent and all(set(b) == {"client_id", "tan"} for b in sent)


def test_every_client_with_an_engagement_has_its_obligations_generated_for_the_books_year(_run):
    """Obligations are not created with a client; they are generated from what the client has engaged the practice for, and
    the call defaults to the financial year the CLOCK is in, which is not the books'. So the year is sent, once per client
    after its engagements, and names the fixture's own."""
    firm = fixture.build()
    engagements = [(p, b) for m, p, b in _run.requests
                   if (m, p) == ("POST", "/api/engagements")]
    generated = [p for m, p, _ in _run.requests
                 if m == "POST" and p.startswith("/api/compliance/obligations/generate?")]
    assert len(engagements) == sum(len(c.engagements) for c in firm.clients) > 0
    assert len(generated) == len(set(generated)) == sum(1 for c in firm.clients if c.engagements), "a client's obligations were not generated"
    assert all(p.endswith(f"&financial_year={firm.financial_year}") for p in generated), generated[:3]
    assert {b["billing_cycle"] for _, b in engagements} <= {
        "Monthly", "Quarterly", "Half-Yearly", "Annually", "One-time"}
    assert all(b["fee_paise"] > 0 and b["fee_paise"] % 100 == 0 for _, b in engagements)


def test_each_statements_rules_are_written_before_it_is_imported_and_none_is_trusted(_run):
    """A rule is a human's decision, which is what grades its line `ready`; it
    has to exist before the first redraft or the drafts are stale at once. And
    trusting one would post its lines with no click, leaving "Pass N ready"
    nothing to pass."""
    firm = fixture.build()
    per_client: list[dict] = []
    for method, path, body in _run.requests:
        if (method, path) == ("POST", "/api/clients"):
            per_client.append({"rules": [], "rules_before_import": True, "imported": False})
        elif (method, path) == ("POST", "/api/banking/rules"):
            per_client[-1]["rules"].append(body)
            if per_client[-1]["imported"]:
                per_client[-1]["rules_before_import"] = False
        elif (method, path) == ("POST", "/api/banking/statements/upload"):
            per_client[-1]["imported"] = True
    assert len(per_client) == len(firm.clients)
    expected = sum(len(c.bank_rules) for c in firm.clients)
    assert expected > 0 and sum(len(p["rules"]) for p in per_client) == expected
    for client, got in zip(firm.clients, per_client, strict=True):
        assert len(got["rules"]) == len(client.bank_rules), client.name
        assert got["rules_before_import"], f"{client.name}: a rule was written after its statement"
        for body in got["rules"]:
            assert body["txn_type"] == "debit" and body["suggested_account_id"]
            assert not body.get("is_trusted"), "a seeded rule is trusted: nothing is left to pass by hand"
            # Every rule says its GST (POST-A-496): the bank's own charge 18%, the rest none (0).
            assert body["suggested_gst_rate_bps"] is not None
            assert (body["suggested_gst_rate_bps"] != 0) == (body["rule_name"] == "Bank charges")


def test_each_project_is_built_out_of_bills_the_books_received_and_is_costed_from_the_engines_figure(_run):
    """A tranche is `from_bill`: it moves the cost a RECEIVED bill already
    charged to Purchases, dated that bill's own date and for the engine's
    taxable value off the create response. `credit` would credit Trade Payables
    with no bill behind it (Verify Books reports that as critical) and `paid`
    takes the bank further down."""
    firm = fixture.build()

    def created(body_id: str):
        # The recorder answers the n-th write with the id `seeded-{n:05d}`.
        return _run.requests[int(body_id.rsplit("-", 1)[1]) - 1]

    received = {p.split("/")[3] for m, p, _ in _run.requests
                if m == "POST" and p.startswith("/api/purchase-bills/") and p.endswith("/receive")}
    projects = _sent(_run, "POST", "/api/cwip")
    assert len(projects) == sum(len(c.cwip_projects) for c in firm.clients) > 0
    sent_costs = [b for m, p, b in _run.requests
                  if m == "POST" and p.startswith("/api/cwip/") and p.endswith("/costs")]
    assert sent_costs, "a project was written with no cost in it"
    for body in sent_costs:
        assert body["acquisition_mode"] == "from_bill", body
        bill_id = body["purchase_bill_id"]
        assert bill_id in received, "a tranche names a bill that was never received, so it posted nothing to reclassify"
        _, bill_path, bill_body = created(bill_id)
        assert bill_path == "/api/purchase-bills/"
        assert body["incurred_on"] == bill_body["bill_date"], "a tranche precedes or follows the debit it reclassifies"
        assert body["amount_paise"] == 100_000_00, "the amount is not the engine's taxable value off the bill's response"
        assert not any(body.get(k) for k in ("igst_paise", "cgst_paise", "sgst_paise")), (
            "a reclassification moves cost and no tax: the credit was claimed on the bill")
        assert body["itc_eligible"] is True and not body.get("bank_account_id") and not body.get("vendor_id")
    # A suspension is written after the project's last tranche, for the date the fixture states.
    suspensions = [(p, b) for m, p, b in _run.requests if m == "PUT" and p.endswith("/status")
                   and p.startswith("/api/cwip/")]
    assert len(suspensions) == sum(1 for c in firm.clients for p in c.cwip_projects if p.suspended_on) > 0
    for path, body in suspensions:
        project_id = path.split("/")[3]
        last_cost = max(i for i, (m, p, _) in enumerate(_run.requests)
                        if m == "POST" and p == f"/api/cwip/{project_id}/costs")
        assert _run.requests.index(("PUT", path, body)) > last_cost
        assert body["status"] == "suspended"


def test_a_clients_projects_are_written_after_every_bill_of_that_client(_run):
    """A tranche reclassifies the cost a RECEIVED bill charged to Purchases, so
    no bill of the client may be created or received after its first project."""
    projects_seen = 0
    in_projects = False
    for method, path, _ in _run.requests:
        if (method, path) == ("POST", "/api/clients"):
            in_projects = False
        elif (method, path) == ("POST", "/api/cwip"):
            in_projects = True
            projects_seen += 1
        elif in_projects:
            assert not path.startswith("/api/purchase-bills/"), (
                f"{method} {path} came after the client's first project")
    assert projects_seen > 0


def test_a_payment_settles_a_fraction_of_what_is_owed_and_not_of_the_face_total():
    """A bill with tax withheld is owed `net_payable_paise`, and a payment of a
    fraction of the TOTAL against it is refused as exceeding the outstanding
    (the door's own check) -- the reason the seeder died once the vendors were
    marked as withheld from."""
    seeder = _seeder()

    class Api:
        def __init__(self):
            self.posted = []

        def post(self, path, body):
            self.posted.append((path, body))
            return {"success": True}

    doc = fixture.DemoDocument(
        doc_date="2025-06-10", party=0, lines=(),
        settlement=fixture.DemoSettlement(paid_after_days=30, fraction_bps=5_000))

    withheld = {"data": {"id": "b1", "total_paise": 118_000_00, "net_payable_paise": 108_000_00}}
    api = Api()
    assert seeder._pay(api, doc, withheld, "c", "v", "bank")
    assert api.posted[0][1]["amount_paise"] == 54_000_00

    plain = {"data": {"id": "b2", "total_paise": 118_000_00}}
    api = Api()
    assert seeder._pay(api, doc, plain, "c", "v", "bank")
    assert api.posted[0][1]["amount_paise"] == 59_000_00, "no net figure: the face total is what is owed"

    for fraction in (3_500, 5_000, 7_000, 10_000):
        full = fixture.DemoDocument(
            doc_date="2025-06-10", party=0, lines=(),
            settlement=fixture.DemoSettlement(paid_after_days=30, fraction_bps=fraction))
        api = Api()
        seeder._pay(api, full, withheld, "c", "v", "bank")
        assert api.posted[0][1]["amount_paise"] <= withheld["data"]["net_payable_paise"]


def test_the_salary_worksheet_is_kept_for_the_salaried_client_before_its_return_and_feeds_the_salary_box_it_is_computed_on(_run):
    """PRE-A-004: the Salary worksheet screen was empty for the one salaried client, whose return was computed on a typed salary.
    The worksheet is one employer's section 17(1) salary, kept before the computation, and the box the server's working puts
    the salary in is the box the computation is given."""
    firm = fixture.build()
    salaried = [c for c in firm.clients if c.income_tax and c.income_tax.salary_paise]
    assert salaried, "no seeded client has a salary"
    puts = [(i, b) for i, (m, p, b) in enumerate(_run.requests) if (m, p) == ("PUT", "/api/income-tax/worksheets/salary")]
    assert len(puts) == len(salaried)
    for (i, body), c in zip(puts, salaried, strict=True):
        (employer,) = body["payload"]["employers"]
        assert employer["salary_17_1_paise"] == c.income_tax.salary_paise
        assert (employer["name"], employer["tan"]) == (c.income_tax.employer_name, c.income_tax.employer_tan)
        computes = [j for j, (m, p, b) in enumerate(_run.requests)
                    if (m, p) == ("POST", "/api/income-tax/compute") and b.get("gross_salary_paise") == c.income_tax.salary_paise]
        assert computes and min(computes) > i, "the return was computed before its salary worksheet was kept"


class _PracticeApi:
    """Just the practice doors, for the branch where the practice is not provisioned yet."""

    def __init__(self, provisioned: bool, can_provision: bool, provision_gives: str | None):
        self.provisioned, self.can_provision, self.provision_gives = provisioned, can_provision, provision_gives
        self.calls: list[tuple[str, str]] = []
        self.identity: dict = {"state_code": "27", "gstin": None}

    def get(self, path):
        self.calls.append(("GET", path))
        return {"success": True, "error": None, "data": {
            "internal_client_id": "practice-1" if self.provisioned else None, "can_provision": self.can_provision, "identity": self.identity}}

    def post(self, path, body=None):
        self.calls.append(("POST", path))
        if path == "/api/practice/provision":
            return {"success": True, "error": None, "data": {"internal_client_id": self.provision_gives}}
        return {"success": True, "error": None, "data": {"id": f"made-{len(self.calls)}"}}


def _written() -> dict:
    return {"catalogue_practice": 0, "bank_accounts_practice": 0, "practice_not_billed": None}


def test_a_practice_that_cannot_be_provisioned_is_named_and_nothing_is_billed():
    seeder = _seeder()
    api, written = _PracticeApi(False, False, None), _written()
    assert seeder._practice_books(api, written) is None
    assert "not provisioned" in written["practice_not_billed"] and "PAN" in written["practice_not_billed"]
    assert [c for c in api.calls if c[0] == "POST"] == [], "nothing is written for a practice that has no books"


def test_a_practice_with_no_state_and_no_gstin_is_named_and_nothing_is_billed():
    """Which GST its fees bear is not known without one (POST-A-998)."""
    seeder = _seeder()
    api, written = _PracticeApi(True, False, None), _written()
    api.identity = {"state_code": None, "gstin": None}
    assert seeder._practice_books(api, written) is None
    assert "no State and no GSTIN" in written["practice_not_billed"]
    assert [c for c in api.calls if c[0] == "POST"] == []


def test_a_practice_that_can_be_provisioned_is_provisioned_through_the_screens_door_first():
    seeder = _seeder()
    api, written = _PracticeApi(False, True, "practice-9"), _written()
    internal_id, _service, _bank = seeder._practice_books(api, written)
    assert internal_id == "practice-9" and written["practice_not_billed"] is None
    assert api.calls[:2] == [("GET", "/api/practice"), ("POST", "/api/practice/provision")]
    assert written["catalogue_practice"] == written["bank_accounts_practice"] == 1
