"""What the payroll routes are sent, beside `models/payroll.py` (the employee, the run, the declaration and the attendance sheet)."""

from typing import Literal, Optional
from datetime import date
from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator
from models.calendar_month import MonthLabel
from core.ist_clock import ist_today
from domain.payroll import ecr_sequence
from domain.payroll import remittance_state
from domain.payroll import bonus as bonus_domain
from domain.payroll import in_lieu
from models.fy import FYLabel, OptionalFYLabel
from models.iso_date import IsoDate, OptionalIsoDate, a_real_date
from models.said import fact


class StaffLinkIn(BaseModel):
    """The team member an employee of the firm's own payroll is, or null to remove the link (POST-A-540)."""
    staff_user_id: Optional[str] = None


class ReverseRunIn(BaseModel):
    """What the Release tab sends with a reversal: the reason the CA wrote.

    OPTIONAL, as a body and as a field, so every caller written before it (a direct call, a script, an older
    browser tab) behaves exactly as it did. The screen has always asked for a reason and has always said "the
    server records it"; until this body existed the request carried none, so the sentence a CA wrote while they
    knew why was discarded and the log said only that a run was reopened.
    """
    reason: Optional[str] = None


def _a_day_the_portal_has_already_seen(value: Optional[str], name: str) -> Optional[str]:
    """A date the CA wrote down about the portal (PRE-A-015): blank is the same as absent, anything else is a real day, and a day that has not come
    yet is refused for the date of a thing ALREADY DONE (these two doors record what a person did at a portal; they plan nothing). That includes the
    date printed on the challan the portal gave (the thirteenth slice judged it as a day only, and the seventeenth refuses a day ahead as it does the
    TDS challan's: a challan exists once the portal or the bank has produced it, and the model records what was done, after it was done).

    WHAT WAS WRONG: the record models took these dates as bare strings, the services compared them as TEXT (`paid_on < submitted_on`) and stored them
    in DATE columns, so a caller that is not the screen sent "30/09/2026" or "soon" and got a 500 from Postgres with no sentence, and a day ahead was
    stored as a payment already made. The sentence names the field the caller sent (`models/iso_date.a_real_date`)."""
    if value is None or str(value).strip() == "":
        return None
    day = a_real_date(value, name)
    if date.fromisoformat(day) > ist_today():
        raise ValueError(f"{name} cannot be in the future: this records what was already done at the portal.")
    return day


class ECRFiledIn(BaseModel):
    """What the CA did at the EPFO portal, recorded after they did it."""
    return_type: str = ecr_sequence.REGULAR
    status: str = ecr_sequence.SUBMITTED
    submitted_on: Optional[str] = None
    approved_on: Optional[str] = None
    #: The RETURN's reference, the Return File ID the portal gives when the file passes its checks (POST-A-518, migration 769).
    return_file_id: Optional[str] = Field(default=None, max_length=64)
    #: The CHALLAN's reference, issued when the dues are prepared for payment after the return is approved.
    trrn: Optional[str] = None

    @field_validator("submitted_on", "approved_on")
    @classmethod
    def _dates_of_what_was_already_done(cls, v, info):
        return _a_day_the_portal_has_already_seen(v, info.field_name)


class RemittanceIn(BaseModel):
    """What the CA did at the ESIC, EPFO or professional-tax portal, after they did it.

    NO CREDENTIAL FIELD AND NO OTP FIELD, and that is not an oversight. This
    product never signs in to a portal on anybody's behalf — an OTP box here
    would be a credential-capture surface whatever it was labelled, and the code
    is typed on the portal, never in the software that prepared the return.
    """
    scheme: str
    wage_month: MonthLabel
    state: Optional[str] = None
    status: str = remittance_state.SUBMITTED
    submitted_on: Optional[str] = None
    paid_on: Optional[str] = None
    challan_number: Optional[str] = None
    challan_date: Optional[str] = None
    amount_paise: int = 0
    run_id: Optional[str] = None
    notes: Optional[str] = None

    @field_validator("submitted_on", "paid_on", "challan_date")
    @classmethod
    def _dates_of_what_was_already_done(cls, v, info):
        return _a_day_the_portal_has_already_seen(v, info.field_name)


