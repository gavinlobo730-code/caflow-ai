"""A payroll sentence about tax year 2026-27 names the Income-tax Act 2025, and one about 2025-26 the 1961 Act (POST-A-899).

The TDS side got one table of each provision's two names under POST-A-855. Payroll kept citing the 1961 Act for every year: the yearly
estimate, the catch-up over the months left, perquisites, the reliefs a declaration claims, the default regime, and a leaver's gratuity and
leave pay. The figures were right; the number a reader looked up was in an Act that does not govern the year.

The two halves: what each builder says for a year of either Act, and that no such sentence is written with a section number of its own.
"""
import ast
import re
from datetime import date
from pathlib import Path

import pytest

from domain.payroll import annexure2, declarations as d, leave_encashment as leave, one_time_earnings as once, settlement
from domain.tds.provisions import PROVISIONS, both, provision
from routers import payroll as payroll_mod
from services.payroll import slip_gaps
from tests import seams

API = Path(__file__).resolve().parents[1]
#: A salary provision of the 1961 Act as this product writes it.
OLD = re.compile(r"(?:§|\bs\.|\bsection )(?:192|115BAC|10\((?:5|10|10AA|13A)\)|16\((?:ia|iii)\)|24\(b\)|80CCD|80C|80D|80TTA)|(?:§|IT Act s\.)17\(|Chapter VI-A")
#: One of the 2025 Act's.
NEW = re.compile(r"\bs\.(?:16|18|19|22|124|126|202|392)\b|Schedule III|Chapter VIII|Income-tax Act 2025")


def _said(fy: str) -> list[str]:
    """Everything the builders say about one year, in the shapes that make them say it."""
    new = d.Declaration(employee_id="e", fy=fy, regime=d.REGIME_NEW, status=d.STATUS_SUBMITTED, rent_paid_declared_paise=2_00_000_00,
                        lta_declared_paise=10_000_00, home_loan_interest_declared_paise=1_00_000_00, house_property_loss_declared_paise=50_000_00,
                        items=[d.DeclarationItem(section="80C", amount_declared_paise=1_00_000_00)])
    unread = d.Declaration(employee_id="e", fy=fy, regime="??")
    old = d.Declaration(employee_id="e", fy=fy, regime=d.REGIME_OLD, status=d.STATUS_SUBMITTED)
    slips = [{"employee_id": "e", "basic_paise": 50_000_00}, {"employee_id": "f", "basic_paise": 50_000_00}]
    detail = annexure2.build_annexure_ii(
        slips=slips, employees_by_id={k: {"id": k, "name": k, "pan": "ABCCE1234F"} for k in "ef"}, financial_year=fy,
        standard_deduction_paise=75_000_00, declarations_by_employee={"e": old})
    left = date(int(fy[:4]), 9, 30)
    args = dict(amount_received_paise=5_00_000_00, average_monthly_salary_paise=60_000_00, completed_years_of_service=10, leave_days_encashed=400,
                retired_on=left, exemption_already_used_paise=0)
    unsaid = {**args, "exemption_already_used_paise": None, "average_monthly_salary_paise": None}
    retired = leave.compute(on_retirement=True, **args)
    during = leave.compute(on_retirement=False, **args)
    official = leave.compute(on_retirement=True, is_government_employee=True, **args)
    s = settlement.build(salary_to_last_day_paise=1_00_000_00, leave=retired, notice_pay_recovered_paise=10_000_00, left_on=left)
    return [*d.validate(new), *d.notices(new), *d.validate(unread), *d.notices(old), *detail.gaps, *detail.problems,
            *retired.gaps, *retired.notes, *during.notes, *official.notes, *leave.compute(on_retirement=True, **unsaid).questions, *leave.compute(on_retirement=None, **args).questions,
            *s.gaps, *[c.statute for c in s.components], *[settlement.exempt_words(k, left) for k in ("10(10)", "10(10AA)")],
            *[settlement.head_words(k, left) for k in (settlement.HEAD_17_1, settlement.HEAD_17_3)],
            *slip_gaps._withholding_rate_gap(fy)]


def test_a_year_of_the_1961_act_is_told_the_1961_acts_sections():
    said = _said("2025-26")
    assert not [t for t in said if NEW.search(t)]
    for words in ("§115BAC(1A)", "§10(13A)", "§10(5)", "§24(b)", "§115BAC(2)", "§192(1)", "§115BAC(6)", "Form 10-IEA", "§16(ia)", "§17(2)", "§17(3)",
                  "Chapter VI-A", "§10(10AA)(ii)", "§10(10AA)(i)", "IT Act s.17(1)", "§10(10)"):
        assert any(words in t for t in said), words


def test_a_year_of_the_2025_act_is_told_the_2025_acts():
    said = _said("2026-27")
    assert not [t for t in said if OLD.search(t)], [t for t in said if OLD.search(t)]
    for words in ("s.202(1)", "Table Sl. No. 11", "Table Sl. No. 8", "s.22(1)(b)", "s.202(2)", "S.392(1)", "s.202(4)", "s.19(1), Table Sl. No. 2", "s.17(1)",
                  "s.18(1)", "Chapter VIII", "Table Sl. No. 14", "Table Sl. No. 13", "s.16 of the Income-tax Act 2025", "s.16(h)"):
        assert any(words in t for t in said), words
    assert not any("10-IEA" in t for t in said), "from tax year 2026-27 the option is exercised in the return"


