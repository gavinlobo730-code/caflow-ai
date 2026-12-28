"""Sentences about company law, the year end and fixed assets that were read against the stored texts and corrected (POST-A-732,
the company-law pass, 25-12-2026).

Each test names the text and then the sentence, so a later edit that brings the old wording back fails beside the words that settle it.
The annual forms' pack is held in test_an_annual_mca_form_has_an_upload_pack_from_the_texts_read.py.
"""
import re
from pathlib import Path
from tests._split_screens import read_screen

API = Path(__file__).resolve().parents[1]
SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources"
WEB = Path(__file__).resolve().parents[2] / "web"


def text(folder: str, name: str) -> str:
    return re.sub(r"\s+", " ", (SOURCES / folder / name).read_text(encoding="utf-8", errors="replace"))


def source(*parts: str) -> str:
    return re.sub(r"\s+", " ", API.joinpath(*parts).read_text(encoding="utf-8"))


def screen(path: str) -> str:
    return re.sub(r"\s+", " ", read_screen(path))


def _division_i() -> str:
    schedule = text("companies-act", "companies-act-2013-schedule-iii.txt")
    return schedule[:schedule.index("Division II Financial Statements for a company")]


def test_the_ratios_are_item_xii_of_the_additional_regulatory_information_and_q_is_cash():
    """Schedule III, Division I, paragraph 6: "Q. Cash and cash equivalents" and "[Y. Additional Regulatory Information ... (xii)
    Following Ratios to be disclosed". Every sentence called the ratio disclosure "clause (Q)"."""
    from domain.reporting import ratios
    division_i = _division_i()
    assert "Q. Cash and cash equivalents" in division_i
    y = division_i.index("[Y. Additional Regulatory Information")
    assert division_i.index("(xii) Following Ratios to be disclosed", y) > y
    assert "Further explanation shall be provided for any change in the ratio by more than 25% as compared to the preceding year" in division_i
    assert "item (xii)" in ratios.GAP_NO_PRIOR[1]
    held = [p for root in (API / "domain", API / "services", API / "routers") for p in root.rglob("*.py")]
    held += [p for root in (WEB / "app", WEB / "components", WEB / "lib") for p in root.rglob("*.ts*")]
    still = [str(p) for p in held if re.search(r"[Cc]lause \(?Q\)?(?![A-Za-z])", p.read_text(encoding="utf-8", errors="replace"))]
    assert not still, still


def test_the_cash_flow_statement_is_as_3s_and_the_acts_and_division_i_sets_no_form_for_it():
    """AS 3 paragraph 18: "(b) the indirect method". Section 2(40): a financial statement includes "(iii) cash flow statement for the
    financial year". Division I of Schedule III never mentions one, and two sentences said the statement was "as presented in" it."""
    assert not re.search(r"(?i)cash flow", _division_i())
    as3 = text("accounting-standards", "as-3-15-18-23-from-the-2021-rules.txt")
    assert re.search(r"18\. An enterprise should report cash flows from operating activities using either: \(a\) the direct method.{0,140}"
                     r"\(b\) the indirect method", as3)
    assert "(iii) cash flow statement for the financial year;" in text("companies-act", "companies-act-2013-s2-definitions-extract.txt")
    builder = source("domain", "reporting", "export_builders.py")
    assert "Prepared under AS 3 by the indirect method (paragraph 18(b)); Division I of Schedule III to " in builder
    assert "as presented in Schedule III" not in builder
    footer = screen("components/accounting/books/CashFlow.tsx")
    assert "AS 3 (Cash Flow Statements) · Companies Act 2013 section 2(40) · Indirect Method" in footer
    assert "Companies Act 2013 Schedule III · Indirect" not in footer


