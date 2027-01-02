"""The handoff: what a CA types, where, with the portal open beside this screen.

WHY THIS EXISTS (Track F, phase F3)

Of the seven steps between "the books are right" and "the obligation is closed"
— compute, emit the artefact, pre-flight, HAND OFF, file, capture the
acknowledgement, reconcile and lock — exactly one belongs to the government
(step 5, because no source read describes a way for software to file it). Six are ours,
and step 4 was the one nothing did.

What that costs is not abstract. A CA settling one client-month opens the
payroll register for the figures, Setup for the establishment code, Outputs for
the file, the EPFO portal, the ESIC portal, the state's own site, and a
spreadsheet to keep track of which of the three are done — then types numbers
from one into another and has nowhere to put the challan number that comes back.
The figures are all computed correctly and the files are all built correctly;
what is missing is the one screen that says, in the portal's own order, what
goes in which box.

WHAT IT IS NOT, AND THIS IS THE PART TO READ

It has NO credential field, NO OTP field and NO embedded portal frame, and none
of those is an oversight:

  * A password box in this product is a credential-capture surface whatever it
    is labelled, and whatever the intention behind it. The same rule already
    governs the GST filing demo and the Account Aggregator consent flow, for
    the same reason.
  * An OTP is typed on the portal, never in the software that prepared the
    return. Even where a real filing integration exists one day, the second
    factor stays where the statute put it.
  * Nothing here transmits. Every panel ends in "download this, upload it
    there, then tell us what came back". The channel EPFO's circular, FAQs and
    manual describe is the establishment's own login on the unified portal, and
    the one ESIC describes is the employer's login on its portal; no source read
    describes an API or a registration that would let software file either, or
    any state's professional tax (docs/compliance/09, the filing access table).

WHY IT IS ASSEMBLED IN apps/api RATHER THAN IN THE SCREEN

Which obligations arise from a month, in what order, with which warnings, is a
statutory judgement and not a layout. Professional tax has no due date this
product will state (each state fixes its own), ESI's period is not the wage
month, and EPFO's blocking rule can make a perfectly correct file unacceptable
today. A browser assembling that from four endpoints would be deciding it.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing in this module transmits.
"""
from __future__ import annotations
from core.brand import PRODUCT_NAME

from dataclasses import dataclass, field
from datetime import date
from typing import Mapping, Optional, Sequence

from domain.compliance_engine import (
    ESI_MONTH_NOTE, esi_deposit_statute, esi_under_2026_regulations, PT_HALF_YEARLY, PT_HOW_OFTEN, PT_NOTES, PT_QUARTERLY, PT_STATES_ASKING_HOW_OFTEN, PT_YEARLY, professional_tax_year_end,
)
from domain.compliance import dates_in_force
from domain.money_sentence import rupee_whole_text
from domain.payroll import ecr_arrears
from domain.payroll import greater_chennai as chennai
from domain.payroll import lwf
from domain.payroll import pf_wage_election as pf_election
from domain.payroll import voluntary_pf
from domain.payroll.professional_tax import LEVYING_STATES, PAID_TO_THE_COUNCIL, state_name
from domain.payroll.statutory import admin_charge_caveat

EPF = "epf"
ESIC = "esic"
PROFESSIONAL_TAX = "professional_tax"
LABOUR_WELFARE_FUND = "lwf"

#: Where the CA actually goes. Named, not linked from a stored config, because
#: a portal hostname that can be edited is a phishing target: a handoff screen
#: that sends a CA to a host somebody typed into a settings table is worse than
#: one that sends them nowhere.
PORTALS: dict[str, tuple[str, str]] = {
    EPF: ("EPFO Unified Portal (Employer)", "unifiedportal-emp.epfindia.gov.in"),
    ESIC: ("ESIC Employer Portal", "esic.gov.in"),
    # Deliberately not a hostname. Professional tax is levied by twenty-two
    # states and each runs its own site — mgstd.gov.in, ctax.kar.nic.in and
    # twenty more. Naming one would send a CA in Karnataka to Maharashtra's.
    PROFESSIONAL_TAX: ("the state commercial-tax portal", ""),
}

#: ESIC's own manual, of a contribution already submitted: "No way contribution
#: amount submitted during monthly contribution will reduce." A supplementary
#: return can only INCREASE it. An over-declaration therefore has no ordinary
#: route back, which makes the confirm-before-submit moment on the ESIC portal
#: materially different from the EPFO one — and is exactly the kind of fact a
#: CA needs BEFORE they click, not in a manual they have not read.
ESIC_IRREVERSIBLE = (
    "Check the figures before you submit. By ESIC's own filing manual, a monthly "
    "contribution already submitted cannot be REDUCED — a supplementary return "
    "can only add to it — so an over-declaration has no ordinary way back."
)

