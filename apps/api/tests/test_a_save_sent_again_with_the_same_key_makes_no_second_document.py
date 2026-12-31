"""A save sent again with the same key makes no second document (POST-B-279, migration 798, `services/idempotency.py`).

THE RULES UNDER TEST
    * Without a key a create runs as it always did.
    * With a key, the first press creates and its answer is kept; a second press with the same key and the same body returns that
      answer and creates nothing.
    * The same key with a different body is refused (422): a key cannot pass one document's answer off as another's.
    * A key whose save is still in progress, or stopped part way, is refused in words (409) and never run a second time blind.
    * A save the server refused (a 4xx: nothing was written) gives its key back, so the corrected request runs with it; any other
      failure keeps the claim.
    * A key of the wrong shape is refused in words; a member's rows older than 48 hours are cleared as they claim a new one; keys
      are the member's own, so the same key from another member is a different save.
    * The four creates (receipt, supplier payment, manual journal, invoice) carry the header, and each asks the client's scope
      before it claims the key.
"""
from __future__ import annotations

import ast
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi import HTTPException

from services import idempotency as I
from tests._schema_checked_db import SchemaCheckedDB
from tests import stores
from tests import seams

API = Path(__file__).resolve().parents[1]
FIRM = "00000000-0000-4000-8000-0000000000f1"
ITS_CLIENTS = {FIRM: ["00000000-0000-4000-8000-0000000000c1"]}
ITS_MEMBERS = {FIRM: ["00000000-0000-4000-8000-0000000000a1"]}
ME = {"id": "00000000-0000-4000-8000-0000000000a1", "firm_id": FIRM, "role": "Executive"}
YOU = {**ME, "id": "00000000-0000-4000-8000-0000000000a2"}
KEY = "save-0001-abcdef"


@pytest.fixture(autouse=True)
def _fresh():
    stores.IDEMPOTENT_REQUESTS.clear()
    yield
    stores.IDEMPOTENT_REQUESTS.clear()


class _Maker:
    """A create that counts how often it ran, and answers with the count."""
    def __init__(self):
        self.runs = 0

    def __call__(self):
        self.runs += 1
        return {"success": True, "data": {"id": f"doc-{self.runs}"}, "error": None}


def _run(db, maker, *, key=KEY, body=None, who=ME, op="receipt.create"):
    return I.run_once(db, key=key, current_user=who, operation=op, body=body or {"amount_paise": 100}, make=maker)


@pytest.mark.parametrize("db", ["schema"], ids=["table"])
def test_a_second_press_with_the_same_key_returns_the_first_answer_and_creates_nothing(db):
    db = SchemaCheckedDB({"idempotent_requests": []}) if db == "schema" else None
    make = _Maker()
    first = _run(db, make)
    again = _run(db, make)
    assert make.runs == 1 and first == {"success": True, "data": {"id": "doc-1"}, "error": None}
    assert again == {"success": True, "data": {"id": "doc-1", "replayed": True}, "error": None}, "a replay says it is one"
    if db is not None:
        [row] = db.rows["idempotent_requests"]
        assert row["state"] == "done" and row["status_code"] == 200 and row["firm_id"] == FIRM and row["user_id"] == ME["id"]


def test_without_a_key_a_create_runs_as_before():
    make = _Maker()
    _run(stores.CURRENT, make, key=None)
    _run(stores.CURRENT, make, key=None)
    assert make.runs == 2


def test_the_same_key_with_another_body_is_refused():
    make = _Maker()
    _run(stores.CURRENT, make)
    with pytest.raises(HTTPException) as e:
        _run(stores.CURRENT, make, body={"amount_paise": 999})
    assert e.value.status_code == 422 and e.value.detail == I.ANOTHER_REQUEST and make.runs == 1


def test_a_save_still_in_progress_or_stopped_part_way_is_never_run_again():
    def crashes():
        raise RuntimeError("the connection to the database dropped after the insert")
    with pytest.raises(RuntimeError):
        _run(stores.CURRENT, crashes)
    make = _Maker()
    with pytest.raises(HTTPException) as e:
        _run(stores.CURRENT, make)
    assert e.value.status_code == 409 and e.value.detail == I.NOT_KNOWN and make.runs == 0


