"""Nothing writes the earlier fee tables, and a staff cost rate is written through the privileged client and names the firm
(ledger POST-A-320, POST-B-193).

THE EARLIER FEE TABLES ARE READ-ONLY HISTORY (POST-B-193, the owner's decision of 20-11-2026). Until 3-12-2026 this module held the
writers of `fee_invoices` to the privileged client and to a named firm (the signed-in role holds no UPDATE there, migrations 172 and
245). On that day every writer was DELETED with the routes, services and nightly sweep that called it, because the practice bills on
the sales engine and the demo seeder no longer called them. What is held now is that nothing in the API, `scripts/` included, writes
`fee_invoices` or `fee_receipts` at all, by any route the scan can read, and that nothing names either table in a way it cannot read.

WHAT IS STILL HELD FOR THE COST RATE (no database)
    * `set_staff_cost_rate` writes `users` through `db_provider.service_db()`, and the route records that a rate was set and not
      the rate;
    * `list_staff_cost_rates` reads `users` through the privileged client too (`users` shows a signed-in caller their own row only).
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

from tests._table_uses import sources, uses

API_ROOT = Path(__file__).resolve().parents[1]
FIRM = "firm-320"


@pytest.mark.parametrize("table", ["fee_invoices", "fee_receipts"])
def test_nothing_writes_the_earlier_fee_tables(table):
    writes, hidden, named = [], [], 0
    for rel, text in sources():
        if table not in text:
            continue
        for kind, fn, line, _receiver, _verbs in uses(text, table):
            named += 1
            if kind == "write":
                writes.append((rel, fn, line))
            elif kind in {"unchained", "named", "raw_write"}:
                hidden.append((rel, line, kind))
    assert not hidden, f"these places name {table} in a way the guard cannot read: {hidden}"
    assert not writes, f"the earlier fee tables are read-only history (POST-B-193); these write {table}: {writes}"
    if table == "fee_invoices":
        assert named > 0, "the scan found no use of fee_invoices at all, so it read nothing"


def test_a_write_through_the_fee_invoice_repository_is_refused_and_reaches_no_table():
    import repositories.invoice_repository as invoice_repository
    repo = invoice_repository.InvoiceRepository()
    for call in (lambda: repo.create({"firm_id": FIRM}), lambda: repo.update("inv-1", {"status": "Paid"}),
                 lambda: repo.soft_delete("inv-1")):
        with pytest.raises(NotImplementedError):
            call()


def test_the_cost_rate_is_written_through_the_privileged_client():
    tree = ast.parse((API_ROOT / "services" / "billing_service.py").read_text(encoding="utf-8"))
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "set_staff_cost_rate")
    users_writes = []
    for call in ast.walk(fn):
        if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr == "table" \
                and call.args and isinstance(call.args[0], ast.Constant) and call.args[0].value == "users":
            users_writes.append(ast.unparse(call.func.value))
    assert users_writes == ["db_provider.service_db()"], users_writes


def _route_user():
    return {"firm_id": FIRM, "id": "u1", "auth_user_id": "a1", "email": "p@t.in", "role": "Partner"}


def test_the_cost_rate_route_records_that_a_rate_was_set_and_not_the_rate(monkeypatch):
    import routers.billing as billing
    monkeypatch.setattr(billing.billing_service, "set_staff_cost_rate", lambda firm, user, rate: {"user_id": user, "cost_rate_paise": rate})
    logged = []
    monkeypatch.setattr(billing, "log_event", lambda *a, **k: logged.append((a, k)))
    out = billing.set_staff_cost_rate("user-9", billing.StaffCostRateIn(cost_rate_paise=80000), current_user=_route_user())
    assert out["data"] == {"user_id": "user-9", "cost_rate_paise": 80000}
    (args, kwargs), = logged
    assert args[:4] == (FIRM, "user", "user-9", "cost_rate_set") and kwargs["actor_id"] == "a1"
    assert "80000" not in repr(kwargs), kwargs


def test_the_cost_rate_list_reads_users_through_the_privileged_client():
    tree = ast.parse((API_ROOT / "services" / "billing_service.py").read_text(encoding="utf-8"))
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "list_staff_cost_rates")
    receivers = [ast.unparse(c.func.value) for c in ast.walk(fn) if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)
                 and c.func.attr == "table" and c.args and isinstance(c.args[0], ast.Constant) and c.args[0].value == "users"]
    assert receivers == ["db_provider.service_db()"], receivers
