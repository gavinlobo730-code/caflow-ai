"""POST-B-170: a deduction recorded in a quarter whose TDS statement is recorded as filed is recorded, and says the quarter needs a correction
statement. It is a warning at every door that writes the register and a refusal at none (the owner, 24-12-2026): June's bank statement is
worked in July, after June's returns are in, and the January to March statement is due on 31 May, after most books are closed.
"""
import pytest

from domain.tds import manual_register
from domain.tds.residency import GAP_MESSAGES, GAP_STATEMENT_ALREADY_FILED as FILED
from services import tds_filed_statement
from tests import test_a_post_dated_cheque_is_a_memo_until_it_is_presented as cheque
from tests import test_multi_invoice_bank_allocation as bank
from tests import test_a_typed_deduction_that_names_its_supplier_shares_the_suppliers_year as typed
from tests.test_an_advance_to_a_contractor_withholds import FIRM, _bill, _pay, _receive, _setup

ADVANCE = 5_00_000_00
app_db = typed.app_db   # the typed door's own fixture


def _statement(db, status="filed", *, firm=FIRM, client="CLI", kind="26Q", fy="2026-27", quarter="Q1"):
    return db.seed("tds_returns", {"id": f"R-{client}-{kind}-{fy}-{quarter}", "firm_id": firm, "client_id": client, "return_type": kind,
                                   "financial_year": fy, "quarter": quarter, "status": status})


def _codes(answer):
    return answer.get("statutory_gaps") or []


@pytest.mark.parametrize("status", ["filed", "revised"])
def test_a_payment_that_withholds_in_a_filed_quarter_is_recorded_and_says_so(monkeypatch, status):
    _pb, pp, db = _setup(monkeypatch)
    _statement(db, status)

    paid = _pay(pp, ADVANCE, on="2026-06-20")

    assert paid["tds_paise"] == 10_000_00 and paid["journal_entry_id"], "the payment is recorded, not refused"
    assert len(db.rows("tds_deductions")) == 1
    assert _codes(paid) == [FILED]
    assert [g["message"] for g in paid["gap_details"]] == [GAP_MESSAGES[FILED]]
    assert "correction statement" in GAP_MESSAGES[FILED] and "unless" in GAP_MESSAGES[FILED]


@pytest.mark.parametrize("statement", [
    {"status": "prepared"}, {"status": "ca_approved"}, {"quarter": "Q2"}, {"fy": "2025-26"}, {"kind": "27Q"}, {"kind": "24Q"},
    {"client": "ANOTHER"}, {"firm": "ANOTHER-FIRM"},
])
def test_only_this_clients_own_filed_statement_of_this_kind_for_this_quarter_counts(monkeypatch, statement):
    _pb, pp, db = _setup(monkeypatch)
    _statement(db, **statement)
    assert _codes(_pay(pp, ADVANCE, on="2026-06-20")) == []


def test_a_payment_that_settles_a_bill_carries_no_tds_and_no_warning(monkeypatch):
    pb, pp, db = _setup(monkeypatch)
    bill = _bill(pb, ADVANCE, bill_no="B-1", on="2026-05-05")
    _receive(pb, bill["id"])
    _statement(db)
    paid = _pay(pp, int(bill["net_payable_paise"]), on="2026-06-20", bill_id=bill["id"])
    assert int(paid.get("tds_paise") or 0) == 0 and _codes(paid) == []


def test_a_bill_received_into_a_filed_quarter_says_so_and_a_later_sync_of_it_does_not(monkeypatch):
    """The second sync is the note's or the repair's: the deduction is not new to the quarter then."""
    from services import tds_register_service
    pb, _pp, db = _setup(monkeypatch)
    bill = _bill(pb, ADVANCE, bill_no="B-1", on="2026-05-05")
    _statement(db)

    answer = _receive(pb, bill["id"])

    assert _codes(answer["tds_register"]) == [FILED]
    stored = next(b for b in db.rows("purchase_bills") if b["id"] == bill["id"])
    vendor = db.rows("vendors")[0]
    assert _codes(tds_register_service.sync_for_bill(db, FIRM, "CLI", stored, vendor)) == []


def test_a_bill_received_before_the_statement_was_filed_is_never_said_to_be_missing_from_it(monkeypatch):
    from services import tds_register_service
    pb, _pp, db = _setup(monkeypatch)
    bill = _bill(pb, ADVANCE, bill_no="B-1", on="2026-05-05")
    _receive(pb, bill["id"])
    _statement(db)
    stored = next(b for b in db.rows("purchase_bills") if b["id"] == bill["id"])
    assert _codes(tds_register_service.sync_for_bill(db, FIRM, "CLI", stored, db.rows("vendors")[0])) == []