class RemittancePaymentIn(BaseModel):
    """The journal entry that paid a remittance already recorded."""
    journal_entry_id: str


class DeclaredMonthIn(BaseModel):
    """A wage month that was not run here, as the CA states it."""
    wage_month: MonthLabel
    kind: str
    #: Whether its return is filed and approved, or, for a month with no employees, its charge is paid.
    done: bool
    done_on: Optional[str] = None
    return_file_id: Optional[str] = Field(default=None, max_length=64)
    trrn: Optional[str] = Field(default=None, max_length=64)

    @field_validator("done_on")
    @classmethod
    def _a_day_already_seen(cls, v, info):
        return _a_day_the_portal_has_already_seen(v, info.field_name)


class MappedIPsIn(BaseModel):
    """The ESIC portal's own list of mapped insured persons, as pasted.

    TEXT, not a file, and that is deliberate. ESIC's manual forbids uploading
    any sheet but the portal's own template, which is Excel 97-2003 — reading
    one would need xlrd/xlwt/xlutils, two of them without a release since 2017
    and one of them parsing an untrusted upload inside the service that holds
    every client's ledger. A list of insurance numbers is a list of numbers;
    asking for it in a file format would take on that cost for no gain.
    """
    mapped_ips: str = ""


# ─── Employee portal provisioning ────────────────────────────────────────────
# Migration 262 made the employee portal readable; migration 264 + these three
# endpoints are what actually links an employee to a login. Guarded by
# rbac("payroll", "write") — Manager and up, the same tier that edits salaries,
# because handing someone access to salary data is a payroll decision.
class EmployeePortalInviteIn(BaseModel):
    email: EmailStr


class PayHeadFormulaTryIn(BaseModel):
    client_id: str
    formula: str = Field(max_length=400)
    month: MonthLabel


# ─── Full and final settlement ───────────────────────────────────────────────

class InLieuIn(BaseModel):
    """One other payment for leaving, with the facts its exemption turns on (section 17(3); domain/payroll/in_lieu.py)."""
    kind: str
    amount_paise: int
    label: str = Field(default="", max_length=80)
    approved_scheme: Optional[bool] = None
    section_25f_paise: int = 0
    vrs_conditions_met: Optional[bool] = None

    def payment(self) -> "in_lieu.Payment":
        return in_lieu.Payment(**self.model_dump())


class SettlementIn(BaseModel):
    """What only a human knows about a departure.

    Everything else — length of service, wages, PF, the gratuity and leave
    formulae — comes off the employee master and the year's payslips. These are
    the facts no record holds: why they left, what the contract says about
    notice, and what they still owe.
    """
    client_id: str
    leaving_date: IsoDate                      # ISO
    on_death_or_disablement: Optional[bool] = None   # waives the five years of service, so it is asked where they are not complete (POST-A-998)
    # A fixed-term employee's five years are waived on the EXPIRY of the term (section 53(1), second proviso), so the person recording
    # the settlement says whether that is why the employment ended; a recorded contract end date that has been reached says it too
    # (POST-A-526, `_fixed_term_for_gratuity`). Meaningless for an employee not recorded as on fixed-term employment.
    fixed_term_contract_expired: bool = False
    # A fixed-term employee who left BEFORE the term ended: the employer pays on one year of service, the Ministry's reading, where the
    # section's own words need five (POST-C-132). The person recording the settlement says it; nothing assumes it.
    fixed_term_one_year_though_left_early: bool = False
    on_retirement: Optional[bool] = None   # decides §10(10AA) entirely, so it is asked where leave is paid out (POST-A-998)
    is_government_employee: bool = fact(False)   # no type of client the product records is a Government, so a blank is its record's own answer

    salary_to_last_day_paise: int = 0
    leave_days_encashed: int = 0
    leave_encashment_paise: int = 0

    # §12 of the Bonus Act compares ₹7,000 with the minimum wage for the
    # scheduled employment. There is no table of those; supplying it is a
    # human step.
    bonus_accounting_year: OptionalFYLabel = None
    bonus_rate_bps: Optional[int] = None
    bonus_months_worked: Optional[int] = None    # both asked where a bonus year is named (POST-A-998)
    bonus_working_days: Optional[int] = None
    minimum_wage_monthly_paise: Optional[int] = None

    notice_pay_recovered_paise: int = 0
    loans_outstanding_paise: Optional[int] = None   # asked where the staff-loan record shows a balance (POST-A-998)
    other_recoveries_paise: int = 0

    # Lifetime limits under §10(10) and §10(10AA) are aggregated across
    # employers. Absent, the settlement asks wherever the answer moves it: 0 is an answer and a blank is not.
    gratuity_exemption_already_used_paise: Optional[int] = None
    leave_exemption_already_used_paise: Optional[int] = None
    gratuity_amount_actually_paid_paise: Optional[int] = None
    average_last_ten_months_paise: Optional[int] = None

    # Compensation for the employment ending, retrenchment or voluntary-retirement money, a Keyman policy's sum (POST-B-166).
    in_lieu: list[InLieuIn] = []


