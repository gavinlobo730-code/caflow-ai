"""Sentences about banking, retention and a firm's privacy duties that were read against the stored texts (POST-A-732, the banking
and privacy pass, 25-12-2026).

Each test names the text and then the sentence, so a later edit that brings the old wording back fails beside the words that settle it.
"""
import re
from pathlib import Path

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources"
WEB = Path(__file__).resolve().parents[2] / "web"


def text(folder: str, name: str) -> str:
    return re.sub(r"\s+", " ", (SOURCES / folder / name).read_text(encoding="utf-8", errors="replace"))


def test_every_class_of_bank_was_given_the_three_months_and_the_note_no_longer_says_three_are_unread():
    """RBI/2011-12/251 of 4 November 2011 (scheduled commercial banks and local area banks), 260 of 16 November (regional rural banks),
    270 of 22 November (State and central co-operative banks) and 288 of 2 December (urban co-operative banks) each direct that a
    cheque dated on or after 1 April 2012 is not paid "if they are presented beyond the period of three months from the date of such
    instrument". The note said the last three "are not read here"; they were stored on 19-12-2026."""
    from domain.banking import pdc
    circulars = {
        "2011-11-04-payment-of-cheques-drafts-pay-orders-validity-three-months.txt": ("November 4, 2011", "All Scheduled Commercial Banks"),
        "rbi-2011-12-260-rrbs-cheque-validity-three-months.txt": ("November 16, 2011", "All Regional Rural Banks"),
        "rbi-2011-12-270-stcbs-dccbs-cheque-validity-three-months.txt": ("November 22, 2011", "All State and Central Co-operative Banks"),
        "rbi-2011-12-288-ucbs-cheque-validity-three-months.txt": ("December 2, 2011", "All Primary (Urban) Co-operative Banks"),
    }
    for name, (dated, addressed) in circulars.items():
        circular = text("rbi-circulars", name)
        assert dated in circular and addressed in circular, name
        assert re.search(r"with effect from April 1, 2012, (banks|RRBs) should not make payment of cheques ?/ ?drafts ?/ ?pay orders ?/ ?"
                         r"banker.s cheques bearing that date or any subsequent date, if they are presented beyond the period of three "
                         r"months from the date of such instrument", circular), name
    said = pdc.VALIDITY_SOURCE
    assert "regional rural banks on 16 November 2011" in said and "State and central co-operative banks on 22 November 2011" in said
    assert "urban co-operative banks on 2 December 2011" in said and "are not read here" not in said
    assert pdc.CHEQUE_VALIDITY_MONTHS == 3 and pdc.VALIDITY_SOURCE in pdc.STALE_SENTENCE


def test_a_statement_is_a_voucher_and_the_books_are_kept_eight_years():
    """Companies Act s.128(5): the books "relating to a period of not less than eight financial years immediately preceding a financial
    year ... together with the vouchers relevant to any entry in such books of account shall be kept in good order"."""
    from domain.dpdp import retention as R
    act = text("companies-act", "companies-act-2013-s128.txt")
    assert ("(5) The books of account of every company relating to a period of not less than eight financial years immediately preceding "
            "a financial year") in act
    assert "together with the vouchers relevant to any entry in such books of account shall be kept in good order" in act
    assert any("eight financial years immediately preceding a financial year" in r.period_words for r in R.RULES.values())


