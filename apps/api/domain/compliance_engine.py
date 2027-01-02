"""
Compliance due date calculation engine.
All rules per CGST Act 2017 and Income Tax Act 1961.
"""
import calendar
from datetime import date, timedelta
from calendar import monthrange
from typing import Optional
from domain.compliance_words import ComplianceStatus, CompliancePriority
from core.ist_clock import ist_today


def last_day_of_month(year: int, month: int) -> date:
    return date(year, month, monthrange(year, month)[1])


def nth_of_month(year: int, month: int, day: int) -> date:
    """Return date for the Nth day of given month, clamped to month end."""
    last = monthrange(year, month)[1]
    return date(year, month, min(day, last))


def next_month(year: int, month: int) -> tuple[int, int]:
    if month == 12:
        return year + 1, 1
    return year, month + 1


# ── QRMP: monthly filing is not the only way, and was the only one modelled ──
#
# Rule 61A with §39(1) and its proviso. From 01-01-2021 (Notifications 82, 84
# and 85/2020-Central Tax, 10-11-2020) a registered person whose aggregate
# turnover in the PRECEDING financial year was up to Rs 5 crore may opt to
# furnish GSTR-1 and GSTR-3B QUARTERLY while paying tax MONTHLY. Above Rs 5
# crore, monthly is compulsory.
#
# QRMP is not simply "the same return, three times less often". For a quarterly
# filer:
#
#   GSTR-1    13th of the month following the quarter
#   GSTR-3B   22nd or 24th of the month following the quarter, BY STATE
#   PMT-06    25th of the following month, for months 1 and 2 of the quarter,
#             because tax is still paid monthly. Month 3 is paid with the return.
#   IFF       optional, months 1 and 2, B2B only, up to Rs 50 lakh a month, by
#             the 13th — so the RECIPIENT's credit does not wait a quarter.
#
# What this module used to do was return the 11th and the 20th for everybody.
# clients.gst_filing_frequency has existed since migration 001 and is settable
# on the client form, but nothing read it, so a quarterly client was quoted
# monthly dates and never told about PMT-06 at all. Late filing is Rs 50 a day
# under §47, so a wrong due date is not cosmetic.
#
# GST quarters follow the financial year: Apr-Jun, Jul-Sep, Oct-Dec, Jan-Mar.

MONTHLY = "monthly"
QUARTERLY = "quarterly"

# The two due-date groups for a quarterly GSTR-3B. The split is the same one
# the staggered monthly due dates used (Notification 29/2020-Central Tax) and
# lands cleanly on the state code: 01-21 and 38 are the northern/eastern group,
# 22-37 the southern/western one.
#
#   22nd  Chhattisgarh(22) MP(23) Gujarat(24) Daman & Diu(25) DNHDD(26)
#         Maharashtra(27) Andhra(28, old) Karnataka(29) Goa(30) Lakshadweep(31)
#         Kerala(32) Tamil Nadu(33) Puducherry(34) Andaman & Nicobar(35)
#         Telangana(36) Andhra Pradesh(37)
#   24th  J&K(01) HP(02) Punjab(03) Chandigarh(04) Uttarakhand(05) Haryana(06)
#         Delhi(07) Rajasthan(08) UP(09) Bihar(10) Sikkim(11) Arunachal(12)
#         Nagaland(13) Manipur(14) Mizoram(15) Tripura(16) Meghalaya(17)
#         Assam(18) West Bengal(19) Jharkhand(20) Odisha(21) Ladakh(38)
GST_STATE_CATEGORY_X = frozenset(f"{n:02d}" for n in range(22, 38))   # 22nd
GST_STATE_CATEGORY_Y = frozenset(f"{n:02d}" for n in range(1, 22)) | {"38"}  # 24th


def gst_state_category(state_code: Optional[str]) -> Optional[str]:
    """'X' (22nd), 'Y' (24th), or None when the state is unknown.

    None is a real answer and callers should surface it: the due date for a
    quarterly GSTR-3B cannot be stated without knowing the state, and a client
    with no state_code is common enough (it is nullable) that guessing quietly
    is the wrong behaviour.
    """
    code = (state_code or "").strip()[:2].zfill(2) if (state_code or "").strip() else ""
    if code in GST_STATE_CATEGORY_X:
        return "X"
    if code in GST_STATE_CATEGORY_Y:
        return "Y"
    return None


