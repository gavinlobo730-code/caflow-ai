"""Whatever reads the migration files in order reads them by NUMBER (29-12-2026, before migration 1000).

WHAT WOULD HAVE GONE WRONG
    A file name sorts as text, and as text 1000 comes before 101. Some fifty tests and the check the server makes as it starts took "the last migration that defines this" from
    `sorted(glob("*.sql"))`, and a dozen more asked for `[0-9][0-9][0-9]_*.sql` or read a number off `name[:3]`. All of them were right while every number had three digits. At
    migration 1000 the first kind would have answered with an older definition, and the second would not have seen the file: guards that pass over what they are there to judge.

WHAT THIS HOLDS
    * `core.migration_files.in_order` is the order the runner applies, over the real directory and over a made one with four digits in it;
    * a column that migration 1000 takes away is not on the list the server expects at boot;
    * nothing under `core`, `scripts` or `tests` sorts the migration files by name, asks for exactly three digits, or reads a number off the first three characters.

WHAT IT DOES NOT SEE
    A list of file names built some other way (`os.listdir`, a shell command) and sorted afterwards.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

from core.migration_files import in_order, number_of, order_of
from core.schema_guard import expected_columns_from_migrations
from scripts.db import apply_migrations as runner

API = Path(__file__).resolve().parents[1]
MIGRATIONS = API / "migrations"


def _made(tmp_path: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    return tmp_path


def test_the_order_is_the_runners_over_the_real_directory():
    assert in_order(MIGRATIONS) == [m.path for m in runner.discover_migrations()]


def test_a_number_of_four_digits_comes_after_one_of_three(tmp_path):
    where = _made(tmp_path, dict.fromkeys(("1000_d.sql", "1000_d_rollback.sql", "101_b.sql", "999_c.sql", "099_a.sql", "094_z.sql", "094_y.sql", "_helper.sql", "notes.txt"), ""))
    assert [p.name for p in in_order(where)] == ["094_y.sql", "094_z.sql", "099_a.sql", "101_b.sql", "999_c.sql", "1000_d.sql"]
    assert [p.name for p in in_order(where, rollbacks=True)][-2:] == ["1000_d.sql", "1000_d_rollback.sql"]
    assert [number_of(n) for n in ("1000_d.sql", "094_y.sql", "_helper.sql")] == [1000, 94, -1] and order_of("999_c.sql") < order_of("1000_d.sql")


def test_the_server_expects_what_the_last_migration_leaves(tmp_path):
    where = _made(tmp_path, {"999_one.sql": "ALTER TABLE public.clients ADD COLUMN IF NOT EXISTS old_thing text;",
                             "1000_two.sql": "ALTER TABLE public.clients DROP COLUMN IF EXISTS old_thing;\nALTER TABLE public.clients ADD COLUMN IF NOT EXISTS new_thing text;"})
    assert expected_columns_from_migrations(where) == {"clients": {"new_thing"}}


# ── nobody goes back to the name ─────────────────────────────────────────────

#: The patterns that name many migration files at once. One that names a number (`864_*.sql`) picks one file and its rollback, and has nothing to order.
_MANY = frozenset({"*.sql", "[0-9]*.sql", "[0-9][0-9][0-9]_*.sql", "migrations/*.sql"})
_THREE_DIGITS = "[0-9][0-9][0-9]_"


def _globs(node: ast.AST) -> list[str]:
    return [c.args[0].value for c in ast.walk(node) if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) and c.func.attr == "glob"
            and c.args and isinstance(c.args[0], ast.Constant) and isinstance(c.args[0].value, str)]


def _first_three_of_a_name(node: ast.AST) -> bool:
    """`<path>.name[:3]`."""
    return (isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute) and node.value.attr == "name" and isinstance(node.slice, ast.Slice)
            and node.slice.lower is None and isinstance(node.slice.upper, ast.Constant) and node.slice.upper.value == 3)


def _reads_a_number_off_three_characters(node: ast.AST) -> bool:
    """`int(<path>.name[:3])`, or the three compared with something: the first letters of a supplier's name are nobody's number."""
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "int":
        return bool(node.args) and _first_three_of_a_name(node.args[0])
    return isinstance(node, ast.Compare) and any(_first_three_of_a_name(side) for side in (node.left, *node.comparators))


def by_name(source: str) -> list[str]:
    """What a module does that is only right while every number has three digits."""
    found = []
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("sorted", "max", "min") and not any(k.arg == "key" for k in node.keywords):
            # A list of NUMBERS is sorted as numbers, whatever the files are called.
            numbers = any(isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id in ("int", "number_of") for a in node.args[:1] if isinstance(a, ast.GeneratorExp)
                          for c in ast.walk(a.elt))
            if not numbers and set(_globs(node)) & _MANY:
                found.append(f"line {node.lineno}: {node.func.id}() over the migration files by name")
        elif _reads_a_number_off_three_characters(node):
            found.append(f"line {node.lineno}: a number read off the first three characters of a name")
    found += [f"a pattern that asks for three digits: {p}" for p in _globs(tree) if p.startswith(_THREE_DIGITS)]
    return found


@pytest.mark.parametrize("source,caught", [
    ('for p in sorted(M.glob("*.sql")):\n    pass', True),
    ('last = sorted(p for p in M.glob("[0-9]*.sql") if "x" in p.read_text())[-1]', True),
    ('for p in M.glob("[0-9][0-9][0-9]_*.sql"):\n    pass', True),
    ('n = int(path.name[:3])', True),
    ('late = path.name[:3] >= "384"', True),
    ('code = vendor.name[:3].upper()', False),
    ('last = max((p for p in M.glob("*.sql")), key=order_of)', False),
    ('n = sorted(int(p.name.split("_")[0]) for p in M.glob("*.sql"))', False),
    ('one = next(p for p in sorted(M.glob("864_*.sql")))', False),
    ('for p in M.glob("*.sql"):\n    pass', False),
])
def test_the_rule_sees_each_way_of_going_by_name(source, caught):
    assert bool(by_name(source)) is caught, by_name(source)


def test_nothing_reads_the_migration_files_by_name():
    offenders = {}
    for root in ("core", "scripts", "tests"):
        for path in (API / root).rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            if path == Path(__file__).resolve() or "migration" not in text.lower():
                continue
            if path == API / "scripts" / "db" / "apply_migrations.py":
                continue   # the runner lists the files by name and then puts them in the order of their numbers itself (`discover_migrations`, held above)
            found = by_name(text)
            if found:
                offenders[str(path.relative_to(API))] = found
    assert not offenders, "read the files through core.migration_files.in_order (number_of for a number): " + repr(offenders)