class SettlementRecordIn(SettlementIn):
    """Recording adds the two facts a preview does not need."""
    # Marks the employee. The Act does not distinguish, but the employer's own
    # records do, and §9 of the Bonus Act turns on dismissal rather than exit.
    new_status: str = fact("resigned")
    # Set when the money actually left, so the ledger date is the payment date
    # rather than the day someone happened to press the button.
    payment_date: OptionalIsoDate = None


# ─── A payment to somebody who has already left ─────────────────────────────

class AfterLeavingIn(BaseModel):
    """Money paid to a former employee after their settlement: section 17(3)(iii)(B), or salary they had earned (domain/payroll/in_lieu.AFTER)."""
    client_id: str
    paid_on: IsoDate
    payments: list[InLieuIn] = []
    # Asked only where no settlement of theirs is on record, because they left before the product kept this client's payroll.
    leaving_date: OptionalIsoDate = None


# ─── Arrears and §89(1) relief ───────────────────────────────────────────────

class ArrearSliceIn(BaseModel):
    fy: FYLabel
    amount_paise: int
    # The employee's total income for that year AS ORIGINALLY ASSESSED. It comes
    # off their own return, not from payroll — the employer never held it.
    total_income_that_year_paise: Optional[int] = None
    # The regime the employee was taxed under in THAT year, where it is known. None: the receipt year's is used and a note says so.
    use_new_regime: Optional[bool] = None


class ArrearsReliefIn(BaseModel):
    client_id: str
    receipt_fy: str
    #: None, like the regime, is "not said": the answer asks for it (POST-A-998).
    total_income_receipt_year_paise: Optional[int]
    arrears: list[ArrearSliceIn] = []
    use_new_regime: Optional[bool] = fact(None)
    # §192(2A) with Rule 21AA (Form No. 10E); rule 73 of the 2026 Rules (Form No. 39) from tax year 2026-27: the employer gives the
    # relief on the form's particulars.
    form_10e_acknowledgement: Optional[str] = None


class EarlierYearIn(BaseModel):
    fy: FYLabel
    # Off the employee's own return of that year; payroll never held it.
    total_income_paise: Optional[int] = Field(default=None, ge=0)
    use_new_regime: Optional[bool] = None


class InLieuReliefIn(BaseModel):
    """Relief on gratuity, compensation or a commuted pension, by averaging rates (domain/payroll/in_lieu_relief.py)."""
    client_id: str
    kind: str
    receipt_fy: FYLabel
    # Only what is in the total income: an exempt part is left out before this is asked.
    amount_in_income_paise: int
    total_income_receipt_year_paise: Optional[int]
    use_new_regime: Optional[bool] = fact(None)
    service_years: Optional[int] = Field(default=None, ge=0, le=80)
    unexpired_years: Optional[int] = Field(default=None, ge=0, le=80)
    voluntary_retirement_exemption_claimed: Optional[bool] = fact(None)
    earlier: list[EarlierYearIn] = []
    form_10e_acknowledgement: Optional[str] = None


