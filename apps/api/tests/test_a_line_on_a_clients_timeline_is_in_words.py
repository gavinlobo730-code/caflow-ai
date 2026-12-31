"""A client's timeline is read by people, so no line written to it is built from a row's id or from a stored code (POST-A-797).

The overview of a client drew "Filing ef5fd742-8b60-49ab-bf92-1af4725d5579 status changed to ready_for_filing" and "GSTR3B GSTR-3B June 2026 due
2026-07-20". The id belongs in `entity_id`, which every such call already passes; the words are for the reader. The rule is over every call of
`timeline_service.log`, by the names of the values put into its title and its description.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

API = Path(__file__).resolve().parents[1]
SCANNED = [p for folder in ("routers", "services", "domain", "jobs") for p in sorted((API / folder).rglob("*.py"))]

#: A value whose name says it is an id or a code. `period_label`, `financial_year` and a reference or acknowledgement number are words or
#: numbers a person knows the thing by.
CODES = {"obligation_type", "new_status", "status", "event_type", "entity_type", "compliance_type"}


#: Where the stored value is itself the word a person reads, so there is no code to translate.
ALREADY_WORDS = {
    ("routers/lifecycle.py", "status"): "a proposal's and a renewal's status arrive as 'Accepted', 'Sent' and the like",
    ("routers/lifecycle.py", "entity_type"): "the kind of client, chosen from a list of words",
    ("services/compliance_record_service.py", "new_status"): "an obligation's status is stored as 'Not Started', 'Filed' and the like",
    ("services/compliance_record_service.py", "status"): "as above",
    ("services/compliance_record_service.py", "compliance_type"): "'GST', 'Income Tax' and the like, and only where the obligation has no label",
}


def _name(node: ast.AST) -> str:
    """The name a value goes by: `x.y`, `row["y"]`, `row.get("y")`, or the plain name."""
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant):
        return str(node.slice.value)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get" and node.args and isinstance(node.args[0], ast.Constant):
        return str(node.args[0].value)
    return ""


def _values(node: ast.AST) -> list[ast.AST]:
    """The values a hole may draw: every side of an `or` and of a choice. A value handed to a function is that function's to word."""
    if isinstance(node, ast.BoolOp):
        return [v for side in node.values for v in _values(side)]
    if isinstance(node, ast.IfExp):
        return _values(node.body) + _values(node.orelse)
    return [node]


def ids_and_codes(source: str) -> list[tuple[int, str]]:
    found = []
    for call in ast.walk(ast.parse(source)):
        if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr == "log"
                and isinstance(call.func.value, ast.Name) and call.func.value.id == "timeline_service"):
            continue
        words = [k.value for k in call.keywords if k.arg in ("title", "description")] + list(call.args[2:4])
        for hole in (h for w in words for h in ast.walk(w) if isinstance(h, ast.FormattedValue)):
            for value in _values(hole.value):
                name = _name(value)
                if name == "id" or name.endswith("_id") or name in CODES:
                    found.append((call.lineno, name))
    return found


def test_no_line_of_the_timeline_is_built_from_an_id_or_a_code():
    seen, wrong = set(), []
    for path in SCANNED:
        where = str(path.relative_to(API))
        for line, name in ids_and_codes(path.read_text()):
            seen.add((where, name))
            if (where, name) not in ALREADY_WORDS:
                wrong.append(f"{where}:{line} puts `{name}` in front of a person")
    assert not wrong, "\n".join(wrong)
    assert not set(ALREADY_WORDS) - seen, f"these no longer need their exception: {set(ALREADY_WORDS) - seen}"


def test_the_scan_reads_the_calls_it_is_about():
    calls = sum(path.read_text().count("timeline_service.log(") for path in SCANNED)
    assert calls >= 30, f"only {calls} calls found: the function was renamed, or the folders moved"


@pytest.mark.parametrize("written,name", [
    ('timeline_service.log(client_id=c, title="T", description=f"Filing {filing_id} moved")', "filing_id"),
    ('timeline_service.log(c, "tax", "T", f"moved to {req.new_status}", "info")', "new_status"),
    ('timeline_service.log(c, "tax", "T", f"{rec.get(\'obligation_type\', \'\')} due", "info")', "obligation_type"),
    ('timeline_service.log(c, "tax", f"Job {job[\'name\'] or job[\'id\']}", "x", "info")', "id"),
])
def test_each_spelling_of_the_fault_is_caught(written, name):
    assert [n for _line, n in ids_and_codes(written)] == [name]


def test_a_value_given_to_a_function_and_a_name_a_person_knows_are_left_alone():
    assert ids_and_codes('timeline_service.log(c, "tax", "T", f"{status_words(row.status)} for FY {row.financial_year}: {ack_number}", "info", entity_id=filing_id)') == []