def test_land_is_not_depreciated_by_as_10_and_schedule_ii_names_no_land():
    """AS 10 paragraph 60: "With some exceptions, such as quarries and sites used for landfill, land has an unlimited useful life and
    therefore is not depreciated." Schedule II lists no land, and two sentences gave it as the authority."""
    assert not re.search(r"(?i)\bland\b", text("companies-act", "companies-act-2013-schedule-ii.txt"))
    assert ("60. Land and buildings are separable assets and are accounted for separately, even when they are acquired together. With "
            "some exceptions, such as quarries and sites used for landfill, land has an unlimited useful life and therefore is not "
            "depreciated.") in text("accounting-standards", "as-5-10-11-26-from-the-2021-rules.txt")
    register = source("domain", "fixed_assets", "opening_register.py")
    assert "is not depreciated (AS 10 paragraph 60, which excepts a quarry or a landfill site; " in register
    assert "never depreciated (Schedule II)" not in register
    workspace = screen("components/fixed-assets/FixedAssetsWorkspace.tsx")
    assert "is not depreciated (AS 10 paragraph 60) — Schedule II lists no useful life for it." in workspace
    assert "is not depreciated under Schedule II" not in workspace


def test_a_revised_life_or_method_is_a_change_of_estimate_under_as_10_and_note_7_is_the_schedules_own_start():
    """AS 10 paragraphs 53 (residual value and useful life) and 63 (method): a change is "accounted for as a change in an accounting
    estimate in accordance with AS 5", whose paragraph 23 puts its effect in the period of the change and future periods. Note 7 of
    Schedule II Part C, which the refusal cited, is what happens "From the date this Schedule comes into effect"."""
    standards = text("accounting-standards", "as-5-10-11-26-from-the-2021-rules.txt")
    assert ("53. The residual value and the useful life of an asset should be reviewed at least at each financial year-end and, if "
            "expectations differ from previous estimates, the change(s) should be accounted for as a change in an accounting estimate in "
            "accordance with AS 5") in standards
    assert re.search(r"63\. The depreciation method applied to an asset should be reviewed at least at each financial year-end.{0,400}"
                     r"Such a change should be accounted for as a change in an accounting estimate in accordance with AS 5\.", standards)
    assert re.search(r"23\. The effect of a change in an accounting estimate should be included in the determination of net profit or loss "
                     r"in: .{0,60}\(a\) the period of the change, if the change affects the period only; or .{0,20}\(b\) the period of the "
                     r"change and future periods, if the change affects both\.", standards)
    assert "7. From the date this Schedule comes into effect, the carrying amount of the asset as on that date—" in text(
        "companies-act", "companies-act-2013-schedule-ii.txt")
    router = source("routers", "fixed_assets.py")
    assert "(AS 10 paragraphs 53 and 63 with AS 5 paragraph 23), and this engine holds one annual " in router
    assert "Schedule II Part C Note 7" not in router and "Part C Note 7" not in router


def test_the_year_end_notes_cite_the_schedule_for_share_capital_and_assert_nothing_about_security():
    """Section 64 is "Notice to be given to Registrar for alteration of share capital"; what the note discloses is Schedule III's 6.A
    ("the number and amount of shares authorised; ... issued, subscribed and fully paid"). The borrowings note said every secured
    loan was "against hypothecation of assets", a fact about the client nobody had recorded: 6.C(ii) asks for the nature of security
    "separately in each case". "Fixed assets" was replaced in the Schedule by "Property, Plant and Equipment"."""
    act = text("companies-act", "companies-act-2013-ss64-73-129-134-143-185-188.txt")
    assert "64. Notice to be given to Registrar for alteration of share capital.—" in act
    division_i = _division_i()
    assert ("A. Share Capital For each class of share capital (different classes of preference shares to be treated separately): (a) the "
            "number and amount of shares authorised; (b) the number of shares issued, subscribed and fully paid, and subscribed but not "
            "fully paid;") in division_i
    assert ("(ii) Borrowings shall further be sub-classified as secured and unsecured. Nature of security shall be specified separately "
            "in each case.") in division_i
    assert re.search(r"\(a\) .{0,3}\[?Property, Plant and Equipment .{0,6}and Intangible assets\]\]", division_i)
    notes = source("routers", "year_end_notes.py")
    assert "[Reference: Companies Act 2013, Schedule III, Division I, note 6.A]" in notes and "§64" not in notes
    assert "PLACEHOLDER — CA to state the nature of security of each secured loan." in notes and "hypothecation" not in notes
    assert '"Property, Plant and Equipment and Intangible assets (Schedule III, Companies Act 2013)"' in notes
    assert "Fixed Assets (Schedule III" not in notes