def test_the_money_laundering_record_of_identity_runs_from_the_end_of_the_relationship():
    """PMLA s.12(3): the record of a transaction, "five years from the date of transaction". s.12(4): the record of identity, "five
    years after the business relationship between a client and the reporting entity has ended or the account has been closed,
    whichever is later". The rule for the identity record said "from the completion of the transaction or the end of the business
    relationship, whichever is later", which is neither. The notification of 03-05-2023 that names a chartered accountant's
    five activities came on 26-12-2026; the note lists them, and what the second one, of 09-05-2023, adds."""
    from domain.dpdp import retention as R
    act = text("pmla", "pmla-2002-s12.txt")
    assert ("(3) The records referred to in clause (a) of sub-section (1) shall be maintained for a period of five years from the date of "
            "transaction between a client and the reporting entity.") in act
    assert ("(4) The records referred to in clause (e) of sub-section (1) shall be maintained for a period of five years after the "
            "business relationship between a client and the reporting entity has ended or the account has been closed, whichever is "
            "later.") in act
    rule = R.RULES["pmla_kyc"]
    assert rule.period_words.startswith("five years after the business relationship has ended or the account has been closed, "
                                        "whichever is later (s. 12(4), the record of identity;")
    assert "s. 12(3) keeps the record of a transaction five years from its date" in rule.period_words
    assert "completion of the transaction" not in rule.period_words
    notice = text("pmla", "so-2036e-2023-05-03-professionals.txt")
    for theirs, ours in (("buying and selling of any immovable property;", "buying and selling immovable property;"),
                         ("managing of client money, securities or other assets;", "managing client money, securities or other assets;"),
                         ("management of bank, savings or securities accounts;", "managing bank, savings or securities accounts;"),
                         ("organisation of contributions for the creation, operation or management of companies;",
                          "organising contributions for the creation, operation or management of companies;"),
                         ("creation, operation or management of companies, limited liability partnerships or trusts, and buying and selling "
                          "of business entities,",
                          "the creation, operation or management of companies, LLPs or trusts, with buying and selling business entities.")):
        assert theirs in notice and ours in rule.note, ours
    assert "a certificate of practice under section 6 of the Chartered Accountants Act, 1949" in notice
    second = text("pmla", "so-2135e-2023-05-09-company-services.txt")
    for theirs, ours in (("acting as a formation agent of companies and limited liability partnerships;", "formation agent of companies or LLPs"),
                         ("a director or secretary of a company, a partner of a firm", "as a director, secretary or partner"),
                         ("providing a registered office, business address or accommodation", "its registered office or address"),
                         ("a trustee of an express trust", "as a trustee"), ("a nominee shareholder for another person", "as a nominee shareholder"),
                         ("to the extent of filing a declaration as required under clause (b) of sub-section (1) of section 7 of Companies Act, 2013",
                          "only files the declaration under s. 7(1)(b) of the Companies Act 2013")):
        assert theirs in second and ours in rule.note, ours


def test_the_logs_of_access_are_kept_a_year_and_erased_and_rule_8_starts_on_13_may_2027():
    """DPDP Rules 2025: rule 6(1)(e) "retain such logs and personal data for a period of one year, unless compliance with any law for
    the time being in force requires otherwise"; rule 8(3) "for a minimum period of one year from the date of such processing ... after
    which the Data Fiduciary shall cause such personal data and logs to be erased, unless further retention is required"; rule 1(4)
    brings rules 3, 5 to 16, 22 and 23 into force eighteen months after 13-11-2025."""
    rules = text("dpdp", "dpdp-rules-2025-gsr-846e-2025-11-13.txt")
    assert ("retain such logs and personal data for a period of one year, unless compliance with any law for the time being in force "
            "requires otherwise") in rules
    assert re.search(r"for a minimum period of one year from the date of such processing, .{0,80}after which the Data Fiduciary shall "
                     r"cause such personal data and logs to be erased, unless further retention is required", rules)
    assert "(4) Rules 3, 5 to 16, 22 and 23 shall come into force eighteen months after the date of publication of this Gazette." in rules
    from domain.dpdp import rights_notice
    assert "apply from 13 May 2027 (rule 1(4))" in rights_notice.IN_FORCE_NOTE


def test_a_grievance_has_ninety_days_from_its_receipt_and_nothing_else_has_a_period():
    """The Act's section 13(2): "within such period as may be prescribed from the date of its receipt". Rule 14(3): "within a reasonable
    period not exceeding ninety days under its grievance redressal system"."""
    from domain.dpdp import rights_notice
    act = text("dpdp", "dpdp-act-2023.txt")
    assert re.search(r"shall respond to any grievances referred to in sub-section \(1\) within such period as may be prescribed from the "
                     r"date of its receipt", act)
    assert "within a reasonable period not exceeding ninety days under its grievance redressal system" in text(
        "dpdp", "dpdp-rules-2025-gsr-846e-2025-11-13.txt")
    assert rights_notice.MAX_GRIEVANCE_DAYS == 90
    assert "at most ninety days from the day it is received" in rights_notice.ONLY_A_GRIEVANCE_HAS_A_PERIOD