#: The same manual, on what the file must contain: "successful transaction only
#: when all the Employees' (who are currently mapped in the system) details are
#: entered perfectly." One missing person fails the whole upload.
ESIC_ALL_OR_NOTHING = (
    "By ESIC's own filing manual the upload is all-or-nothing against the "
    "portal's own list of mapped insured persons. If somebody is mapped at ESIC and missing from this file, "
    "the whole file is rejected — not just their row."
)

#: And on a zero: "Once 0 wages given, IP will be removed from the employer's
#: record." A zero-wage row does not report a month, it de-registers somebody.
ESIC_ZERO_REMOVES = (
    "Never enter 0 wages to report an unpaid month. By ESIC's own filing manual a "
    "zero takes the insured person OFF the establishment's record at ESIC, and they stop being listed "
    "in later months. An unpaid month needs a reason code, which is why members "
    "with no wages come back as problems here rather than as rows."
)

#: The file format, which the panel said nothing about (POST-A-088). ESIC's manual says the bulk upload takes only the
#: portal's own "Sample MC Template" (Excel 97-2003, every column as Text), and this product builds a CSV. The sentence
#: is the MANUAL's statement, of unknown vintage, and is worded as that: it has not been confirmed against the live
#: portal (docs/compliance/08, F1), and no part of the product claims the portal rejects or accepts any other format.
ESIC_THEIR_TEMPLATE = (
    "ESIC's own manual says the bulk upload takes only the portal's Sample MC Template (Excel 97-2003, every column "
    "as Text), and this file is a CSV: copy its rows into that template before you upload. That is the manual's "
    "statement, not something this product has confirmed on the live portal."
)


# THE THREE THINGS A CA DOES AT THE PORTAL BEFORE AN ECR UPLOAD THAT THE PRODUCT CANNOT DO FOR THEM (POST-A-520). They are advice and carry no claim of what the
# portal will accept: the product does not see EPFO's record of the members, so a file that is right by the books can still disagree with it. Their source is
# EPFO's own FAQs (question 23 on exits; question 9 on what a return is checked against) and the Unified Portal User Manual v3.0 (page 6, the "Download Active
# Member List" Excel; page 8, the upload form's contribution rate), read on 19-11-2026. Nothing in them is a figure or a date.
EPF_MARK_EXITS_FIRST = (
    "Before you upload, mark on the portal the exit of everyone who has left. EPFO's own FAQs say that exits not marked in "
    "time leave members treated as active, and that this may block future filings.")
EPF_COMPARE_WITH_THE_PORTALS_LIST = (
    f"The portal checks a return against its own record of each member, which {PRODUCT_NAME} cannot see, so a file that is right "
    "by your books can still disagree with it. Download the portal's Active Member List (an Excel file with each member's UAN, "
    "date of joining, date of exit, Aadhaar status and pension flags) and compare it with this file before you upload.")


def _percent(bps: int) -> str:
    """1200 -> "12", 833 -> "8.33", in integer arithmetic."""
    return f"{bps // 100}.{bps % 100:02d}".rstrip("0").rstrip(".")


def epf_rate_sentence(employee_rate_bps: int) -> str:
    """What the upload form's contribution-rate box should be set to, said from the rate the payslips deducted at."""
    return (f"The portal's upload form asks for the contribution rate (12% or 10%). This file was built at "
            f"{_percent(int(employee_rate_bps))}%, the employee rate the payslips deducted at: choose the same on the portal so the "
            f"box and the file agree.")


@dataclass(frozen=True)
class IdentityField:
    """One identifier the portal asks for, and where it came from."""
    label: str
    value: Optional[str]
    note: Optional[str] = None

    def to_dict(self) -> dict:
        return {"label": self.label, "value": self.value, "note": self.note}


@dataclass(frozen=True)
class Figure:
    """A number the portal will show back and ask the CA to confirm.

    `amount_paise` and `count` are alternatives, not a pair: a headcount is not
    money and formatting it as ₹40.00 because the field was called amount is
    the kind of thing a CA notices and stops trusting the screen over.

    `rupees` is for the two files that carry WHOLE RUPEES on the wire — the ECR
    and the ESIC return both do, because both portals work in rupees — so the
    figure is reported in the unit the portal will show, not converted into
    paise and back.
    """
    label: str
    amount_paise: Optional[int] = None
    rupees: Optional[int] = None
    count: Optional[int] = None
    note: Optional[str] = None

    def to_dict(self) -> dict:
        return {"label": self.label, "amount_paise": self.amount_paise,
                "rupees": self.rupees, "count": self.count, "note": self.note}


@dataclass(frozen=True)
class Artefact:
    """The file the CA uploads, or an honest account of why there is none."""
    available: bool
    filename: Optional[str] = None
    endpoint: Optional[str] = None
    why_not: Optional[str] = None

    def to_dict(self) -> dict:
        return {"available": self.available, "filename": self.filename,
                "endpoint": self.endpoint, "why_not": self.why_not}


