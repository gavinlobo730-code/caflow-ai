"""The migration files in the order they are applied: by NUMBER, then by name.

A file name sorts as text, and as text 1000 comes before 101. A reader that took "the last migration that defines this function" from `sorted(glob("*.sql"))` was right
while every number had three digits; from migration 1000 on it would answer with an older definition, and one that asked for `[0-9][0-9][0-9]_*.sql` would not see the new
file at all. `scripts/db/apply_migrations.py` has always ordered by the number. Everything else that reads the files in order asks here
(`tests/test_migration_files_are_read_in_the_order_they_are_applied.py`).
"""
from __future__ import annotations

import re
from pathlib import Path

_NUMBER = re.compile(r"^(\d+)_")


def number_of(path: "Path | str") -> int:
    """The number a migration's file name starts with; -1 for a file that has none."""
    found = _NUMBER.match(Path(path).name)
    return int(found.group(1)) if found else -1


def order_of(path: "Path | str") -> tuple[int, str]:
    """What a migration file is sorted by."""
    return number_of(path), Path(path).name


def in_order(directory: Path, *, rollbacks: bool = False) -> list[Path]:
    """Every numbered migration file of a directory in the order it is applied. A rollback stands after its migration and is left out unless it is asked for: the runner
    never applies one."""
    files = (p for p in directory.glob("*.sql") if number_of(p) >= 0 and (rollbacks or "rollback" not in p.name))
    return sorted(files, key=order_of)