@pytest.mark.parametrize("kind", once.KINDS)
def test_a_one_time_payment_is_salary_under_the_act_of_the_month_it_is_paid_in(kind):
    """The labour Codes' wage rule began on 21-11-2025 and the new income-tax Act on 1 April 2026, so four months are under one and not the other."""
    before = once.statutory_defaults(kind, code_governs=False).reason
    between = once.statutory_defaults(kind, code_governs=True, month="2026-03").reason
    after = once.statutory_defaults(kind, code_governs=True, month="2026-04").reason
    unsaid = once.statutory_defaults(kind, code_governs=True).reason
    # A profit in lieu of salary is section 17(3) and not 17(1) (POST-B-166).
    where = "§17(3)" if kind in once.IN_LIEU_CLAUSE else "IT Act s.17(1)"
    assert where in before and where in between and "Income-tax Act 2025" not in before + between
    assert "of the Income-tax Act 2025" in after and where not in after and "s.17(1)" not in after
    assert where in unsaid and "of the Income-tax Act 2025 from FY 2026-27" in unsaid


def test_the_salary_details_columns_are_headed_in_the_acts_own_words():
    assert annexure2.annexure_columns("2025-26") is annexure2.ANNEXURE_II_COLUMNS
    new = annexure2.annexure_columns("2026-27")
    assert [k for _h, k in new] == [k for _h, k in annexure2.ANNEXURE_II_COLUMNS], "the same figures in the same order"
    heads = {k: h for h, k in new}
    assert heads["salary_17_1_paise"] == "Salary u/s 16" and heads["perquisites_17_2_paise"] == "Perquisites u/s 17(1)"
    assert not [h for h in heads.values() if "VI-A" in h or "17(2)" in h or "16(i" in h or "u/s 10" in h]


def test_the_declarations_list_names_each_claim_for_its_year(monkeypatch):
    seams.put(monkeypatch, "payroll", "assert_client_access", lambda *_a: None)
    ask = lambda fy: payroll_mod.list_declarations("c", fy=fy, current_user={"id": "u", "auth_user_id": "u", "firm_id": "f", "role": "Partner"})["data"]["provisions"]  # noqa: E731
    old, new = ask("2025-26"), ask("2026-27")
    assert set(old) == set(new) and set(d.VALID_SECTIONS) <= set(new)
    assert old["rent_allowance"] == "§10(13A)" and new["rent_allowance"] == "Schedule III, Table Sl. No. 11"
    assert old["80CCD(2)"] == "§80CCD(2)" and new["80CCD(2)"] == "s.124(1)"
    assert not [v for v in new.values() if OLD.search(v)]


def test_every_provision_has_a_short_form_and_names_both_acts_where_no_year_is_known():
    for name, (_old, new) in PROVISIONS.items():
        short = provision(name, fy_label="2026-27", short=True)
        assert short and not short.endswith(",") and "of the Income-tax" not in short, (name, short)
        assert new.startswith(short)
        assert "from FY 2026-27" in both(name)


# ── no sentence carries a number of its own ──────────────────────────────────

#: (file, a piece of the sentence): what still writes a 1961 number itself, and why that is right.
ALLOWED = {
    ("domain/payroll/declarations.py", "Form 10-IEA by the"): "said only for a year of the 1961 Act; the other branch has the 2025 Act's words",
    ("domain/payroll/form24q.py", "section 192(1); section 392(1) of the 2025 Act"): "names both",
    ("domain/payroll/form24q.py", "No §192 challan is recorded"): "names both",
    ("domain/payroll/gratuity.py", "§10(10)"): "that module chooses by the leaving day itself (INCOME_TAX_ACT_2025_FROM)",
    ("domain/payroll/one_time_earnings.py", "not salary under IT Act s.17(1)"): "a month before the labour Codes, so a year of the 1961 Act",
    ("domain/payroll/one_time_earnings.py", "Salary under IT Act s.17(1)(iv)"): "the same",
    ("domain/payroll/arrears.py", "section 192(2A) with Rule 21AA"): "said only for a year of the 1961 Act",
    ("domain/payroll/annexure2.py", "u/s 17("): "the headings of a year of the 1961 Act",
    ("domain/payroll/annexure2.py", "u/s 16("): "the same",
    ("domain/payroll/annexure2.py", "Chapter VI-A"): "the same",
}
_SPOKEN = re.compile(OLD.pattern + r"|u/s (?:16|17)\(")


def _sentences(path: Path):
    tree = ast.parse(seams.text(path))
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Constant) and isinstance(node.value, str)) or isinstance(parents.get(node), ast.Expr):
            continue                                                             # an expression of its own is a docstring
        yield node.lineno, node.value


def test_no_payroll_sentence_writes_a_1961_section_of_its_own():
    found, used = [], set()
    for path in [*sorted((API / "domain/payroll").glob("*.py")), API / "routers/payroll.py", *sorted((API / "services/payroll").glob("*.py"))]:
        name = str(path.relative_to(API))
        for line, text in _sentences(path):
            if not _SPOKEN.search(text) or text.startswith("could not read"):     # the second is the server's log, which no person using it reads
                continue
            keys = [k for k in ALLOWED if k[0] == name and k[1] in text]
            used.update(keys)
            if not keys:
                found.append(f"{name}:{line} {text[:110]}")
    assert not found, "Take the words from domain/tds/provisions.py, by the year:\n" + "\n".join(found)
    assert not (set(ALLOWED) - used), f"no longer written, so remove: {set(ALLOWED) - used}"