@dataclass(frozen=True)
class Obligation:
    """One statutory settlement, in the order its portal asks for it."""
    scheme: str
    key: str
    title: str
    authority: str
    portal: str
    portal_host: str
    wage_month: str
    period_label: str
    state: Optional[str] = None
    due_date: Optional[str] = None
    due_note: Optional[str] = None
    statute: Optional[str] = None
    identity: list[IdentityField] = field(default_factory=list)
    confirm: list[Figure] = field(default_factory=list)
    artefact: Artefact = field(default_factory=lambda: Artefact(False))
    blocking: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    record_back: Optional[str] = None
    #: Where the acknowledgement is one of a fixed set, the set — EPFO's return
    #: types, which this product already decides (ecr_sequence.decide_returns)
    #: and which the recording form used to ask about from scratch, defaulting
    #: to Regular whatever the month actually needed.
    record_options: list[str] = field(default_factory=list)
    recorded: Optional[dict] = None
    #: Where the return and the payment are two records (EPF; POST-A-267): what to write down of the PAYMENT, and the payment recorded. For a
    #: scheme with one record both are None and `recorded` says all there is.
    payment_record_back: Optional[str] = None
    payment_recorded: Optional[dict] = None

    def to_dict(self) -> dict:
        return {
            "scheme": self.scheme,
            "key": self.key,
            "title": self.title,
            "authority": self.authority,
            "portal": self.portal,
            "portal_host": self.portal_host,
            "wage_month": self.wage_month,
            "period_label": self.period_label,
            "state": self.state,
            "due_date": self.due_date,
            "due_note": self.due_note,
            "statute": self.statute,
            "identity": [f.to_dict() for f in self.identity],
            "confirm": [f.to_dict() for f in self.confirm],
            "artefact": self.artefact.to_dict(),
            "blocking": list(self.blocking),
            "warnings": list(self.warnings),
            "record_back": self.record_back,
            "record_options": list(self.record_options),
            "recorded": self.recorded,
            "payment_record_back": self.payment_record_back,
            "payment_recorded": self.payment_recorded,
        }


def contribution_period_label(period: str) -> str:
    """"2026-H1" as a CA would say it out loud.

    ESI Rule 50's periods are April-September and October-March, labelled by the
    year the period STARTED — so the second one spans a calendar year boundary
    and "2026-H2" means October 2026 to March 2027, not anything in H2 of 2026.
    Spelling it out is the whole point: the label is ambiguous to everybody who
    has not read Rule 50, and this screen is read under time pressure.
    """
    year, half = period.split("-")
    y = int(year)
    if half == "H1":
        return f"April – September {y} (contribution period {period})"
    return f"October {y} – March {y + 1} (contribution period {period})"


#: Paragraph 29(2) of the Employees' Provident Funds Scheme, 2026 (G.S.R. 525(E) of 29-06-2026, stored, read 15-12-2026).
EPF_LATE_FEE = (
    "From 29 June 2026, a return filed late carries a fee of ₹500 for each day of delay, at most the administrative charges for "
    "the month it relates to (Employees' Provident Funds Scheme, 2026, paragraph 29(2)). The day a return is filed is the "
    "portal's, so the fee is not computed here.")


def month_label(wage_month: str) -> str:
    """"2026-09" as "September 2026"."""
    names = ("January", "February", "March", "April", "May", "June", "July",
             "August", "September", "October", "November", "December")
    y, m = int(wage_month[:4]), int(wage_month[5:7])
    return f"{names[m - 1]} {y}"


def _employer_pf_column(file_totals: dict) -> int:
    """File column 9 in whole rupees: the totals' own figure where they carry one, else column 7 less column 8 (EPFO's rule)."""
    carried = file_totals.get("employer_epf_contribution")
    if carried is not None:
        return int(carried)
    return int(file_totals.get("epf_contribution") or 0) - int(file_totals.get("eps_contribution") or 0)


