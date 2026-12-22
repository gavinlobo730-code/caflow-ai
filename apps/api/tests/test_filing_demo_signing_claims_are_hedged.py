"""A filing walk-through does not state WHO MUST SIGN HOW as an unqualified rule.

WHY THIS EXISTS
    Every flow in `services/filing_demo/` ends in a signature stage whose
    methods carry a one-line note, and several of those notes stated a
    requirement as fact: "Class 3 digital signature via emSigner; mandatory
    for companies and LLPs" (GSTR-1, GSTR-3B, GSTR-9) and "Digital signature
    via emBridge; mandatory for companies and audit cases (Rule 12, IT Rules
    1962)" (ITR). docs/compliance/02-gst.md §3 calls CGST Rule 26 (whether the
    COVID EVC provisos of 27-04-2021 to 31-10-2021 ever became permanent) the
    single highest-priority verification in the GST file, and the Rule 12
    citation on the ITR note belongs to a different provision (the ERI
    scheme) than the one the sentence is about. These walk-throughs are shown
    to practising CAs, so a requirement is either read from a primary source
    or said "generally" with a pointer to the portal.

    POST-A-733 (17-12-2026) read the sources: GSTN's GSTR-1, GSTR-3B and
    GSTR-9 manuals say only "select the certificate and SIGN" and name no
    signer utility, and Rule 12(3) of the Income-tax Rules 1962 says who
    furnishes how. So the GST notes say what the manuals say, and the ITR
    note states Rule 12(3), which is on the list of rules READ below.

THE RULE, NOT A LIST OF TODAY'S FLOWS
    Every signature-method note in the package is found by walking the source
    of every module in `services/filing_demo/` (a dict literal with an `otp`
    key, and the argument of `_dsc_only(...)`), so a flow added next year is
    covered the day it is written. A note that states a requirement ("must",
    "mandatory", "required", "compulsory") has to carry a hedge ("generally",
    "usually", "typically" or "confirm") or cite a rule on READ_RULES, and no
    note cites a rule that is not on it, because an unread number is the part
    nobody has checked. A rule goes on READ_RULES with the stored file that
    holds it and words of it the test finds there.

    The MCA walk-through, whose "who certifies" claims were held in its own
    test, was retired on 17-12-2026 (POST-A-476) with the TDS, PF and ESI ones.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent / "services" / "filing_demo"

REQUIREMENT = re.compile(
    r"\b(mandatory|compulsory|required|must|obligatory)\b", re.IGNORECASE)
HEDGE = re.compile(r"\b(generally|usually|typically|confirm)\b", re.IGNORECASE)
RULE_CITATION = re.compile(r"\bRule\s+\d+[A-Z]?(?:\(\d+\))?", re.IGNORECASE)
SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources"
# A rule a note may cite, with the stored text that holds it and words the test finds there (whitespace folded).
READ_RULES = {
    "Rule 12(3)": ("income-tax/income-tax-rules-1962-part-3.txt", [
        "(3) The return of income referred to in sub-rule (1) shall be furnished by a person mentioned in column (ii)",
        "2 Company In all cases. Electronically under digital signature.",
        "(a) In case of a political party; Electronically under digital signature;",
        "(a) Accounts are required to be audited under section 44AB of Electronically under digital signature;",
    ]),
    "Rule 26(1)": ("gst-notifications/11-2017-central-tax.txt", [
        "In pursuance of sub-rule (1) of rule 26 of the Central Goods and Services Tax Rules, 2017",
        "Electronic verification code generated through net banking login on the common portal;",
        "Electronic verification code generated on the common portal.",
    ]),
}


def _constant_string(node: ast.AST):
    return node.value if (isinstance(node, ast.Constant)
                          and isinstance(node.value, str)) else None


def signature_notes() -> list[tuple[str, int, str]]:
    """(module, line, note) for every literal signature-method note."""
    found: list[tuple[str, int, str]] = []
    for path in sorted(PACKAGE.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Dict):
                keys = {_constant_string(k): v
                        for k, v in zip(node.keys, node.values, strict=True)
                        if _constant_string(k) is not None}
                if "otp" in keys and "note" in keys:
                    note = _constant_string(keys["note"])
                    if note is not None:
                        found.append((path.name, node.lineno, note))
            elif (isinstance(node, ast.Call)
                  and getattr(node.func, "id", None) == "_dsc_only"
                  and node.args):
                note = _constant_string(node.args[0])
                if note is not None:
                    found.append((path.name, node.lineno, note))
    return found


def _cites_a_read_rule(note: str) -> bool:
    cited = RULE_CITATION.findall(note)
    return bool(cited) and all(c in READ_RULES for c in cited)


def unqualified_requirements(notes) -> list[str]:
    return [f"{m}:{line}: {note!r}" for m, line, note in notes
            if REQUIREMENT.search(note) and not HEDGE.search(note)
            and not _cites_a_read_rule(note)]


def rule_citations(notes) -> list[str]:
    """Citations of a rule that is not on READ_RULES."""
    return [f"{m}:{line}: {note!r}" for m, line, note in notes
            if any(c not in READ_RULES for c in RULE_CITATION.findall(note))]


def test_the_scan_finds_the_signature_notes_it_is_meant_to_judge():
    """Vacuity floor: the GST returns and the ITR each carry at least two
    methods, so a refactor that hides the notes from the walk (a builder
    function, a variable) fails here instead of passing the rule below over
    nothing. (The TDS statement and MCA carried theirs until their
    walk-throughs were retired on 17-12-2026, POST-A-476.)"""
    notes = signature_notes()
    modules = {m for m, _, _ in notes}
    assert {"gstr1.py", "gstr3b.py", "gstr9.py", "itr.py"} <= modules, modules
    assert len(notes) >= 8, len(notes)


def test_no_signature_note_states_a_requirement_without_a_hedge():
    """"Mandatory for companies and LLPs" is a reading of CGST Rule 26 that
    the compliance file records as unsettled; a note may say what is
    generally expected and send the reader to the portal, and may not
    legislate."""
    assert unqualified_requirements(signature_notes()) == []


def test_no_signature_note_cites_a_rule_it_has_not_read():
    assert rule_citations(signature_notes()) == []


def test_every_rule_a_note_may_cite_is_stored_and_says_what_it_is_cited_for():
    for rule, (path, words) in READ_RULES.items():
        text = " ".join((SOURCES / path).read_text(encoding="utf-8").split())
        for w in words:
            assert w in text, f"{rule}: {w!r} is not in {path}"


def test_the_dsc_notes_still_say_what_the_method_is():
    """Correcting is not deleting: each note says what the method is, in the
    source's words. The GST manuals say select the certificate and sign (and
    name no signer utility, so neither emSigner nor a certificate class is
    claimed); the ITR note says digital signature and states Rule 12(3)."""
    by_module: dict[str, list[str]] = {}
    for m, _, note in signature_notes():
        by_module.setdefault(m, []).append(note)
    for gst, manual in (("gstr1.py", "GSTR-1"), ("gstr3b.py", "GSTR-3B"), ("gstr9.py", "GSTR-9")):
        assert any("certificate" in n and " sign" in n and f"{manual} manual" in n
                   for n in by_module[gst]), gst
        assert not any("emSigner" in n or "Class 3" in n for n in by_module[gst]), gst
    assert any("Digital signature" in n and "Rule 12(3)" in n for n in by_module["itr.py"])
    assert not any("emBridge" in n for n in by_module["itr.py"])


def test_the_detectors_catch_the_notes_that_were_removed():
    """The negative control, kept: the two detectors must flag the sentences
    these flows used to carry."""
    removed = [
        ("gstr3b.py", 1, "Class 3 digital signature via emSigner; mandatory "
                         "for companies and LLPs"),
        ("itr.py", 2, "Digital signature via emBridge; mandatory for "
                      "companies and audit cases (Rule 12, IT Rules 1962)"),
    ]
    assert len(unqualified_requirements(removed)) == 2
    assert len(rule_citations(removed)) == 1
    unread = [("gstr1.py", 4, "Companies must use DSC (Rule 26 of the CGST Rules)")]
    assert len(unqualified_requirements(unread)) == 1 and len(rule_citations(unread)) == 1
    read = [("itr.py", 5, "Rule 12(3) says who must use it: a company always")]
    assert unqualified_requirements(read) == [] and rule_citations(read) == []
    hedged = [("gstr3b.py", 3, "Companies and LLPs are generally expected to "
                               "use DSC; confirm on the GST portal")]
    assert unqualified_requirements(hedged) == []