def test_a_refused_save_gives_its_key_back_so_the_corrected_one_runs():
    def refused():
        raise HTTPException(status_code=422, detail="Amount must be positive")
    with pytest.raises(HTTPException):
        _run(stores.CURRENT, refused, body={"amount_paise": 0})
    make = _Maker()
    _run(stores.CURRENT, make, body={"amount_paise": 100})
    assert make.runs == 1


def test_a_key_of_the_wrong_shape_is_refused_in_words():
    for bad in ("short", "has a space in it", "x" * 101, "semi;colon-key"):
        with pytest.raises(HTTPException) as e:
            _run(stores.CURRENT, _Maker(), key=bad)
        assert e.value.status_code == 422 and e.value.detail == I.BAD_KEY


def test_keys_are_the_members_own_and_old_ones_are_cleared():
    make = _Maker()
    _run(stores.CURRENT, make)
    _run(stores.CURRENT, make, who=YOU)
    assert make.runs == 2, "another member's same key is another save"
    old = datetime.now(timezone.utc) - timedelta(hours=49)
    stores.IDEMPOTENT_REQUESTS.append({"firm_id": FIRM, "user_id": ME["id"], "key": "older-key-0001", "id": "x", "operation": "receipt.create", "fingerprint": "f", "state": "done",
                                                   "status_code": 200, "response": {}, "created_at": old.isoformat()})
    I.claim(stores.CURRENT, firm_id=FIRM, user_id=ME["id"], key="newer-key-0001", operation="receipt.create", body={})
    assert "x" not in [r["id"] for r in stores.IDEMPOTENT_REQUESTS]


def test_a_replay_says_it_is_one_and_an_answer_with_no_object_is_returned_as_kept():
    """POST-A-620: the receipt import sends many saves and must tell a row made now from one an earlier run made."""
    assert I.replayed({"success": True, "data": {"id": "r-1"}, "error": None})["data"] == {"id": "r-1", "replayed": True}
    assert I.replayed({"success": True, "data": ["a"], "error": None}) == {"success": True, "data": ["a"], "error": None}
    assert I.replayed("kept") == "kept"


def test_the_fingerprint_does_not_depend_on_the_order_of_the_fields():
    assert I.fingerprint("op", {"a": 1, "b": 2}) == I.fingerprint("op", {"b": 2, "a": 1})
    assert I.fingerprint("op", {"a": 1}) != I.fingerprint("other", {"a": 1})


# ── the money creates ─────────────────────────────────────────────────────────────────────────────────────────────────

CREATES = {
    "routers/receipts.py": "create_receipt",
    "routers/purchase_payments.py": "create_purchase_payment",
    "routers/accounting.py": "create_journal_entry",
    "routers/sales_invoices.py": "create_invoice",
    # POST-A-620: the purchase bill and the four section 34 notes.
    "routers/purchase_bills.py": "create_purchase_bill_keyed",
    "routers/credit_notes.py": "create_credit_note_keyed",
    "routers/debit_notes.py": "create_debit_note_keyed",
    "routers/purchase_credit_notes.py": "create_purchase_credit_note_keyed",
    "routers/sales_debit_notes.py": "create_sales_debit_note_keyed",
}


@pytest.mark.parametrize("path, name", sorted(CREATES.items()))
def test_each_money_create_takes_the_key_and_asks_the_clients_scope_before_it_claims_it(path, name):
    tree = ast.parse(seams.text(API / path))
    [fn] = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name]
    src = ast.unparse(fn)
    assert "idempotency_key" in [a.arg for a in fn.args.args], f"{name} takes no key"
    assert "Header(alias=idempotency.HEADER)" in src
    assert src.index("assert_client_access(") < src.index("idempotency.run_once("), f"{name} claims the key before the scope"


