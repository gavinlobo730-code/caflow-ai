"""EVERY DEFAULT OF A REQUEST IS A FACT THE SCREEN MUST SAY, OR AN OPTION WITH A REASON (POST-A-998).

`models/said.py` says why. A default answers for a caller that said nothing, and for a fact about the client's affairs that is the product making one up: a bill
line's 18 per cent. GST, a salary template's 5 per cent. of leave travel, a person resident in India and under sixty. 188 of them stood in 50 files on
2-1-2027, and the screens were leaving 27 unsaid without anybody seeing it. So each field that states a fact is `fact(...)`, which the browser's contract asks
for with no question mark, and each that does not is named below with what kind of option it is.

WHAT THIS DOES NOT SEE. An amount that defaults to 0, and a blank or an empty list: an amount left out is read as none of it, and whether that is right is each
form's own question. A default inside a service or an engine, which a caller written in Python may meet. And a screen that says a fact nobody told it (a box that
starts on an answer): that is the browser's half, and the drive scenarios hold the ones that were found.
"""
from __future__ import annotations

import ast
import pathlib
import re

API_ROOT = pathlib.Path(__file__).resolve().parents[1]

#: The kind of option, and the fields that are one. Keyed by the field's name; `Class.field` where the word means something else in another request.
OPTIONS: dict[str, tuple[str, ...]] = {
    "only look, do not save; or save although it was warned about": (
        "dry_run", "is_dry_run", "preview", "force", "resend", "confirmed", "in_addition", "acknowledge_stale", "acknowledge_incomplete", "limit", "only_trusted", "on_portal"),
    "the person's own act, which has not been done until the request says it has": (
        "ca_approved", "approve", "reviewed", "consent", "proofs_verified", "form_facts_checked"),
    "where the record itself starts: in use, a draft, open, the first stage": (
        "is_active", "status", "stage", "entry_type", "kyc_status", "source", "provider", "is_test", "is_default", "is_pinned", "create_onboarding", "open_sign_in"),
    "how a thing is ordered, sorted, drawn or worded, and no figure rests on it": (
        "priority", "default_priority", "severity", "visibility", "is_urgent", "category", "QuestionListIn.purpose", "context_type", "from_ca", "template_type", "logo_position", "header_style",
        "footer_style", "signature_placement", "group_by", "true_label", "false_label", "use_as_narration"),
    "a setting of a rule, a reminder or a schedule the person is making, shown in its own box": (
        "match_field", "match_operator", "value_type", "logic", "due_hours", "delay_hours", "days", "day_of_month", "derive_category", "include_amendments"),
    "a tick for the exception, whose absence the screen shows as the ordinary case": (
        "from_midday", "until_midday", "round_off_enabled", "quantity_is_provisional"),
    "nothing stated, which the rule reads as nothing stated: the two States then decide (domain/gst/inter_state)": ("is_inter_state",),
    "asked of one kind of person or client alone, by the screen that is for it, and read for nobody else": (
        "fixed_term_contract_expired", "fixed_term_one_year_though_left_early", "company_is_registered_charity", "claimed_specified_deduction", "is_expired"),
}
KIND_OF = {name: kind for kind, names in OPTIONS.items() for name in names}


def _listed(name: str, where: str) -> bool:
    return name in KIND_OF or f"{where.split(':')[1]}.{name}" in KIND_OF


def _states_something(default: ast.expr) -> bool:
    """A yes, a no, a word or a number other than nought. None, a blank and 0 say nothing was given."""
    if not isinstance(default, ast.Constant):
        return False
    v = default.value
    if isinstance(v, bool):
        return True
    return v is not None and v is not Ellipsis and v not in ("", 0)


def _default_of(value: ast.expr) -> tuple[ast.expr, bool] | None:
    """The default of a field, and whether it is marked a fact."""
    if isinstance(value, ast.Call):
        name = getattr(value.func, "id", "")
        if name == "fact":
            return value.args[0], True
        if name == "Field":
            given = value.args[0] if value.args else next((k.value for k in value.keywords if k.arg == "default"), None)
            return None if given is None else (given, False)
        return None
    return value, False