def test_an_llps_prescribed_statement_is_named_and_the_layout_is_not_said_to_be_the_only_form():
    """LLP Act s.34(2): "prepare a Statement of Account and Solvency ... in such form as may be prescribed"; rule 24(4) of the LLP Rules
    2009: "shall file the Statement of Account and Solvency in Form 8". The layout's first note said an LLP has "no statutory format
    for [its] final accounts"."""
    from domain.reporting import non_corporate
    assert re.search(r"\(2\) Every limited liability partnership shall, within a period of six months from the end of each financial "
                     r"year, prepare a Statement of Account and Solvency .{0,120}in such form as may be prescribed",
                     text("partnership-and-llp", "limited-liability-partnership-act-2008.txt"))
    rules = text("partnership-and-llp", "llp-rules-2009-rules-24-25-as-notified.txt")
    assert re.search(r"partnership shall file the Statement of Account and Solvency in Form .{0,12}8 with the Registrar, within a period of "
                     r"thirty days from the end of six .{0,12}months of the financial year", rules)
    assert "partnership shall file an annual return with the Registrar in Form 11." in rules
    assert not re.search(r"(?i)balance.sheet|form of account|statement of account",
                         text("partnership-and-llp", "indian-partnership-act-1932.txt"))
    said = source("domain", "reporting", "non_corporate.py")
    assert ("the Partnership Act sets no format for a firm's accounts, no \" \"text held here sets one for a proprietorship, and an LLP's "
            "prescribed statement is its Statement of Account and Solvency \" \"(s.34(2) of the LLP Act), which this is not.") in said
    assert "have no \" \"statutory format for their final accounts" not in said
    assert "Form 8 under rule 24(4) of the \" \"LLP Rules 2009" in said
    assert non_corporate.__doc__ and "practice layout" in non_corporate.__doc__


def test_mgt_7_is_every_companys_form_and_the_firms_list_does_not_call_it_the_private_companys():
    """Rule 11(1) of the Management and Administration Rules: "Every company shall file its annual return in Form No.MGT-7 except One
    Person Company (OPC) and Small Company." The firm's MCA list offered it as "Annual Return Pvt Ltd"."""
    assert ("(1) Every company shall file its annual return in Form No.MGT-7 except One Person Company (OPC) and Small Company."
            in text("companies-act", "management-and-administration-rules-2014-rules-11-12.txt"))
    page = screen("app/mca/page.tsx")
    assert 'label: "MGT-7 — Annual Return (Section 92)"' in page and "Annual Return Pvt Ltd" not in page


def test_the_exclusions_from_additional_depreciation_are_the_second_proviso():
    """Section 32(1)(iia): the first proviso is the thirty-five per cent of a notified backward area; "Provided further that no deduction
    shall be allowed in respect of— (A) any machinery or plant which, before its installation by the assessee, was used ..." is the
    second. The asset form called the exclusions "the whole first proviso"."""
    act = re.sub(r"\s+", " ", " ".join(p.read_text(encoding="utf-8") for p in sorted((SOURCES / "income-tax").glob("ita-1961-pages-0*.txt"))))
    first = act.index('as if for the words "twenty per cent", the words "thirty-five per cent" had been substituted')
    second = act.index("Provided further that no deduction shall be allowed in respect of— (A) any machinery or plant which, before its "
                       "installation by the assessee, was used either within or outside India by any other person", first)
    assert 0 < second - first < 400
    workspace = screen("components/fixed-assets/FixedAssetsWorkspace.tsx")
    assert "This asserts the whole second proviso: not used by anybody before you installed it" in workspace
    assert "whole first proviso" not in workspace


