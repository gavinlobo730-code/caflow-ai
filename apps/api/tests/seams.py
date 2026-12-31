"""A router whose work is done in a package of modules (POST-A-039): what a test replaces in it, or reads as source, it replaces or reads in all of them.

`monkeypatch.setattr(router, "_db", ...)` reaches the router alone, and the function that reads the table is in one of `services/payroll/`'s modules, each
with its own import of the name. A name DEFINED in one of those modules is patched there, as anything is; this is for the names they import."""
from __future__ import annotations

import ast
import functools
import importlib
import inspect
import pkgutil
import re
from pathlib import Path

API = Path(__file__).resolve().parents[1]

#: router -> the package that does its work
PACKAGES = {"payroll": "services.payroll", "sales_invoices": "services.sales_invoices",
            "purchase_bills": "services.purchase_bills", "banking": "services.banking", "income_tax": "services.income_tax",
            "gst_workspace": "services.gst_workspace", "gst": "services.gst_from_books"}

#: router -> where its request models went with it, which read the clock and the lists of kinds
REQUESTS = {"payroll": "models.payroll_requests", "sales_invoices": "models.sales_invoice_requests",
            "purchase_bills": "models.purchase_bill_requests", "income_tax": "models.income_tax_requests",
            "gst_workspace": "models.gst_workspace_requests", "gst": "models.gst_requests"}


#: a module -> the one below it that took part of its work, because something else below asked for that part (POST-A-032)
BESIDE = {"routers.health": "services.client_health_scoring", "routers.document_intelligence_v1": "services.invoice_reading",
          "routers.document_intelligence_v2": "services.notice_reading", "routers.lifecycle": "services.lead_stage_service",
          "routers.engagement_letters": "services.engagement_letter_records", "routers.itr_workspace": "services.itr_acknowledgement_service",
          "routers.sales_debit_notes": "services.sales_debit_note_creation", "routers.scheduler_trigger": "services.scheduler_token",
          "routers.year_end": "services.year_end_scope", "routers.customers": "services.customer_records", "routers.client_documents": "services.client_document_scope",
          "middleware.platform_auth": "services.platform_admins",
          "domain.reporting.fixed_asset_movement": "services.depreciation_in_the_books"}


def modules(router: str) -> list:
    """The router's module, its request models, then every module of its package."""
    package = importlib.import_module(PACKAGES[router])
    return [importlib.import_module(f"routers.{router}"), *([importlib.import_module(REQUESTS[router])] if router in REQUESTS else []),
            *(importlib.import_module(f"{PACKAGES[router]}.{m.name}") for m in pkgutil.iter_modules(package.__path__))]


def put(monkeypatch, router, name: str, value) -> None:
    """`name`, which these modules import from elsewhere (the clock, the database, who may reach a client), is `value` in every one that has it.
    `router` is a router's name, or the modules themselves, each widened to its package."""
    held = [m for m in (modules(router) if isinstance(router, str) else widened(router)) if name in vars(m)]
    assert held, f"no module of {router} has {name}: the test replaces nothing"
    for module in held:
        monkeypatch.setattr(module, name, value)


def source(router: str) -> str:
    """The text of all of them, the router's first."""
    return "\n".join(inspect.getsource(m) for m in modules(router))


def text(path) -> str:
    """The source of a module as a rule about HANDLERS should read it: a router whose work is in a package comes back whole, each route with the body of
    the function it calls in place of the call, and the package's own functions beside it, named without their module. Any other file is its own text.

    A rule that reads `routers/*.py` one function at a time (who may, whose client, which database) judges what a request DOES. Read off the routes alone
    it would find nothing to judge and pass."""
    path = Path(path)
    if path.parent.name != "routers" or path.stem not in PACKAGES or not (path.parents[1] / PACKAGES[path.stem].replace(".", "/")).is_dir():
        return path.read_text(encoding="utf-8")
    return joined(path.stem, path.parents[1])