def epf_obligation(
    *,
    wage_month: str,
    due_date: Optional[str],
    establishment_code: Optional[str],
    identity_gaps: list[str],
    file_totals: dict,
    edli_paise: int,
    admin_paise: int,
    problems: list[str],
    filable: bool,
    filename: Optional[str],
    blocking_months: list[str],
    sequence_note: Optional[str],
    required_returns: list[str],
    return_type_reason: Optional[str],
    interest_note: Optional[str],
    recorded: Optional[dict] = None,
    employee_rate_bps: Optional[int] = None,
    one_time_pf_wages: Sequence[tuple[str, int]] = (),
    payment_recorded: Optional[dict] = None,
) -> Obligation:
    """The EPFO ECR panel.

    The confirm block mixes two sources ON PURPOSE, and says so. The wages and
    contributions are the FILE's own totals — they are what the portal will read
    back off the upload, so a CA comparing the screen to the portal is comparing
    like with like. EDLI (A/c 21) and the administrative charge (A/c 2) are NOT
    in the file: the portal raises them on the challan itself, and the figures
    here are this product's own, carried so the CA can see a disagreement rather
    than discover it as an unexplained difference on the challan.

    A BLOCKED MONTH IS NOT A WRONG FILE. EPFO's revamped ECR will not accept a
    month while an earlier one is unapproved, and that is a fact about the
    upload, not about the return — so it goes in `blocking`, which the screen
    shows beside the download rather than instead of it. Folding it into
    `problems` would withhold a correct return.
    """
    identity = [IdentityField(
        "EPF establishment code", establishment_code,
        "EPFO takes the establishment from your portal login — the ECR file "
        "does not carry it — so this is here to tell you which establishment "
        "this file belongs to.")]

    # Members declared on ACTUAL wages above the ceiling by the employer's
    # recorded election (payroll-22). With none, every line below reads exactly
    # as it always did; with some, EPF wages are no longer the base A/c 21 is
    # raised on, and saying so is the point of the extra figure and the warning.
    on_actual = int(file_totals.get("members_on_actual_wages") or 0)
    voluntary = int(file_totals.get("voluntary_contribution") or 0)

    confirm = [
        Figure("Members in the file", count=int(file_totals.get("members") or 0)),
        Figure("Total EPF wages", rupees=int(file_totals.get("epf_wages") or 0),
               note=("what the portal computes A/c 1 from; EDLI (A/c 21) is "
                     "raised on the EDLI wages below, which stay at the ceiling"
                     if on_actual else
                     "what the portal computes A/c 1 and A/c 21 from")),
        Figure("Total EPS wages", rupees=int(file_totals.get("eps_wages") or 0),
               note="capped at the notified wage ceiling per member (₹25,000 from "
                    "17-09-2026, ₹15,000 before)"),
        # THE THREE CONTRIBUTION COLUMNS UNDER EPFO'S OWN NAMES, then the account they make up (POST-A-517). Column 9 is column 7
        # less column 8 by EPFO's own rule, so it is derived here when a caller's totals do not carry it; account 1 is the employee
        # column plus the employer column, which is what the portal raises on the challan (User Manual v3.0, pages 12 and 22).
        Figure("Employee PF contribution (file column 7)",
               rupees=int(file_totals.get("epf_contribution") or 0),
               note=(f"the employees' share, with {rupee_whole_text(voluntary * 100)} of voluntary contribution in it" if voluntary else
                     "the employee's share alone, as in EPFO's own sample")),
        Figure("Employer EPS contribution (file column 8, A/c 10)",
               rupees=int(file_totals.get("eps_contribution") or 0)),
        Figure("Employer PF contribution (file column 9)",
               rupees=_employer_pf_column(file_totals),
               note=("column 7 less the voluntary contribution less column 8" if voluntary else
                     "column 7 less column 8, which is how EPFO derives it")),
        Figure("EPF, A/c 1 (columns 7 and 9 together)",
               rupees=int(file_totals.get("epf_contribution") or 0) + _employer_pf_column(file_totals),
               note="what the portal raises on the challan as account 1"),
        Figure("EDLI (A/c 21)", amount_paise=int(edli_paise or 0),
               note="not in the file — the portal raises it on the challan. "
                    "This is our figure; they should agree."),
        Figure("Administrative charges (A/c 2)", amount_paise=int(admin_paise or 0),
               note=" ".join(filter(None, (
                   "not in the file — the portal raises it on the challan. "
                   "0.50% of pay with a ₹500-a-month minimum for the establishment, as S.O. 2011(E) of 2018 set "
                   "it; a month with no contributory member carries a ₹75 minimum, paid by direct challan "
                   "entry, which nothing here posts.",
                   admin_charge_caveat(wage_month))))),
        Figure("Total to pay", amount_paise=100 * (int(file_totals.get("epf_contribution") or 0) + _employer_pf_column(file_totals)
                                                   + int(file_totals.get("eps_contribution") or 0)) + int(edli_paise or 0) + int(admin_paise or 0),
               note="every line above that is money, added up. The challan can differ by a few rupees: EDLI and the administrative charge "
                    "are rounded for each employee here and on the whole wage at the portal."),
    ]

    if on_actual:
        # Right after the EPS line, where the EDLI base belongs.
        confirm.insert(3, Figure(
            "Total EDLI wages", rupees=int(file_totals.get("edli_wages") or 0),
            note="what the portal computes A/c 21 from; capped at the ceiling "
                 "per member"))

    blocking: list[str] = []
    if blocking_months:
        blocking.append(sequence_note or (
            f"EPFO is still waiting for {', '.join(blocking_months)}. This "
            f"month's file is correct, but the portal will not accept it until "
            f"those months are filed and approved."))

    # ecr_sequence's own values are lowercase — REGULAR = "regular" — and they
    # go back to the API unchanged. Title case is for the sentence only; a
    # comparison against "Regular" would fire this warning on every ordinary
    # month, which is the way to make a real one invisible.
    beyond_regular = [r for r in required_returns if r.lower() != "regular"]
    warnings: list[str] = []
    if beyond_regular:
        warnings.append(
            "Upload this as a "
            + " and a ".join(r.title() for r in beyond_regular)
            + " return"
            + (f" — {return_type_reason}" if return_type_reason else "."))
    if on_actual:
        warnings.append(pf_election.ECR_WARNING.format(n=on_actual))
    if voluntary:
        warnings.append(voluntary_pf.FILE_WARNING.format(
            n=int(file_totals.get("members_with_a_voluntary_contribution") or 0), amount=rupee_whole_text(voluntary * 100),
            wages=rupee_whole_text(int(file_totals.get("voluntary_wages") or 0) * 100)))
    # Arrears go through a file of their own on EPFO's account, and the product makes only the monthly one (POST-A-927). Said only when there
    # is a file to upload, like the three below.
    arrears = ecr_arrears.warning(one_time_pf_wages) if filable else None
    if arrears:
        warnings.append(arrears)
    # What the product cannot see at the portal (POST-A-520): the exits, the portal's own record of the members, and the rate box.
    # THREE SENTENCES ABOUT UPLOADING A FILE, so they are said only when there is a file: a run in which nobody carries a PF
    # contribution has none, and "this file was built at 12%" beside "there is no ECR to build" is a panel that contradicts itself.
    if filable:
        warnings.append(EPF_MARK_EXITS_FIRST)
        warnings.append(EPF_COMPARE_WITH_THE_PORTALS_LIST)
        if employee_rate_bps:
            warnings.append(epf_rate_sentence(employee_rate_bps))
    # THE RETURN AND THE PAYMENT ARE TWO ACTS WITH TWO REFERENCES (POST-A-518). On EPFO's revamped system the return gets a Return
    # File ID when the file passes, the employer approves the return statement, and only then does the portal prepare the challan,
    # which gets its TRRN when it is finalised and is paid through a bank. The Employees' Provident Funds Scheme, 2026 puts them
    # in two steps as well (paras 24(2)(ix) and 28(3)). The panel records the two apart (POST-A-267), so a recorded return never reads as
    # the dues having been paid.
    warnings.append(
        "Paying is a second act. After the return is approved the portal prepares the challan, issues its TRRN when you "
        "finalise it, and takes the payment through your bank. Record the return and then the payment below, each on its own: "
        "keep the TRRN and the receipt from View/Pay Challan.")
    # The 2026 Scheme's late fee (POST-A-523): paragraph 29(2), stored and read, "a late fee of five hundred rupees per day for delay
    # in filing any return required to be filed under this Scheme", the proviso capping the total at the administrative charges for
    # the month the return relates to. It turns on when a return is FILED, which this panel cannot know, so it is said on every
    # panel from the Scheme's date and never computed.
    warnings.append(EPF_LATE_FEE)
    if identity_gaps:
        warnings.extend(identity_gaps)
    if interest_note:
        warnings.append(interest_note)

    return Obligation(
        scheme=EPF,
        key=EPF,
        title="EPF contribution (ECR)",
        authority="EPFO",
        portal=PORTALS[EPF][0],
        portal_host=PORTALS[EPF][1],
        wage_month=wage_month,
        period_label=month_label(wage_month),
        due_date=due_date,
        statute="Employees' Provident Funds Scheme, 2026, paras 24(2)(ix) and 28(3)",
        identity=identity,
        confirm=confirm,
        artefact=Artefact(
            available=bool(filable),
            filename=filename,
            endpoint="/api/payroll/runs/{run_id}/ecr",
            why_not=None if filable else (
                "; ".join(problems) if problems else
                "No member of this run carries a PF contribution, so there is "
                "no ECR to build.")),
        blocking=blocking,
        warnings=warnings,
        record_back=("the return: the Return File ID the portal gave when the file passed its checks, the return "
                     "type, and the date you submitted it — and tick approved once you have approved the return "
                     "statement on the portal, which is what clears the month"),
        record_options=list(required_returns) or ["regular"],
        recorded=recorded,
        payment_record_back="the payment: the TRRN from the challan, the day the money left, and the amount on the challan",
        payment_recorded=payment_recorded,
    )


