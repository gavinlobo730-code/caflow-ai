"""The control accounts carry a key and the posting kernel asks it within the client's own chart (POST-B-174, migration 827).

The kernel finds a control ledger by `system_account_key` first and by its name pattern only for an unkeyed chart. Three rules here:
the key lookup is the client's own keyed ledger, then the firm's, and never another client's (it used to be firm-wide); a firm
onboarded from today is seeded with every control key on the standard chart's own row; and the vocabulary's patterns are the ones the
kernel itself searches with, so a stamped key finds what the name found.
"""
from __future__ import annotations

import ast
import inspect
from pathlib import Path

from domain.accounting import control_accounts as C
from domain.gst import tax_control_accounts
from services import coa_seed_service as seed
from services.phase2_journal_service import phase2_journal_service as K

API = Path(__file__).resolve().parents[1]
FIRM, CLIENT, OTHER = "f1", "c1", "c2"


class _Q:
    def __init__(self, rows):
        self.rows, self.eqs, self.scope, self.null, self.like = rows, [], None, [], None

    def select(self, *a, **k): return self
    def limit(self, *a, **k): return self

    def eq(self, col, val):
        self.eqs.append((col, val))
        return self

    def or_(self, expr):
        self.scope = expr
        return self

    def is_(self, col, val):
        self.null.append(col)
        return self

    def ilike(self, col, pattern):
        self.like = pattern.strip("%").lower()
        return self

    def execute(self):
        out = [r for r in self.rows if all(r.get(c) == v for c, v in self.eqs)]
        if self.scope:
            client = self.scope.split("client_id.eq.")[1].split(",")[0]
            out = [r for r in out if r.get("client_id") in (client, None)]
        out = [r for r in out if all(r.get(c) is None for c in self.null)]
        if self.like:
            out = [r for r in out if self.like in (r.get("account_name") or "").lower()]

        class R:
            data = out
        return R()


class DB:
    def __init__(self, rows):
        self.rows = rows

    def table(self, name):
        assert name == "chart_of_accounts"
        return _Q(self.rows)


def _row(id_, *, client=None, key=None, name="Trade Receivables"):
    return {"id": id_, "firm_id": FIRM, "client_id": client, "system_account_key": key, "is_active": True, "account_name": name}


def test_another_clients_keyed_ledger_is_never_the_answer():
    db = DB([_row("theirs", client=OTHER, key="ar"), _row("firm", key="ar")])
    assert K._find_account(db, FIRM, CLIENT, "%Trade Receivable%", system_key="ar") == "firm"


def test_the_clients_own_keyed_ledger_wins_over_the_firms():
    db = DB([_row("firm", key="ar"), _row("own", client=CLIENT, key="ar")])
    assert K._find_account(db, FIRM, CLIENT, "%Trade Receivable%", system_key="ar") == "own"


def test_an_unkeyed_chart_is_still_found_by_its_name():
    db = DB([_row("named", name="Trade Receivables")])
    assert K._find_account(db, FIRM, CLIENT, "%Trade Receivable%", system_key="ar") == "named"


def test_a_new_firm_is_seeded_with_every_control_key_on_the_standard_row():
    keyed = {name: seed.standard_key(code, name) for code, name, _t, _s in seed.STANDARD_COA}
    seeded = (*C.ALL, *C.GST_INPUT_BY_HEAD)
    for ledger in seeded:
        assert keyed.get(ledger.name) == ledger.key, ledger.key
        assert any(code == ledger.code and name == ledger.name and atype == ledger.account_type
                   for code, name, atype, _s in seed.STANDARD_COA), ledger.key
    # nothing else on the chart picked up a control key by accident
    assert sorted(k for k in keyed.values() if k and not k.startswith("payroll_")) == sorted(ledger.key for ledger in seeded)


def test_each_vocabulary_pattern_is_one_the_kernel_itself_searches_that_key_with():
    asked: dict[str, set[str]] = {}
    for f in list((API / "services").rglob("*.py")) + list((API / "domain").rglob("*.py")):
        try:
            tree = ast.parse(f.read_text())
        except (SyntaxError, UnicodeDecodeError):
            continue
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("_find_account", "find_account"):
                pattern = next((a.value for a in n.args if isinstance(a, ast.Constant) and isinstance(a.value, str) and "%" in a.value),
                               None)
                key = next((k.value.value for k in n.keywords if k.arg == "system_key" and isinstance(k.value, ast.Constant)), None)
                if pattern and key:
                    asked.setdefault(key, set()).add(pattern)
    # The input-tax ledger is found by a finder of its own, because there may be one for each head (POST-B-176): the same key and name.
    finder = inspect.getsource(K.gst_input_ledgers)
    assert "tax_control_accounts.INPUT_KEYS" in finder and "tax_control_accounts.INPUT_NAME" in finder
    assert {C.GST_INPUT.key, *(ledger.key for ledger in C.GST_INPUT_BY_HEAD)} == tax_control_accounts.INPUT_KEYS
    asked.setdefault(C.GST_INPUT.key, set()).add(tax_control_accounts.INPUT_NAME)
    for ledger in C.ALL:
        assert ledger.pattern in asked.get(ledger.key, set()), (ledger.key, sorted(asked.get(ledger.key, set())))