# ─── §17(2) perquisites, valued under Rule 3 ─────────────────────────────────

class PerquisiteValuationIn(BaseModel):
    """Rule 3's inputs. Each block is optional — an employee with a car and no
    flat sends only the car. What the value of a benefit turns on is said or asked (`perquisite_desk._not_said`): it is never filled in."""
    client_id: str
    fy: FYLabel
    salary_for_rule_3_paise: Optional[int] = None

    # Rule 3(1) — accommodation
    accommodation: bool = fact(False)
    population_lakh: Optional[int] = None
    accommodation_months: Optional[int] = Field(default=None, ge=0, le=12)
    employer_owns_accommodation: Optional[bool] = None
    actual_lease_rent_paise: Optional[int] = None
    rent_recovered_from_employee_paise: int = 0

    # Rule 3(2) — motor car
    motor_car: bool = fact(False)
    car_months: Optional[int] = Field(default=None, ge=0, le=12)
    engine_litres: Optional[float] = None
    employer_bears_running_costs: Optional[bool] = None
    with_driver: Optional[bool] = None
    car_wholly_official: Optional[bool] = None
    car_wholly_personal: Optional[bool] = None
    car_amount_recovered_paise: int = Field(default=0, ge=0)
    # A wholly private car only: what the employer spent running it in the year, the driver included, and what it cost (POST-B-169).
    car_running_expenditure_paise: Optional[int] = Field(default=None, ge=0)
    car_actual_cost_paise: Optional[int] = Field(default=None, ge=0)
    # Rule 15(3) puts an electric car with the smaller engines, from FY 2026-27.
    car_is_electric: Optional[bool] = None

    # Rule 3(7)(i) — concessional loan
    loan: bool = fact(False)
    loan_maximum_outstanding_paise: Optional[int] = None
    # SBI's rate on the first day of the year for a loan for the same purpose. Absent, the loan is not valued and the answer
    # lists what SBI published for that day (domain/payroll/sbi_loan_rates).
    sbi_rate_bps: Optional[int] = None
    loan_interest_charged_paise: int = 0
    loan_months: Optional[int] = Field(default=None, ge=0, le=12)
    loan_for_specified_disease: Optional[bool] = None

    # Rule 3(7)(iii) and (iv)
    meals_provided: int = 0
    cost_per_meal_paise: int = 0
    gifts_total_paise: int = 0
    # The rule makes the whole of the year's gifts the value once they reach its limit. True charges only what is over it.
    gifts_only_the_excess: bool = fact(False)


class PerquisiteRecordIn(BaseModel):
    client_id: str
    fy: FYLabel
    items: list[dict] = []


# ─── Salary revisions and employee loans ─────────────────────────────────────

class SalaryRevisionIn(BaseModel):
    """The whole component set as at an effective date, not a delta.

    Deltas compose, and composing them across a backdated revision inserted
    between two others gives a different answer depending on the order they
    were entered.
    """
    client_id: str
    effective_from: IsoDate                    # ISO date
    #: The whole set, so the sender says every one: a component left out used to be a component taken away (POST-A-998).
    basic_paise: int = fact(0)
    hra_percent: float = fact(0)
    da_percent: float = fact(0)
    lta_paise: int = fact(0)
    medical_paise: int = fact(0)
    special_allowance_paise: int = fact(0)
    other_allowances_paise: int = fact(0)
    reason: str = ""


class EmployeeLoanIn(BaseModel):
    client_id: str
    principal_paise: int
    monthly_instalment_paise: int
    # Rule 3(7)(i): below the SBI rate for the same kind of loan, the shortfall
    # is a perquisite. Zero means interest-free.
    interest_rate_bps: int = fact(0)
    purpose: str = ""
    started_on: OptionalIsoDate = None


