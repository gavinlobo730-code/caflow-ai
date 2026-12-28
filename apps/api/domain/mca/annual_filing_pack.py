"""The upload pack for a company's annual filings with the Registrar: AOC-4 (the financial statements) and MGT-7 or MGT-7A (the
annual return) (POST-A-476, with POST-A-734 (3)).

WHY A PACK. No source read describes a way for software to file an MCA form (docs/compliance/09: "No route confirmed"), so the
walk-throughs that simulated one were retired on 17-12-2026 on the owner's decision of 16-12-2026, and the product hands the CA what
the filing needs instead, from the texts read.

EVERY SENTENCE IS FROM A TEXT READ, OR SAYS IT IS NOT (docs/compliance/sources/companies-act/, read 16 and 18-12-2026, IST):
    * The forms: Companies (Accounts) Rules 2014, rule 12(1): the financial statements with Form AOC-4, the consolidated ones with
      AOC-4 CFS. Companies (Management and Administration) Rules 2014, rule 11(1) as substituted in 2021: the annual return in
      MGT-7, except a One Person Company and a small company, which file MGT-7A from FY 2020-21.
    * The dates: s.137(1), within thirty days of the date of the annual general meeting; s.92(4), within sixty days of the AGM, or of
      the date it should have been held together with a statement of the reasons for not holding it. A One Person Company's AOC-4
      is due within one hundred eighty days from the closure of the financial year (s.137(1), third proviso; POST-A-734).
    * Late: the Registration Offices and Fees Rules 2014, Table of Fees I.D(i): an additional fee of one hundred rupees a day of
      delay beyond the period in s.92(4) or s.137(1), for a period expiring after 30-06-2018. Apart from it, the PENALTIES: s.92(5)
      ten thousand rupees and one hundred a day after the first, at most two lakh for the company and fifty thousand for an officer
      in default; s.137(3) ten thousand rupees and one hundred a day for the company, at most two lakh, and for the officers named
      there ten thousand and one hundred a day after the first, at most fifty thousand.
    * Who signs: s.92(1), a director and the company secretary, or where there is none, a company secretary in practice; for a One
      Person Company and a small company, the company secretary, or where there is none, the director. Rule 11(2): the annual return
      of a listed company, or of one with paid-up capital of ten crore rupees or more or turnover of fifty crore rupees or more, is
      certified by a company secretary in practice in Form MGT-8. Every e-form is authenticated with a digital signature by an
      authorised signatory (Fees Rules rule 8(1), (4)), on the company's behalf by the managing director, a director, the secretary
      or other key managerial personnel (rule 8(5)). AOC-4 of a company other than a One Person Company or a small company is
      certified by a chartered accountant, company secretary or cost accountant in whole-time practice (rule 8(12)(b)(iv), as
      substituted on 7-11-2016; read 22-12-2026, POST-A-759).
    * XBRL: rule 12(2) of the Accounts Rules leaves the classes to a Central Government notification. Read 25-12-2026: rule 3 of the
      XBRL Rules 2015 as substituted by G.S.R. 1372(E) of 06-11-2017 (stored 19-12-2026); its proviso is cut off in the copy held.
    * Paying: rule 13 of the Fees Rules, by credit card, internet banking or at an authorised bank's counter, or another mode the
      Central Government approves. The windows for uploading and paying against the reference (POST-A-734 (3)) are portal behaviour: MCA's
      kits for AOC-4 and MGT-7 (August 2025, stored under mca-instruction-kits/, read 26-12-2026) give them; no kit for MGT-7A is held.
    * After filing: rule 10 of the Fees Rules: the Registrar decides within thirty days; a call for information or a defect gets
      fifteen days to answer or resubmit (10(3)); unanswered, the form is rejected or treated as invalid (10(4)) and is filed afresh
      with fee and additional fee (10(5)); a Straight Through Process form noticed as defective is filed afresh within thirty days of
      the notice (10(6)).
    * The portal's own screens (the V3 web forms) rest on no source read (correction (41)), so the steps are the texts' and the portal's
      names are not given.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing here transmits.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from domain.compliance import dates_in_force

FORMS = ("AOC-4", "MGT-7", "MGT-7A")

#: The additional fee of the Fees Rules' Table of Fees, I.D, for the annual return and the financial statements: each day of delay, with no limit.
ADDITIONAL_FEE_A_DAY_PAISE = 100_00

_LATE_FEE = ("Late: the Registration Offices and Fees Rules 2014 (Table of Fees, I.D) add one hundred rupees for every day of delay "
             "beyond the period in {limb}, on top of the normal fee.")
_PENALTY = {
    "AOC-4": ("Apart from the fee, section 137(3) makes the company liable to a penalty of ten thousand rupees and one hundred rupees "
              "for every day the failure continues, at most two lakh rupees, and the officers it names to ten thousand rupees and one "
              "hundred rupees for every day after the first, at most fifty thousand rupees."),
    "MGT-7": ("Apart from the fee, section 92(5) makes the company and every officer in default liable to a penalty of ten thousand "
              "rupees and one hundred rupees for every day after the first, at most two lakh rupees for the company and fifty "
              "thousand rupees for an officer."),
}
_REGISTRAR = ("After filing, the Registrar decides within thirty days. A call for more information or a defect is answered within "
              "fifteen days (rule 10(3) of the Registration Offices and Fees Rules); left unanswered, the form is rejected or treated "
              "as invalid and must be filed afresh with the fee and additional fee then applicable (rule 10(4), (5)). A form taken "
              "on record by Straight Through Process and later noticed as defective is filed afresh within thirty days of the "
              "notice (rule 10(6)).")
_PAYMENT = ("The fee is paid by credit card, internet banking or at the counter of an authorised bank, or any other mode the Central "
            "Government approves (rule 13 of the Registration Offices and Fees Rules).")
_KIT = ("MCA's own guide to this form (August 2025): once the portal gives the form's reference (SRN), the signed PDF is uploaded within "
        "fifteen days, and the fee is paid within seven days of that upload or by two days after the form's due date, whichever is "
        "earlier; otherwise the reference is cancelled. ")
_KIT_AFTER = {
    "AOC-4": ("The form is taken on record at once and cannot be sent in again, so check every figure first. Only a revised financial "
              "statement, or a filing that reduces the paid-up capital, is examined by the Registrar's office; one it sends back is "
              "completed within fifteen days."),
    "MGT-7": ("The form is taken on record at once and cannot be sent in again, so check every particular first. The certificate of the "
              "company secretary in practice (Form MGT-8) is filled in and signed inside the form and is no longer a separate attachment."),
}
_PORTAL_WITH_KIT = ("The portal's own screens are not confirmed by any text read here, so they are not given as steps: follow the form's own "
                    "instructions. MCA may have changed its guide since August 2025.")
_PORTAL = ("The portal's own screens, where its reference number appears, and any time the form's own instruction kit allows to "
           "upload or pay against that reference are not confirmed by any text read here (this form's kit is not held), so they are "
           "not given as steps: follow the form's own instructions.")


def _what(form: str) -> str:
    if form == "AOC-4":
        return ("Form AOC-4 files the financial statements with the Registrar; consolidated financial statements, if any, go with "
                "Form AOC-4 CFS (rule 12(1) of the Companies (Accounts) Rules 2014).")
    return ("The annual return is filed in Form MGT-7, except by a One Person Company or a small company, which file Form MGT-7A "
            "from FY 2020-21 (rule 11(1) of the Companies (Management and Administration) Rules 2014). Whether the company is small "
            "is the CA's statement. Section 2(85) makes it a company other than a public company whose paid-up share capital is at most "
            "four crore rupees and whose turnover in the preceding financial year is at most forty crore rupees (rule 2(1)(t) of the "
            "Companies (Specification of Definitions Details) Rules 2014, as substituted in 2022), and never a holding or subsidiary "
            "company, a section 8 company or one governed by a special Act.")


def _who(form: str) -> str:
    if form == "AOC-4":
        return ("The e-form is authenticated with a digital signature by an authorised signatory: on the company's behalf the "
                "managing director, a director, the secretary or other key managerial personnel (rule 8(1), (4) and (5) of the "
                "Registration Offices and Fees Rules). It is certified by a chartered accountant, a company secretary or a cost "
                "accountant in whole-time practice, except for a One Person Company or a small company (rule 8(12)(b)(iv)).")
    return ("The annual return is signed by a director and the company secretary, or where there is no company secretary, by a "
            "company secretary in practice; for a One Person Company or a small company, by the company secretary, or where there "
            "is none, by the director (section 92(1)). The return of a listed company, or of one with paid-up share capital of ten "
            "crore rupees or more or turnover of fifty crore rupees or more, is certified by a company secretary in practice in "
            "Form MGT-8 (rule 11(2)). The e-form is authenticated with a digital signature (rule 8(1) of the Registration Offices "
            "and Fees Rules).")


def annual_filing_pack(*, form: str, financial_year: str, agm_date: Optional[date] = None) -> dict:
    """The pack for one annual form of one financial year. `agm_date`, where the company record holds it, dates the filing; without
    it the period is said and no date is invented."""
    if form not in FORMS:
        raise ValueError(f"{form!r} is not an annual MCA form here: one of {', '.join(FORMS)}.")
    key = "AOC-4" if form == "AOC-4" else "MGT-7"
    period = ("within thirty days of the date of the annual general meeting (section 137(1))" if key == "AOC-4"
              else "within sixty days of the date of the annual general meeting, or where none is held, of the date it should have "
                   "been held, with a statement of the reasons for not holding it (section 92(4))")
    # The date in force (a recorded extension included), the way the calendar's stored obligation carries it.
    due = dates_in_force.mca_for_agm(agm_date, "AOC-4" if key == "AOC-4" else "MGT-7").isoformat() if agm_date else None
    notes = [_KIT + _KIT_AFTER[form]] if form in _KIT_AFTER else []
    if key == "AOC-4":
        by_close = dates_in_force.opc_financial_statements(int(financial_year[:4]) + 1)
        notes.append("A One Person Company holds no annual general meeting. Its financial statements, adopted by its member, are due "
                     "within one hundred and eighty days of the close of the financial year (the third proviso to section 137(1)): by "
                     f"{by_close.day} {by_close:%B %Y} for FY {financial_year}.")
        notes.append("Form AOC-4 XBRL is filed by a company listed in India and its Indian subsidiaries, a company with paid-up "
                     "capital of five crore rupees or more, one with turnover of one hundred crore rupees or more, and one that must "
                     "prepare its statements under the Companies (Indian Accounting Standards) Rules 2015 (rule 3 of the Companies "
                     "(Filing of Documents and Forms in Extensible Business Reporting Language) Rules 2015, as substituted in 2017, "
                     "under rule 12(2) of the Accounts Rules). The 2015 rule's proviso exempted companies in banking, insurance, the "
                     "power sector and non-banking financial companies; the words after the list in the 2017 substitution are cut off "
                     "in the copy held, and a change after 2017 was not checked: confirm the class before filing.")
    return {
        "form": form, "financial_year": financial_year,
        "what": _what(form),
        "period": f"Due {period}.",
        "due_date": due,
        "due_date_basis": ("from the AGM date recorded on the company" if due else
                           "no AGM date is recorded on the company, so no date is given"),
        "late_fee": _LATE_FEE.format(limb="section 137(1)" if key == "AOC-4" else "section 92(4)"),
        "penalty": _PENALTY[key],
        "who": _who(form),
        "steps": [
            {"text": "Complete the e-form with the figures and documents it asks for; the financial statements and the reports this "
                     "product prepares are on the year-end screens." if key == "AOC-4" else
                     "Complete the e-form with the particulars section 92(1) lists; the shareholding and the directors' details are "
                     "the company's records.",
             "source": "section 137(1)" if key == "AOC-4" else "section 92(1)"},
            {"text": "Have it signed and authenticated with the digital signatures the rules require (see who signs).",
             "source": "rule 8 of the Registration Offices and Fees Rules"},
            {"text": "File it with the Registrar with the fee, and any additional fee for delay.",
             "source": "section 137(1)" if key == "AOC-4" else "section 92(4)"},
            {"text": "Record the filing here with the date and the reference the portal gives.", "source": "this product"},
        ],
        "payment": _PAYMENT,
        "registrar": _REGISTRAR,
        "not_confirmed": _PORTAL_WITH_KIT if form in _KIT_AFTER else _PORTAL,
        "notes": notes,
        "ca_review_required": True,
    }