def gst_quarter_end_month(period_month: int) -> int:
    """Last month of the GST quarter containing `period_month` (Apr-Jun etc)."""
    # Apr(4)->Jun(6), Jul(7)->Sep(9), Oct(10)->Dec(12), Jan(1)->Mar(3)
    return ((period_month - 4) % 12 // 3) * 3 + 6 if period_month >= 4 else 3


def gst_quarter_bounds(period_year: int, period_month: int) -> tuple[int, int]:
    """(year, month) of the quarter END for the period given.

    Jan-Mar is the fourth quarter of the financial year that STARTED the
    previous April, but it still ends in March of its own calendar year — so
    the year only rolls forward for Oct-Dec, which ends in December.
    """
    end_month = gst_quarter_end_month(period_month)
    return period_year, end_month


def gst_period_month_in_quarter(period_month: int) -> int:
    """1, 2 or 3 — where this month sits in its GST quarter.

    PMT-06 is due for months 1 and 2 only; month 3's tax is paid with the
    quarterly return itself.
    """
    return ((period_month - 4) % 3) + 1


# CGST Act §37 with Rule 59 — GSTR-1.
#   monthly    11th of the following month
#   quarterly  13th of the month following the quarter (QRMP)
# WHAT BACKS THESE DATES (the no-assumption sweep, 18-12-2026): s.37(1) as stored (consolidated to 28-09-2022) says the details are
# furnished "on or before the tenth day of the month succeeding the said tax period", and a proviso lets the Commissioner "by
# notification, extend the time limit". Rule 59 as stored gives no date for GSTR-1 itself. READ 19-12-2026: Notification 83/2020-
# Central Tax, made under the second proviso to s.37(1), extends it to the eleventh day of the month after the tax period, and to the
# thirteenth day of the month after the quarter for a person furnishing quarterly returns. The printed form's own instruction still
# says the 10th; the notification supersedes it.
def gstr1_due_date(period_year: int, period_month: int,
                   frequency: str = MONTHLY) -> date:
    if frequency == QUARTERLY:
        qy, qm = gst_quarter_bounds(period_year, period_month)
        ny, nm = next_month(qy, qm)
        return nth_of_month(ny, nm, 13)
    ny, nm = next_month(period_year, period_month)
    return nth_of_month(ny, nm, 11)


# CGST Act §39 with Rule 61 — GSTR-3B.
#   monthly    20th of the following month
#   quarterly  22nd (category X) or 24th (category Y) of the month following
#              the quarter, decided by the state of registration
# READ 18-12-2026 in the stored Rules (consolidated to 26-12-2022): rule 61(1)(i), "on or before the twentieth day of the month
# succeeding such month"; rule 61(1)(ii) and its Table, the "twenty-second" or "twenty-fourth day of the month succeeding such
# quarter" by the State of the principal place of business.
def gstr3b_due_date(period_year: int, period_month: int,
                    frequency: str = MONTHLY,
                    state_code: Optional[str] = None) -> date:
    if frequency != QUARTERLY:
        ny, nm = next_month(period_year, period_month)
        return nth_of_month(ny, nm, 20)

    qy, qm = gst_quarter_bounds(period_year, period_month)
    ny, nm = next_month(qy, qm)
    # An unknown state gets the EARLIER of the two dates. Being early costs
    # nothing; being late is Rs 50 a day under §47, so a guess must never be
    # the generous one. gst_state_category() returns None for the same input,
    # which is how a caller knows to say the date is assumed rather than known.
    return nth_of_month(ny, nm, 24 if gst_state_category(state_code) == "Y" else 22)


def pmt06_due_date(period_year: int, period_month: int) -> Optional[date]:
    """Rule 61(3) — monthly tax payment for a QRMP filer (who opts under Rule 61A), "by the twenty fifth day of the month succeeding
    such month" for "each of the first two months of the quarter" (read 18-12-2026 in the stored Rules; this said Rule 61A, which is
    the option itself). None for the third month of a quarter, whose tax is paid with the quarterly GSTR-3B rather than by a separate
    challan."""
    if gst_period_month_in_quarter(period_month) == 3:
        return None
    ny, nm = next_month(period_year, period_month)
    return nth_of_month(ny, nm, 25)


def iff_due_date(period_year: int, period_month: int) -> Optional[date]:
    """Invoice Furnishing Facility — Rule 59(2), optional, months 1 and 2 of a
    quarter, B2B only, 13th of the following month ("from the 1st day of the month succeeding such month till the 13th day of the said
    month", read 18-12-2026 in the stored Rules). None for month 3, which is
    covered by the quarterly GSTR-1 itself.

    Optional in the strict sense: nothing is due if it is not used. It is
    offered because the recipient's ITC otherwise waits for the quarter.
    """
    if gst_period_month_in_quarter(period_month) == 3:
        return None
    ny, nm = next_month(period_year, period_month)
    return nth_of_month(ny, nm, 13)


# CGST Act, Section 44 — GSTR-9 annual return due 31st December: rule 80(1), "on or before the thirty-first day of December following
# the end of such financial year" (read 18-12-2026 in the stored Rules).
#: Rule 80(1A), in the rule itself: "Notwithstanding anything contained in sub-rule (1), for the financial year 2020-2021 the said
#: annual return shall be furnished on or before the twenty-eighth day of February, 2022"; rule 80(3A) says the same of the
#: reconciliation statement in FORM GSTR-9C, which takes its date from here. Read 24-12-2026 in the stored Rules (POST-A-732); until
#: then this answered 31-12-2021 for that year, two months early, and the s.36 retention date measured from it was 31-12-2027 where
#: the rule gives 28-02-2028. A year's date moved by a notification outside the Act and the Rules is an extension, held in
#: `domain/compliance/due_date_extensions.py` (FY 2017-18, 2018-19 and 2019-20 each have one; POST-A-888).
GSTR9_DUE_FOR_FY_END_2021 = date(2022, 2, 28)

#: The Explanation to section 44, as the Eighth and the Tenth Removal of Difficulties Orders of 2019 left it: the annual return for
#: 1 July 2017 to 31 March 2018 "shall be furnished on or before the 31st January, 2020", and that for FY 2018-19 "on or before the 31st
#: March, 2020". The section's own dates, so they are the rule's and not an extension's; read 25-12-2026 (POST-A-888).
GSTR9_DUE_BY_SECTION_44S_EXPLANATION = {2018: date(2020, 1, 31), 2019: date(2020, 3, 31)}


def gstr9_due_date(financial_year_end: int) -> date:
    # financial_year_end is the calendar year in which Mar 31 falls
    if financial_year_end == 2021:
        return GSTR9_DUE_FOR_FY_END_2021
    if financial_year_end in GSTR9_DUE_BY_SECTION_44S_EXPLANATION:
        return GSTR9_DUE_BY_SECTION_44S_EXPLANATION[financial_year_end]
    return date(financial_year_end, 12, 31)


# CGST Rules 2017, rule 62(1)(i) (stored, docs/compliance/sources/gst-notifications/cgst-rules-consolidated-to-2022-12-26-part-1.txt,
# read 18-12-2026): a person paying tax under section 10 shall "furnish a statement, every quarter ... in FORM GST CMP-08, till the
# 18th day of the month succeeding such quarter" (POST-B-099).
def cmp08_due_date(quarter_end_year: int, quarter_end_month: int) -> date:
    """The 18th of the month after the quarter that ends in (`quarter_end_year`, `quarter_end_month`)."""
    y, m = (quarter_end_year + 1, 1) if quarter_end_month == 12 else (quarter_end_year, quarter_end_month + 1)
    return date(y, m, 18)


#: Rule 62(1)(ii) gives FORM GSTR-4 "till the thirtieth day of April following the end of such financial year"; the proviso
#: Notification 12/2024-Central Tax inserted (stored, read 18-12-2026) moves it to "the thirtieth day of June" for "a financial year
#: from FY 2024-25 onwards" (POST-B-099).
GSTR4_JUNE_FROM_FY_START_YEAR = 2024


def gstr4_due_date(financial_year_end: int) -> date:
    """The composition dealer's annual return: 30 April after the year, or 30 June from FY 2024-25."""
    if financial_year_end - 1 >= GSTR4_JUNE_FROM_FY_START_YEAR:
        return date(financial_year_end, 6, 30)
    return date(financial_year_end, 4, 30)


# THE FOUR RETURNS OF A REGISTRATION THAT FILES NEITHER GSTR-1 NOR GSTR-3B (POST-A-852, read 26-12-2026 in the stored texts), each for a
# calendar month and each counted from its end:
#   GSTR-5  a non-resident taxable person: s.39(5), "within thirteen days after the end of a calendar month or within seven days after the
#           last day of the period of registration specified under sub-section (1) of section 27, whichever is earlier" (rule 63 printed
#           twenty days until Notification 05/2026-Central Tax, para 15; the section governs).
#   GSTR-6  an Input Service Distributor: s.39(4), "within thirteen days after the end of such month".
#   GSTR-7  a s.51 deductor: rule 66(1), "on or before the tenth day of the month succeeding the calendar month" (Notification
#           20/2024-Central Tax, para 5), for every month "whether or not any deductions have been made" (the proviso to s.39(3), Finance
#           (No. 2) Act 2024 s.124), both from 01-11-2024.
#   GSTR-8  a s.52 operator: s.52(4), "within ten days after the end of such month".
OTHER_GST_RETURN_DAY = {"GSTR5": 13, "GSTR6": 13, "GSTR7": 10, "GSTR8": 10}

#: The first financial year whose months the calendar holds for these four. Before it the dates were moved by notifications that are not all
#: held (the December 2024 month of each was extended; the States' own copies are what India Code has), and until November 2024 a deductor
#: owed GSTR-7 only for a month in which it deducted, which this product cannot know.
OTHER_GST_RETURNS_FROM_FY_START_YEAR = 2025


def other_gst_return_due_date(form: str, period_year: int, period_month: int, registration_ended_on: Optional[date] = None) -> date:
    """The due date of GSTR-5, 6, 7 or 8 for one calendar month. `registration_ended_on` moves a GSTR-5 alone: s.39(5)'s second limb is seven days after the registration's last day, and the
    earlier of the two governs."""
    ny, nm = next_month(period_year, period_month)
    due = nth_of_month(ny, nm, OTHER_GST_RETURN_DAY[form])
    return min(due, registration_ended_on + timedelta(days=7)) if form == "GSTR5" and registration_ended_on is not None else due


# CGST Act §37(3) proviso and §39(9) proviso (rectifying GSTR-1 / GSTR-3B), and
# §16(4) (taking input tax credit) — all three windows close on the SAME date,
# amended to 30 November by the Finance Act 2022 (from the old "September
# return" formulation).
#
# The statute reads: 30 November following the end of the financial year, OR
# the furnishing of the relevant annual return, WHICHEVER IS EARLIER. Filing
# GSTR-9 early therefore shuts the window early — see
# correction_window_closes(), which is the function to use. This one is only the
# statutory outer limit.
def november_30_cutoff(financial_year_end: int) -> date:
    """30 November following the FY that ended on 31 March of `financial_year_end`.

    FY 2025-26 ends 31 Mar 2026, so its cutoff is 30 Nov 2026.
    """
    return date(financial_year_end, 11, 30)


def correction_window_closes(
    financial_year_end: int, annual_return_filed_on: Optional[date] = None
) -> date:
    """The date after which a period can no longer be corrected at all.

    THE "WHICHEVER IS EARLIER" IS NOT A DETAIL. §37(3), §39(9) and §16(4) each
    close on 30 November OR on the date the annual return is furnished,
    whichever comes first. A client who files GSTR-9 in August has lost the
    ability to amend that year from August — three months before the date
    everyone quotes. Treating 30 November as the answer would tell a CA a
    correction is still available when it is not.
    """
    statutory = november_30_cutoff(financial_year_end)
    if annual_return_filed_on and annual_return_filed_on < statutory:
        return annual_return_filed_on
    return statutory


# IT Act, Section 139(1) — ITR due date, Explanation 2.
#   31 July     — any other assessee
#   31 August   — an assessee with income from business or profession whose
#                 accounts are NOT required to be audited, and a partner of such
#                 a firm (from FY 2025-26; see below)
#   31 October  — a company, or an assessee whose accounts must be audited under
#                 the Act or any other law (and a partner of such a firm)
#   30 November — where a report under §92E (transfer pricing) is required
#
# THE 31 AUGUST ROW IS THE FINANCE ACT 2026's. Its section 5(a), "with effect
# from the 1st day of March, 2026", substitutes Explanation 2 with a four-row
# table, row 3 being "(i) Assessee having income from profits and gains of
# business or profession whose accounts are not required to be audited under
# this Act or under any other law for the time being in force; (ii) partner of a
# firm whose accounts are not required to be audited ..." with "31st August".
# Its section 66 gives §263(1)(c) of the Income-tax Act 2025 the same four rows
# (§172 in place of §92E) for tax year 2026-27 onward. So the row reaches every
# return whose due date falls after the substitution: FY 2025-26 (AY 2026-27)
# onward. Read 05-12-2026 from docs/compliance/sources/income-tax/
# finance-act-2026-part-1.txt. [P]
UNAUDITED_BUSINESS_31_AUGUST_FROM_FY_END = 2026
#
# The third case was missing, and it is not a rarity that can be left to a CA's
# memory: it governs any assessee with an international or specified domestic
# transaction. It matters beyond the return itself, because §115BAC(6) hangs
# Form 10-IEA's deadline on this same date — a taxpayer told 31 October when
# the Act allows 30 November is pushed to file a month early or, worse, told
# they are late when they are not.
def itr_due_date(financial_year_end: int, is_audit: bool = False,
                 has_transfer_pricing_report: bool = False,
                 business_income_not_audited: bool = False) -> date:
    """`business_income_not_audited` is row 3: income from business or
    profession AND accounts not required to be audited. A caller that does not
    know both leaves it False and gets 31 July, the earliest date, never a later
    one it cannot support."""
    if has_transfer_pricing_report:
        return date(financial_year_end, 11, 30)
    if is_audit:
        return date(financial_year_end, 10, 31)
    if (business_income_not_audited
            and financial_year_end >= UNAUDITED_BUSINESS_31_AUGUST_FROM_FY_END):
        return date(financial_year_end, 8, 31)
    return date(financial_year_end, 7, 31)


def tax_audit_report_due_date(financial_year_end: int, has_transfer_pricing_report: bool = False) -> date:
    """The s.44AB "specified date" — when Form 3CA/3CB with 3CD must be filed.

    IT ACT s.44AB, EXPLANATION (ii), as substituted by the Finance Act 2020
    with effect from AY 2020-21: "specified date", in relation to the accounts
    of the assessee of the previous year relevant to an assessment year, means
    DATE ONE MONTH PRIOR TO the due date for furnishing the return of income
    under sub-section (1) of section 139.

    So it is 30 SEPTEMBER, not 31 October. The obligation generator dated the
    audit report at itr_due_date(is_audit=True) — the RETURN's date — which is
    a month late. A CA who files the report on the date the calendar showed
    them is exposed to s.271B: 0.5% of turnover, capped at Rs 1,50,000. It is
    also self-defeating as a sequence, since the return's own s.139(1) date
    assumes the report is already on record.

    A SEPARATE DATE FROM THE RETURN'S, DERIVED FROM IT, so the two cannot
    drift: Explanation (ii) defines this one BY REFERENCE to s.139(1), and if a
    CBDT notification moves the return the report moves with it.

    WHERE A TRANSFER-PRICING REPORT IS REQUIRED (s.92E; s.172 of the 2025 Act)
    the s.139(1) date is 30 November, and the date one month prior to it is 30
    October (POST-C-101). Advisers commonly state 31 October. The section says
    "date one month prior to", and CBDT's Circular 07/2026 counts it to the
    same day of the month: a return date of 21-11-2026 made the report due
    21-10-2026. 30 October is also the earlier of the two, so it is the one
    that cannot make a report late.
    """
    due = itr_due_date(financial_year_end, is_audit=True,                                 # 31 October, or 30 November
                       has_transfer_pricing_report=has_transfer_pricing_report)
    return _one_month_before(due)


#: Said beside the two dates wherever they are shown. The dates in it are the engine's; see `tax_audit_report_due_date`.
TAX_AUDIT_TRANSFER_PRICING_NOTE = (
    "Where a transfer-pricing report is required (section 92E, section 172 of the 2025 Act), the return is due {ret} and the audit report "
    "{report}, one month before it. Some advisers use 31 October; the section says the date one month before, so this uses the earlier day.")


def _one_month_before(d: date) -> date:
    """The same day of the previous month, clamped to that month's last day.

    Clamping matters: 31 October has no counterpart on 31 September, and the
    statute says a DATE one month prior rather than "thirty days".
    """
    year = d.year if d.month > 1 else d.year - 1
    month = d.month - 1 if d.month > 1 else 12
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


# IT Act, Section 200(3) — TDS return due 31st of month following quarter end
TDS_QUARTER_END_MONTHS = {
    "Q1": (6, 31),   # Apr-Jun → 31 Jul
    "Q2": (9, 31),   # Jul-Sep → 31 Oct
    "Q3": (12, 31),  # Oct-Dec → 31 Jan (next year)
    "Q4": (3, 31),   # Jan-Mar → 31 May
}


def tds_return_due_date(quarter: str, financial_year_end: int) -> date:
    """
    quarter: 'Q1', 'Q2', 'Q3', 'Q4'
    financial_year_end: calendar year when Mar 31 falls (e.g. 2025 for FY 2024-25)
    """
    end_month, due_day = TDS_QUARTER_END_MONTHS[quarter]
    if quarter == "Q3":
        return date(financial_year_end, 1, 31)
    if quarter == "Q4":
        return date(financial_year_end, 5, 31)
    return date(financial_year_end - 1, end_month + 1 if end_month < 12 else 1, due_day)


#: The first financial year whose statement of tax COLLECTED has the TDS statements' own dates (as its end year): tax year 2026-27, under
#: rule 219(4) of the Income-tax Rules 2026, whose one table covers Sl. No. 4 of rule 219(1) (Form No. 143) with the rest.
TCS_STATEMENT_ON_TDS_DATES_FROM_FY_END = 2027


def tcs_statement_due_date(quarter: str, financial_year_end: int) -> date:
    """When the quarterly statement of tax collected at source is due.

    Up to FY 2025-26 it is Form No. 27EQ and Rule 31AA(2) of the 1962 Rules dates it a fortnight before the TDS statements: 15 July,
    15 October, 15 January and, for the quarter to March, 15 May. From tax year 2026-27 it is Form No. 143 and has their dates."""
    of_tds = tds_return_due_date(quarter, financial_year_end)
    return of_tds if financial_year_end >= TCS_STATEMENT_ON_TDS_DATES_FROM_FY_END else of_tds.replace(day=15)


def tds_quarter_of_month(period_month: int) -> str:
    """Which TDS quarter a WAGE MONTH falls in. Financial-year quarters.

    Apr-Jun Q1, Jul-Sep Q2, Oct-Dec Q3, Jan-Mar Q4 — so January is Q4, whose
    return is not due until 31 May, while the Q3 return is due on 31 January
    itself. A calendar that shows only "the quarter this month is in" therefore
    shows a CA a deadline five months out in the same week the real one falls,
    which is why `tds_return_due_dates_for_fy` below returns all four rather
    than making the caller pick.
    """
    if 4 <= period_month <= 6:
        return "Q1"
    if 7 <= period_month <= 9:
        return "Q2"
    if 10 <= period_month <= 12:
        return "Q3"
    return "Q4"


def tds_return_due_dates_for_fy(financial_year_end: int) -> list[dict]:
    """All four quarters' TDS return dates for one financial year, in order.

    Rule 31A(2) sets ONE date per quarter whatever the form — 24Q, 26Q, 27Q —
    and Q4 is the exception: 31 May, not the end of the month following quarter
    end. Returned together so a calendar never has to decide which quarter to
    show, which is the decision the browser was getting wrong.
    """
    return [
        {"quarter": q, "due_date": tds_return_due_date(q, financial_year_end)}
        for q in ("Q1", "Q2", "Q3", "Q4")
    ]


# ── Payroll deposit dates ────────────────────────────────────────────────────
# The three a payroll actually runs on every month, and the three this module
# did not have. Missing any of them costs interest, and two of them cost it at a
# rate that makes the omission expensive rather than embarrassing.

# Employees' Provident Funds Scheme, 2026, paras 24(2)(ix) and 28(3) (which replaced para 38(1) of the 1952 Scheme on 29-06-2026):
# the employer uploads the return and remits the contributions within FIFTEEN DAYS of the close of the month. A late deposit draws
# interest and damages; the 2026 Scheme names sections 127 and 128 of the Code on Social Security, 2020 for them (para 20(7)). The
# figures this comment used to give, 12% a year under §7Q and up to 100% under §14B, belong to the 1952 Act repealed from
# 21-11-2025, and no current rate is held here (POST-A-525).
EPF_DEPOSIT_DAY: int = 15

# Within FIFTEEN DAYS of the last day of the calendar month: regulation 31 of the ESI (General) Regulations 1950, and regulation 19
# of the ESI (General) Regulations, 2026, which superseded them on 21-11-2026. It was the 21st until the amendment of 2017, so a figure
# copied from older material is a week late.
ESI_DEPOSIT_DAY: int = 15

#: The Employees' State Insurance (General) Regulations, 2026 were published on this day (Gazette of India Extraordinary No. 690; stored,
#: labour-codes/, read 26-12-2026) "in supersession of" those of 1950, "except as respects things done or omitted to be done before such
#: supersession". They name no other day of commencement. A wage month that had ended by then keeps the 1950 text; one that ends on or
#: after it is under the new one (POST-A-905).
ESI_REGULATIONS_2026_FROM = date(2026, 11, 21)

# IT Act §192 with Rule 30(2): tax deducted is deposited by the SEVENTH of the
# following month — except tax deducted in MARCH, which is due by 30 APRIL.
# March is the exception that catches people out, and §201(1A)(ii) charges
# 1.5% per month or part month on a late deposit, running from the date of
# deduction rather than the due date.
TDS_DEPOSIT_DAY: int = 7
TDS_MARCH_DEPOSIT_MONTH_DAY: tuple[int, int] = (4, 30)


def epf_deposit_due_date(period_year: int, period_month: int) -> date:
    """EPF contributions for a wage month — paras 24(2)(ix) and 28(3) of the Employees' Provident Funds Scheme, 2026."""
    y, m = next_month(period_year, period_month)
    return nth_of_month(y, m, EPF_DEPOSIT_DAY)


def esi_deposit_due_date(period_year: int, period_month: int) -> date:
    """ESI contributions for a wage month: fifteen days, by the regulations of its own time (`esi_deposit_statute`)."""
    y, m = next_month(period_year, period_month)
    return nth_of_month(y, m, ESI_DEPOSIT_DAY)


def esi_under_2026_regulations(period_year: int, period_month: int) -> bool:
    """Whether a wage month ended on or after the day the 2026 Regulations replaced those of 1950: November 2026 is the first."""
    return last_day_of_month(period_year, period_month) >= ESI_REGULATIONS_2026_FROM


def esi_deposit_statute(period_year: int, period_month: int) -> str:
    """What a wage month's ESI date rests on. From November 2026 the month's return falls on the same day as the payment."""
    return ("ESI (General) Regulations, 2026, regs. 16 (the month's return) and 19 (the payment)"
            if esi_under_2026_regulations(period_year, period_month) else "ESI (General) Regulations 1950, reg. 31")


#: Regulation 26(1)(a) of the ESI (General) Regulations 1950: the return of contributions reaches ESIC "within 42 days of the termination
#: of contribution period to which it relates"; regulation 4 ends the two periods on 30 September and 31 March.
ESI_RETURN_DAYS = 42

#: The first proviso to regulation 16 of the 2026 Regulations: each month's return is due within fifteen days of the month, and "in any
#: case ... all the monthly returns for a contribution period within 45 days of the termination of the contribution period".
ESI_MONTHLY_RETURNS_LAST_DAYS = 45

#: Said on each half-yearly row of the 1950 text: the regulation is read, and whether the return was still taken is settled by no text held.
ESI_RETURN_STANDING = (
    "Regulation 26 of the ESI (General) Regulations 1950 asked for this return within 42 days of the end of each contribution period. No "
    "text held here says whether ESIC still took it once each month's contribution was filed on its portal, so check there. The "
    "Regulations of 2026 replaced it with a return every month from 21 November 2026.")

ESI_MONTHLY_RETURNS_NOTE = (
    "Each month's ESI return is due within 15 days of the month's end, with the payment (regulations 16 and 19 of the ESI (General) "
    "Regulations, 2026). This is the last day the Regulations leave for any of the half-year's returns, 45 days after it ends.")

#: The return in Form 8B: regulation 38(3), "at such intervals as he may choose but at least once in every month", stating the insured
#: persons certified unfit for work or on benefit, "and where there is no such insured person, a nil return shall be furnished".
ESI_FORM_8B_TYPE = "ESI_FORM_8B"
#: The first whole month the Regulations cover. They were published on 21-11-2026, and whether the nine days left of November owed a
#: return is not stated, so no row is made for it and the note says so.
ESI_FORM_8B_FROM = (2026, 12)
ESI_FORM_8B_NOTE = (
    "A return in Form 8B is owed at least once in every month through ESIC's employers' portal, for insured persons certified unfit for "
    "work or on benefit, and a nil return where there are none (regulation 38(3) of the ESI (General) Regulations, 2026). The Regulations "
    "give no day, so the last day of the month is shown. They were published on 21 November 2026 and do not say whether November owed one.")


#: The one return the four labour codes ask for in a year: Form XXIII under rule 53(5)(a) of the Social Security (Central) Rules, 2026
#: (G.S.R. 344(E), in force 08-05-2026; stored, read 27-12-2026), "on or before the 28th or 29th day of February in each year ... in
#: respect of the preceding year", the Form's own year ending on 31 December.
LABOUR_ANNUAL_RETURN_TYPE = "LABOUR_ANNUAL_RETURN"
LABOUR_RULES_2026_FROM = date(2026, 5, 8)
#: Chapters V and VI (gratuity and maternity benefit) reach a shop or establishment "in which ten or more employees are employed, or were
#: employed, on any day of the preceding twelve months" (First Schedule to the Code on Social Security, 2020); a factory whatever its number.
LABOUR_ANNUAL_RETURN_EMPLOYEES = 10


def labour_annual_return(financial_year_end: int) -> Optional[dict]:
    """The Form XXIII that falls due in the financial year ending in `financial_year_end`: the calendar year before that February, or None for
    one that ended before the rules began."""
    start, end = date(financial_year_end - 1, 1, 1), date(financial_year_end - 1, 12, 31)
    if end < LABOUR_RULES_2026_FROM:
        return None
    return {"label": f"Labour annual return, Form XXIII, {start.year}", "period_start": start, "period_end": end,
            "due_date": last_day_of_month(financial_year_end, 2), "authority": "Ministry of Labour and Employment",
            "statute": "Social Security (Central) Rules, 2026, rule 53(5)(a)"}


def esi_form_8b_due_date(period_year: int, period_month: int) -> Optional[date]:
    """The last day a month's Form 8B can still be "at least once in every month", or None for a month before the first whole one."""
    return last_day_of_month(period_year, period_month) if (period_year, period_month) >= ESI_FORM_8B_FROM else None


def esi_returns_of_contributions(financial_year_end: int) -> list[dict]:
    """The half-yearly ESI rows that fall due from the first day of the financial year ending in `financial_year_end`, soonest first: the
    one for the October to March just ended, then the year's own two. For a period that ended before 21-11-2026 it is the return of
    regulation 26 (42 days: 12 May and 11 November); for a later one, the last day for the half-year's monthly returns (45 days: 15 May
    and 14 November)."""
    ends = (date(financial_year_end - 1, 3, 31), date(financial_year_end - 1, 9, 30), date(financial_year_end, 3, 31))
    out = []
    for e in ends:
        new = e >= ESI_REGULATIONS_2026_FROM
        out.append({"kind": "half_year", "label": "ESI monthly returns, last day for the half-year" if new else "ESI return of contributions",
                    "authority": "ESIC", "period_start": date(e.year, 4, 1) if e.month == 9 else date(e.year - 1, 10, 1), "period_end": e,
                    "due_date": e + timedelta(days=ESI_MONTHLY_RETURNS_LAST_DAYS if new else ESI_RETURN_DAYS),
                    "statute": "ESI (General) Regulations, 2026, reg. 16, first proviso" if new else "ESI (General) Regulations 1950, reg. 26",
                    "note": ESI_MONTHLY_RETURNS_NOTE if new else ESI_RETURN_STANDING})
    return out


def esi_form_8b_returns(financial_year_end: int) -> list[dict]:
    """One row for each month of the financial year that owes a Form 8B (`esi_form_8b_due_date`)."""
    months = [(financial_year_end - 1, m) for m in range(4, 13)] + [(financial_year_end, m) for m in range(1, 4)]
    return [{"kind": "form_8b", "label": "ESI Form 8B", "authority": "ESIC", "period_start": date(y, m, 1), "period_end": due, "due_date": due,
             "statute": "ESI (General) Regulations, 2026, reg. 38(3)", "note": ESI_FORM_8B_NOTE}
            for y, m in months if (due := esi_form_8b_due_date(y, m)) is not None]


def tds_deposit_due_date(period_year: int, period_month: int) -> date:
    """TDS deducted in a month — Rule 30(2). Salary and non-salary alike.

    The seventh of the following month, EXCEPT March: tax deducted in March is
    due by 30 April, not 7 April. That single exception is the one most often
    missed, and §201(1A)(ii) charges 1.5% a month on a late deposit from the
    date of DEDUCTION, so being three weeks late on March costs two months of
    interest, not one.

    Rule 30(2) binds every deductor other than an office of the government, so
    it is NOT a salary rule and the docstring used to say it was. The
    non-salary caller is `domain/tds/deposit_due.py`, which runs the same date
    over the deduction register; there is deliberately no second copy of the
    seventh-and-March arithmetic.
    """
    if period_month == 3:
        month, day = TDS_MARCH_DEPOSIT_MONTH_DAY
        return nth_of_month(period_year, month, day)
    y, m = next_month(period_year, period_month)
    return nth_of_month(y, m, TDS_DEPOSIT_DAY)


#: Days after the month a deduction is made in, to pay the tax on property, rent, a large contract or a virtual digital asset with its own statement.
CHALLAN_STATEMENT_DAYS = 30
#: Days after that, to hand the person paid their certificate.
CHALLAN_STATEMENT_CERTIFICATE_DAYS = 15


def tds_challan_statement_due_date(deducted_on: date) -> date:
    """When tax paid with its own challan-cum-statement is due, and the statement with it (POST-A-592).

    "within a period of thirty days from the end of the month in which the deduction is made and shall be accompanied by a challan-cum-statement": rule 30(2A)
    to (2D) of the 1962 Rules (Forms 26QB, 26QC, 26QD and 26QE) and rule 218(3) of the 2026 Rules (Form No. 141), with rules 31A(4A) to (4D) and 219(5) the
    same for the statement. March has no date of its own here: thirty days from 31 March is 30 April. Tax deducted in January is due on 2 March, and on
    1 March in a leap year."""
    return last_day_of_month(deducted_on.year, deducted_on.month) + timedelta(days=CHALLAN_STATEMENT_DAYS)


def tds_challan_statement_certificate_due_date(statement_due: date) -> date:
    """The certificate to the person paid: "within fifteen days from the due date for furnishing" the statement (rule 31(3A) to (3D) of the 1962 Rules, Forms
    16B, 16C, 16D and 16E; rule 215(1), Table Sl. No. 3 of the 2026 Rules, Form No. 132). Counted from the due date and not from the day it was filed."""
    return statement_due + timedelta(days=CHALLAN_STATEMENT_CERTIFICATE_DAYS)


def salary_tds_deposit_due_date(wage_year: int, wage_month: int, paid_on: Optional[date] = None) -> date:
    """When the tax on one wage month's salary is due for deposit, given the day that salary was paid (POST-A-466).

    Tax on salary is deducted "at the time of payment": section 192(1) of the 1961 Act, and section 392(1) of the 2025 Act ("this
    deduction shall be made at the time of such payment"). Rule 30(2) of the 1962 Rules and rule 218(2) of the 2026 Rules then set
    the deposit "on or before seven days from the end of the month in which the deduction is made", and "on or before 30th day of
    April where the income or amount is credited or paid in the month of March". So the month that dates the deposit is the month
    the salary is PAID, which is the wage month only where the salary is paid within it. Read 18-12-2026 (IST)
    (ita-1961-pages-0701-0800.txt, income-tax-act-2025.txt, income-tax-rules-1962-part-4.txt, income-tax-rules-2026-pages-201-300.txt).

    `paid_on` None (no payment recorded yet) answers the wage month's own date, the earliest the law can set for it, which is what
    the calendar is generated with. A payment in the wage month or before it gives the payment month's date.

    ONE READING IS LEFT OPEN AND THE EARLIER DATE IS KEPT: March salary paid in April or later. Sub-rule (2)(a) reaches income
    "credited or paid" in March, and a March wage month's salary is credited in the March books when the run is finalised; read so,
    the deposit is due on 30 April. Read as reaching salary only when it is PAID in March (because section 192 deducts at payment),
    (2)(b) dates it from the payment month. The text does not settle which, so this keeps 30 April, the date that cannot be late on
    either reading, and `salary_tds_deposit_open_reading` names the other for the CA.
    """
    if paid_on is None:
        return tds_deposit_due_date(wage_year, wage_month)
    if wage_month == 3 and (paid_on.year, paid_on.month) > (wage_year, 3):
        return tds_deposit_due_date(wage_year, 3)
    return tds_deposit_due_date(paid_on.year, paid_on.month)


def salary_tds_deposit_open_reading(wage_year: int, wage_month: int, paid_on: Optional[date] = None) -> Optional[date]:
    """The later due date the other reading of Rule 30(2) / rule 218(2) would give, where the text leaves one open (March salary
    paid after March: `salary_tds_deposit_due_date`), or None where the date is settled."""
    if paid_on is None or wage_month != 3 or (paid_on.year, paid_on.month) <= (wage_year, 3):
        return None
    return tds_deposit_due_date(paid_on.year, paid_on.month)


#: The first financial year tax COLLECTED in March is due by 30 April: the Income-tax Rules 2026, rule 218(2)(a), "on or before 30th
#: April, where the income or amount is credited or paid, or debited or received in the month of March", which covers collection
#: under Chapter XIX-B. Before it the 1962 Rules' rule 37CA(2) governs: "within one week from the last day of the month in which the
#: collection is made", with no March exception. Read 17-12-2026 (POST-A-722; income-tax-rules-1962-part-4.txt,
#: income-tax-rules-2026-pages-201-300.txt).
TCS_MARCH_ON_30_APRIL_FROM_FY: int = 2026


def tcs_deposit_due_date(period_year: int, period_month: int) -> date:
    """TCS collected in a month by a collector that is not an office of the Government.

    Up to FY 2025-26, rule 37CA(2): one week from the last day of the month, so the seventh of the next month, March included (7
    April). From FY 2026-27, rule 218(2): 30 April for March and the seventh otherwise, the same as tax deducted. The
    calendar's TCS deposit reads it (POST-A-590), so that it does not take `tds_deposit_due_date`'s 30 April for an earlier March.
    """
    fy_start = period_year if period_month >= 4 else period_year - 1
    if period_month == 3 and fy_start >= TCS_MARCH_ON_30_APRIL_FROM_FY:
        month, day = TDS_MARCH_DEPOSIT_MONTH_DAY
        return nth_of_month(period_year, month, day)
    y, m = next_month(period_year, period_month)
    return nth_of_month(y, m, TDS_DEPOSIT_DAY)


#: Said beside the ESI date on the payroll hand-off for a wage month under the 2026 Regulations (POST-A-905): what falls on that day, and
#: the return that has no day of its own.
ESI_MONTH_NOTE = (
    "The month's ESI return and its payment are both due within 15 days of the month's end (regulations 16 and 19 of the ESI (General) "
    "Regulations, 2026, in force from 21 November 2026). A return in Form 8B is owed as well, at least once in every month, nil where "
    "nobody was certified unfit for work or on benefit (regulation 38(3)). It is filed on ESIC's portal and is not prepared here.")


def payroll_deposit_due_dates(period_year: int, period_month: int) -> list[dict]:
    """Every statutory deposit arising from one month's payroll, soonest first.

    Professional tax is not here: each state fixes its own dates, so a month
    has no date until the client's states are known. `professional_tax_dates`
    below gives them for the states whose text has been read.
    """
    from domain.tds.provisions import provision
    wage_month = date(period_year, period_month, 1)
    return sorted(
        [
            {"label": "EPF contribution", "authority": "EPFO",
             "due_date": epf_deposit_due_date(period_year, period_month),
             "statute": "Employees' Provident Funds Scheme, 2026, paras 24(2)(ix) and 28(3)"},
            {"label": "ESI contribution", "authority": "ESIC",
             "due_date": esi_deposit_due_date(period_year, period_month),
             "statute": esi_deposit_statute(period_year, period_month)},
            {"label": "TDS on salary", "authority": "Income Tax Department",
             "due_date": tds_deposit_due_date(period_year, period_month),
             "statute": f"{provision('salary_tax', event_date=wage_month)} with {provision('deposit_date', event_date=wage_month)}"},
        ],
        key=lambda d: d["due_date"],
    )


# ── Professional tax: each state's own Act (POST-A-883, POST-B-152) ─────────
#
# The owner's decision of 01-12-2026: built-in dates, one state at a time, each
# after its text is read; no date a firm types. Read 25-12-2026 from the copies
# stored under docs/compliance/sources/state-professional-tax/:
#
#   Maharashtra  Rule 11(3) of the 1975 Rules, as amended on 28-02-2026. Tax and
#                return go together (rule 11(1)). An employer whose tax of the
#                previous year was below Rs 1,00,000 files once, by 15 March,
#                for the twelve months from March to February; one whose tax was
#                Rs 1,00,000 or more files every month, by the 15th, for the
#                month before. Until the amendment the days were 31 March and
#                the last day of the month. An employer registered during the
#                year files monthly until it ends (rule 11A).
#   Karnataka    Section 6A of the 1976 Act: a statement with the tax within
#                twenty days of the expiry of the month; section 6: a return
#                within sixty days of the expiry of the year.
#   West Bengal  Rule 12 of the 1979 Rules (the Department's copy of 2008): the
#                tax within twenty-one days of the expiry of each month; the
#                yearly return within one month of the expiry of the year. The
#                Department's own page (25-12-2026) says the same for all
#                employers: the 21st of the next month, and 30 April.
#   Tripura      Rule 12(1) of the 1998 Rules: a monthly return "on or before the
#                last day of every month" for the month immediately before, and
#                rule 12(2): the tax is paid before the return is furnished.
#   Madhya Pradesh  Section 12(2) of the 1995 Act: the tax "within ten days of the
#                end of the month for which the deduction has been made"; rule
#                11(1): a return for each quarter "on or before the fifteenth
#                day of the month following the quarter".
#   Jharkhand    Sections 5 and 6 of the 2011 Act: the quarter's tax "by the
#                fifteenth day of the month after the expiry of a quarter". Rule
#                12(1) prints the returns' days as 15 May, 16 August, 15 November
#                and 15 February for the quarters ending 30 June, 30 September, 31
#                December and 31 March: each falls inside
#                the quarter they report, so no return date is given (`PT_NOTES`).
#   Punjab       Rule 10 of the 2018 Rules: the yearly return by 30 April with the
#                receipted challans. Section 10(2) of the Act has the tax paid
#                every month "within the prescribed time" and the Rules read
#                prescribe no day, so the month has no date (`PT_NOTES`).
#
# Read 1 and 2 January 2027 (POST-A-1005):
#   Assam        Rule 12 of the 1947 Rules, as substituted from 30-09-1992: a monthly
#                return "on or before the last day of every month" for the month
#                immediately before, and the tax is paid before it is furnished.
#   Telangana    The Commercial Taxes Department's own help page: the return and the
#                tax "on or before 10th day of month succeeding the month for which
#                the return to be filed". The Rules of 1987 print no day.
#   Gujarat      The Surat Municipal Corporation's answer 20: an employer with 20
#                staff pays "after completing the month within 15 days", and one with
#                fewer "after completing three month within 15 day", with Form 5.
#   Kerala       Kerala Panchayat Raj Act, 1994 (section 205F(2)) and the same words in the
#                Kerala Municipality Act, 1994 (its stored copy has lost that section's
#                number): the half-year's tax "Before the end of
#                August and February every year". It is taken in those two months.
#   Manipur and Mizoram   "within thirty days of such deduction" (section 19(3) of the
#                1981 Act; section 18(3) of the 1995 Act): thirty days from the day the
#                pay was given, which is not one day of the month (`PT_NOTES`).
#   Nagaland     Section 8 of its Act leaves the day to Rules that were not found
#                (`PT_NOTES`).
#
# A state is added here when its own text has been read, and never before.
#: The words `client_pt_registrations.return_frequency` stores (migration 907).
PT_MONTHLY, PT_YEARLY = "monthly", "annual"
#: The quarter's tax (Jharkhand) and the quarter's return (Madhya Pradesh).
PT_QUARTERLY = "quarterly"
#: Kerala's, whose tax is for a half-year.
PT_HALF_YEARLY = "half_yearly"
PT_DATED_STATES: dict[str, str] = {"AS": "Assam", "GJ": "Gujarat", "JH": "Jharkhand", "KA": "Karnataka", "KL": "Kerala", "MH": "Maharashtra", "MP": "Madhya Pradesh",
                                   "PB": "Punjab", "TG": "Telangana", "TR": "Tripura", "WB": "West Bengal"}
#: The states where how often an employer files decides the dates, and is a fact about the client that somebody records: the two answers each takes, and the
#: rule in the words of the screen that asks. `client_pt_registrations.return_frequency` holds the answer (migrations 907 and 1025).
PT_HOW_OFTEN: dict[str, tuple[str, str]] = {"GJ": (PT_MONTHLY, PT_QUARTERLY), "MH": (PT_MONTHLY, PT_YEARLY)}
PT_HOW_OFTEN_RULE: dict[str, str] = {
    "GJ": ("In Gujarat an employer with 20 or more staff pays by the 15th of the next month, and one with fewer by the 15th after every three months (Surat Municipal "
           "Corporation, answer 20)."),
    "MH": ("In Maharashtra an employer files monthly where its professional tax of the year before was Rs 1,00,000 or more, or where it was registered during this "
           "year, and yearly where it was less (rule 11(3) and rule 11A). The department shows it on the registration's own profile."),
}
PT_STATES_ASKING_HOW_OFTEN: frozenset[str] = frozenset(PT_HOW_OFTEN)
#: The obligation each professional tax date is recorded under. The state is in the key, because one client can owe two states for the
#: same month and the calendar keys a row on (type, period start); and Maharashtra's two kinds of filer are two keys, because a change
#: from one to the other is what `_stale_professional_tax_rows` has to see. A test holds these to `PT_DATED_STATES`.
PT_OBLIGATION_TYPES: dict[tuple[str, str], str] = {
    ("MH", PT_MONTHLY): "PT_MH_DEPOSIT", ("MH", PT_YEARLY): "PT_MH_YEARLY_DEPOSIT",
    ("KA", PT_MONTHLY): "PT_KA_DEPOSIT", ("KA", PT_YEARLY): "PT_KA_RETURN",
    ("WB", PT_MONTHLY): "PT_WB_DEPOSIT", ("WB", PT_YEARLY): "PT_WB_RETURN",
    ("TR", PT_MONTHLY): "PT_TR_DEPOSIT", ("PB", PT_YEARLY): "PT_PB_RETURN",
    ("MP", PT_MONTHLY): "PT_MP_DEPOSIT", ("MP", PT_QUARTERLY): "PT_MP_RETURN", ("JH", PT_QUARTERLY): "PT_JH_DEPOSIT",
    ("GJ", PT_MONTHLY): "PT_GJ_DEPOSIT", ("GJ", PT_QUARTERLY): "PT_GJ_QUARTERLY_DEPOSIT", ("AS", PT_MONTHLY): "PT_AS_DEPOSIT", ("TG", PT_MONTHLY): "PT_TG_DEPOSIT",
    ("KL", PT_HALF_YEARLY): "PT_KL_DEPOSIT",
}
#: What a State's own text says about its dates that a date on the calendar cannot, told beside the rows the calendar did get.
PT_NOTES: dict[str, str] = {
    "JH": ("Jharkhand's quarterly return has no date here. Rule 12(1) prints 15 May, 16 August, 15 November and 15 February for the quarters ending 30 June, "
           "30 September, 31 December and 31 March, which puts them inside the quarter they report. The dates added are the Act's own for the tax "
           "(sections 5 and 6). Check the return's day with the Department."),
    "PB": ("Punjab's professional tax is deducted by the month and has no monthly date here. Section 10(2) of its Act has it paid every month within the "
           "prescribed time, and its Rules prescribe no day. The date added is the yearly return's (rule 10), which carries the receipted challans."),
    "MN": ("Manipur's professional tax has no date here. It is paid within thirty days of the day it was taken from the pay (section 19(3) of its Act), and the day "
           "the pay was given is not one day of the month."),
    "MZ": ("Mizoram's professional tax has no date here. It is paid within thirty days of the day it was taken from the pay (section 18(3) of its Act), and the day "
           "the pay was given is not one day of the month."),
    "NL": ("Nagaland's professional tax has no date here. Section 8 of its Act leaves the day to Rules that were not found."),
}
#: The Greater Chennai Corporation's own professional tax (POST-A-885). It is a city's and not a State's, so it is not one of `PT_DATED_STATES`: Tamil
#: Nadu as a State has no date. Rule 277(3) of the Tamil Nadu Urban Local Bodies Rules, 2023 (stored, read 27-12-2026): the employer pays the
#: half-year's tax "by 30 September and 31 March every year along with the details in Form 14". The Rules are in force from 13-04-2023.
GREATER_CHENNAI_PT_TYPE = "PT_TN_CHENNAI_DEPOSIT"
GREATER_CHENNAI_PT_FROM_FY_END = 2024


def greater_chennai_pt_due_date(half_year_start: date) -> date:
    """The day the professional tax of the half-year beginning on 1 April or 1 October is paid to the Corporation by."""
    return date(half_year_start.year, 9, 30) if half_year_start.month == 4 else date(half_year_start.year + 1, 3, 31)


def greater_chennai_pt_dates(financial_year_end: int) -> list[dict]:
    """The two half-years of a financial year, each with the day it is paid by; [] for a year before the Rules."""
    if financial_year_end < GREATER_CHENNAI_PT_FROM_FY_END:
        return []
    halves = ((date(financial_year_end - 1, 4, 1), date(financial_year_end - 1, 9, 30)), (date(financial_year_end - 1, 10, 1), date(financial_year_end, 3, 31)))
    return [{"period_start": start, "period_end": end, "due_date": greater_chennai_pt_due_date(start),
             "label": f"{start:%B} {start.year} to {end:%B} {end.year}", "statute": "Tamil Nadu Urban Local Bodies Rules, 2023, rule 277(3)"}
            for start, end in halves]


#: The Labour Welfare Fund of the two States whose Acts are held (POST-A-934; both read 27-12-2026): the last day each lets the money be paid on in
#: the month after the count. Maharashtra's section 6BB(3) says "before the 15th day of July and 15th day of January", which is by the 14th;
#: Karnataka's section 7A(3) "on or before 15th January of the following year".
LWF_PAID_BY_DAY: dict[str, int] = {"MH": 14, "KA": 15}
#: One obligation type a State, for every State that levies the fund: a firm may record one that is not held here (POST-B-159), and its pay-by day then
#: comes from what the firm recorded. A test holds the keys to `domain.payroll.lwf.LEVYING_STATES`.
LWF_OBLIGATION_TYPES: dict[str, str] = {code: f"LWF_{code}_DEPOSIT" for code in ("MH", "KA", "AP", "CG", "CH", "DL", "GA", "GJ", "HR", "KL", "MP", "OD", "PB", "TG", "TN",
                                                                                 "WB")}


def lwf_due_date(state: str, counted_on: date) -> date:
    """The last day the fund counted on `counted_on` (30 June or 31 December) is paid to the State's Board by."""
    year, month = (counted_on.year + 1, 1) if counted_on.month == 12 else (counted_on.year, counted_on.month + 1)
    return date(year, month, LWF_PAID_BY_DAY[state])


#: Maharashtra's last change to the Rs 1,00,000 line before the one above was of 06-06-2019, so no earlier year is dated. Gujarat's and Kerala's begin with the
#: rates they belong to.
PT_DATES_FROM_FY_END = 2020
_GJ_FROM_FY_END, _KL_FROM_HALF_YEAR = 2023, date(2024, 10, 1)
_MH_DAY_15_FROM = (2026, 3)


def professional_tax_dates(state: str, financial_year_end: int, how_often: Optional[str] = None) -> list[dict]:
    """What an employer owes one state for one financial year, soonest first: `kind`, `label`, `period_start`, `period_end`,
    `due_date` and `statute`. [] for a state not read, a year before `PT_DATES_FROM_FY_END`, and for Maharashtra and Gujarat while `how_often`
    is not known: the caller says why there is no date, and none is ever guessed."""
    y = financial_year_end
    if state not in PT_DATED_STATES or y < PT_DATES_FROM_FY_END:
        return []
    fy = [(y - 1, m) for m in range(4, 13)] + [(y, m) for m in range(1, 4)]
    out: list[dict] = []

    def add(kind, label, start, end, due, statute):
        out.append({"kind": kind, "label": label, "period_start": start, "period_end": end, "due_date": due, "statute": statute})

    if state == "MH":
        statute = "Rule 11(3), Maharashtra State Tax on Professions, Trades, Callings and Employments Rules, 1975"
        if how_often == PT_YEARLY:
            due = date(y, 3, 15) if (y, 3) >= _MH_DAY_15_FROM else date(y, 3, 31)
            add(PT_YEARLY, "tax and yearly return", date(y - 1, 3, 1), last_day_of_month(y, 2), due, statute)
        elif how_often == PT_MONTHLY:
            for ry, rm in fy:                                   # the RETURN month; it reports the month before
                wy, wm = (ry, rm - 1) if rm > 1 else (ry - 1, 12)
                due = date(ry, rm, 15) if (ry, rm) >= _MH_DAY_15_FROM else last_day_of_month(ry, rm)
                add(PT_MONTHLY, "tax and return", date(wy, wm, 1), last_day_of_month(wy, wm), due, statute)
        return out
    if state == "PB":
        add(PT_YEARLY, "yearly return", date(y - 1, 4, 1), date(y, 3, 31), date(y, 4, 30), "Rule 10, Punjab State Development Tax Rules, 2018")
        return out
    if state in ("AS", "TR"):
        statute = ("Rule 12, Tripura Professions, Trades, Callings and Employments Taxation Rules, 1998" if state == "TR" else
                   "Rule 12, Assam Professions, Trades, Callings and Employments Taxation Rules, 1947")
        for wy, wm in fy:
            add(PT_MONTHLY, "tax and return", date(wy, wm, 1), last_day_of_month(wy, wm), last_day_of_month(*next_month(wy, wm)), statute)
        return out
    if state == "TG":
        for wy, wm in fy:
            add(PT_MONTHLY, "tax and return", date(wy, wm, 1), last_day_of_month(wy, wm), nth_of_month(*next_month(wy, wm), 10),
                "Commercial Taxes Department, Telangana: its help page on professional tax returns")
        return out
    if state == "KL":
        for start, end, due in ((date(y - 1, 4, 1), date(y - 1, 9, 30), date(y - 1, 8, 31)), (date(y - 1, 10, 1), date(y, 3, 31), last_day_of_month(y, 2))):
            if start >= _KL_FROM_HALF_YEAR:
                add(PT_HALF_YEARLY, "tax", start, end, due, "Section 205F(2), Kerala Panchayat Raj Act, 1994, and the same words in the Kerala Municipality Act, 1994")
        return out
    if state == "GJ":
        statute = "Surat Municipal Corporation, Profession Tax Recovery Cell, answer 20"
        if y < _GJ_FROM_FY_END:
            return []
        for wy, wm in (fy if how_often == PT_MONTHLY else fy[2::3] if how_often == PT_QUARTERLY else ()):
            first = date(wy, wm if how_often == PT_MONTHLY else wm - 2, 1)
            add(str(how_often), "tax and return", first, last_day_of_month(wy, wm), nth_of_month(*next_month(wy, wm), 15), statute)
        return out
    if state in ("JH", "MP"):
        for qy, qm in fy[2::3]:                                 # the last month of each quarter
            label, statute = (("tax", "Sections 5 and 6, Jharkhand Tax on Professions, Trades, Callings and Employments Act, 2011") if state == "JH" else
                              ("quarterly return", "Rule 11, Madhya Pradesh Vritti Kar Niyam, 1995"))
            add(PT_QUARTERLY, label, date(qy, qm - 2, 1), last_day_of_month(qy, qm), nth_of_month(*next_month(qy, qm), 15), statute)
        if state == "MP":
            for wy, wm in fy:
                add(PT_MONTHLY, "tax", date(wy, wm, 1), last_day_of_month(wy, wm), nth_of_month(*next_month(wy, wm), 10),
                    "Section 12(2), Madhya Pradesh Vritti Kar Adhiniyam, 1995")
        return sorted(out, key=lambda d: d["due_date"])
    days, monthly_statute, yearly_due, yearly_statute = {
        "KA": (20, "Section 6A, Karnataka Tax on Professions, Trades, Callings and Employments Act, 1976",
               date(y, 3, 31) + timedelta(days=60),
               "Section 6, Karnataka Tax on Professions, Trades, Callings and Employments Act, 1976"),
        "WB": (21, "Rule 12, West Bengal State Tax on Professions, Trades, Callings and Employments Rules, 1979",
               date(y, 4, 30), "Rule 12, West Bengal State Tax on Professions, Trades, Callings and Employments Rules, 1979"),
    }[state]
    for wy, wm in fy:
        add(PT_MONTHLY, "tax", date(wy, wm, 1), last_day_of_month(wy, wm), nth_of_month(*next_month(wy, wm), days), monthly_statute)
    add(PT_YEARLY, "yearly return", date(y - 1, 4, 1), date(y, 3, 31), yearly_due, yearly_statute)
    return sorted(out, key=lambda d: d["due_date"])


def professional_tax_year_end(state: str, wage_year: int, wage_month: int) -> int:
    """The calendar year in which the financial year whose list carries this wage month ends. Maharashtra's list runs March to
    February, because a return reports the month before it; the others run April to March."""
    first = 3 if state == "MH" else 4
    return wage_year + 1 if wage_month >= first else wage_year


def professional_tax_date_for_month(state: str, wage_year: int, wage_month: int, how_often: Optional[str] = None) -> Optional[dict]:
    """The row of `professional_tax_dates` by which this month's deduction is paid, or None where there is no date."""
    rows = professional_tax_dates(state, professional_tax_year_end(state, wage_year, wage_month), how_often)
    start = date(wage_year, wage_month, 1)
    monthly = next((r for r in rows if r["kind"] == PT_MONTHLY and r["period_start"] == start), None)
    if monthly or state not in ("MH", "JH", "GJ", "KL"):
        return monthly
    if state == "KL" and wage_month not in (8, 2):
        return None                                             # Kerala's half-year is taken in August and in February and in no other month
    return next((r for r in rows if r["period_start"] <= start <= r["period_end"]), None)


# IT Act, Section 211 — Advance tax due dates
ADVANCE_TAX_SCHEDULE = [
    (6, 15, 15),   # 15% by 15 Jun
    (9, 15, 45),   # 45% by 15 Sep
    (12, 15, 75),  # 75% by 15 Dec
    (3, 15, 100),  # 100% by 15 Mar
]

# Companies Act 2013 — annual ROC filing offsets from the AGM date. R3.1:
# these three offsets used to be hardcoded independently in both
# services/compliance_obligation_service.py::_roc_obligations (AOC-4/MGT-7
# only) and routers/mca_workspace.py's /calendar endpoint (all three) — now
# a single source both call.
MCA_AGM_OFFSET_DAYS = {
    "ADT-1": 15,   # §139 — Auditor Appointment
    "AOC-4": 30,   # §137 — Financial Statements
    "MGT-7": 60,   # §92  — Annual Return
}


def mca_due_date(agm_date: date, form_type: str) -> date:
    return agm_date + timedelta(days=MCA_AGM_OFFSET_DAYS[form_type])


#: The third proviso to s.137(1) of the Companies Act 2013 (stored, docs/compliance/sources/companies-act/): a One Person Company
#: files its financial statements "within one hundred eighty days from the closure of the financial year". It holds no AGM, so
#: nothing is counted from one, and the member's resolution (s.122(3)) does not move this date either.
OPC_FINANCIAL_STATEMENTS_DAYS = 180


def opc_financial_statements_due_date(financial_year_end: int) -> date:
    """AOC-4 of a One Person Company for the year ending 31 March `financial_year_end`: 27 September."""
    return date(financial_year_end, 3, 31) + timedelta(days=OPC_FINANCIAL_STATEMENTS_DAYS)


#: LLP Act 2008 s.35(1): the annual return "within sixty days of closure of its financial year". Section 34(2) and (3) with rule 24(4) of the LLP Rules 2009:
#: the Statement of Account and Solvency "within a period of thirty days from the end of six months" after the year, which MCA's own guide to the form counts
#: from 30 September. Both texts are stored (docs/compliance/sources/partnership-and-llp/, mca-instruction-kits/). An LLP holds no AGM, so nothing moves either.
LLP_FORM_11_DAYS = 60
LLP_FORM_8_DAYS = 30


def llp_form_11_due_date(financial_year_end: int) -> date:
    """LLP Form 11 for the year ending 31 March `financial_year_end`: 30 May."""
    return date(financial_year_end, 3, 31) + timedelta(days=LLP_FORM_11_DAYS)


def llp_form_8_due_date(financial_year_end: int) -> date:
    """LLP Form 8 for the year ending 31 March `financial_year_end`: 30 October."""
    return date(financial_year_end, 9, 30) + timedelta(days=LLP_FORM_8_DAYS)


def advance_tax_due_dates(financial_year_end: int) -> list[dict]:
    fy_start = financial_year_end - 1
    results = []
    for month, day, cumulative_pct in ADVANCE_TAX_SCHEDULE:
        year = fy_start if month >= 4 else financial_year_end
        results.append({
            "due_date": date(year, month, day).isoformat(),
            "cumulative_percentage": cumulative_pct,
            "installment": f"{cumulative_pct}% by {date(year, month, day).strftime('%d %b %Y')}",
        })
    return results


def days_remaining(due_date: date) -> int:
    return (due_date - ist_today()).days


def compute_priority(days_left: int) -> CompliancePriority:
    if days_left < 0:
        return CompliancePriority.CRITICAL
    if days_left <= 3:
        return CompliancePriority.CRITICAL
    if days_left <= 7:
        return CompliancePriority.HIGH
    if days_left <= 15:
        return CompliancePriority.MEDIUM
    return CompliancePriority.LOW


def compute_status(days_left: int, current_status: str) -> ComplianceStatus:
    if current_status == "filed":
        return ComplianceStatus.FILED
    if days_left < 0:
        return ComplianceStatus.OVERDUE
    return ComplianceStatus.PENDING


def enrich_compliance_task(task: dict) -> dict:
    """Add computed days_remaining, priority, and derived status to a compliance task dict."""
    due = date.fromisoformat(task["due_date"])
    d = days_remaining(due)
    task["days_remaining"] = d
    task["priority"] = compute_priority(d).value
    task["status"] = compute_status(d, task.get("status", "pending")).value
    return task