# ── The annual statutory bonus register (Payment of Bonus Act 1965, PAY-23) ───
#
# `domain/payroll/bonus.py` has implemented this Act since the payroll module
# was built and its only caller was a LEAVER'S settlement, so a client's
# continuing employees were never computed for. §10 makes the minimum payable
# "whether or not the employer has any allocable surplus", §19 makes it due
# within eight months of the year's close and §28 makes non-payment an offence
# — a debt the balance sheet owes, that nothing in the product produced.
#
# `domain/payroll/bonus_register.py` is the rule and
# `services/bonus_register_service.py` fetches its inputs. Nothing is decided
# here and nothing is posted: the provision is a journal the CA raises.
class BonusDeclarationIn(BaseModel):
    """The employer's own §10/§11 determination for one accounting year.

    `rate_bps` is where the ALLOCABLE SURPLUS under §§4-7 and the Second
    Schedule places them between §10's 8.33% and §11's 20% — their computation
    from their own accounts, which payroll cannot derive. It is asked for: the
    minimum is due whatever the surplus is, and more may be (POST-A-998).

    `minimum_wage_monthly_paise` is §12's comparator and is OPTIONAL: where it
    would move somebody's bonus the register asks for it.
    """
    client_id: str
    accounting_year: FYLabel
    rate_bps: Optional[int] = None
    allocable_surplus_paise: Optional[int] = None
    minimum_wage_monthly_paise: Optional[int] = None
    scheduled_employment: Optional[str] = None
    notes: Optional[str] = None
    # Which law the employer follows for 2025-26, the year the Code commenced inside (POST-A-666); refused for any other year.
    governing_law: Optional[Literal["payment_of_bonus_act_1965", "code_on_wages_2019"]] = None

    @model_validator(mode="after")
    def the_rate_is_said(self):
        if self.rate_bps is None:
            raise ValueError("Say the rate of bonus: 8.33 where the allocable surplus is no more than the minimum bonus, or the rate it supports, up to 20.")
        return self

    @model_validator(mode="after")
    def only_the_year_with_two_laws(self):
        if self.governing_law and len(bonus_domain.governing_laws(self.accounting_year)) == 1:
            raise ValueError(f"Only the bonus of {bonus_domain.STRADDLING_YEAR} can be under either law, so there is nothing to record for "
                             f"{self.accounting_year}.")
        return self


class BonusDisqualificationIn(BaseModel):
    """§9 — forfeiture of the WHOLE bonus.

    `ground` is validated against `domain/payroll/bonus_register`'s own list,
    which is the two laws': a free-text reason would let "poor performance"
    forfeit a statutory debt, and §9 reaches DISMISSAL for fraud, riotous or
    violent behaviour on the premises, or theft, misappropriation or sabotage
    of the establishment's property — and nothing else.
    """
    client_id: str
    employee_id: str
    accounting_year: FYLabel
    ground: str
    dismissed_on: IsoDate
    notes: Optional[str] = None

    @field_validator("ground")
    @classmethod
    def a_ground_the_act_names(cls, v: str) -> str:
        from domain.payroll import bonus_register as br
        key = (v or "").strip().lower()
        if key not in br.SECTION_9_GROUNDS:
            raise ValueError(
                "Section 29 of the Code on Wages (section 9 of the Payment of "
                "Bonus Act 1965 before 21-11-2025) forfeits a bonus on DISMISSAL "
                "for fraud, riotous or violent behaviour on the premises, or "
                "theft, misappropriation or sabotage of the establishment's "
                "property; the Code adds conviction for sexual harassment. One of: "
                + ", ".join(sorted(br.SECTION_9_GROUNDS)))
        return key

    @model_validator(mode="after")
    def a_ground_the_year_has(self):
        from domain.payroll import bonus_register as br
        problem = br.ground_problem(self.ground, self.accounting_year, str(self.dismissed_on))
        if problem:
            raise ValueError(problem)
        return self