def esic_obligation(
    *,
    wage_month: str,
    contribution_period: str,
    due_date: Optional[str],
    employer_code: Optional[str],
    identity_gaps: list[str],
    file_totals: dict,
    employee_share_paise: int,
    employer_share_paise: int,
    problems: list[str],
    filable: bool,
    filename: Optional[str],
    recorded: Optional[dict] = None,
) -> Obligation:
    """The ESIC monthly contribution panel.

    THE CONTRIBUTIONS ARE THE PORTAL'S FIGURES, NOT OURS, and the note says so.
    ESIC's manual is explicit — "IP Contribution and Employer contribution
    calculation will be automatically done by the system" — so the file carries
    days and wages only. Our own figures are shown beside them precisely so a CA
    can spot a disagreement at the confirm screen, which is the last moment it
    can be fixed: see ESIC_IRREVERSIBLE.

    THE PERIOD IS NOT THE MONTH. A CA looking for September 2026 on the portal
    finds it under contribution period 2026-H1, and the label is spelled out
    rather than shown as "2026-H1", which means nothing to anyone who has not
    read Rule 50.
    """
    year, month = int(wage_month[:4]), int(wage_month[5:7])
    identity = [IdentityField(
        "ESIC employer code", employer_code,
        "esic.gov.in takes the employer from your portal login — the "
        "contribution file does not carry it.")]

    confirm = [
        Figure("Insured persons in the file",
               count=int(file_totals.get("members") or 0)),
        Figure("Total wages", rupees=int(file_totals.get("wages_rupees") or 0),
               note="the portal computes both contributions from this"),
        Figure("Total days", count=int(file_totals.get("days") or 0)),
        Figure("Employee share (0.75%)", amount_paise=int(employee_share_paise or 0),
               note="our figure — the portal computes its own. Both shares are "
                    "rounded UP to the next whole rupee."),
        Figure("Employer share (3.25%)", amount_paise=int(employer_share_paise or 0),
               note="our figure — the portal computes its own."),
    ]

    return Obligation(
        scheme=ESIC,
        key=ESIC,
        title="ESI contribution",
        authority="ESIC",
        portal=PORTALS[ESIC][0],
        portal_host=PORTALS[ESIC][1],
        wage_month=wage_month,
        period_label=f"{month_label(wage_month)} · "
                     f"{contribution_period_label(contribution_period)}",
        due_date=due_date,
        due_note=ESI_MONTH_NOTE if esi_under_2026_regulations(year, month) else None,
        statute=esi_deposit_statute(year, month),
        identity=identity,
        confirm=confirm,
        artefact=Artefact(
            available=bool(filable),
            filename=filename,
            endpoint="/api/payroll/runs/{run_id}/esic",
            why_not=None if filable else (
                "; ".join(problems) if problems else
                "No member of this run carries an ESI contribution, so there is "
                "no return to build.")),
        blocking=list(problems) if not filable else [],
        warnings=[ESIC_THEIR_TEMPLATE, ESIC_IRREVERSIBLE, ESIC_ALL_OR_NOTHING, ESIC_ZERO_REMOVES]
                 + list(identity_gaps),
        record_back="the challan number and the amount that left the bank",
        recorded=recorded,
    )


