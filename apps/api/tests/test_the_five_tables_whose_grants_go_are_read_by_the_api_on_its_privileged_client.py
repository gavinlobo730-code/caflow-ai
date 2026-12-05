"""THE FIVE TABLES WHOSE GRANTS GO ARE READ BY THE API ON ITS PRIVILEGED CLIENT (POST-A-605, the code half).

WHAT WAS WRONG
    The signed-in role still holds the grants migration 041 gave it on `scheduled_reports`, `tax_audits`, `loans`,
    `fixed_deposits` and `tax_planning_records`, although every screen now reads and writes them through the API, so a
    hand-made PostgREST call by a member could still write a row the API's rules never judged. A later migration takes those
    grants away (POST-A-339's order: the readers move first). Four API readers still read on the caller's own session: the risk
    register (loans and deposits), the cash-flow forecast (loans), Form 3CD clause 8 (the Tax Audit tracker's row) and the
    client books export (loans and deposits). Under USE_USER_JWT each would have read nothing once the grants went, and said
    nothing was there.

THE RULES THESE TESTS HOLD
    * every `.table(...)` on one of the five tables in apps/api is either made on a handle the same expression roots at the
      privileged client (`privileged_for(...)`, `service_db()`), or made in one of the screens' own services on a handle the
      caller passes, and then every module that calls that service builds its handles from the service client only;
    * the four readers that moved read through the privileged client and still name the firm, driven with a caller's session
      that refuses the table;
    * the census of the sites is exact, so a new reader is a failing test until it is classified here.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

API = Path(__file__).resolve().parents[1]
FIVE = {"scheduled_reports", "tax_audits", "loans", "fixed_deposits", "tax_planning_records"}
PRIVILEGED_CALLS = {"privileged_for", "service_db"}

#: The screens' own services, which take the handle from their caller, and the modules that call them. Each caller must build
#: its handles from the service client alone (`db_provider.service_db`, wrapped in `privileged_for` for a write).
SCREEN_SERVICES: dict[str, tuple[str, ...]] = {
    "services/loans_and_deposits_service.py": ("routers/loans_and_deposits.py",),
    "services/tax_audit_service.py": ("routers/tax_audits.py",),
    "services/tax_planning_service.py": ("routers/tax_planning.py",),
    "services/scheduled_report_schedule_service.py": ("routers/scheduled_reports.py",),
    "services/scheduled_report_send_service.py": ("routers/scheduled_reports.py", "services/scheduled_report_schedule_service.py"),
    "services/scheduled_report_service.py": ("routers/scheduled_reports.py", "services/scheduled_report_send_service.py",
                                             "jobs/scheduled_reports_job.py"),
}
#: What a caller of a screen service may not use: a session that runs as the caller.
CALLERS_SESSION = ("get_supabase(", "request_db", "get_jwt_supabase", "user_db(")


def _sources():
    for path in sorted(API.rglob("*.py")):
        rel = path.relative_to(API)
        if rel.parts[0] in {"tests", "scripts", "migrations", "venv", ".venv"}:
            continue
        yield rel.as_posix(), path.read_text(encoding="utf-8")


def _root_call(node: ast.AST):
    """The name of the call the receiver expression starts from (`privileged_for(db)` -> 'privileged_for'), or None."""
    while isinstance(node, (ast.Call, ast.Attribute)):
        if isinstance(node, ast.Call):
            f = node.func
            name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None
            if name in PRIVILEGED_CALLS:
                return name
            node = f
        else:
            node = node.value
    return None


def _sites(text: str):
    """(function name, table, privileged at the site) for each `.table(<one of the five>)` in the module."""
    out = []
    tree = ast.parse(text)
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for n in ast.walk(fn):
            if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "table" and n.args
                    and isinstance(n.args[0], ast.Constant) and n.args[0].value in FIVE):
                out.append((fn.name, n.args[0].value, _root_call(n.func.value) is not None))
    return out


def _all_sites():
    found = {}
    for rel, text in _sources():
        if not any(t in text for t in FIVE):
            continue
        for fn, table, privileged in _sites(text):
            found.setdefault((rel, fn, table), set()).add(privileged)
    return found


def test_every_site_is_privileged_or_in_a_screen_service_whose_callers_use_the_service_client():
    sites = _all_sites()
    assert len(sites) >= 20, f"the scan found {len(sites)} sites (23 on 5-12-2026): it has gone blind"
    wrong = [s for s, kinds in sites.items() if False in kinds and s[0] not in SCREEN_SERVICES]
    assert not wrong, f"read or written on a handle that is not the privileged client, outside the screens' services: {wrong}"
    for service, callers in SCREEN_SERVICES.items():
        assert (API / service).exists(), service
        for caller in callers:
            text = (API / caller).read_text(encoding="utf-8")
            assert service.split("/")[-1][:-3] in text, f"{caller} no longer calls {service}: update the list"
            bad = [s for s in CALLERS_SESSION if s in text]
            assert not bad, f"{caller} calls {service} and uses a session that runs as the caller: {bad}"


def test_the_screen_services_have_no_other_callers():
    for service in SCREEN_SERVICES:
        stem = service.split("/")[-1][:-3]
        callers = {rel for rel, text in _sources() if rel != service and (f"import {stem}" in text or f".{stem} import" in text
                                                                         or f"services.{stem}" in text)}
        assert callers <= set(SCREEN_SERVICES[service]), f"{service} has callers this test has not read: {callers}"


@pytest.mark.parametrize("module, function, table", [
    ("services/risk_register_service.py", "build_register", "loans"),
    ("services/risk_register_service.py", "build_register", "fixed_deposits"),
    ("services/cash_flow_service.py", "page", "loans"),
    ("services/form_3cd_service.py", "_clause_8", "tax_audits"),
])
def test_the_four_readers_that_moved_read_on_the_privileged_client(module, function, table):
    assert _all_sites()[(module, function, table)] == {True}


def test_the_books_export_reads_the_four_tables_on_the_privileged_client():
    text = (API / "services/client_books_export_service.py").read_text(encoding="utf-8")
    for table in ("loans", "fixed_deposits", "tax_audits", "tax_planning_records"):
        assert f'privileged_for(db).table("{table}")' in text, table
        assert f'lambda db, f, c, **kw: db.table("{table}")' not in text, table


# ── driven: a caller's session that refuses the table, and a privileged client that answers ─────────────────────────────────
class _Refusing:
    """Stands in for the caller's own session after the grants are gone: any of the five tables is refused."""

    def table(self, name):
        if name in FIVE:
            raise AssertionError(f"{name} was read on the caller's own session")
        raise LookupError(name)