def test_a_receipt_pressed_twice_with_one_key_is_one_receipt(monkeypatch):
    """Through the real route in mock mode: the second press is the first answer, and the store holds one receipt."""
    import routers.receipts as R
    made = []
    monkeypatch.setattr(R, "_create_receipt", lambda data, user: made.append(data) or {"success": True, "data": {"id": "r-1"},
                                                                                        "error": None})
    from models.invoices import ReceiptIn
    body = ReceiptIn(client_id="00000000-0000-4000-8000-0000000000c1", customer_id="00000000-0000-4000-8000-0000000000d1",
                     amount_paise=100_00, receipt_date="2026-11-30", payment_mode="bank")
    first = R.create_receipt(body, current_user=ME, idempotency_key=KEY)
    second = R.create_receipt(body, current_user=ME, idempotency_key=KEY)
    assert second == {**first, "data": {**first["data"], "replayed": True}} and len(made) == 1


@pytest.mark.parametrize("module, inner", [
    ("services.purchase_bills.bill_creation", "create_purchase_bill"), ("routers.credit_notes", "create_credit_note"),
    ("routers.debit_notes", "create_debit_note"), ("routers.purchase_credit_notes", "create_purchase_credit_note"),
    ("routers.sales_debit_notes", "create_sales_debit_note"),
])
def test_a_bill_or_a_note_pressed_twice_with_one_key_is_one_document(monkeypatch, module, inner):
    """POST-A-620: through the real route in mock mode, the second press of Save is the first answer and the store holds one document,
    and the route still runs as before when no key is sent (its direct callers, the recurring bill among them, send none)."""
    import importlib
    R = importlib.import_module(module)
    made = []
    monkeypatch.setattr(R, inner, lambda data, current_user: made.append(data) or {"success": True, "data": {"id": "d-1"}, "error": None})
    monkeypatch.setattr(R, "assert_client_access", lambda user, client_id, **k: None)
    public = getattr(R, inner + "_keyed")
    body = type("Body", (), {"client_id": "00000000-0000-4000-8000-0000000000c1",
                             "model_dump": lambda self: {"client_id": "00000000-0000-4000-8000-0000000000c1", "total_paise": 100}})()
    key = KEY + inner[-6:].replace("_", "y")
    first = public(data=body, current_user=ME, idempotency_key=key)
    second = public(data=body, current_user=ME, idempotency_key=key)
    assert second == {**first, "data": {**first["data"], "replayed": True}} and len(made) == 1, module
    public(data=body, current_user=ME)
    assert len(made) == 2, f"{module}: without a key the create runs as before"


@pytest.mark.parametrize("name, body", [
    ("loan", {"loan_type": "term_loan", "lender_name": "Canara Bank", "principal_paise": 100, "outstanding_paise": 100, "interest_rate_percent": "10.5",
              "disbursement_date": "2025-04-01"}),
    ("fixed_deposit", {"bank_name": "Canara Bank", "principal_paise": 100, "interest_rate_percent": "7.1", "start_date": "2026-01-01",
                       "maturity_date": "2027-01-01"}),
])
def test_a_row_of_loans_or_deposits_run_again_records_nothing_twice(monkeypatch, name, body):
    """POST-B-213: a file of loans or fixed deposits carries a key a row, so running it again after a page closed half way adds nothing."""
    import routers.loans_and_deposits as R
    made = []
    monkeypatch.setattr(R, f"_record_{name}", lambda data, user: made.append(data) or {"success": True, "data": {name: {}}, "error": None})
    order = []
    monkeypatch.setattr(R, "assert_client_access", lambda user, client_id, **k: order.append("scope"))
    monkeypatch.setattr(R, "assert_partner_for_internal_id", lambda client_id, user: order.append("practice"))
    model = {"loan": R.LoanIn, "fixed_deposit": R.DepositIn}[name](client_id="00000000-0000-4000-8000-0000000000c1", **body)
    public = getattr(R, f"record_{name}")
    first = public(model, current_user=ME, idempotency_key=KEY)
    second = public(model, current_user=ME, idempotency_key=KEY)
    assert second == {**first, "data": {**first["data"], "replayed": True}} and len(made) == 1
    assert order == ["scope", "practice"] * 2, "a replayed answer is still asked whose client it is"
    public(model, current_user=ME)
    assert len(made) == 2, "without a key the form saves as before"