def test_a_statement_that_cannot_be_read_does_not_fail_the_payment_and_is_reported(monkeypatch):
    _pb, pp, db = _setup(monkeypatch)
    seen = []
    monkeypatch.setattr("core.observability.capture_soft_failure", lambda exc, **k: seen.append(k["operation"]))
    real = db.table

    def table(name, *a, **k):
        if name == "tds_returns":
            raise RuntimeError("the database is away")
        return real(name, *a, **k)
    monkeypatch.setattr(db, "table", table)

    paid = _pay(pp, ADVANCE, on="2026-06-20")

    assert paid["tds_paise"] == 10_000_00 and _codes(paid) == [] and seen == ["tds.filed_statement.is_filed"]
    monkeypatch.setattr(db, "table", real)
    assert len(db.rows("tds_deductions")) == 1


def test_a_cheque_presented_with_an_advance_on_it_carries_the_sentence(monkeypatch):
    db = cheque._book(monkeypatch)
    db.table("vendors").update({"tds_applicable": True, "tds_section": "194C", "residential_status": "resident"}).eq("id", "VEND").execute()
    _statement(db, firm=cheque.FIRM, quarter="Q3")
    made = cheque.svc.create(
        db, cheque.FIRM, cheque.CLI, direction=cheque.P.ISSUED, customer_id=None, vendor_id="VEND", cheque_no="55001",
        cheque_date="2026-11-15", amount_paise=ADVANCE, drawee_bank=None, bank_account_id=None, allocations=[], notes=None,
        actor=cheque.CALLER, today=cheque.TODAY)
    out = cheque.svc.convert(db, cheque.FIRM, cheque.CLI, made["id"], actor=cheque.CALLER, today=cheque.TODAY)
    assert out["document"]["tds_notes"] == [GAP_MESSAGES[FILED]]


def test_a_bank_line_that_leaves_an_advance_carries_the_sentence_on_its_payment(monkeypatch):
    import services.bank_posting_service as bps
    from models.parties import VendorIn
    _cu, ve, _si, pb, db = bank._setup(monkeypatch)
    vendor = ve.create_vendor(VendorIn(client_id="CLI", name="Vendor Bulk", state_code="27"), bank.CALLER)["data"]
    bill = bank._bill(pb, vendor["id"], 70_000, "BILL-1")
    db.table("vendors").update({"tds_applicable": True, "tds_section": "194C", "residential_status": "resident", "pan": "PQRST9012K"}).eq(
        "id", vendor["id"]).execute()
    txn = bank._txn(db, ADVANCE + 70_000, is_credit=False)
    day = str(txn["transaction_date"])[:10]
    from services.tds_register_service import _as_date, fy_label, fy_quarter
    _statement(db, firm=bank.FIRM, fy=fy_label(_as_date(day)), quarter=fy_quarter(_as_date(day)))

    result = bps.bank_posting_service.match_and_settle_multi(
        db, bank.FIRM, txn["id"], "purchase_bill", [{"entity_id": bill["id"], "allocated_paise": 70_000}], actor=bank.CALLER)

    assert int(result["purchase_payment"]["tds_paise"]) > 0
    assert GAP_MESSAGES[FILED] in [g["message"] for g in result["purchase_payment"]["gap_details"]]


def test_a_typed_deduction_says_it_before_and_when_it_is_saved(app_db):
    app, db = app_db
    typed._supplier(db)
    _statement(db, firm=typed.FIRM, client=typed.CLIENT)

    saved = typed._post(app, vendor_id=typed.SUPPLIER)

    assert saved.status_code == 200, saved.text
    assert GAP_MESSAGES[FILED] in saved.json()["data"]["explain"]["gap_messages"]
    assert manual_register.GAP_MESSAGES[FILED] == GAP_MESSAGES[FILED]
    assert len(db.rows("tds_deductions")) == 1


def test_one_list_says_which_statuses_are_a_filed_statement():
    from routers import tds_workspace
    from services import tds_challan_retraction_service
    assert tds_workspace._TDS_RETURN_FURNISHED is tds_filed_statement.FILED_STATEMENT_STATUSES
    assert tds_challan_retraction_service.FILED_STATEMENT_STATUSES is tds_filed_statement.FILED_STATEMENT_STATUSES
