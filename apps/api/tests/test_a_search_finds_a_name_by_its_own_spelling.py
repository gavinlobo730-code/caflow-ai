"""Typing a name the way it is written finds it, whatever marks are in it (24 December 2026).

The browser robot (POST-A-672) typed "Mounting bracket, mild steel" into the invoice's product list and was told there was no such product: the search
turned every mark into a space. The same cleaning hid "Welding electrodes 3.15 mm" from "3.15" and every HSN description with a comma, and the bank's
search and the relationship register's, which cleaned nothing, were refused outright by PostgREST when a comma was typed. `core.search_text.typed` is
the one rule now; it was tried against a real PostgREST before these were written.
"""
import ast
import re
from pathlib import Path
from unittest.mock import patch

import pytest

from core.search_text import typed
from tests.e2e_harness import FakeDB

API = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("words,sent", [
    ("Mounting bracket, mild steel", "Mounting bracket_ mild steel"),
    ("Welding electrodes 3.15 mm", "Welding electrodes 3.15 mm"),
    ("  leasing (other)  ", "leasing _other_"),
    ('12" pipe', "12_ pipe"),
    ("2*3", "2_3"),
    ("50%", "50\\%"),
    ("GST_IN", "GST\\_IN"),
    ("a\\b", "a\\\\b"),
    ("", ""),
])
def test_a_mark_that_would_end_the_condition_stands_for_one_character(words, sent):
    assert typed(words) == sent


def test_nothing_that_ends_a_condition_is_left_in_what_is_sent():
    assert not re.search(r'[,()"*]', typed('a,b(c)d"e*f'))


class _Asked:
    """Records the one `or=(…)` a search sends."""

    def __init__(self):
        self.sent = []

    def or_(self, expr):
        self.sent.append(expr)
        return self


def test_the_bank_search_sends_three_conditions_for_a_narration_with_a_comma():
    from services.bank_matching_service import bank_matching_service

    asked = _Asked()
    bank_matching_service._search_filter(asked, "NEFT, ANAND (PUNE)")
    assert asked.sent == ["description.ilike.*NEFT_ ANAND _PUNE_*,reference_no.ilike.*NEFT_ ANAND _PUNE_*,payee_name.ilike.*NEFT_ ANAND _PUNE_*"]


@pytest.mark.parametrize("words", ["Mounting bracket, mild steel", "bracket, mild", "BRACKET, MILD STEEL"])
def test_a_product_with_a_comma_in_its_name_is_found_by_typing_it(words):
    from routers import service_catalogue

    db = FakeDB()
    for name in ("Mounting bracket, mild steel", "Welding electrodes 3.15 mm"):
        db.seed("service_catalogue", {"firm_id": "f1", "client_id": "c1", "name": name, "is_active": True, "last_used_at": None, "use_count": 0})
    # The double reads `%` as "anything" and PostgREST reads `*` as well, so the request is handed over in the double's spelling.
    real = FakeDB.table

    def table(self, name):
        query = real(self, name)
        ask = query.or_
        query.or_ = lambda expr: ask(expr.replace("*", "%"))
        return query

    with patch.object(service_catalogue, "_USE_MOCK", False), patch("core.supabase_client.get_supabase", lambda: db), \
            patch.object(service_catalogue, "assert_client_access", lambda *a, **k: None), patch.object(FakeDB, "table", table):
        answer = service_catalogue.list_services(client_id="c1", q=words, include_archived=False, limit=8, current_user={"firm_id": "f1", "role": "Partner"})
    assert [r["name"] for r in answer["data"]] == ["Mounting bracket, mild steel"]


def _text_conditions():
    """(file, function, interpolated name) of every f-string handed to `.or_(…)` that compares text."""
    for folder in ("routers", "services", "domain", "repositories", "core", "jobs"):
        for path in sorted((API / folder).rglob("*.py")):
            source = path.read_text(encoding="utf-8")
            if ".or_(" not in source or "ilike" not in source:
                continue
            for function in [n for n in ast.walk(ast.parse(source)) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]:
                for call in ast.walk(function):
                    if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr == "or_":
                        for part in ast.walk(call):
                            if isinstance(part, ast.JoinedStr) and "ilike" in ast.unparse(part):
                                for value in part.values:
                                    if isinstance(value, ast.FormattedValue):
                                        yield str(path.relative_to(API)), function, ast.unparse(value.value)


def test_every_text_search_inside_an_or_goes_through_the_one_function():
    seen, bare = set(), []
    for file, function, name in _text_conditions():
        cleaned = {ast.unparse(name) for n in ast.walk(function) if isinstance(n, ast.Assign) and "typed(" in ast.unparse(n.value)
                   for t in n.targets for name in (t.elts if isinstance(t, ast.Tuple) else [t])}
        # A nested function reads the name its parent made.
        if name not in cleaned and not re.search(rf"\b{re.escape(name)} = .*typed\(", (API / file).read_text(encoding="utf-8")):
            bare.append(f"{file}: {function.name} puts {name!r} into an or() as it was typed; use core.search_text.typed")
        seen.add(file)
    assert seen == {"routers/hsn.py", "routers/firm_hsn_library.py", "routers/service_catalogue.py", "routers/search.py", "routers/relationships.py",
                    "services/ai_draft_service.py", "services/bank_matching_service.py"}, "a search was added or has gone: read it and correct this list"
    assert not bare, "\n".join(sorted(set(bare)))
