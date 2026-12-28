"""A tax screen's own labels name their sections in the Act of the year the screen is on (POST-B-119).

The server says its sentences for the year asked about (`domain/income_tax/act_2025_places.py`), and a label a screen draws is looked up in a file written
from the same table. This holds the two together from the side that owns the table: a label handed over and not written, or written and changed since, fails;
and so does a section number put on one of these screens without handing it over, unless it is on the list below with the reason.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

from domain.income_tax.act_2025_places import FROM_YEAR, in_label_words
from domain.tds.vocabulary import ACT_2025, act_for_fy
from scripts import write_act_words as words

WEB = Path(__file__).resolve().parents[2] / "web"
SCREENS = sorted([*WEB.glob("components/tax/*.tsx"), *WEB.glob("app/clients/[[]id[]]/tax/**/*.tsx"), *(p for p in WEB.glob("lib/tax/*.ts") if ".test." not in p.name)])

#: The screens whose section numbers are not handed over, with why.
STAYS = {
    "MinimumTaxAnswer.tsx": "the credit of the 1961 Act by its own name, set off under s. 206(3) of the 2025 Act, which it says",
    "Section80jjaa.tsx": "each label names the section in both Acts",
    "CarriedOver43bh.tsx": "a disallowance of a bill's own earlier year, under the 1961 Act",
    "ItNoticesTracker.tsx": "a notice is recorded under the section it was issued under, of any year",
    "LossAssessmentModal.tsx": "an order of an earlier year, under the section printed on it",
    "Form3cdRegister.tsx": "Form 3CD is the 1961 Act's form; a year of the 2025 Act is answered on Form No. 26 by the server",
    "filing/page.tsx": "the return in force is of the 1961 Act until the forms for tax year 2026-27 are notified; the server names a later year's sections",
    "tax/page.tsx": "the due dates of the returns now being filed, for FY 2025-26",
    "clientTaxDirectory.ts": "the list of a client's tax screens, each of which serves every year",
    "TaxAuditTracker.tsx": "the list covers every year and names both Acts; the entry form's own labels are handed over",
    "CapitalGains.tsx": "the register covers every year, and the reinvestment note names both Acts; the two forms' own labels are handed over",
    "Msme43bh.tsx": "sections 15 and 16 of the MSMED Act 2006",
    "RetirementBenefitLines.tsx": "section 25F(b) of the Industrial Disputes Act 1947, which both Acts' retrenchment exemption names",
}
#: Where a screen hands some over and keeps others, the ones it keeps: nothing else in the file may stay.
KEPT = {
    "TaxAuditTracker.tsx": ["Under §44AD(1) or §44ADA(1); from FY 2026-27, as per s.58(2) or s.61(2) of the Income-tax Act 2025", "§44AD (s.58(2) Table Sl. No. 1)", "§44ADA (s.58(2) Table Sl. No. 3)", "§44AE (s.58(2) Table Sl. No. 2)",
                            "§44BB (s.61(2) Table Sl. No. 5)", "§44BBB (s.61(2) Table Sl. No. 4)", "(§44AD(4); s.58(7))", "(Explanation (ii) to §44AB; section 63(5) of the 2025 Act",
                            "Section 44AB; section 63 of the Income-tax Act 2025"],
    "CapitalGains.tsx": [">s.54<", "those of sections 54, 54B, 54EC and 54F of the Income-tax Act 1961 (sections 82, 83, 85 and 86 of the Income-tax Act 2025",
                         "of bonds under s. 54EC within six months", "within two years under s. 54B", "cost that ss. 54 and 54F count", "IT Act Section 48 — Base year"],
    "RetirementBenefitLines.tsx": ["the sum under section 25F(b)", "Sum under section 25F(b), Industrial Disputes Act (₹)"],
    "Msme43bh.tsx": ["MSMED §15", "MSMED §16", "so §16 charges nothing", ">§15 limit<"],
}
_COMMENT = re.compile(r"/\*.*?\*/|(?<![:\"'])//[^\n]*", re.S)
_SECTION = re.compile(r"(?:§|\b[Ss]ections? |\bss?\. ?|u/s )\d+[A-Z]{0,4}|(?<![\w\"'§_])(?:80[A-Z]{1,4}|87A|115[A-Z]{2,4}|234[A-F]|44A[A-E]{1,2}|54[A-Z]{1,2}|111A|112A)(?![\w\"'])")


def _name(path: Path) -> str:
    return next((k for k in STAYS if str(path).endswith("/" + k)), path.name)


def _left(path: Path) -> list[str]:
    text = words._HANDED.sub("", _COMMENT.sub("", path.read_text(encoding="utf-8")))
    text = re.sub(r"\s+", " ", text)
    for kept in KEPT.get(_name(path), []):
        assert kept in text, f"{path.name} no longer says {kept!r}: take it off the list"
        text = text.replace(kept, "")
    return [text[max(0, m.start() - 40):m.end() + 40] for m in _SECTION.finditer(text)]


def test_the_file_the_screens_read_is_the_tables():
    assert words.OUT.read_text(encoding="utf-8") == words.wanted(), "run: cd apps/api && python3 -m scripts.write_act_words"
    assert len(words.labels()) > 150


def test_the_script_says_so_too():
    done = subprocess.run([sys.executable, "-m", "scripts.write_act_words", "--check"], cwd=words.WEB.parent / "api", capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr


def test_the_year_the_screens_change_at_is_the_acts_first():
    assert act_for_fy(FROM_YEAR) == ACT_2025 and act_for_fy("2025-26") != ACT_2025


def test_no_section_on_these_screens_is_left_out():
    assert len(SCREENS) > 25
    left = {}
    for path in SCREENS:
        if _name(path) in STAYS and _name(path) not in KEPT:
            continue
        found = _left(path)
        if found:
            left[path.name] = found
    assert not left, f"hand these to say(...) with the screen's year, or give the reason: {left}"
    named = {_name(p) for p in SCREENS}
    assert set(STAYS) <= named and set(KEPT) <= set(STAYS)
    quiet = [k for k in STAYS if k not in KEPT and not any(_left(p) for p in SCREENS if _name(p) == k)]
    assert not quiet, f"nothing on these names a section any more: {quiet}"


def test_a_label_keeps_the_number_the_person_knows():
    assert in_label_words("§80C — own savings (₹)") == "§123 (was §80C) — own savings (₹)"
    assert in_label_words("§44AE — goods carriages") == "§58(2) (Table: Sl. No. 2; was §44AE) — goods carriages"
    assert in_label_words("House rent allowance — §10(13A), for the year") == "House rent allowance — Schedule III (Table: Sl. No. 11; was §10(13A)), for the year"
    assert in_label_words("IT Act §139(1), Explanation 2(aa) — a report under §92E is required.").startswith("§263(1)(c) (Table: Sl. No. 1), 2025 Act — a report under §172")
    assert in_label_words("Declared income") == "Declared income"
