"""The TDS sentences a person reads on a screen are the stored texts' own (POST-A-732, the TDS pass, area 3, read 24-12-2026).

WHAT WAS WRONG, each against the text that settles it
    * The bank-rule screen (and the brief the AI is given) said tax not deducted from a resident "disallows the whole expense under
      s.40(a)(ia)". The clause says "thirty per cent of any sum payable to a resident"; the whole sum is s.40(a)(i)'s, a payment to
      a non-resident. The 2025 Act keeps the two apart as s.35(b)(i) and (ii).
    * The bill editor said "TDS is always deducted in ₹ per IT Act §194". Section 194 is dividends. What the law says about a sum
      payable in a foreign currency is rule 26 of the 1962 Rules and rule 207 of the 2026 Rules: the State Bank of India's telegraphic
      transfer buying rate on the day the tax is required to be deducted. The product used the bill's own rate and said so; since
      POST-A-859 a bill may carry that rate beside its own, and the server says which one the tax was worked at.
    * The client's own TDS was to be reconciled by typing "each deductee line from Form 26AS". Rule 114-I uploads that statement in
      the registered account of the ASSESSEE it is about, so it is the vendor's, not the deductor's.
    * A challan's late fee was said to be worked out by the Deposit Due panel, which works out interest only.
    * "IT Act Section 194" stood for the whole chapter, and a person was sent to file 24Q, 26Q and 27Q, or issue Form 16 and 16A, in a
      year whose forms are 138, 140, 144, 130 and 131.
    * Form 26AS was to be pasted from a PDF turned into text. The reader splits on tabs and | only, and refuses such a paste.
    * A foreign supplier's tax number was "required on 27Q without a PAN"; it is needed only where the rate is below 20%.
"""
from __future__ import annotations

import pathlib
import re

import pytest

_ROOT = pathlib.Path(__file__).resolve().parents[3]
_SOURCES = _ROOT / "docs/compliance/sources/income-tax"


def _flat(pattern: str) -> str:
    return " ".join(" ".join(p.read_text(encoding="utf-8", errors="ignore").split()) for p in sorted(_SOURCES.glob(pattern)))


def _screen(path: str) -> str:
    return " ".join((_ROOT / path).read_text(encoding="utf-8").replace("&apos;", "'").split())


def test_the_texts_these_screens_rest_on():
    act61, act25 = _flat("ita-1961-pages-*.txt"), _flat("income-tax-act-2025.txt")
    assert "(ia) thirty per cent of any sum payable to a resident, on which tax is deductible at source under Chapter XVII-B" in act61
    assert "(b)(i) 30% of any sum payable to a resident, on which tax is deductible at source under Chapter XIX-B" in act25
    r62, r26 = _flat("income-tax-rules-1962-part-*.txt"), _flat("income-tax-rules-2026-pages-*.txt")
    assert "shall be the telegraphic transfer buying rate of such currency as on the date on which the tax is required to be deducted at source" in r62
    assert "but where the telegraphic transfer buying rate is not published on such date, the last such published rate may be taken" in r26
    assert "upload in the registered account of the assessee an annual information statement in Form No. 26AS" in r62
    assert "under section 510, upload in the registered account of the assessee" in r26 and "Form No. 168" in r26


_WHOLE = re.compile(r"\b(whole|entire|full)\s+(of\s+)?(the\s+)?(expen\w+|sum|payment|amount)", re.I)


def _couplings(text: str) -> list[str]:
    """Each place that names s.40(a)(ia), the resident's clause, beside the WHOLE of the expense: the two joined by nothing but
    the words between them, so a sentence that sets (ia)'s 30% against (i)'s whole sum is not one."""
    flat = re.sub(r"\s*\n\s*(#:?|//|\*)?\s*", " ", text)
    out = []
    for m in re.finditer(r"40\(a\)\(ia\)", flat):
        around = flat[max(0, m.start() - 90):m.end() + 70]
        if _WHOLE.search(around) and "30%" not in around and "thirty per cent" not in around and "40(a)(i)" not in around:
            out.append(around)
    return out


def test_nothing_says_a_residents_payment_is_disallowed_whole():
    assert _couplings("under-deduction disallows the whole expense under IT Act s.40(a)(ia), so")       # the vacuity guard
    assert not _couplings("s.40(a)(ia) disallows 30% of the expenditure (the whole of it under s.40(a)(i))")
    found = []
    for folder, patterns in (("apps/api/domain", ("*.py",)), ("apps/api/services", ("*.py",)), ("apps/api/routers", ("*.py",)),
                             ("apps/web/app", ("*.ts", "*.tsx")), ("apps/web/components", ("*.ts", "*.tsx")),
                             ("apps/web/lib", ("*.ts", "*.tsx"))):
        for pattern in patterns:
            for path in (_ROOT / folder).rglob(pattern):
                found += [f"{path.relative_to(_ROOT)}: …{c}…" for c in _couplings(path.read_text(encoding="utf-8"))]
    assert found == []