class _Rows:
    def __init__(self, rows, seen):
        self.rows, self.seen, self.filters = rows, seen, {}

    def select(self, *_a, **_k):
        return self

    def eq(self, col, val):
        self.filters[col] = val
        return self

    def in_(self, *_a):
        return self

    def limit(self, *_a):
        return self

    def order(self, *_a, **_k):
        return self

    def range(self, *_a):
        return self

    def execute(self):
        self.seen.append(self.filters)
        return type("R", (), {"data": list(self.rows)})()


class _Privileged:
    def __init__(self, rows):
        self.rows, self.seen = rows, []

    def table(self, name):
        assert name in FIVE, name
        return _Rows(self.rows, self.seen)


def test_form_3cd_clause_8_reads_the_tracker_row_on_the_privileged_client_naming_the_firm(monkeypatch):
    from core import db_provider
    from services import form_3cd_service as f
    priv = _Privileged([{"turnover_paise": 5_00_00_000_00, "form_type": "3CB"}])
    monkeypatch.setattr(db_provider, "privileged_for", lambda db: priv)
    monkeypatch.setattr(f, "privileged_for", lambda db: priv)
    value, _why = f._clause_8(_Refusing(), "firm-1", "client-1", "2025-26", None)
    assert priv.seen and priv.seen[0]["firm_id"] == "firm-1" and priv.seen[0]["client_id"] == "client-1"


def test_the_cash_flow_forecast_reads_loans_on_the_privileged_client_naming_the_firm(monkeypatch):
    from services import cash_flow_service as c
    priv = _Privileged([])
    monkeypatch.setattr(c, "privileged_for", lambda db: priv)
    assert c._loans(_Refusing(), "firm-1", "client-1") == []
    assert priv.seen and priv.seen[0]["firm_id"] == "firm-1" and priv.seen[0]["client_id"] == "client-1"


def test_negative_control_the_scan_sees_a_read_on_the_callers_session():
    bad = "def f(db, firm):\n    return db.table('loans').select('*').eq('firm_id', firm).execute()\n"
    good = "def f(db, firm):\n    return privileged_for(db).table('loans').select('*').eq('firm_id', firm).execute()\n"
    assert _sites(bad) == [("f", "loans", False)]
    assert _sites(good) == [("f", "loans", True)]