def test_row_i_of_the_payables_ageing_is_read_with_the_balance_sheets_own_line():
    """Schedule III's balance sheet: "(b) Trade payables (A) total outstanding dues of micro enterprises and small enterprises; and (B)
    total outstanding dues of creditors other than micro enterprises and small enterprises." The ageing schedule heads its first row
    "MSME" and no text says a medium enterprise is in it; the sentences now say how the row is read."""
    division_i = _division_i()
    assert ("(b) Trade payables (A) total outstanding dues of micro enterprises and small enterprises; and (B) total outstanding dues of "
            "creditors other than micro enterprises and small enterprises.") in division_i
    assert re.search(r"\(i\) MSME \(ii\) Others \(iii\) Disputed dues", division_i)
    assert "(n) “supplier” means a micro or small enterprise" in text("msmed-act", "msmed-act-2006.txt")
    service = source("services", "ageing_schedule_service.py")
    assert "is read with the balance sheet's own line, total outstanding dues \" f\"of micro enterprises and small enterprises" in service
    page = screen("app/clients/[id]/reports/ageing/page.tsx")
    assert "is read with the balance sheet&apos;s own line, dues of micro enterprises and small enterprises." in page


def test_the_cin_refusal_does_not_give_the_act_as_the_source_of_its_format():
    """Section 7(3) says only that "the Registrar shall allot to the company a corporate identity number"; no text held gives its
    twenty-one characters, so the refusal no longer ends "Companies Act 2013."."""
    page = screen("app/clients/[id]/compliance/mca/page.tsx")
    assert '"Invalid CIN. Format: U74999MH2020PTC123456 (21 chars, starts with L or U)."' in page
    assert "starts with L or U). Companies Act 2013." not in page


def test_msme_form_i_is_half_yearly_by_31_october_and_30_april():
    """The Specified Companies (Furnishing of information about payment to micro and small enterprise suppliers) Order, 2019, order
    3: "by 31st October for the period from April to September and by 30th April for the period from October to March". The firm's MCA
    screen dates its two cards from it; the Order was not held until 25-12-2026."""
    order = text("companies-act", "msme-form-i-order-2019-so-368e.txt")
    assert ("3. Every specified company shall file a return as per MSME Form I annexed to this Order, by 31st October for the period "
            "from April to September and by 30th April for the period from October to March.") in order
    page = screen("app/mca/page.tsx")
    assert "_nextOccurrence(10, 31)" in page and "_nextOccurrence(4, 30)" in page


def test_schedule_iii_has_four_ageing_schedules_and_none_is_for_inventories():
    """Division I gives ageing schedules for trade payables, trade receivables, capital work-in-progress and intangible assets under
    development. The stock-ageing note said they "cover trade receivables and trade payables only"."""
    from domain.reporting import stock_ageing
    division_i = _division_i()
    for heading in ("Trade Payables ageing schedule", "Trade Receivables ageing schedule", "CWIP aging schedule",
                    "Intangible assets under development aging schedule"):
        assert heading in division_i, heading
    assert not re.search(r"(?i)inventor(y|ies) ag(e)?ing", division_i)
    said = stock_ageing.BANDS_ARE_A_CONVENTION
    assert "cover trade receivables, trade payables, capital work-in-progress and intangible assets under development, not inventories" in said
    assert "trade payables only" not in said