def test_the_breach_register_states_cert_ins_six_hours_and_leaves_who_it_binds_to_the_adviser():
    """CERT-In's Directions of 28 April 2022, direction (ii): "Any service provider, intermediary, data centre, body corporate and
    Government organisation shall mandatorily report cyber incidents as mentioned in Annexure I to CERT-In within 6 hours of noticing
    such incidents or being brought to notice about such incidents." Annexure I lists "Data Breach" and "Data Leak". The screen said
    the Directions "are not read here"; they were stored on 19-12-2026. They do not define a body corporate, so the screen does not
    say a firm is one."""
    directions = text("it-act", "cert-in-directions-70b-2022-04-28.txt")
    assert ("Any service provider, intermediary, data centre, body corporate and Government organisation shall mandatorily report cyber "
            "incidents as mentioned in Annexure I to CERT-In within 6 hours of noticing such incidents or being brought to notice about "
            "such incidents.") in directions
    assert "xi. Data Breach xii. Data Leak" in directions
    page = re.sub(r"\s+", " ", (WEB / "app/settings/data-protection/page.tsx").read_text(encoding="utf-8"))
    assert ("CERT-In&apos;s Directions of 28 April 2022 have a service provider, intermediary, data centre, body corporate or Government "
            "organisation report a data breach or a data leak within 6 hours of noticing it or being told of it; whether your firm is "
            "one of those is for your adviser.") in page
    assert "directions are not read here" not in page
    assert "within seventy-two hours of the firm becoming aware" in page
    rules = text("dpdp", "dpdp-rules-2025-gsr-846e-2025-11-13.txt")
    assert "within seventy-two hours of becoming aware of the breach, or within such longer period as the Board may allow on a request made in writing" in rules


def test_the_assistant_is_told_a_tax_year_and_the_2025_acts_own_sections_for_2026_27():
    """The Income-tax Act 2025 s.3(1): "tax year" means the twelve months period of the financial year commencing on the 1st April;
    the Act as enacted nowhere says "assessment year". s.202(1) is the new regime, s.156 the rebate and s.19(1) Table serial 2 the
    standard deduction (the Department's navigator: 115BAC to 202, 87A to 156, 16 to 19). The brief headed the 2026-27 rates
    "FY 2026-27 / AY 2027-28" and said the application "does not hold how" the 2025 Act renumbers the three sections."""
    from datetime import date
    from domain.ai import statutory_brief
    act = text("income-tax", "income-tax-act-2025.txt")
    assert "“tax year” means the twelve months period" in act and "of the financial year commencing on the 1st April" in act
    assert not re.search(r"(?i)assessment year", act)
    assert "Standard deduction. (a) ₹ 75000 or the salary, whichever is less, where income-tax is computed under section 202(1); (b) ₹ 50000" in act
    navigator = text("income-tax", "income-tax-act-2025-navigator.txt")
    assert re.search(r"87A Rebate of income-tax in case of certain individuals\. 156", navigator)
    assert re.search(r"115BAC Tax on income of individuals Hindu undivided family and others 202", navigator)
    assert re.search(r" 16 Deductions from salaries\. 19", navigator)
    block = statutory_brief.income_tax_block(date(2026, 12, 25))
    heading = block.splitlines()[0]
    assert heading == ("INCOME TAX RATES (Finance Act 2026, verified for tax year 2026-27, the Income-tax Act 2025's name (s.3) for "
                       "FY 2026-27; that Act has no assessment year):")
    assert ("For tax year 2026-27 these figures stand in the Income-tax Act 2025: s.202(1) the new regime (1961: s.115BAC), s.156 the "
            "rebate (1961: s.87A) and s.19(1), Table serial 2, the standard deduction (1961: s.16(ia)).") in block
    assert "does not hold how" not in block and "AY 2027-28" not in block


def test_the_assistant_is_told_the_rebate_is_a_residents_and_stops_at_the_slab_tax():
    """s.156(1) and (2) of the 2025 Act reach "an individual resident in India" and a "resident individual assessee"; s.156(3): the
    deduction "shall not exceed income-tax payable as per the rates provided in section 202(1)". The Finance Act 2025 (s.20) put the
    same cap in s.87A of the 1961 Act from 1 April 2026. The brief said "no tax payable if total income <= Rs 12,00,000" of everyone
    and of every kind of income."""
    from datetime import date
    from domain.ai import statutory_brief
    act = text("income-tax", "income-tax-act-2025.txt")
    assert "156. (1) An assesse, being an individual resident in India" in act
    assert "(2) Where the total income of a resident individual assessee for any tax year is chargeable to tax under section 202(1)" in act
    assert "(3) The deduction under sub-section (2), shall not exceed income-tax payable as per the rates provided in section 202(1)." in act
    fa25 = text("income-tax", "finance-act-2025.txt")
    assert "Provided further that the deduction under the first proviso, shall not exceed the amount of income-tax payable as per the rates provided in sub-section (1A) of section 115BAC." in fa25
    block = statutory_brief.income_tax_block(date(2026, 12, 25))
    line = next(ln for ln in block.splitlines() if ln.startswith("- Rebate u/s 87A (a resident individual only), new regime"))
    assert "no tax payable at the slab rates if total income <= Rs 12,00,000, capped at Rs 60,000 and at the tax at the new regime's own slab rates" in line
    assert "tax charged at a special rate is not rebated" in line and "marginal relief applies just above the limit" in line


