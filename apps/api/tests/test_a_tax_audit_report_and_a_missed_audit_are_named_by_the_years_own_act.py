"""What the tax-audit answer tells a CA to file, and what a missed audit costs, follow the year's own Act (POST-A-732).

The answer named Form 3CA or 3CB with 3CD for every year and s.271B as the cost of a missed audit. From tax year 2026-27 rule 47 of
the Income-tax Rules 2026 puts the report in Part A or Part B of Form No. 26 with the particulars in Parts C and D, and the Finance
Act 2026 makes the default a fee under s.428(c) of the Income-tax Act 2025 (Rs 75,000 for a delay up to one month, Rs 1,50,000
thereafter), having replaced the penalty section the Act was printed with. A CA preparing FY 2026-27 was told to file a form that
year does not have. And "3CB" was said of everyone but a company, where rule 6G gives Form 3CA to any person another law requires
to be audited.

Each text is read here from the stored copy, so the sentences cannot outlive the texts."""
from __future__ import annotations

from pathlib import Path

from domain.income_tax import tax_audit as ta

CRORE = ta.CRORE_PAISE
SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "income-tax"


def _flat(*names: str) -> str:
    return " ".join(" ".join((SOURCES / n).read_text(encoding="utf-8").split()) for n in names)


def test_the_stored_rules_name_the_forms():
    rules_2026 = _flat(*sorted(p.name for p in SOURCES.glob("income-tax-rules-2026-pages-*.txt")))
    assert ("who is required by or under any law other than the Act to get his accounts audited, be in Part A of Form No. 26"
            in rules_2026)
    assert "but not being a person referred to in clause (a), shall be in Part B of Form No. 26" in rules_2026
    assert "The particulars required to be furnished under section 63 shall also be in Part C and D of Form No. 26" in rules_2026
    rules_1962 = _flat(*sorted(p.name for p in SOURCES.glob("income-tax-rules-1962-part-*.txt")))
    assert "who is required by or under any other law to get his accounts audited, be in Form No. 3CA" in rules_1962
    assert "but not being a person referred to in clause (a), be in Form No. 3CB" in rules_1962
    assert "The particulars which are required to be furnished under section 44AB shall be in Form No. 3CD" in rules_1962


def test_the_finance_act_2026_makes_a_missed_audit_a_fee_under_section_428():
    fa26 = _flat("finance-act-2026-part-1.txt", "finance-act-2026-part-2.txt")
    assert ("fails to get his accounts audited for any tax year or years and furnish the report of such audit as required under "
            "section 63, he shall be liable to pay by way of fee,–– (i) a sum of ₹ 75000 for a delay up to one month for which "
            "such failure continues; and (ii) a sum of ₹ 150000 thereafter") in fa26
    assert "sections 2 to 129, clause (b) of section 152 and section 156 shall come into force on the 1st day of April, 2026" in fa26
    # the section the 2025 Act was printed with for this default now carries another subject
    assert "For section 446 of the Income-tax Act, the following section shall be" in fa26
    act = _flat("income-tax-act-2025.txt")
    assert "it shall be sufficient compliance of this section" in act and "means the date one month prior to the due date" in act


def test_the_report_is_named_by_the_year():
    assert ta.report_form_name("3CA-3CD", "2025-26") == "Form 3CA with Form 3CD"
    assert ta.report_form_name("3CB-3CD", "2019-20") == "Form 3CB with Form 3CD"
    assert ta.report_form_name("3CA-3CD", "2026-27") == "Form No. 26, Part A with Parts C and D"
    assert ta.report_form_name("3CB-3CD", "2027-28") == "Form No. 26, Part B with Parts C and D"
    assert ta.report_form_name(None, "2026-27") is None


