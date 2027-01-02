"""
Opening-balance date resolution through the REAL (non-mock) create_service /
bulk_create_services code paths — the mock-mode tests in
test_service_catalogue.py / test_service_catalogue_bulk_create.py never
exercise _resolve_opening_balance_date at all (it's gated behind
`if not _USE_MOCK`), so this uses the e2e FakeDB harness the same way
test_purchase_bill_bulk_create.py does.
"""
import routers.service_catalogue as sc
from tests.e2e_harness import FakeDB, wire_e2e
from tests._route_answer import answer

FIRM = "FIRM-A"
CALLER = {"firm_id": FIRM, "id": "user-1", "auth_user_id": "auth-1", "email": "ca@firma.test", "role": "Partner"}
CLIENT = "CLI-A"
ITS_CLIENTS = {FIRM: [CLIENT]}


def _setup(monkeypatch):
    db = FakeDB()
    wire_e2e(monkeypatch, db, [sc])
    return db


class _BulkPayload:
    def __init__(self, services, opening_balance_date=None):
        self.services = services
        self.opening_balance_date = opening_balance_date


def test_opening_stock_with_no_day_is_asked_for_it_and_nothing_is_saved(monkeypatch):
    """It was dated 1 April of the year the request arrived in (POST-A-998)."""
    db = _setup(monkeypatch)

    from models.service_catalogue import ServiceCatalogueIn
    data = ServiceCatalogueIn(
        client_id=CLIENT, name="Widget", kind="good",
        opening_qty_units=10, opening_cost_paise=10_000_00,
    )
    resp = answer(sc.create_service, data, CALLER)

    assert (resp["status_code"], resp["error"]) == (422, sc.OPENING_DATE_NEEDED)
    assert db.rows("service_catalogue") == [] and db.rows("inventory_stock_ledger") == []


def test_a_file_whose_opening_stock_has_no_day_says_so_on_each_such_row(monkeypatch):
    db = _setup(monkeypatch)
    items = [{"client_id": CLIENT, "name": "Widget", "kind": "good", "opening_qty_units": 10, "opening_cost_paise": 10_000_00},
             {"client_id": CLIENT, "name": "Bolt", "kind": "good"}]

    resp = answer(sc.bulk_create_services, _BulkPayload(items), CALLER)

    assert [r["name"] for r in resp["data"]["created"]] == ["Bolt"]
    assert [(e["name"], e["error"]) for e in resp["data"]["errors"]] == [("Widget", sc.OPENING_DATE_NEEDED)]
    assert db.rows("inventory_stock_ledger") == []


def test_an_edit_of_the_quantity_stands_on_the_day_already_recorded(monkeypatch):
    db = _setup(monkeypatch)
    from models.service_catalogue import ServiceCatalogueIn, ServiceCatalogueUpdateIn
    made = answer(sc.create_service, ServiceCatalogueIn(client_id=CLIENT, name="Widget", kind="good", opening_qty_units=10,
                                                        opening_balance_date="2025-07-09"), CALLER)["data"]
    db.rows("service_catalogue")[0]["opening_balance_date"] = "2025-07-09"

    assert answer(sc.update_service, made["id"], ServiceCatalogueUpdateIn(opening_cost_paise=5_000_00), CALLER)["success"] is True

    assert [r["movement_date"] for r in db.rows("inventory_stock_ledger")] == ["2025-07-09"]


def test_create_service_honors_explicit_opening_balance_date(monkeypatch):
    db = _setup(monkeypatch)

    from models.service_catalogue import ServiceCatalogueIn
    data = ServiceCatalogueIn(
        client_id=CLIENT, name="Widget", kind="good",
        opening_qty_units=10, opening_cost_paise=10_000_00,
        opening_balance_date="2026-06-01",
    )
    resp = answer(sc.create_service, data, CALLER)

    assert resp["data"]["opening_balance_date"] == "2026-06-01"
    assert db.rows("inventory_stock_ledger")[0]["movement_date"] == "2026-06-01"


def test_bulk_create_reads_the_client_once_and_not_once_per_row(monkeypatch):
    db = _setup(monkeypatch)
    calls = {"clients": 0}
    orig_table = db.table

    def counting_table(name):
        if name == "clients":
            calls["clients"] += 1
        return orig_table(name)

    monkeypatch.setattr(db, "table", counting_table)

    items = [
        {"client_id": CLIENT, "name": f"Widget {i}", "kind": "good",
         "opening_qty_units": 10, "opening_cost_paise": 10_000_00}
        for i in range(5)
    ]
    resp = answer(sc.bulk_create_services, _BulkPayload(items, opening_balance_date="2025-04-01"), CALLER)

    assert resp["success"] is True
    assert len(resp["data"]["created"]) == 5
    for row in resp["data"]["created"]:
        assert row["opening_balance_date"] == "2025-04-01"
    assert calls["clients"] == 2  # whose client it is, and the one date for the batch: never once per row

    ledger = db.rows("inventory_stock_ledger")
    assert len(ledger) == 5
    assert all(r["movement_date"] == "2025-04-01" for r in ledger)


def test_bulk_create_honors_explicit_batch_opening_balance_date(monkeypatch):
    db = _setup(monkeypatch)

    items = [{"client_id": CLIENT, "name": "Widget", "kind": "good",
              "opening_qty_units": 10, "opening_cost_paise": 10_000_00}]
    resp = answer(sc.bulk_create_services, _BulkPayload(items, opening_balance_date="2026-05-20"), CALLER)

    assert resp["data"]["created"][0]["opening_balance_date"] == "2026-05-20"
    assert db.rows("inventory_stock_ledger")[0]["movement_date"] == "2026-05-20"


