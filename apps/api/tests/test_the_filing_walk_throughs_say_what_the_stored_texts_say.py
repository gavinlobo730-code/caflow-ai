"""POST-A-732, the GST filing walk-throughs: the sentences corrected on 24-12-2026, each held to the stored text it rests on.

  * "import records from ICEGATE do not pass through IMS" was half of what GSTN's IMS FAQs say: the same page's Import of Goods part
    shows bills of entry in IMS;
  * Table 4's new layout was dated "01-09-2022", a day in no stored text; the GSTR-3B manual gives the tax period;
  * Rule 88A was said to be "under section 49B, w.e.f. 29-03-2019"; the stored footnote gives the notification's date only;
  * "the portal also takes a code from Aadhaar or from a net-banking login" described a screen no stored manual shows; the
    notification NOTIFIES those modes;
  * "the portal's Returns Dashboard says so too" (a nil GSTR-1 by SMS) rested on no stored text;
  * "the notified JSON schema, version 1.1" stops being true on 1 January 2027;
  * the number a filed return is given was called the "Acknowledgement Reference Number"; GSTN's texts call it the "Application
    Reference Number (ARN)".
"""
from pathlib import Path

from services.filing_demo import einvoice, gstr1, gstr3b, gstr9

_SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources"


def _text(*parts: str) -> str:
    return " ".join((_SOURCES.joinpath(*parts)).read_text(encoding="utf-8").split())


def _src(module) -> str:
    return " ".join(Path(module.__file__).read_text(encoding="utf-8").replace('"', " ").split())


def test_ims_and_imports_gives_both_answers_of_the_same_page():
    faq = _text("gstn-faqs", "ims-faqs.txt")
    assert "Below records will not be part of IMS but will directly flow to GSTR-2B" in faq and "2. ICEGATE documents" in faq
    assert "Bill of Entry data are updated in the IMS on near real-time basis from ICEGATE system" in faq
    src = _src(gstr3b)
    assert "import records from ICEGATE do not pass through IMS" not in src
    assert "Reverse-charge records do not pass through IMS" in src and "bills of entry are shown in IMS" in src


def test_table_4_is_dated_by_the_tax_period_the_manual_gives():
    manual = _text("gstn-faqs", "gstr-3b-manual.txt")
    assert "(up to 07 2022)" in manual and "(from 08 2022)" in manual
    src = _src(gstr3b)
    assert "the portal from the August 2022 tax period" in src and "live on the portal from 01-09-2022" not in src


def test_rule_88a_is_cited_by_what_the_stored_footnote_gives():
    rules = _text("gst-notifications", "cgst-rules-consolidated-to-2022-12-26-part-2.txt")
    assert "Inserted vide Notification No. 16/2019-CT dated 29.03.2019" in rules
    src = _src(gstr3b)
    assert "16/2019-Central Tax of 29-03-2019" in src and "w.e.f. 29-03-2019" not in src


def test_the_other_verification_modes_are_notified_modes_not_a_screen():
    n6, n11 = _text("gst-notifications", "06-2017-central-tax.txt"), _text("gst-notifications", "11-2017-central-tax.txt")
    assert "(i) Aadhaar based Electronic Verification Code (EVC);" in n6
    assert "Electronic verification code generated through net banking login on the common portal" in n11
    for module in (gstr1, gstr3b):
        src = _src(module)
        assert "The notified modes also include an Aadhaar-based code" in src and "The portal also takes a code" not in src


def test_a_nil_gstr1_by_sms_cites_rule_67a_alone():
    rules = _text("gst-notifications", "cgst-rules-consolidated-to-2022-12-26-part-1.txt")
    assert "Rule 67A" in rules and "short messaging service" in rules
    assert "Returns Dashboard says so too" not in _src(gstr1)


def test_the_schema_version_says_what_changes_on_1_january_2027():
    nic = _text("e-invoice", "generate-irn-api-and-validations.txt")
    assert "should be latest as per the latest notification. Presently it should be passed as ‘1.1’" in nic
    n5 = _text("gst-notifications", "05-2026-central-tax.txt")
    assert "in FORM GST INV-01 with effect from 1st day of January, 2027" in n5
    assert "“Schema (Version 1.1)”, the words, brackets and figure “Schema (Version 1.2)”" in n5
    src = _src(einvoice)
    assert "version 1.2 from 1 January 2027, Notification 05/2026-Central Tax" in src


def test_the_number_a_filed_return_is_given_is_named_as_gstn_names_it():
    assert "Application Reference Number (ARN) gets generated on successful filing of Form GSTR-1" in _text(
        "gstn-faqs", "gst-portal-faqs-gstr-1.txt")
    assert "ARN is generated on successful filing of the return in Form GSTR-9" in _text("gstn-faqs", "gstr-9-manual.txt")
    for module in (gstr1, gstr3b, gstr9):
        src = _src(module)
        assert "Application Reference Number (ARN)" in src and "Acknowledgement Reference Number" not in src
    for screen in ("gstr1", "gstr3b"):
        page = (Path(__file__).resolve().parents[2] / "web" / "app" / "gst" / screen / "page.tsx").read_text(encoding="utf-8")
        assert page.count("ARN (Application Reference Number)") == 2 and "Acknowledgment Reference Number" not in page
