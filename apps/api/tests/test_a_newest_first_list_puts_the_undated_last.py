"""A list ordered newest first puts the rows with no date at the end (24 December 2026).

Postgres puts an empty value FIRST when it orders downwards. The product picker on an invoice asks for the products picked most recently, and was
answered with every product nobody had ever picked; the browser robot (POST-A-672) could not find the bracket the company sells every week.
`core.db_order.newest_first` is the one way to ask, and the rule below is over every column that may be empty.
"""
import ast
import json
from pathlib import Path
from unittest.mock import patch

import pytest
from postgrest import SyncPostgrestClient

from core.db_order import newest_first
from tests.e2e_harness import FakeDB

API = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((API / "tests/fixtures/production_schema_2026-09-03.json").read_text(encoding="utf-8"))
READ = ("routers", "services", "domain", "repositories", "jobs", "core")

#: A read ordered downwards on a column that may be empty, where no row it can return has it empty. (file, table, column): why.
NEVER_EMPTY_HERE = {
    ("routers/fixed_assets.py", "journal_entries", "reference_no"): "the read asks for references between two values, and an empty one is between nothing",
    ("routers/lifecycle.py", "onboarding_checklists", "started_at"): "the one insert writes the moment it starts",
    ("services/epfo_ecr_filing_service.py", "epfo_ecr_filings", "approved_on"): "the read asks for APPROVED returns, which carry the day",
}


def _param(query) -> str:
    return str(dict(query.params)["order"]) if hasattr(query, "params") else str(query.request.params["order"])


def test_the_request_says_that_the_empty_ones_go_last():
    table = SyncPostgrestClient("http://localhost/rest/v1").from_("service_catalogue")
    assert _param(newest_first(table.select("*"), "last_used_at").order("name")) == "last_used_at.desc.nullslast,name"
    # What the client sends when it is asked the way it offers: nothing about the empty rows, which is why the function exists.
    table = SyncPostgrestClient("http://localhost/rest/v1").from_("service_catalogue")
    assert _param(table.select("*").order("last_used_at", desc=True, nullsfirst=False)) == "last_used_at.desc"


def test_the_products_picked_most_recently_come_before_the_ones_never_picked():
    from routers import service_catalogue

    db = FakeDB()
    for name, used, count in (("Never picked A", None, 0), ("Picked last week", "2025-12-01T10:00:00+00:00", 4), ("Never picked B", None, 0),
                              ("Picked today", "2025-12-08T10:00:00+00:00", 1)):
        db.seed("service_catalogue", {"firm_id": "f1", "client_id": "c1", "name": name, "is_active": True, "last_used_at": used, "use_count": count})
    with patch.object(service_catalogue, "_USE_MOCK", False), patch("core.supabase_client.get_supabase", lambda: db), \
            patch.object(service_catalogue, "assert_client_access", lambda *a, **k: None):
        answer = service_catalogue.list_services(client_id="c1", q=None, include_archived=False, limit=8, current_user={"firm_id": "f1", "role": "Partner"})
    assert [r["name"] for r in answer["data"]] == ["Picked today", "Picked last week", "Never picked A", "Never picked B"]


def _downward_orders():
    """(file, line, table, column) of every literal `.order("x", desc=True)`, the table read off the chain or, where the chain starts from a name, off
    the nearest `.table("…")` above it in the same function."""
    for folder in READ:
        for path in sorted((API / folder).rglob("*.py")):
            source = path.read_text(encoding="utf-8")
            if ".order(" not in source:
                continue
            tables: list[tuple[int, str]] = []
            calls = []
            for node in ast.walk(ast.parse(source)):
                if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.args and isinstance(node.args[0], ast.Constant)):
                    continue
                if node.func.attr in ("table", "from_"):
                    tables.append((node.lineno, str(node.args[0].value)))
                elif node.func.attr == "order" and any(k.arg == "desc" and getattr(k.value, "value", None) is True for k in node.keywords):
                    calls.append(node)
            for node in calls:
                yield str(path.relative_to(API)), node, _table_of(node, tables)


def _table_of(node, tables):
    inner = node.func.value
    while isinstance(inner, ast.Call) and isinstance(inner.func, ast.Attribute):
        if inner.func.attr in ("table", "from_") and inner.args and isinstance(inner.args[0], ast.Constant):
            return str(inner.args[0].value)
        inner = inner.func.value
    above = [name for line, name in sorted(tables) if line <= node.lineno]
    return above[-1] if above else None


def test_every_column_that_may_be_empty_is_ordered_through_the_one_function():
    bare, seen, read = [], set(), 0
    for file, node, table in _downward_orders():
        read += 1
        column = str(node.args[0].value)
        about = SCHEMA.get(table or "", {}).get(column)
        # A column the database fills in by itself is empty only where somebody wrote NULL on purpose, and nothing here does.
        if not about or about["nullable"] == "NO" or about["default"]:
            continue
        seen.add((file, table, column))
        if (file, table, column) not in NEVER_EMPTY_HERE:
            bare.append(f"{file}:{node.lineno}: {table}.{column} may be empty, and downwards the empty ones come first. Use core.db_order.newest_first")
    assert read > 100, "the scan has gone blind"
    assert not bare, "\n".join(bare)
    assert not set(NEVER_EMPTY_HERE) - seen, "a reason nothing needs any more: delete it"


@pytest.mark.parametrize("folder", READ)
def test_nothing_asks_the_client_for_an_order_it_does_not_send(folder):
    asked = [str(p.relative_to(API)) for p in (API / folder).rglob("*.py") if "nullsfirst=False" in p.read_text(encoding="utf-8") and p.name != "db_order.py"]
    assert not asked, f"`nullsfirst=False` sends nothing: {asked}"
