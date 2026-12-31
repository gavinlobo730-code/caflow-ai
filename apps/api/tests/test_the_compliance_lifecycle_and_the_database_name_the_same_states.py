"""The states a compliance obligation moves through are the ones the database accepts (ledger POST-A-209).

A default of `"pending"`, a word outside `compliance_records_status_check` (migration 108) and outside `VALID_TRANSITIONS`, once
passed the in-memory suite where the real table would have refused the insert. The route that carried it had no screen and was
deleted with POST-A-162; what is still worth holding is that the lifecycle's own states and the constraint's are one list. It is
asserted against the CHECK constraint's own text, so a state added to one and not the other fails here.
"""
from __future__ import annotations

import re
from pathlib import Path

from core.migration_files import in_order
from services.compliance_record_service import VALID_TRANSITIONS

_MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"


def _statuses_the_database_accepts() -> set[str]:
    """The LAST migration that defines the constraint, found by number."""
    defining = [p for p in in_order(_MIGRATIONS) if "ADD CONSTRAINT compliance_records_status_check" in p.read_text(encoding="utf-8")]
    text = defining[-1].read_text(encoding="utf-8")
    block = text.split("ADD CONSTRAINT compliance_records_status_check", 1)[1].split(";", 1)[0]
    return set(re.findall(r"'([^']+)'", block))


def test_the_lifecycle_and_the_constraint_name_the_same_states():
    accepted = _statuses_the_database_accepts()
    assert len(accepted) >= 8, accepted
    assert set(VALID_TRANSITIONS) == accepted