def test_the_ai_is_told_thirty_per_cent():
    from domain.ai import statutory_brief
    from core.ist_clock import ist_fy_label
    block = statutory_brief.two_limb_block(ist_fy_label())
    assert "disallows 30% of the payment under s.40(a)(ia)" in block and "whole expenditure" not in block


@pytest.mark.parametrize("path, says, never", [
    ("apps/web/components/banking/RulesTab.tsx", "disallows 30% of a payment to a resident (IT Act s.40(a)(ia); s.35(b)(i) of the 2025 Act)",
     "disallows the whole expense"),
    ("apps/web/components/purchases/PurchaseBillEditor.tsx", "tds.data.tds_exchange_rate_note", "per IT Act §194."),
    # The sentence is the server's since POST-A-859, because it depends on the supplier and on the bill's day.
    ("apps/api/domain/tds/exchange_rate.py", "For income payable outside India the law names the {RATE_NAME} on the", "per IT Act §194."),
    ("apps/web/components/purchases/PurchasePayments.tsx", "deducted on the advance (credit or payment, whichever is earlier)",
     "deducted on the advance, IT Act §194/§195"),
    ("apps/web/components/purchases/PurchaseVendors.tsx", "needed without a PAN where the rate is below 20%", "required on 27Q without a PAN"),
    ("apps/web/components/purchases/PurchaseVendors.tsx", "record it for the country under Settings, Treaty rates", "the software holds no treaty rates"),
    ("apps/web/components/tds/TdsWorkspace.tsx", "That statement is in the vendor's own account on the portal, not the client's",
     "Type each deductee line from Form 26AS — the register"),
    ("apps/web/components/tds/TdsWorkspace.tsx", "From FY 2026-27 the three are Forms 140, 144 and 138 (rule 219(1))", "what Form 26Q reports"),
    ("apps/web/app/tds/page.tsx", "works out the interest; it does not work out the fee", "works both out for you"),
    ("apps/web/app/tds/page.tsx", "IT Act Chapter XVII-B (Chapter XIX-B of the 2025 Act)", "IT Act Section 194 —"),
    ("apps/web/app/tds/page.tsx", "Forms 138, 140, 144 and 143 from FY 2026-27", "(IT Act §200)"),
    ("apps/web/app/tds/returns/page.tsx", "27Q (Form 144 from FY 2026-27)", "post-filing only (Form 16/16A"),
    ("apps/web/app/settings/treaty-rates/page.tsx", "puts it or a change to it into effect (§90(1))", "over ninety countries, MFN clauses"),
    ("apps/web/app/payroll/reports/page.tsx", "Form 24Q; Form 138 from FY 2026-27", "Form 24Q annual return"),
    ("apps/web/components/tds/InterestPayeeInstitutionSelect.tsx", "bears no deduction on its interest. </p>", "leaves the point open"),
    ("apps/web/components/tax/Form26ASRecon.tsx", "columns separated by tabs or the | character", "convert PDF to text"),
])
def test_a_screen_says_what_the_text_says(path, says, never):
    screen = _screen(path)
    assert says in screen
    assert never not in screen


def test_the_years_own_form_beside_each_form_a_person_picks():
    """Forms 138, 140 and 144 are the 2026 Rules' statements (rule 219(1)); 130 and 131 their certificates (rule 215(1))."""
    from domain.tds import vocabulary as v
    kinds = {"24Q": v.SALARY, "26Q": v.RESIDENT_NON_SALARY, "27Q": v.NON_RESIDENT}
    for path in ("apps/web/components/tds/TdsWorkspace.tsx", "apps/web/app/tds/returns/page.tsx"):
        for old, kind in kinds.items():
            assert f"{old} (Form {v.statement_form(kind, fy_label='2026-27')} from FY 2026-27)" in _screen(path)
    certificates = _screen("apps/web/components/tds/TdsWorkspace.tsx")
    for old, kind in (("16", v.SALARY_CERTIFICATE), ("16A", v.NON_SALARY_CERTIFICATE)):
        assert f"Form {old} (Form {v.certificate_form(kind, fy_label='2026-27')} from FY 2026-27)" in certificates
