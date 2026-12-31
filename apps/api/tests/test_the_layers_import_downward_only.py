"""The layers of the backend import downward only (POST-A-032, finished 31-12-2026).

THE RULE. Every module of the backend belongs to one layer, and a module imports its own layer or one below it, never one above:

    core           who is calling, the database client, the clock, settings, what every other layer stands on
    domain         the rules and the arithmetic; no database
    models         what a request may carry, judged with core's and domain's rules
    repositories   the reads and writes of one table each
    services       the work: rules, repositories and other services put together
    jobs           what runs by itself at night, through services
    middleware     the gates a request passes before a route runs
    routers        the HTTP doors

A router imports no other router: what it wanted is a helper, and a helper belongs in a service. `main.py` puts the routers together, so it
stands above them all and nothing imports it.

WHY. An import that points up is a loop waiting to happen (which is why most of them hid inside functions), and it means the thing imported
lives in the wrong place: until this was finished, a customer was added to the books by calling an HTTP route from a service. Nothing
enforced the order: on 28-11-2026 there were 106 upward import statements in 47 files of `domain`, `services` and `routers`, a list that
could only shrink held them, and it was emptied on 31-12-2026, when `core`, `models`, `repositories`, `jobs` and `middleware` were given
their places too. There is no list any more: an upward import fails, and the way out is to move what is needed down into the layer that owns it.

WHAT IS HELD. The scan reads every module of the layers with `ast`, resolves a relative import against the importer's own package, and
judges each import STATEMENT wherever it sits (a lazy import inside a function counts). `from services import x` is an import of `services.x`.

WHAT IT DOES NOT HOLD. An import made by `importlib` or by name in a string; `scripts/` and `tests/`, which may import anything.
"""
from __future__ import annotations

import ast
import collections
from pathlib import Path

import pytest

API = Path(__file__).resolve().parents[1]

#: The layers, lowest first. A module may import its own layer and every one before it.
LAYERS = ("core", "domain", "models", "repositories", "services", "jobs", "middleware", "routers")
PLACE = {layer: i for i, layer in enumerate(LAYERS)}


def modules(root: Path = API) -> dict[str, str]:
    """{dotted module name: text} for every module of the layers."""
    found = {}
    for layer in LAYERS:
        for p in (root / layer).rglob("*.py"):
            if "__pycache__" in p.parts:
                continue
            found[".".join(p.relative_to(root).with_suffix("").parts)] = p.read_text(encoding="utf-8")
    return found


def _package_of(module: str, is_package: bool) -> list[str]:
    parts = module.split(".")
    return parts if is_package else parts[:-1]


def imported_modules(module: str, text: str, is_package: bool = False) -> list[str]:
    """The dotted module each import statement of `module` names (one entry per statement and name, relative imports resolved)."""
    out: list[str] = []
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Import):
            out.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = _package_of(module, is_package)
                if node.level - 1 >= len(base):
                    continue      # beyond the top-level package: Python refuses it (ImportError), so no such import can exist
                base = base[: len(base) - (node.level - 1)]
                target = ".".join(base + ([node.module] if node.module else []))
            else:
                target = node.module or ""
            if not target:
                continue
            if "." not in target and target in PLACE:
                # `from services import x` imports services.x
                out.extend(f"{target}.{alias.name}" for alias in node.names)
            else:
                out.append(target)
    return out


def broken_by(importer: str, imported: str) -> str | None:
    """What an import breaks, in words, or None when it points down or sideways."""
    mine, theirs = importer.split(".")[0], imported.split(".")[0]
    if theirs == "main":
        return "nothing imports main.py, which stands above every layer"
    if mine not in PLACE or theirs not in PLACE:
        return None                                       # the standard library or an installed package
    if PLACE[theirs] > PLACE[mine]:
        return f"{mine} must not import {theirs}"
    if mine == theirs == "routers" and imported.split(".")[:2] != importer.split(".")[:2]:
        return "a router must not import another router"
    return None


def violations(sources: dict[str, str]) -> dict[tuple[str, str, str], int]:
    """{(what it breaks, importer module, imported module): number of import statements} for every import that does not point down."""
    found: dict[tuple[str, str, str], int] = collections.Counter()
    for module, text in sources.items():
        is_package = module.endswith(".__init__")
        name = module[: -len(".__init__")] if is_package else module
        for imported in imported_modules(name, text, is_package):
            breaks = broken_by(name, imported)
            if breaks:
                found[(breaks, module, imported)] += 1
    return dict(found)