_PT_NO_DATE = (
    "No due date is shown because professional tax is a STATE levy and each state fixes its own, and this state's dates have not been "
    "read here. Read it off the state's own notification; a date guessed here would go straight into your calendar.")


def _professional_tax_due(code: str, wage_month: str, registration: dict) -> tuple[Optional[str], str, Optional[str]]:
    """(the due date, the sentence beside it, the rule it comes from) for one state's deduction of one month."""
    year, month = int(wage_month[:4]), int(wage_month[5:7])
    how_often = None
    if code in PT_STATES_ASKING_HOW_OFTEN:
        fy_end = professional_tax_year_end(code, year, month)
        fy = f"{fy_end - 1}-{str(fy_end)[-2:]}"
        how_often = registration.get("return_frequency") if registration.get("return_frequency_fy") == fy else None
        if how_often is None:
            return None, (f"No due date is shown: say under Payroll → Setup whether this client files professional tax in "
                          f"{LEVYING_STATES[code]} {' or '.join({PT_YEARLY: 'yearly'}.get(k, k) for k in PT_HOW_OFTEN[code])} for FY {fy}. The date turns on it."), None
    row = dates_in_force.professional_tax_for_month(code, year, month, how_often)
    if row is None:
        return None, PT_NOTES.get(code, _PT_NO_DATE), None
    note = {PT_HALF_YEARLY: "The half-year's tax, paid to the council where the person works before the end of the month it is taken in.",
            PT_YEARLY: "Paid with the yearly return, which covers the twelve months from March to February.",
            PT_QUARTERLY: "Taken by the month and paid for the quarter: this month's deduction goes with the quarter's other months by this day.",
            }.get(row["kind"], "The day the State's own rules give for this month's deduction.")
    return row["due_date"].isoformat(), note, row["statute"]


