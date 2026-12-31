"""Every obligation the calendar can hold has one name, served to every screen (POST-A-687).

WHAT WAS WRONG
    The client's compliance calendar and the Upcoming list on its overview showed the stored key ("GSTR1", "GSTR3B",
    "TDS_SALARY_DEP…", "ESI_DEPOSIT"; seen on the demo company on 7-12-2026 IST) where a CA expects "GSTR-1" or "TDS deposit —
    salaries". The key is stable on purpose (the generator deduplicates on it), so what was missing is a name.

WHAT THIS HOLDS
    * every key the generator, the hand-added door and the status rules can write is in `domain/compliance_names`, read from the
      code rather than listed here, so a new obligation without a name fails;
    * a name is words a person reads, never the key itself (except "TDS", which is both);
    * the route serves exactly that list.
"""
from __future__ import annotations

import ast
from pathlib import Path

from domain.compliance_names import OBLIGATION_NAMES, name_of

API = Path(__file__).resolve().parents[1]
GENERATOR = API / "services" / "compliance_obligation_service.py"
RULES = API / "services" / "compliance_record_service.py"
NAMED_SETS = {"RETURN_OBLIGATION_TYPES", "REOPENABLE_OBLIGATION_TYPES", "NOT_REQUIRABLE_OBLIGATION_TYPES",
              "NO_TAX_DEDUCTED_OBLIGATION_TYPES"}


def _keys_the_code_writes() -> set[str]:
    keys: set[str] = set()
    for path in (GENERATOR, RULES):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            # _spec("GSTR1", ...): the generator's one constructor of an obligation
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "_spec" and node.args:
                first = node.args[0]
                if isinstance(first, ast.Constant) and isinstance(first.value, str):
                    keys.add(first.value)
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                names = {getattr(t, "id", None) for t in targets}
                value = node.value
                if names & {"_PAYROLL_OBLIGATION_TYPE"} and isinstance(value, ast.Dict):
                    keys |= {v.value for v in value.values if isinstance(v, ast.Constant)}
                if names & {"HAND_ADDED_RETURNS"} and isinstance(value, ast.Dict):
                    keys |= {k.value for k in value.keys if isinstance(k, ast.Constant)}
                if names & NAMED_SETS and isinstance(value, ast.Call) and value.args:
                    keys |= {e.value for e in ast.walk(value.args[0]) if isinstance(e, ast.Constant) and isinstance(e.value, str)}
    return keys


def test_the_code_writes_the_keys_this_test_reads():
    keys = _keys_the_code_writes()
    assert {"GSTR1", "GSTR3B", "TDS_SALARY_DEPOSIT", "ESI_DEPOSIT", "EPF_DEPOSIT", "TDS24Q", "MCA_AOC4"} <= keys, keys


def test_every_key_the_calendar_can_hold_has_a_name():
    missing = sorted(_keys_the_code_writes() - set(OBLIGATION_NAMES))
    assert not missing, f"obligation keys with no name in domain/compliance_names.py: {missing}"


def test_a_name_is_words_and_not_the_key():
    for key, name in OBLIGATION_NAMES.items():
        assert name.strip(), key
        if key != "TDS":
            assert name != key and "_" not in name, f"{key} is named {name!r}"
    assert name_of("GSTR3B") == "GSTR-3B" and name_of("TDS_SALARY_DEPOSIT") == "TDS deposit — salaries"
    assert name_of("SOMETHING_NEW") == "SOMETHING_NEW" and name_of(None) == ""


def test_the_route_serves_the_list():
    from routers.compliance_ops import obligation_names
    out = obligation_names(current_user={"firm_id": "f", "role": "Partner"})
    assert out["success"] and out["data"]["names"] == OBLIGATION_NAMES