# ── the rule over the tree ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_every_import_points_down():
    found = violations(modules())
    assert not found, (
        "These imports point up. Move what is needed down into the layer that should own it (a helper a router wanted from another router "
        "is a service):\n  " + "\n  ".join(f"{importer} imports {imported} ({n}): {what}" for (what, importer, imported), n in sorted(found.items())))


def test_every_folder_of_the_backends_own_code_has_a_place():
    """A new folder of modules is given a place in the order above, or named here with why it needs none."""
    outside = {"tests": "may import anything", "seed": "rows for a developer's own database, imported by nothing", "scripts": "run by hand or by CI, never imported by the server", "migrations": "SQL"}
    folders = {p.name for p in API.iterdir() if p.is_dir() and any(f for f in p.rglob("*.py") if "__pycache__" not in f.parts)}
    assert folders - set(LAYERS) - set(outside) == set()


def test_the_scan_reads_enough_to_mean_something():
    sources = modules()
    per_layer = collections.Counter(m.split(".")[0] for m in sources)
    assert per_layer["domain"] >= 100 and per_layer["services"] >= 150 and per_layer["routers"] >= 80, per_layer
    assert all(per_layer[layer] >= 3 for layer in LAYERS), per_layer
    assert sum(len(imported_modules(m, t, m.endswith(".__init__"))) for m, t in sources.items()) >= 5000


# ── the rule can fail, and it reads what it claims to ─────────────────────────────────────────────────────────────────────────────────────────

def test_an_upward_import_is_found_wherever_it_sits():
    top = violations({"domain.a": "from services.x import f\n"})
    lazy = violations({"domain.a": "def g():\n    from services.x import f\n    return f()\n"})
    plain = violations({"domain.a": "import services.x\n"})
    assert top == lazy == plain == {("domain must not import services", "domain.a", "services.x"): 1}


@pytest.mark.parametrize("lower, upper", [(LAYERS[i], LAYERS[j]) for i in range(len(LAYERS)) for j in range(i + 1, len(LAYERS))])
def test_each_layer_may_import_the_ones_below_it_and_none_above(lower, upper):
    assert violations({f"{upper}.a": f"from {lower}.x import f\n"}) == {}
    assert violations({f"{lower}.a": f"from {upper}.x import f\n"}) == {(f"{lower} must not import {upper}", f"{lower}.a", f"{upper}.x"): 1}


def test_from_a_layer_import_a_name_is_an_import_of_that_module():
    assert violations({"domain.a": "from services import audit_service\n"}) == {
        ("domain must not import services", "domain.a", "services.audit_service"): 1}


def test_a_relative_import_is_resolved_against_the_importers_own_package():
    assert violations({"domain.gst.a": "from ..x import f\n"}) == {}
    assert violations({"domain.gst.a": "from ...services.x import f\n"}) == {}, "three dots from domain.gst leaves the top-level package: Python refuses it"
    assert violations({"domain.a": "from .x import f\n"}) == {}
    assert violations({"domain.gst.a": "from .. import services\n"}) == {}, "'..' of domain.gst is the package domain"
    assert imported_modules("domain.gst.a", "from .b import f\n") == ["domain.gst.b"]
    assert imported_modules("domain.gst", "from .b import f\n", is_package=True) == ["domain.gst.b"]
    assert imported_modules("domain.gst.a", "from ..b import f\n") == ["domain.b"]


def test_a_router_importing_a_router_is_found_and_itself_is_not_another():
    assert violations({"routers.a": "from routers.b import h\n"}) == {("a router must not import another router", "routers.a", "routers.b"): 1}
    assert violations({"routers.a": "from routers import b\n"}) == {("a router must not import another router", "routers.a", "routers.b"): 1}
    assert violations({"routers.a": "from routers.a import h\n"}) == {}


def test_nothing_imports_main():
    assert list(violations({"services.a": "from main import app\n"})) == [("nothing imports main.py, which stands above every layer", "services.a", "main")]


def test_two_statements_of_one_pair_are_counted_twice():
    both = "from services.x import f\ndef g():\n    from services.x import h\n"
    assert violations({"domain.a": both}) == {("domain must not import services", "domain.a", "services.x"): 2}