def test_bulk_create_service_rows_without_opening_balance_get_no_date(monkeypatch):
    db = _setup(monkeypatch)

    items = [{"client_id": CLIENT, "name": "Statutory Audit", "kind": "service"}]
    resp = answer(sc.bulk_create_services, _BulkPayload(items), CALLER)

    assert resp["data"]["created"][0].get("opening_balance_date") is None
    assert db.rows("inventory_stock_ledger") == []


def _block_posting_date(monkeypatch, message="Cannot post to a locked financial year: 2025-26."):
    from fastapi import HTTPException

    def _blocked(firm_id, date_str):
        raise HTTPException(status_code=422, detail=message)

    monkeypatch.setattr(sc.period_validation_service, "validate_posting_date", _blocked)


def test_create_service_fails_outright_when_opening_date_falls_in_locked_fy(monkeypatch):
    """An unresolvable opening-balance date must fail the whole create —
    silently creating the product without the opening balance the CA asked
    for (while reporting success) is itself the bug this feature exists to
    fix."""
    db = _setup(monkeypatch)
    _block_posting_date(monkeypatch)

    from models.service_catalogue import ServiceCatalogueIn
    data = ServiceCatalogueIn(
        client_id=CLIENT, name="Widget", kind="good",
        opening_qty_units=10, opening_cost_paise=10_000_00, opening_balance_date="2025-04-01",
    )
    resp = answer(sc.create_service, data, CALLER)

    assert resp["success"] is False and resp["status_code"] == 422
    assert "locked financial year" in resp["error"]
    assert db.rows("service_catalogue") == []
    assert db.rows("inventory_stock_ledger") == []


def test_bulk_create_reports_locked_fy_as_a_per_row_error_not_a_silent_skip(monkeypatch):
    db = _setup(monkeypatch)
    _block_posting_date(monkeypatch)

    items = [
        {"client_id": CLIENT, "name": "Widget A", "kind": "good",
         "opening_qty_units": 10, "opening_cost_paise": 10_000_00},
        {"client_id": CLIENT, "name": "Service Only", "kind": "service"},
    ]
    resp = answer(sc.bulk_create_services, _BulkPayload(items, opening_balance_date="2025-04-01"), CALLER)

    assert resp["success"] is True  # the batch itself still completes
    created_names = {r["name"] for r in resp["data"]["created"]}
    assert created_names == {"Service Only"}
    assert len(resp["data"]["errors"]) == 1
    assert resp["data"]["errors"][0]["name"] == "Widget A"
    assert "locked financial year" in resp["data"]["errors"][0]["error"]
    assert not any(r["name"] == "Widget A" for r in db.rows("service_catalogue"))
    assert db.rows("inventory_stock_ledger") == []


def test_update_service_seeds_when_patch_only_sends_the_field_missing_from_create(monkeypatch):
    """A PATCH that supplies only ONE of opening_qty_units/opening_cost_paise
    (the other already set from an earlier save) must still resolve+seed
    against the combined state — not silently skip because this one PATCH
    didn't repeat both keys."""
    db = _setup(monkeypatch)

    from models.service_catalogue import ServiceCatalogueIn, ServiceCatalogueUpdateIn
    created = answer(sc.create_service, 
        ServiceCatalogueIn(client_id=CLIENT, name="Widget", kind="good", opening_qty_units=10),
        CALLER,
    )
    service_id = created["data"]["id"]
    assert db.rows("inventory_stock_ledger") == []  # no cost yet on create — nothing seeded

    resp = answer(sc.update_service, service_id, ServiceCatalogueUpdateIn(opening_cost_paise=5_000_00, opening_balance_date="2025-04-01"), CALLER)

    assert resp["success"] is True
    ledger = db.rows("inventory_stock_ledger")
    assert len(ledger) == 1
    assert ledger[0]["movement_date"] == "2025-04-01"


def test_update_service_never_nulls_existing_opening_date_on_locked_fy_failure(monkeypatch):
    """A locked-FY resolution failure on edit must fail the whole PATCH, not
    silently null out an already-persisted opening_balance_date while still
    reporting success."""
    db = _setup(monkeypatch)

    from models.service_catalogue import ServiceCatalogueIn, ServiceCatalogueUpdateIn
    created = answer(sc.create_service, 
        ServiceCatalogueIn(client_id=CLIENT, name="Widget", kind="good",
                            opening_qty_units=10, opening_cost_paise=10_000_00, opening_balance_date="2025-04-01"),
        CALLER,
    )
    service_id = created["data"]["id"]
    assert created["data"]["opening_balance_date"] == "2025-04-01"

    _block_posting_date(monkeypatch)
    resp = answer(sc.update_service, 
        service_id, ServiceCatalogueUpdateIn(opening_qty_units=20, opening_cost_paise=20_000_00), CALLER,
    )

    assert resp["success"] is False and resp["status_code"] == 422
    row = next(r for r in db.rows("service_catalogue") if r["id"] == service_id)
    assert row["opening_balance_date"] == "2025-04-01"  # untouched
    assert row["opening_qty_units"] == 10  # untouched too — the whole PATCH was rejected
