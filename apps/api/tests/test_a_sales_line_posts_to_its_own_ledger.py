"""A sales line posts to the ledger it names, its item's, or Sales (POST-B-177).

Held here: which ledger a saved line gets and what is refused; that the three sales entries split their revenue by those ledgers and still
balance, a foreign invoice included; and that no GST module reads the column. Migration 864 and its guards are proven on a real database in
`test_864_*_pg.py`. The double refuses a column the schema does not have.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import HTTPException

import core.supabase_client as sc
import routers.sales_invoices as si
import routers.service_catalogue as cat
import services.phase2_journal_service as pjs
from models.invoices import PurchaseNoteLineIn, SalesInvoiceLineIn, SalesNoteLineIn
from models.service_catalogue import ServiceCatalogueIn, ServiceCatalogueUpdateIn
from services import income_ledger
from tests._schema_checked_db import SchemaCheckedDB

FIRM, CLIENT, OTHER = "f1", "c1", "c2"
SALES, EXPORT, SERVICES, CLOSED, RENT, THEIRS = "a-sales", "a-export", "a-services", "a-closed", "a-rent", "a-theirs"


def _ledger(id_: str, client: str | None = CLIENT, kind: str = "Revenue", active: bool = True, firm: str = FIRM) -> dict:
    return {"id": id_, "firm_id": firm, "client_id": client, "account_type": kind, "is_active": active}


def _item(id_: str, ledger: str | None, name: str = "Consulting", client: str = CLIENT) -> dict:
    return {"id": id_, "firm_id": FIRM, "client_id": client, "name": name, "income_account_id": ledger}


def _db(**tables) -> SchemaCheckedDB:
    chart = [_ledger(SALES, client=None), _ledger(EXPORT), _ledger(SERVICES), _ledger(CLOSED, active=False), _ledger(RENT, kind="Expense"),
             _ledger(THEIRS, client=OTHER)]
    return SchemaCheckedDB({"chart_of_accounts": chart, "service_catalogue": [_item("i-export", EXPORT, "Export consulting"), _item("i-plain", None),
                                                                           _item("i-stale", CLOSED, "Old goods")], **tables})


def _settle(lines: list, db=None, **kw) -> list:
    computed = [{"service_catalogue_id": ln.get("service_catalogue_id")} for ln in lines]
    income_ledger.put_on(db or _db(), FIRM, CLIENT, computed, lines, **kw)
    return [ln["income_account_id"] for ln in computed]


# ── which ledger a line gets ──────────────────────────────────────────────────────────────────────────────────────

def test_the_line_first_then_its_item_then_sales():
    assert _settle([{"service_catalogue_id": "i-export", "income_account_id": SERVICES}, {"service_catalogue_id": "i-export"},
                    {"service_catalogue_id": "i-plain"}, {}]) == [SERVICES, EXPORT, None, None]


def test_a_shared_ledger_of_the_firm_is_the_clients_to_use():
    assert _settle([{"service_catalogue_id": "i-export", "income_account_id": SALES}]) == [SALES]


@pytest.mark.parametrize("ledger", [CLOSED, RENT, THEIRS, "nowhere"])
def test_a_ledger_that_is_not_an_active_income_ledger_of_the_client_is_refused_naming_the_line(ledger):
    with pytest.raises(HTTPException) as e:
        _settle([{"service_catalogue_id": "i-plain"}, {"service_catalogue_id": "i-plain", "income_account_id": ledger}])
    assert e.value.status_code == 422 and e.value.detail.startswith("Line 2 posts to a sales ledger that is not an active income ledger of this client.")


def test_an_items_archived_ledger_is_refused_by_the_items_name_and_never_becomes_sales():
    with pytest.raises(HTTPException) as e:
        _settle([{"service_catalogue_id": "i-stale"}])
    assert "\"Old goods\"" in e.value.detail and "choose another on the line" in e.value.detail


def test_nothing_is_written_to_any_line_when_one_is_refused():
    computed = [{"service_catalogue_id": "i-export"}, {"service_catalogue_id": "i-stale"}]
    with pytest.raises(HTTPException):
        income_ledger.put_on(_db(), FIRM, CLIENT, computed, [{}, {}])
    assert all("income_account_id" not in ln for ln in computed)


# ── a note follows its invoice ────────────────────────────────────────────────────────────────────────────────────

def _invoice(*lines: tuple) -> dict:
    return {"client_sales_invoice_lines": [{"sales_invoice_id": "inv", "service_catalogue_id": i, "income_account_id": a} for i, a in lines]}


def test_a_note_takes_back_from_the_ledger_the_invoice_used_even_after_the_items_own_changed():
    db = _db(**_invoice(("i-export", SERVICES), ("i-plain", EXPORT)))
    assert _settle([{"service_catalogue_id": "i-export"}, {"service_catalogue_id": "i-plain"}], db, invoice_id="inv") == [SERVICES, EXPORT]


def test_an_invoice_that_went_to_sales_is_taken_back_from_sales():
    assert _settle([{"service_catalogue_id": "i-export"}], _db(**_invoice(("i-export", None))), invoice_id="inv") == [None]


def test_a_note_line_for_none_of_the_invoices_items_follows_the_invoice_when_it_used_one_ledger():
    assert _settle([{"service_catalogue_id": "i-plain"}], _db(**_invoice(("i-export", EXPORT))), invoice_id="inv") == [EXPORT]


def test_two_ledgers_for_one_item_settle_nothing_and_the_items_own_answers():
    db = _db(**_invoice(("i-export", SERVICES), ("i-export", None)))
    assert _settle([{"service_catalogue_id": "i-export"}], db, invoice_id="inv") == [EXPORT]


def test_a_note_line_may_say_another():
    assert _settle([{"service_catalogue_id": "i-export", "income_account_id": SERVICES}], _db(**_invoice(("i-export", EXPORT))), invoice_id="inv") == [SERVICES]


# ── a bulk import reads once ──────────────────────────────────────────────────────────────────────────────────────

def test_a_bulk_import_reads_each_item_and_each_ledger_once():
    class Counting(SchemaCheckedDB):
        reads: list = []

        def table(self, name):
            self.reads.append(name)
            return super().table(name)
    db, cache = Counting(_db().rows), {}
    for _ in range(5):
        assert _settle([{"service_catalogue_id": "i-export"}, {"service_catalogue_id": "i-plain"}], db, cache=cache) == [EXPORT, None]
    assert db.reads == ["service_catalogue", "chart_of_accounts"]


def test_the_bulk_route_hands_every_invoice_the_same_memory(monkeypatch):
    seen = []
    monkeypatch.setattr(si, "_create_invoice_core", lambda data, user, bulk_cache=None: seen.append(bulk_cache["income_ledgers"]) or {"id": data["invoice_no"], "lines": []})
    rows = [{"client_id": CLIENT, "customer_id": "cu1", "invoice_no": f"INV-{n}", "invoice_date": "2026-06-01", "lines": [{"description": "x", "rate_paise": 1, "service_catalogue_id": "i"}]} for n in (1, 2)]
    monkeypatch.setattr(si, "_USE_MOCK", True)
    monkeypatch.setattr(si, "_assert_batch_scope", lambda user, clients: None)
    si.bulk_create_invoices(si._BulkInvoicesIn(invoices=rows), current_user={"id": "u", "firm_id": FIRM, "role": "Partner", "auth_user_id": "a", "email": "p@firm.test"})
    assert len(seen) == 2 and seen[0] is seen[1]


def test_an_id_the_catalogue_does_not_hold_is_asked_for_once():
    class Counting(SchemaCheckedDB):
        reads: list = []

        def table(self, name):
            self.reads.append(name)
            return super().table(name)
    db, cache = Counting(_db().rows), {}
    for _ in range(3):
        assert _settle([{"service_catalogue_id": "gone"}], db, cache=cache) == [None]
    assert db.reads == ["service_catalogue"]


# ── the entry ─────────────────────────────────────────────────────────────────────────────────────────────────────

def _row(ledger: str | None, paise: int) -> dict:
    return {"income_account_id": ledger, "taxable_amount_paise": paise}


def _by_ledger(rows: list, taxable_paise: int, **said) -> dict:
    """What each ledger is moved by. No line here names a cost centre, so none of the legs does (POST-A-965)."""
    legs = income_ledger.revenue_legs(rows, SALES, taxable_paise, **said)
    assert all(leg.centre is None for leg in legs)
    return {leg.account: value for leg, value in legs.items()}


def test_each_ledger_is_moved_by_its_share_sales_first():
    assert list(_by_ledger([_row(EXPORT, 300), _row(None, 500), _row(EXPORT, 200)], 1000).items()) == [(SALES, 500), (EXPORT, 500)]


def test_a_document_all_on_one_ledger_does_not_touch_sales():
    assert _by_ledger([_row(EXPORT, 1000)], 1000) == {EXPORT: 1000}


@pytest.mark.parametrize("rows", [[], [_row(EXPORT, 999)], [_row(EXPORT, 1100), _row(None, -100)]])
def test_lines_that_do_not_make_the_documents_own_figure_are_not_split(rows):
    assert _by_ledger(rows, 1000) == {SALES: 1000}


def test_a_foreign_invoice_shares_its_rupee_value_in_proportion_to_the_paisa():
    # USD 100.01 at 83.3333: the lines are in cents and the header in paise.
    legs = _by_ledger([_row(EXPORT, 3333), _row(SERVICES, 3334), _row(None, 3334)], 8_334_16, lines_taxable=10_001)
    assert sum(legs.values()) == 8_334_16 and set(legs) == {SALES, EXPORT, SERVICES}
    assert all(abs(legs[a] - 8_334_16 * w / 10_001) < 1 for a, w in ((EXPORT, 3333), (SERVICES, 3334), (SALES, 3334)))


DOCUMENTS = {
    "invoice": ("journal_for_sales_invoice", "client_sales_invoice_lines", "sales_invoice_id", {"invoice_no": "INV-1", "invoice_date": "2026-06-01"}, "credit_paise"),
    "credit note": ("journal_for_credit_note", "credit_note_lines", "credit_note_id", {"credit_note_no": "CN-1", "credit_note_date": "2026-06-01"}, "debit_paise"),
    "debit note": ("journal_for_sales_debit_note", "sales_debit_note_lines", "debit_note_id", {"debit_note_no": "SDN-1", "debit_note_date": "2026-06-01"}, "credit_paise"),
}


def _posted(monkeypatch, kind: str, rows: list, **header) -> list:
    method, table, fk, particulars, _side = DOCUMENTS[kind]
    db = SchemaCheckedDB({table: [{fk: "d1", **r} for r in rows]})
    captured: dict = {}
    keys = {"revenue": SALES, "ar": "a-ar", "gst_cgst": "a-cgst", "gst_sgst": "a-sgst", "gst_igst": "a-igst"}
    monkeypatch.setattr(pjs, "_USE_MOCK", False)
    monkeypatch.setattr(sc, "get_supabase", lambda: db)
    monkeypatch.setattr(pjs.Phase2JournalService, "_find_account", lambda self, db, f, c, pattern, system_key=None: keys[system_key])
    monkeypatch.setattr(pjs.Phase2JournalService, "_party_name", lambda self, *a, **k: "Acme")
    monkeypatch.setattr(pjs.Phase2JournalService, "_currency_kwargs", lambda self, *a, **k: {})
    monkeypatch.setattr(pjs.Phase2JournalService, "_create_journal", lambda self, **k: captured.update(k) or "J-1")
    document = {"id": "d1", "customer_id": "cu", "taxable_amount_paise": 100_000, "cgst_paise": 9_000, "sgst_paise": 9_000, "igst_paise": 0,
                "total_paise": 118_000, **particulars, **header}
    assert getattr(pjs.Phase2JournalService(), method)(document, FIRM, CLIENT) == "J-1"
    return captured["lines"]


@pytest.mark.parametrize("kind", sorted(DOCUMENTS))
def test_each_sales_entry_splits_its_revenue_and_balances(monkeypatch, kind):
    lines = _posted(monkeypatch, kind, [_row(EXPORT, 60_000), _row(None, 40_000)])
    side = DOCUMENTS[kind][4]
    assert {ln["account_id"]: ln[side] for ln in lines if ln["account_id"] in (SALES, EXPORT)} == {SALES: 40_000, EXPORT: 60_000}
    assert sum(ln["debit_paise"] for ln in lines) == sum(ln["credit_paise"] for ln in lines) == 118_000


@pytest.mark.parametrize("kind", sorted(DOCUMENTS))
def test_a_document_whose_lines_name_no_ledger_posts_as_it_always_did(monkeypatch, kind):
    lines = _posted(monkeypatch, kind, [_row(None, 60_000), _row(None, 40_000)])
    side = DOCUMENTS[kind][4]
    assert [(ln["account_id"], ln[side]) for ln in lines if ln["account_id"] == SALES] == [(SALES, 100_000)]
    assert len(lines) == 4


def test_a_foreign_invoices_entry_splits_the_rupees(monkeypatch):
    lines = _posted(monkeypatch, "invoice", [_row(EXPORT, 60_000), _row(SERVICES, 40_000)], txn_currency="USD", txn_taxable=100_000,
                    taxable_amount_paise=8_333_33, cgst_paise=0, sgst_paise=0, total_paise=8_333_33)
    credits = {ln["account_id"]: ln["credit_paise"] for ln in lines if ln["credit_paise"]}
    assert credits == {EXPORT: 5_000_00, SERVICES: 3_333_33}


# ── the doors ─────────────────────────────────────────────────────────────────────────────────────────────────────

LINE = {"description": "x", "rate_paise": 1, "service_catalogue_id": "i"}


@pytest.mark.parametrize("model", [SalesInvoiceLineIn, SalesNoteLineIn])
def test_a_sales_line_takes_a_ledger_id_a_blank_or_nothing(model):
    known = "86400000-0000-0000-0000-0000000000A1"
    assert model(**LINE, income_account_id=known).income_account_id == known.lower()
    assert model(**LINE, income_account_id=" ").income_account_id is None and model(**LINE).income_account_id is None
    with pytest.raises(ValueError, match="must be one of the client's ledgers"):
        model(**LINE, income_account_id="Export Sales")


def test_a_purchase_note_does_not_take_a_field_it_would_drop():
    assert "income_account_id" not in PurchaseNoteLineIn.model_fields


def test_an_item_takes_one_and_an_edit_can_take_it_away():
    with pytest.raises(ValueError, match="must be one of the client's ledgers"):
        ServiceCatalogueIn(client_id="c", name="x", income_account_id="Export Sales")
    from models.clearable import patch_dict
    assert patch_dict(ServiceCatalogueUpdateIn(income_account_id=None)) == {"income_account_id": None}


def test_an_import_takes_out_the_rows_whose_ledger_cannot_be_used_and_says_why():
    rows = [(0, {"client_id": CLIENT, "name": "A", "income_account_id": EXPORT}), (1, {"client_id": CLIENT, "name": "B", "income_account_id": THEIRS}),
            (2, {"client_id": CLIENT, "name": "C"})]
    errors: list = []
    cat._take_out_unusable_income_ledgers(_db(), FIRM, rows, errors)
    assert [i for i, _ in rows] == [0, 2] and [(e["index"], e["name"]) for e in errors] == [(1, "B")] and "income ledger" in errors[0]["error"]


def test_an_edit_asks_only_about_a_ledger_it_changes():
    on_file = {"client_id": CLIENT, "income_account_id": CLOSED}
    for harmless in ({"name": "New name"}, {"income_account_id": CLOSED}, {"income_account_id": EXPORT}):
        if "income_account_id" in harmless:
            cat._refuse_an_unusable_income_ledger(_db(), FIRM, on_file, harmless)
    cat._refuse_an_unusable_income_ledger(_db(), FIRM, on_file, {"income_account_id": None})
    with pytest.raises(HTTPException):
        cat._refuse_an_unusable_income_ledger(_db(), FIRM, on_file, {"income_account_id": RENT})


def test_an_items_ledger_is_asked_about_and_none_is_not():
    income_ledger.assert_usable(_db(), FIRM, CLIENT, EXPORT)
    income_ledger.assert_usable(None, FIRM, CLIENT, "anything")
    income_ledger.assert_usable(_db(), FIRM, CLIENT, None)
    with pytest.raises(HTTPException) as e:
        income_ledger.assert_usable(_db(), FIRM, CLIENT, RENT)
    assert e.value.status_code == 422


def test_no_gst_module_reads_the_ledger_of_a_line():
    api = Path(__file__).resolve().parents[1]
    readers = [*(api / "domain" / "gst").rglob("*.py"), *(api / "services").glob("gst*.py"), *(api / "services").glob("itc*.py")]
    assert len(readers) > 30, "the scan found too few files to mean anything"
    assert [p.name for p in readers if income_ledger.COLUMN in p.read_text(encoding="utf-8")] == []