def test_the_seeded_tax_letters_name_the_2025_acts_sections_and_form_26():
    """The Income-tax Act 2025: s.63 is the tax audit, s.263 the return, s.172 the report on an international or specified domestic
    transaction, s.270 assessment (the Department's navigator: 44AB to 63, 139 to 263, 92E to 172, 143 to 270). Rule 47 of the
    Income-tax Rules 2026: the audit report "required to be furnished under section 63" is in Part A or Part B of Form No. 26. The
    letters a practice is seeded with named the 1961 Act's sections and Form 3CA/3CB with 3CD alone, and cited section 139, the
    return, for the computation of income."""
    from routers import engagement_letters as E
    act = text("income-tax", "income-tax-act-2025.txt")
    assert "63. (1) Every person, carrying on the business or profession fulfilling any of" in act
    assert "shall get his accounts of the tax year audited by an accountant, before the specified date" in act
    assert "263. (1)(a) Every person as mentioned below shall, for a tax year, on or" in act
    assert "172. Every person who has entered into an international transaction or" in act
    navigator = text("income-tax", "income-tax-act-2025-navigator.txt")
    for old, new in (("44AB Audit of accounts by certain persons carrying on profession or business.", "63"),
                     ("139 Return of Income", "263"), ("143 Assessment", "270"), ("92E", "172")):
        assert re.search(re.escape(old) + r" " + new + r"\b", navigator), old
    rules = text("income-tax", "income-tax-rules-2026-pages-001-100.txt")
    assert ("47. (1) The report of audit of the accounts of a person required to be furnished under section 63 shall,— (a) in the case "
            "of a person who carries on business or profession and who is required by or under any law other than the Act to get his "
            "accounts audited, be in Part A of Form No. 26;") in rules
    letters = {t["service_type"]: re.sub(r"\s+", " ", t["content"]) for t in E._DEFAULT_TEMPLATES}
    audit, itr = letters["Tax Audit"], letters["Income Tax Return"]
    assert "under Section 44AB of the Income Tax Act, 1961 (Section 63 of the Income-tax Act, 2025 for a tax year from 2026-27)" in audit
    assert "Form 3CA/3CB and Form 3CD (Form No. 26 for a tax year from 2026-27, rule 47 of the Income-tax Rules 2026)" in audit
    assert "(IT Act Section 92E; Section 172 of the 2025 Act)" in audit and "by 30th September" in audit
    assert ("Computation of total income and tax liability for the return of income — IT Act Section 139 (Section 263 of the "
            "Income-tax Act 2025 from tax year 2026-27)") in itr
    assert "IT Act Section 143(1) / 143(2) (Section 270 of the Income-tax Act 2025)" in itr
    assert "the relevant Assessment Year (the tax year, for income of 2026-27 onwards)" in itr


def test_the_din_refusal_cites_the_sub_section_that_bars_the_appointment():
    """Companies Act 2013 s.152(3): "No person shall be appointed as a director of a company unless he has been allotted the Director
    Identification Number under section 154 or any other number as may be prescribed under section 153." Section 153 is the
    individual's application for one. The refusal cited s.153 for "every director must hold a valid DIN"."""
    from domain import validators
    act = text("companies-act", "companies-act-2013-ss152-155.txt")
    assert re.search(r"\(3\) No person shall be appointed as a director of a company unless he has been allotted the Director "
                     r"Identification Number under section 154 1?\[?or any other number as may be prescribed under section 153\]?\.", act)
    assert "153. Application for allotment of Director Identification Number.—Every individual intending to be appointed as director" in act
    said = validators.validate_din("")
    assert said == ("DIN is required. Companies Act 2013 §152(3): no person is appointed a director without a DIN allotted under §154 "
                    "(or a number prescribed under §153).")
    browser = re.sub(r'"\s*\+\s*"', "", (WEB / "lib/identifiers/din.ts").read_text(encoding="utf-8"))
    assert said in re.sub(r"\s+", " ", browser)