def _greater_chennai_obligation(*, wage_month: str, state: str, number: Optional[str], inside: tuple[int, int], everyone: tuple[int, int],
                                recorded: Optional[dict]) -> Obligation:
    """The Corporation's half-yearly tax for the month it was taken in: `inside` and `everyone` are (employees, paise), the second counting staff
    elsewhere in Tamil Nadu too, whose tax goes to their own council."""
    month_start = date(int(wage_month[:4]), int(wage_month[5:7]), 1)
    half = chennai.half_year_of(month_start)
    label = chennai.half_year_label(half)
    on_time = month_start.month in chennai.DEDUCTED_IN
    due = dates_in_force.greater_chennai_deposit(half) if on_time else None
    outside = (everyone[0] - inside[0], everyone[1] - inside[1])
    return Obligation(
        scheme=PROFESSIONAL_TAX,
        key=f"{PROFESSIONAL_TAX}:{state}",
        title="Professional tax — Greater Chennai Corporation",
        authority="Greater Chennai Corporation, Revenue Department",
        portal="the Corporation, as its own notice says",
        portal_host="",
        wage_month=wage_month,
        period_label=f"{month_label(wage_month)}, for {label}",
        state=state,
        due_date=due.isoformat() if due else None,
        due_note=("The employer pays by this day with Form 14, whether or not the tax was deducted (rule 277(3)). Rule 284 of the same Rules says before it. "
                  "Late payment bears interest of 1% a month (rule 286)." if due else
                  "No pay was drawn in the month this tax is taken in, so it was taken this month: it is paid with Form 14 within fifteen days of the day it "
                  "was taken (rule 277(5)). That day is not on record here."),
        statute=f"rule 277, {chennai.RULES}",
        identity=[IdentityField(
            "PTNAN", number,
            "the Corporation's Profession Tax New Account Number of this employer, which its notice asks the payment to be made under."
            + ("" if number else " Nothing is recorded: enter it for Tamil Nadu under Payroll → Setup."))],
        confirm=[
            Figure("Employees", count=inside[0]),
            Figure("Professional tax deducted", amount_paise=inside[1], note=f"one amount for {label}"),
        ] + ([Figure("Elsewhere in Tamil Nadu", amount_paise=outside[1],
                     note=f"deducted from {outside[0]} employee{'' if outside[0] == 1 else 's'} outside Greater Chennai: it goes to their own council and not to "
                          "the Corporation")] if outside[1] else []),
        artefact=Artefact(
            available=False,
            why_not=("This product does not produce the Corporation's forms. Its notice of 4 August 2026 asks for Form 14 with the payment and for the list of "
                     "employees the tax was taken from, which it attaches as Form 15. Take the bank details from the Corporation's own notice.")),
        blocking=[] if number else [
            "No PTNAN is recorded for the Greater Chennai Corporation. The payment is made under that number: enter it for Tamil Nadu under "
            "Payroll → Setup."],
        warnings=[],
        record_back="the challan or transfer reference and the amount that left the bank",
        recorded=recorded,
    )