@functools.cache
def joined(router: str, api: Path = API) -> str:
    folder = api / PACKAGES[router].replace(".", "/")
    files = {p.stem: p.read_text(encoding="utf-8") for p in sorted(folder.glob("*.py")) if p.stem != "__init__"}
    own = {stem: {n.name if hasattr(n, "name") else t.id for n in ast.parse(src).body for t in (getattr(n, "targets", None) or [getattr(n, "target", n)])
                  if hasattr(n, "name") or isinstance(t, ast.Name)} for stem, src in files.items()}

    named = re.compile(r"\b(" + "|".join(files) + r")\.([A-Za-z_]\w*)")

    def pieces(src: str):
        lines, at = src.split("\n"), 0
        for n in ast.parse(src).body:
            first = min([n.lineno, *(d.lineno for d in getattr(n, "decorator_list", []))])
            yield n, "\n".join(lines[at:first - 1]), "\n".join(lines[first - 1:n.end_lineno]), lines
            at = n.end_lineno
    imports, bodies, rest = [], {}, []
    for src in files.values():
        for n, above, own_text, lines in pieces(src):
            if isinstance(n, (ast.Import, ast.ImportFrom)):
                if getattr(n, "module", "") != PACKAGES[router]:
                    imports.append(own_text)
            elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                bodies[n.name] = ("\n".join(lines[n.body[0].lineno - 1:n.end_lineno]), above, own_text)
            elif not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)):
                rest.append(above + "\n" + own_text)
    out, served = [], set()
    for n, above, own_text, lines in pieces((api / "routers" / f"{router}.py").read_text(encoding="utf-8")):
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            if getattr(n, "module", "") != PACKAGES[router]:
                imports.append(own_text)
            continue
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in bodies and any(ast.unparse(d).startswith("router.") for d in n.decorator_list):
            first = min(d.lineno for d in n.decorator_list)
            own_text = "\n".join(lines[first - 1:n.body[0].lineno - 1]) + "\n" + bodies[n.name][0]
            served.add(n.name)
        out.append(above + "\n" + own_text)
    helpers = [above + "\n" + own_text for name, (_body, above, own_text) in bodies.items() if name not in served]
    whole = named.sub(lambda m: m[2] if m[2] in own[m[1]] else m[0], "\n".join([*dict.fromkeys(imports), *rest, *helpers, *out])) + "\n"
    ast.parse(whole)
    return whole


def files(path) -> list[Path]:
    """The file of a router and, where its work is in a package, the package's own files: for a rule that reads each module by itself and names it."""
    path = Path(path)
    package = path.parents[1] / PACKAGES[path.stem].replace(".", "/") if path.stem in PACKAGES else None
    return [path, *(sorted(p for p in package.glob("*.py") if p.stem != "__init__") if package else [])]


def handler(router: str, name: str) -> str:
    """One function of a router whose work is in a package, as `text` reads it: a route with its decorator and signature over the body that does the work,
    or one of the package's own functions."""
    whole = joined(router)
    n = next(n for n in ast.parse(whole).body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name)
    return "\n".join(whole.split("\n")[min([n.lineno, *(d.lineno for d in n.decorator_list)]) - 1:n.end_lineno])


def of(function) -> str:
    """The source of a route's own function, wherever its work is."""
    router = function.__module__.rpartition(".")[2] if function.__module__.startswith("routers.") else ""
    return handler(router, function.__name__) if router in PACKAGES else inspect.getsource(function)


def widened(given) -> list:
    """The modules given (or their dotted names), with each such router's package, or the module that took part of its work, beside it."""
    out = []
    for module in (importlib.import_module(m) if isinstance(m, str) else m for m in given):
        name = module.__name__.rpartition(".")[2] if module.__name__.startswith("routers.") else ""
        out.extend(modules(name) if name in PACKAGES else [module])
        if module.__name__ in BESIDE:
            out.append(importlib.import_module(BESIDE[module.__name__]))
    return out


def work_of(router: str) -> dict:
    """Each route of the router -> (its own node, the node of the function that does its work, the text of both). A rule about what a handler DOES
    reads the second: the route itself asks who may and calls it."""
    trees = {m.__name__.rpartition(".")[2]: ast.parse(inspect.getsource(m)) for m in modules(router)}
    texts = {m.__name__.rpartition(".")[2]: inspect.getsource(m) for m in modules(router)}
    named = {(mod, n.name): n for mod, tree in trees.items() for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    out = {}
    for n in trees[router].body:
        if not (isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and any(ast.unparse(d).startswith("router.") for d in n.decorator_list)):
            continue
        call = next((c for c in ast.walk(n.body[-1]) if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)
                     and isinstance(c.func.value, ast.Name) and (c.func.value.id, c.func.attr) in named), None)
        mod, work = (call.func.value.id, named[call.func.value.id, call.func.attr]) if call else (router, n)
        text = ast.get_source_segment(texts[router], n) or ""
        out[n.name] = (n, work, text if work is n else text + "\n" + (ast.get_source_segment(texts[mod], work) or ""))
    return out
