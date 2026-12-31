"""A PAN that can be nobody's is not a PAN (POST-A-078).

The Department's FAQs on PAN (stored) give its structure: a fourth letter from ten, and four digits from 0001 to 9999. About a dozen
modules held the shape alone, so AAAAA0000A and ABCDE1234F were PANs: tax was deducted at the ordinary rate from a payee recorded under
one, where s.206AA(6) of the 1961 Act deems an invalid PAN not furnished, and two payees under one dummy were added up as one person.
"""
from __future__ import annotations

import pathlib
import re

import pytest

from domain.validators import validate_pan
from domain import pan as rule
from domain.demo import fixture
from domain.tds import manual_register
from domain.tds.tds_computer import has_pan
from domain.tds.tds_validator import TDSValidator

_API = pathlib.Path(__file__).resolve().parents[1]
_FAQS = _API.parents[1] / "docs" / "compliance" / "sources" / "income-tax" / "faqs-on-permanent-account-number.txt"
REAL = ["ALWPG5809L", "AABCU9603R", "AAAFA0001A", "ZZZTZ9999Z", " alwpg5809l "]
NOBODYS = ["AAAAA0000A", "ABCDE1234F", "AAAKA1234A", "ABCPE0000F"]


def test_the_ten_letters_and_the_digits_are_the_departments():
    said = " ".join(_FAQS.read_text(encoding="utf-8").split())
    paragraph = said[said.index("The fourth character of PAN represents the status"):said.index("Fifth character of PAN")]
    assert set(re.findall(r'"([A-Z])" stands for', paragraph)) == set(rule.HOLDER_KINDS)
    assert "sequential numbers running from 0001 to 9999" in said and "alphabetic series running from AAA to ZZZ" in said


@pytest.mark.parametrize("value", REAL)
def test_a_pan_the_department_could_have_issued_is_one(value):
    assert rule.pan_problem(value) is None and validate_pan(value) is None and has_pan(value)


@pytest.mark.parametrize("value", NOBODYS)
def test_one_it_could_not_have_is_refused_everywhere_and_counts_as_none(value):
    assert "cannot be a PAN" in (rule.pan_problem(value) or "") and validate_pan(value) == rule.pan_problem(value)
    assert not has_pan(value), "s.206AA(6): an invalid PAN is one not furnished"
    assert manual_register.usable_pan_key(value) is None, "two payees typed under one dummy are not one payee"
    assert not TDSValidator.validate_pan(value)


def test_the_words_a_payee_without_a_pan_is_filed_under_still_pass_the_statement():
    assert TDSValidator.validate_pan("PANNOTAVBL") and TDSValidator.validate_pan("PANAPPLIED")
    assert not has_pan("PANNOTAVBL") and not has_pan("PANAPPLIED") and not has_pan(None) and not has_pan("")


def test_the_shape_is_written_once():
    """The rule, not the dozen files it was in: nothing else on the server spells a whole PAN as a pattern. The redactor hides anything
    shaped like one on purpose, and the certificate reader finds one inside a line of text."""
    pattern = re.compile(r"\[A-Z\]\{5\}(?:\[0-9\]|\\d)\{4\}\[A-Z\](?:\{1\})?(?!\[)")
    allowed = {"domain/pan.py", "domain/ai/redaction.py", "routers/salary_tds_certificates.py",
               # The two read the Department's own statement and say when its PAN is not one; they judge the shape a file prints.
               "domain/income_tax/ais.py", "domain/income_tax/form26as_matcher.py"}
    found = set()
    for folder in ("core", "middleware", "domain", "models", "routers", "services", "jobs"):
        for path in (_API / folder).rglob("*.py"):
            code = "\n".join(line.split("#", 1)[0] for line in path.read_text(encoding="utf-8").splitlines())
            if pattern.search(code):
                found.add(str(path.relative_to(_API)))
    assert found == allowed, f"ask domain/pan instead: {sorted(found - allowed)}; gone from the list: {sorted(allowed - found)}"


def test_every_pan_the_demo_and_the_robot_use_could_be_somebodys():
    from scripts.robot_ca import company

    text = repr(fixture.build("2025-26"))
    pans = set(re.findall(r"(?<![A-Z0-9])([A-Z]{5}[0-9]{4}[A-Z])(?![A-Z0-9])", text)) | {
        g[2:12] for g in re.findall(r"(?<![A-Z0-9])(\d{2}[A-Z]{5}[0-9]{4}[A-Z][0-9A-Z]Z[0-9A-Z])(?![A-Z0-9])", text)}
    assert len(pans) > 40
    assert not {p for p in pans | {company.COMPANY_PAN} if not rule.is_pan(p)}


def test_a_company_in_the_demo_has_a_companys_letter_and_its_people_have_an_individuals():
    assert fixture._pan_letters_for("Ravindra Packaging Private Limited", "ABCDE") == "ABCCR"
    assert fixture._pan_letters_for("Hinjewadi Facilities LLP", "ABCDE") == "ABCFH"
    assert fixture._pan_letters_for("Ganesh Transport", "ABCDE") == "ABCPE"
    assert fixture._pan_letters_for("Rohan Kulkarni", "ABCDE", individual=True) == "ABCPK"