def test_an_answer_for_2026_27_names_form_26_and_keeps_the_stored_key():
    company = ta.answer(nature="business", turnover_paise=5 * CRORE, financial_year="2026-27", is_company=True).to_dict()
    assert company["form_type"] == "3CA-3CD" and company["form_name"] == "Form No. 26, Part A with Parts C and D"
    assert any("section 63(4) of the Income-tax Act 2025" in c and "Part A of Form No. 26" in c for c in company["caveats"])
    assert not any("Form 3CA" in c for c in company["caveats"])
    other = ta.answer(nature="profession", turnover_paise=60 * ta.LAKH_PAISE, financial_year="2026-27").to_dict()
    assert other["form_name"] == "Form No. 26, Part B with Parts C and D"
    assert any("Part B of Form No. 26 is for a person no other law requires" in c and "rule 47" in c for c in other["caveats"])


def test_an_answer_for_2025_26_names_3ca_or_3cb_and_says_when_the_other_applies():
    company = ta.answer(nature="business", turnover_paise=5 * CRORE, financial_year="2025-26", is_company=True).to_dict()
    assert company["form_name"] == "Form 3CA with Form 3CD"
    assert any("Form 3CA with 3CD" in c and "Companies Act 2013 §139" in c for c in company["caveats"])
    other = ta.answer(nature="profession", turnover_paise=60 * ta.LAKH_PAISE, financial_year="2025-26").to_dict()
    assert other["form_name"] == "Form 3CB with Form 3CD"
    assert any("Where another law does, the report is Form 3CA with 3CD (rule 6G" in c for c in other["caveats"])
    none = ta.answer(nature="business", turnover_paise=10 * ta.LAKH_PAISE, financial_year="2025-26").to_dict()
    assert none["form_name"] is None and not any("Form 3C" in c for c in none["caveats"])


def test_an_audit_required_by_the_presumptive_limb_alone_names_its_report_too():
    a = ta.answer(nature="business", turnover_paise=50 * ta.LAKH_PAISE, financial_year="2026-27", presumptive_regime="44AD",
                  claims_lower=True, income_exceeds_exemption=True).to_dict()
    assert a["required"] is True and a["clause"] == "58(3)"
    assert a["form_name"] == "Form No. 26, Part B with Parts C and D"
    assert any("Part B of Form No. 26" in c for c in a["caveats"])


def test_a_missed_audit_is_section_271b_to_2025_26_and_the_section_428_fee_after():
    def said(fy: str) -> str:
        a = ta.answer(nature="business", turnover_paise=4 * CRORE, financial_year=fy)
        return next(c for c in a.caveats if "It was NOT applied" in c)
    assert said("2025-26").endswith("a missed audit and §271B.")
    assert said("2026-27").endswith("a missed audit and the fee under section 428 of the Income-tax Act 2025.")
    assert "271B" not in said("2026-27")


def test_the_list_of_audits_names_the_report_for_each_rows_year(monkeypatch):
    import routers.tax_audits as mod
    rows = [{"id": "a1", "client_id": "c1", "financial_year": "2026-27", "form_type": "3CA-3CD"},
            {"id": "a2", "client_id": "c1", "financial_year": "2026-27", "form_type": "3CB-3CD"}]
    monkeypatch.setattr(mod.audits, "list_audits", lambda *a, **k: [dict(r) for r in rows])
    monkeypatch.setattr(mod, "filter_by_client", lambda user, rs: rs)
    monkeypatch.setattr(mod, "_reader", lambda: object())
    out = mod.list_tax_audits("2026-27", current_user={"firm_id": "f1"})
    assert [r["form_name"] for r in out["data"]["audits"]] == ["Form No. 26, Part A with Parts C and D",
                                                              "Form No. 26, Part B with Parts C and D"]
    for r in rows:
        r["financial_year"] = "2025-26"
    out = mod.list_tax_audits("2025-26", current_user={"firm_id": "f1"})
    assert [r["form_name"] for r in out["data"]["audits"]] == ["Form 3CA with Form 3CD", "Form 3CB with Form 3CD"]