def professional_tax_obligations(
    *,
    wage_month: str,
    by_state: dict[str, int],
    headcount_by_state: dict[str, int],
    registrations: list[dict],
    recorded_by_state: Optional[dict[str, dict]] = None,
    greater_chennai: tuple[int, int] = (0, 0),
) -> list[Obligation]:
    """One panel per STATE this month deducted professional tax in.

    ONE PER STATE, NEVER ONE FOR THE MONTH. A client with staff in Maharashtra
    and Karnataka owes two different authorities, on two different due dates,
    against two different registration certificates, with two challans. A single
    "professional tax: ₹x" row is not a smaller version of that — it is a figure
    that cannot be paid.

    TWO REFUSALS, BOTH DELIBERATE, BOTH NAMED ON THE PANEL:

      * NO DUE DATE for a state whose own text has not been read, or where the
        date turns on how often the employer files and nobody has said
        (`_professional_tax_due`). A wrong date in a CA's calendar is worse
        than a missing one.
      * NO FILE. Nothing in this product produces a professional-tax challan or
        return for any state (Track F, phase F5). The panel says so rather than
        offering a download that is not there.

    PTRC, NOT PTEC. The Registration Certificate is the employer's authority to
    deduct from employees and deposit; the Enrolment Certificate is the entity's
    own levy on itself. Showing a PTEC where the CA needs a PTRC would send them
    to the portal with the wrong number.

    TAMIL NADU IS NOT ONE AUTHORITY (POST-A-885). `greater_chennai` is how many
    employees, and how much, of the month's Tamil Nadu deduction is the Greater
    Chennai Corporation's: it is paid to the Corporation, on its Rules' own dates
    and under its own account number (`_greater_chennai_obligation`).
    """
    ptrc = {(r.get("state") or "").strip().upper(): r for r in (registrations or [])}
    recorded_by_state = recorded_by_state or {}

    out: list[Obligation] = []
    for state in sorted(by_state):
        code = state.strip().upper()
        reg = ptrc.get(code, {})
        number = (reg.get("ptrc_number") or "").strip() or None
        if code == chennai.STATE and greater_chennai[1]:
            out.append(_greater_chennai_obligation(
                wage_month=wage_month, state=state, number=number, inside=greater_chennai, recorded=recorded_by_state.get(state),
                everyone=(int(headcount_by_state.get(state, 0)), int(by_state.get(state, 0)))))
            continue
        name = state_name(code) if len(code) == 2 else state.title()
        due_date, due_note, rule = _professional_tax_due(code, wage_month, reg)
        out.append(Obligation(
            scheme=PROFESSIONAL_TAX,
            key=f"{PROFESSIONAL_TAX}:{state}",
            title=f"Professional tax — {name}",
            authority=PAID_TO_THE_COUNCIL.get(code) or f"{name} commercial tax department",
            portal="the council, as its own notice says" if code in PAID_TO_THE_COUNCIL else PORTALS[PROFESSIONAL_TAX][0],
            portal_host="" if code in PAID_TO_THE_COUNCIL else PORTALS[PROFESSIONAL_TAX][1],
            wage_month=wage_month,
            period_label=month_label(wage_month),
            state=state,
            due_date=due_date,
            due_note=due_note,
            statute=rule or f"the {name} professional tax Act",
            identity=[] if code in PAID_TO_THE_COUNCIL else [IdentityField(
                "PTRC number", number,
                "the Registration Certificate — the employer's authority to "
                "deduct from employees and deposit. Not the PTEC, which is the "
                "entity's own enrolment."
                + ("" if number else
                   " Nothing is recorded for this state; the employer cannot "
                   "deposit what it has already deducted without one."))],
            confirm=[
                Figure("Employees", count=int(headcount_by_state.get(state, 0))),
                Figure("Professional tax deducted",
                       amount_paise=int(by_state.get(state, 0))),
            ],
            artefact=Artefact(
                available=False,
                why_not=(
                    "This product does not produce a professional-tax challan or "
                    "return for any state yet. The figure above is computed from "
                    "the payslips and is what you enter on the state's portal.")),
            blocking=[] if number or code in PAID_TO_THE_COUNCIL else [
                f"No PTRC is recorded for {name}. The employer cannot "
                f"deposit what it has deducted without one — record it under "
                f"Payroll → Setup."],
            warnings=[],
            record_back="the challan number and the amount that left the bank",
            recorded=recorded_by_state.get(state),
        ))
    return out


def labour_welfare_fund_obligations(*, wage_month: str, shares: dict[str, tuple[int, int, int]], numbers: dict[str, str],
                                    recorded_by_state: dict[str, dict], acts: Mapping[str, lwf.Act] = lwf.ACTS) -> list[Obligation]:
    """One panel a State whose Labour Welfare Fund this month's payslips carry: `shares` is (people, the employees' paise, the employer's paise). The two
    shares go to the State's Labour Welfare Board together, once in Karnataka's year and twice in Maharashtra's (POST-A-934)."""
    year, month = int(wage_month[:4]), int(wage_month[5:7])
    out = []
    for state in sorted(set(shares) & set(acts)):
        act, on, number = acts[state], lwf.count_day(state, year, month, acts), (numbers.get(state) or "").strip() or None
        if on is None:
            continue
        people, employees, employer = shares[state]
        out.append(Obligation(
            scheme=LABOUR_WELFARE_FUND, key=f"{LABOUR_WELFARE_FUND}:{state}", title=f"Labour Welfare Fund — {act.name}", authority=f"{act.name} Labour Welfare Board",
            portal="the Board, as its own notice says", portal_host="", wage_month=wage_month, period_label=lwf.period_words(act, on), state=state,
            due_date=dates_in_force.lwf_deposit(state, lwf.period_start(act, on), act.paid_by(on)).isoformat(),
            due_note=f"Both shares are paid {act.paid_by_words}, as recorded from {act.read_in}." if act.read_in else f"{act.section}(3) has both shares paid {act.paid_by_words}." + (
                " From 7 January 2026 it takes the money by net banking, NEFT, RTGS, UPI or demand draft only." if state == "KA" else ""),
            statute=act.read_in or f"{act.act}, {act.section}",
            identity=[IdentityField("Number with the Board", number, "the number the Board gave this establishment."
                                    + ("" if number else " Nothing is recorded: enter it under Payroll → Setup if it has one."))],
            confirm=[Figure("Employees", count=people), Figure("Employees' contribution", amount_paise=employees),
                     Figure("Employer's contribution", amount_paise=employer, note="never taken from the employees")],
            artefact=Artefact(available=False, why_not="This product does not produce the Board's form or statement. The figures above come from the payslips."),
            blocking=[], warnings=[], record_back="the receipt or challan number and the amount that left the bank", recorded=recorded_by_state.get(state)))
    return out
