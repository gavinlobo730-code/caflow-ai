"""A quotation, order, challan, purchase order or goods receipt can be typed, and a credit or debit note imported, with
prices including GST, each worked back by the server (POST-A-587 (2)).

The owner approved on 12-12-2026 (IST) carrying the "Amounts are: Including GST" switch from the six editors to the cycle
documents and the credit and debit note imports. These hold:
  * the sales cycle has its own route, under `invoice:write` (the permission that writes those documents), answering with
    the invoice editor's rule, so the switch never offers a tool its person cannot use; the purchase cycle uses the bill's
    route, whose permission is the purchase cycle's own;
  * a cycle line is priced as an invoice line is, so the route's rate is the line the document stores;
  * each of the four note create routes takes `rates_include_gst`, works the lines back BEFORE the idempotency key is
    claimed, and answers with a sentence per line no rate reaches exactly; without it nothing changes;
  * a purchase note under reverse charge is refused in the rule's words.

Negative control: against the previous code the route, the helper and the routes' parameter do not exist.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest
from fastapi import HTTPException

from domain.sales import inclusive_price as ip

ITS_CLIENTS = {"FIRM-A": ["CLI"]}

API_ROOT = Path(__file__).resolve().parents[1]
CALLER = {"firm_id": "FIRM-A", "auth_user_id": "u1", "email": "ca@firma.test", "role": "Partner"}


def _fn(path: str, name: str) -> ast.FunctionDef:
    tree = ast.parse((API_ROOT / path).read_text(encoding="utf-8"))
    return next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == name)


def _rbac_of(fn: ast.FunctionDef) -> tuple[str, str]:
    for d in fn.args.defaults + fn.args.kw_defaults:
        if isinstance(d, ast.Call) and getattr(d.func, "id", "") == "Depends":
            inner = d.args[0]
            if isinstance(inner, ast.Call) and getattr(inner.func, "id", "") == "rbac":
                return tuple(a.value for a in inner.args)  # type: ignore[return-value]
    raise AssertionError(f"{fn.name} declares no rbac")


# ── the sales cycle's own route ─────────────────────────────────────────────

def test_the_sales_cycle_route_asks_the_permission_that_writes_its_documents_and_the_client():
    route = _fn("routers/sales_cycle.py", "cycle_inclusive_rate")
    create = _fn("routers/sales_cycle.py", "create_quotation")
    assert _rbac_of(route) == _rbac_of(create) == ("invoice", "write")
    first = route.body[1] if isinstance(route.body[0], ast.Expr) else route.body[0]
    assert isinstance(first, ast.Expr) and getattr(first.value.func, "id", "") == "assert_client_access"


def test_the_sales_cycle_route_answers_with_the_invoice_editors_rule():
    from models.sales_cycle import CycleInclusiveRateIn
    from routers import sales_cycle as sc
    got = sc.cycle_inclusive_rate(CycleInclusiveRateIn(client_id="CLI", inclusive_paise=118_000, quantity=3,
                                                       gst_rate_bps=1800), CALLER)
    want = ip.rate_for_inclusive(inclusive_paise=118_000, basis="unit", quantity=3, gst_rate_bps=1800)
    assert got["success"] and got["data"] == want.as_dict()


def test_a_price_the_rule_cannot_work_back_is_a_422_in_its_words():
    from models.sales_cycle import CycleInclusiveRateIn
    from routers import sales_cycle as sc
    with pytest.raises(HTTPException) as e:
        sc.cycle_inclusive_rate(CycleInclusiveRateIn(client_id="CLI", inclusive_paise=0, quantity=1, gst_rate_bps=1800),
                                CALLER)
    assert e.value.status_code == 422 and e.value.detail


@pytest.mark.parametrize("service", ["sales_cycle_service", "purchase_cycle_service"])
@pytest.mark.parametrize("typed, quantity, rate", [(118_000, 3, 1800), (100_004, 1, 1800), (52_500, 2.5, 500)])
def test_a_cycle_line_is_priced_as_the_rule_prices_it_so_the_answer_is_the_line_it_stores(service, typed, quantity, rate):
    """The route's answer is the line the document stores only if the cycle service prices a line as the rule does
    (quantity times rate, truncated, then the one line-tax function). If it priced differently, the switch would store a
    line nobody saw."""
    import importlib
    svc = importlib.import_module(f"services.{service}")
    answer = ip.rate_for_inclusive(inclusive_paise=typed, basis="unit", quantity=quantity, gst_rate_bps=rate)
    _lines, totals = svc.compute_lines([{"quantity": quantity, "rate_paise": answer.rate_paise,
                                         "gst_rate_percent": rate / 100, "is_service": False}], is_inter_state=False)
    assert totals["taxable_paise"] == answer.list_value_paise
    assert totals["total_paise"] == answer.list_total_paise


# ── the four note imports ──────────────────────────────────────────────────

NOTE_ROUTES = [
    ("routers/credit_notes.py", "create_credit_note_keyed"),
    ("routers/sales_debit_notes.py", "create_sales_debit_note_keyed"),
    ("routers/debit_notes.py", "create_debit_note_keyed"),
    ("routers/purchase_credit_notes.py", "create_purchase_credit_note_keyed"),
]


@pytest.mark.parametrize("path, name", NOTE_ROUTES)
def test_each_note_route_takes_the_choice_and_works_back_before_the_key_is_claimed(path, name):
    fn = _fn(path, name)
    params = [a.arg for a in fn.args.args + fn.args.kwonlyargs]
    assert "rates_include_gst" in params, f"{name} does not take the import's choice"
    calls = [c for c in ast.walk(fn) if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)]
    work = [c for c in calls if c.func.attr == "rates_before_gst"]
    claim = [c for c in calls if c.func.attr == "run_once"]
    assert work and claim, name
    assert work[0].lineno < claim[0].lineno, f"{name} claims the key before it works the rates back"


def _purchase_note(rate_paise=118_000, reverse=False):
    from models.invoices import PurchaseNoteLineIn
    from routers.debit_notes import DebitNoteIn
    fields = DebitNoteIn.model_fields
    data = {"client_id": "CLI", "is_reverse_charge": reverse,
            "lines": [PurchaseNoteLineIn(description="Paper", quantity=3, rate_paise=rate_paise, gst_rate_percent=18.0,
                                       service_catalogue_id="SVC-1")]}
    for k, f in fields.items():
        if f.is_required() and k not in data:
            data[k] = {"vendor_id": "VEND", "note_date": "2026-04-05", "debit_note_date": "2026-04-05",
                       "purchase_bill_id": "BILL", "reason": "Return"}.get(k, "X")
    return DebitNoteIn(**data)


def test_with_the_choice_off_the_note_reaches_the_create_unchanged():
    from services.inclusive_import import rates_before_gst
    note = _purchase_note()
    out, notes = rates_before_gst(note, rates_include_gst=False, label="Debit note")
    assert out is note and notes == []


def test_with_the_choice_on_each_line_is_worked_back_by_the_rule():
    from services.inclusive_import import rates_before_gst
    out, notes = rates_before_gst(_purchase_note(118_000), rates_include_gst=True, label="Debit note")
    want = ip.rate_for_inclusive(inclusive_paise=118_000, basis="unit", quantity=3, gst_rate_bps=1800)
    assert out.lines[0].rate_paise == want.rate_paise == 100_000 and notes == []


def test_an_inexact_line_is_named_and_a_reverse_charge_note_is_refused():
    from services.inclusive_import import rates_before_gst, with_import_notes
    _out, notes = rates_before_gst(_purchase_note(100_004), rates_include_gst=True, label="Debit note")
    assert notes and notes[0].startswith("Debit note, line 1: ")
    answer = with_import_notes({"success": True, "data": {"id": "N1"}, "error": None}, notes)
    assert answer["data"]["import_notes"] == notes and answer["data"]["id"] == "N1"
    assert with_import_notes({"success": True, "data": {"id": "N1"}}, []) == {"success": True, "data": {"id": "N1"}}
    with pytest.raises(HTTPException) as e:
        rates_before_gst(_purchase_note(118_000, reverse=True), rates_include_gst=True, label="Debit note")
    assert e.value.status_code == 422 and "reverse charge" in e.value.detail