def test_a_society_files_with_the_registrar_its_act_names_and_the_screen_names_none():
    """Societies Registration Act 1860, section 1, as India Code prints the central Act: "by subscribing their names to a memorandum of
    association, and filing the same with the Registrar of Joint-stock Companies ... form themselves into a society under this Act".
    The State amendments printed with it appoint a Registrar of Societies. The MCA tab told a society it is registered "not with the
    Registrar of Companies", which the central text does not bear out."""
    act = text("central-acts", "societies-registration-act-1860-sections-1-3.txt")
    assert re.search(r"may, by subscribing their names to a memorandum of association, and ?filing the same with the Registrar of "
                     r"Joint-stock Companies .{0,12}, form themselves into a society under this Act\.", act)
    assert "Appointment of Registrar of Societies.—The State Government may, by notification, appoint" in act
    said = screen("lib/entityObligations.ts")
    assert ("A society is formed under the Societies Registration Act 1860 (or the State's own Act) by filing its memorandum with the "
            "registrar that Act names, and is not a company under the Companies Act 2013.") in said
    assert "not with the Registrar of Companies" not in said


def test_the_trusts_act_is_the_private_trusts_and_leaves_endowments_out():
    """Indian Trusts Act 1882: "An Act to define and amend the law relating to Private Trusts and Trustees", and section 1: "nothing
    herein contained ... applies to public or private religious or charitable endowments"."""
    act = text("central-acts", "indian-trusts-act-1882-sections-1-3.txt")
    assert "An Act to define and amend the law relating to Private Trusts and Trustees." in act
    assert re.search(r"Savings\.—But nothing herein contained affects the rules of Muhammadan law as to waqf, .{0,140}"
                     r"or applies to public or private religious or charitable endowments", act)
    said = screen("lib/entityObligations.ts")
    assert ("the Indian Trusts Act 1882 for a private trust (section 1 leaves religious and charitable endowments, public or private, "
            "outside it)") in said
    assert "for a public one — and is not registered with the Registrar of Companies" not in said


def test_the_three_forms_the_firms_list_names_are_the_rules_own():
    """ADT-1: rule 4(2) of the Audit and Auditors Rules. CHG-1: rule 3(1) of the Registration of Charges Rules, for section 77.
    INC-20A: rule 23A of the Incorporation Rules, for section 10A. None of the three was held before 25-12-2026."""
    assert ("(2) The notice to Registrar about appointment of auditor under fourth proviso to sub-section (1) of section 139 shall be "
            "in Form ADT-1.") in text("companies-act", "audit-and-auditors-rules-2014-rule-4.txt")
    assert re.search(r"3\. Registration of creation or modification of charge\. \(1\) For registration of charge as provided in sub- ?"
                     r"section \(1\) of Section 77, Section 78 and Section 79, .{0,140}in Form No\.CHG-1 \(for other than Debentures\)",
                     text("companies-act", "registration-of-charges-rules-2014-rule-3.txt"))
    assert ("23A. Declaration at the time of commencement of business.-The declaration under section 10A by a director shall be in "
            "Form No.INC-20A") in text("companies-act", "incorporation-fourth-amendment-rules-2018-gsr-1219e.txt")
    page = screen("app/mca/page.tsx")
    for label in ('"ADT-1 — Auditor Appointment (Section 139)"', '"CHG-1 — Charge Creation (Section 77)"',
                  '"INC-20A — Commencement of Business (Section 10A)"'):
        assert label in page, label


def test_the_udin_sentence_says_which_part_of_its_format_was_read():
    """ICAI's Peer Review Guidelines 2022, paragraph 2(24), call the UDIN "the 18-Digit system generated random unique number"
    generated through the UDIN Portal (the Institute's text is not stored; see sources/icai/README.md). The split into a year, a
    membership number and ten characters is in no text read, and the sentence says so."""
    from domain.udin import UDIN_LENGTH, describe_udin_format
    said = describe_udin_format()
    assert UDIN_LENGTH == 18
    assert "A UDIN is 18 characters (ICAI's Peer Review Guidelines 2022, paragraph 2(24))" in said
    assert "that breakdown has not been read in a text of the Institute's" in said
    assert "Peer Review Guidelines" in (SOURCES / "icai" / "README.md").read_text(encoding="utf-8")