def _answers_a_request(path: pathlib.Path) -> bool:
    """The models of what the API ANSWERS are not requests."""
    return not path.name.endswith("_answers.py") and path.name != "answers.py"


def found(root: pathlib.Path = API_ROOT) -> dict[str, dict[str, bool]]:
    """{field name: {"file:Class": marked a fact}} for every default of a request model that states something."""
    out: dict[str, dict[str, bool]] = {}
    for path in sorted([*(root / "models").glob("*.py"), *(root / "routers").glob("*.py")]):
        if not _answers_a_request(path):
            continue
        for cls in [n for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))) if isinstance(n, ast.ClassDef)]:
            for line in cls.body:
                if not (isinstance(line, ast.AnnAssign) and isinstance(line.target, ast.Name) and line.value is not None) or "ClassVar" in ast.unparse(line.annotation):
                    continue
                default = _default_of(line.value)
                if default and _states_something(default[0]):
                    out.setdefault(line.target.id, {})[f"{path.name}:{cls.name}"] = default[1]
    return out


def test_every_default_is_a_fact_or_an_option_with_a_reason():
    unexplained = {f"{where}.{name}" for name, places in found().items() for where, is_fact in places.items() if not is_fact and not _listed(name, where)}
    assert not unexplained, (
        "A request's default answers for a caller that said nothing. Mark it `fact(...)` (models/said.py) so a screen must say it, or name it in OPTIONS with the "
        f"kind of option it is: {sorted(unexplained)}")


def test_an_option_is_not_also_a_fact_and_every_one_listed_is_still_there():
    places = found()
    here = set(places) | {f"{where.split(':')[1]}.{name}" for name, w in places.items() for where in w}
    assert not set(KIND_OF) - here, f"no longer a default of any request, so take it off the list: {sorted(set(KIND_OF) - here)}"
    both = {name for name, where in places.items() if name in KIND_OF and any(where.values())}
    assert not both, f"the same word is an option in one request and a fact in another, so a reader cannot tell which it is: {sorted(both)}"


def test_the_scan_finds_the_facts_it_is_for():
    """Vacuity: the marks are there in number, and the ones that mattered most are among them."""
    places = found()
    facts = {name for name, where in places.items() if any(where.values())}
    assert sum(sum(w.values()) for w in places.values()) > 120
    assert {"gst_rate_percent", "itc_eligible", "is_resident", "is_senior_citizen", "disposal_type", "minor_head"} <= facts


def test_a_fact_has_no_question_mark_in_the_browsers_contract():
    contract = (API_ROOT.parent / "web" / "contract" / "routes.generated.ts").read_text(encoding="utf-8")
    line = re.search(r"type PurchaseNoteLineIn = \{(.*?)\n\}", contract, re.S)
    assert line and re.search(r"\bitc_eligible: boolean", line.group(1)), "a note line whose credit was never said would pass the type checker"
    assert re.search(r"\bblocked_credit_reason\?:", line.group(1)), "what is not a fact keeps its question mark"


def test_the_rule_sees_a_new_default_however_it_is_written(tmp_path):
    (tmp_path / "models").mkdir()
    (tmp_path / "routers").mkdir()
    (tmp_path / "models" / "x.py").write_text(
        "class A(BaseModel):\n    a: bool = True\n    b: int = Field(12, ge=0)\n    c: str = Field(default='Sale')\n    d: float = fact(18.0)\n"
        "    e: int = 0\n    f: str = ''\n    g: bool = Field(default=False)\n    h: int = Field(ge=0)\n", encoding="utf-8")
    (tmp_path / "models" / "x_answers.py").write_text("class B(BaseModel):\n    z: bool = True\n", encoding="utf-8")
    assert {name: list(places.values()) for name, places in found(tmp_path).items()} == {"a": [False], "b": [False], "c": [False], "d": [True], "g": [False]}
