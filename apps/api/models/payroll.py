"""
Pydantic request models for payroll endpoints.
Employees' Provident Funds Scheme, 2026 para 18: PF = 12% of the PF wage (Basic + DA before 21-11-2025, the Code on Social Security's
s.2(88) base after). ESI: employee 0.75%, employer 3.25%.
IT Act §192: TDS on salary (new regime slabs + 4% cess).
All monetary amounts in integer paise.
"""
from decimal import Decimal
from datetime import date as _date
from pydantic import AfterValidator, BaseModel, Field, StrictBool, field_validator, model_validator
from pydantic_core import PydanticCustomError
from typing import Annotated, ClassVar, FrozenSet, Literal, Optional
import re

from domain.validators import validate_pan
from domain.pan import NOT_THE_SHAPE, pan_problem
from domain.payroll import greater_chennai, lwf, pf_terms
from domain.payroll import identity as identity_domain
from domain.payroll import pf_wage_election as pf_election_domain
from domain.payroll import work_state
from domain.quantity import quantity_violation
from models.calendar_month import MonthLabel
from models.cost_centre import NamesACostCentre
from models.fy import FYLabel, OptionalFYLabel
from models.iso_date import IsoDate, OptionalIsoDate, PatchIsoDate, a_real_date
from models.said import fact
from core.ist_clock import ist_today


#: A State in a request: its two-letter code, or its name, kept as the code. Anything that is not one of the thirty-six is refused in a sentence.
WorkState = Annotated[Optional[str], AfterValidator(work_state.code_or_refuse)]


def _relief_date_records_the_disability(row):
    """Rule 19(2)'s relief from the employer's ESI share reaches a person with disability and nobody else, so a date of relief records the
    person as one, and a request that gives the date and says they are not is refused rather than read either way (POST-B-145)."""
    if row.esi_disability_relief_from:
        if "person_with_disability" in row.model_fields_set and row.person_with_disability is False:
            raise ValueError("The employer's ESI share is relieved only for an employee with a disability: tick that they are one, or "
                             "leave the date out.")
        row.person_with_disability = True
    return row


def _no_state() -> str:
    raise ValueError("Say which State this is for, by its name or its two-letter code such as MH or GJ.")


def _stated_income_has_its_year(row):
    """The income stated for Greater Chennai's professional tax is of one financial year, so the two are given and removed together (POST-A-885)."""
    sent = {"pt_half_yearly_income_paise", "pt_half_yearly_income_fy"} & row.model_fields_set
    if sent and (row.pt_half_yearly_income_paise is None) != (row.pt_half_yearly_income_fy is None):
        raise ValueError("Give the average half-yearly income and the financial year it is of, together.")
    return row


def _normalize_gender(v: Optional[str]) -> Optional[str]:
    """Normalize free-text gender to a canonical 'male'/'female'/'other'/None.
    Used for Maharashtra Professional Tax, where women earning ≤ ₹25,000/month
    are exempt (w.e.f. 01-Apr-2023). An unset gender stays None and is treated
    as non-exempt by the PT engine (we never grant an exemption we can't
    substantiate)."""
    if v is None:
        return None
    s = v.strip().lower()
    if not s:
        return None
    if s in {"m", "male", "man"}:
        return "male"
    if s in {"f", "female", "woman", "women", "w"}:
        return "female"
    return "other"


class EmployeeIn(NamesACostCentre):
    client_id: str
    name: str
    # The identifier this CLIENT uses — EMP001, a number off their previous
    # payroll software. Unique per client (migration 333) and what the bulk
    # import is idempotent on.
    employee_code: Optional[str] = None
    pan: Optional[str] = None
    # NOT demographics: Part III of the First Schedule widens the OLD-regime nil
    # band at 60 and again at 80, and domain/payroll/age.py reads this to decide
    # which ladder §192 withholds on.
    date_of_birth: OptionalIsoDate = None
    # Privacy-by-design: we store ONLY the last 4 digits of Aadhaar, never the full
    # number (UIDAI norms). The full value must never reach the backend.
    aadhaar_last4: Optional[str] = None
    gender: Optional[str] = None
    designation: Optional[str] = None
    department: Optional[str] = None
    joining_date: OptionalIsoDate = None
    basic_paise: int = 0
    hra_percent: float = 0.0
    da_percent: float = 0.0
    other_allowances_paise: int = 0
    lta_paise: int = 0
    medical_paise: int = 0
    special_allowance_paise: int = 0
    pf_applicable: bool = fact(True)
    esi_applicable: bool = fact(True)
    #: The State they work in, asked of everyone (POST-A-996: `domain/payroll/work_state`). `pt_applicable` is that State's professional tax being theirs: not
    #: said means yes wherever a State is recorded, and a recorded no is somebody its Act leaves out.
    pt_applicable: Optional[bool] = None
    pt_state: WorkState = None
    #: POST-A-885, migration 939: for an employee in Tamil Nadu, whose professional tax it is, and the income the Corporation's is read against where
    #: this client's payslips do not hold it (`domain/payroll/greater_chennai`). None: not recorded.
    pt_local_body: Optional[greater_chennai.LocalBody] = None
    pt_half_yearly_income_paise: Optional[int] = Field(None, ge=0)
    pt_half_yearly_income_fy: OptionalFYLabel = None
    #: POST-A-934, migration 947: why the State's Labour Welfare Fund Act does not count this person (`domain/payroll/lwf`). None: it does.
    lwf_left_out_as: Optional[lwf.LeftOutAs] = None
    uan: Optional[str] = None
    esi_number: Optional[str] = None
    bank_account_no: Optional[str] = None
    bank_ifsc: Optional[str] = None
    bank_name: Optional[str] = None
    #: Membership of the Employees' Pension Scheme, 2026. FALSE only where para 7(1) of the scheme excludes the member: they joined
    #: EPF on or after 01-09-2014 with pay AT JOINING above the wage ceiling and were still above it on 17-09-2026 (sub-para (iii),
    #: added by G.S.R. 847(E), brings in a member at or below the ceiling that day). Not derivable — the master holds pay today,
    #: and the test is pay then.
    #:
    #: SETTABLE FROM NOWHERE UNTIL NOW (PAY-12 residual). Migration 295 added
    #: the column with `DEFAULT true` and `services/payroll/` reads it as
    #: `emp.get("eps_eligible", True)` at four sites — but it was on neither
    #: model, in no CSV column and on no form, so every employee was EPS-
    #: eligible forever. For a member the scheme excludes, that diverts 8.33%
    #: of the employer's contribution to EPS ON THE ECR, which is a statutory
    #: return, and nothing in the product could correct it.
    #: None: not said, which is only for somebody with no provident fund; a fund member's employer share is split by it (`pension_membership_is_said`).
    eps_eligible: Optional[bool] = fact(True)
    #: POST-A-521, migration 845: the member, having attained 58, has opted under the Employees' Pension Scheme, 2026 para 12(9) to
    #: defer drawing pension and continue contributions (to 60 at most). Without it the pension share stops after the month of the
    #: 58th birthday (`domain/payroll/pension_age`).
    eps_deferred_to_60: bool = fact(False)
    #: POST-A-746, migration 847: the date of commencement of the contribution period from which rule 19(2) of the Code on Social
    #: Security (Central) Rules 2026 relieves the employer's ESI share for a person with disability, for up to three years
    #: (`domain/payroll/esi_disability`). None: not recorded.
    esi_disability_relief_from: OptionalIsoDate = None
    #: POST-B-145, migration 883: the CA has recorded that this employee is a person with disability, so the ESI wage limit asked of
    #: them is Rs 25,000 a month. None: not said, and the run asks where the month's wage is between the two limits. A date of relief above records it too.
    person_with_disability: Optional[bool] = fact(False)
    #: Whether gratuity (section 53 of the Code on Social Security, 2020; until 21-11-2025 the Payment of Gratuity Act, 1972, which
    #: reached an establishment by headcount: §1(3), and §1(3A), which kept it applying once it had) reaches this employee's
    #: establishment. How the Code decides which establishments it reaches has not been read for this. Not derived from headcount:
    #: today's count is not the count on the qualifying date.
    #:
    #: Same hole, same shape (migration 298). It decides WHICH limb of IT Act
    #: §10(10) computes the exemption — clause (ii) for a covered employee,
    #: clause (iii) for one who is not, and they are a different formula with a
    #: different divisor — so a wrong value changes money actually paid to a
    #: leaver.
    #: None: not said. Nothing of a month's pay turns on it; a settlement and the year's provision ask where their figure does.
    gratuity_act_covered: Optional[bool] = fact(True)
    #: THE EMPLOYER'S ELECTION TO CONTRIBUTE PF ON ACTUAL WAGES ABOVE THE
    #: CEILING (payroll-22, migration 477) — paragraph 9(4) of the Employees' Provident Funds Scheme, 2026, a joint option in
    #: writing of employee and employer: the product never checks that the option exists. NULL (the default, and every
    #: employee that exists today) is "never recorded" and computes on the
    #: ceiling, exactly as before; TRUE elects; FALSE withdraws. Per employee and
    #: never inferred from wages. The date is when the election takes effect (a
    #: month ending before it stays capped; none means every month); the
    #: reference is the employer's own words about where the request is kept.
    #: domain/payroll/pf_wage_election.py is the authority.
    pf_on_actual_wages: Optional[bool] = None
    pf_on_actual_wages_from: Optional[str] = None
    pf_on_actual_wages_reference: Optional[str] = None
    #: FIXED-TERM EMPLOYMENT (POST-A-526, migration 770): an employee engaged on a fixed-term contract is eligible for gratuity on at
    #: least ONE year of service under the contract, not five (the second proviso to section 53(1) of the Code on Social Security,
    #: 2020; rule 33(1)(a) of the Social Security (Central) Rules, 2026). NULL (the default, and every employee that exists today) is
    #: "not recorded" and is the ordinary five-year rule, exactly as before; TRUE records it; FALSE withdraws it. Never inferred from
    #: an end date or a short service. The end date is the contract's, optional, and belongs only to a fixed-term employee.
    fixed_term_employment: Optional[bool] = None
    fixed_term_end_date: OptionalIsoDate = None
    #: The team member (`users.id`) this employee IS, for an employee of the firm's OWN payroll only (POST-A-540, migration 776). A link,
    #: never a merge: nothing of the member is copied here. The create door asks the three rules of a link before it writes
    #: (`practice_staff_link_service.the_member_may_be_linked`). Absent on an edit on purpose: the link has a door of its own.
    staff_user_id: Optional[str] = None

    @field_validator("name")
    @classmethod
    def name_not_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Employee name cannot be blank.")
        return v.strip()

    @model_validator(mode="after")
    def pension_membership_is_said(self):
        if problem := pf_terms.membership_not_said(self.pf_applicable, self.eps_eligible):
            raise ValueError(problem)
        return self

    @model_validator(mode="after")
    def a_contract_end_date_belongs_to_a_fixed_term_employee(self):
        if self.fixed_term_end_date and self.fixed_term_employment is not True:
            raise ValueError("A contract end date belongs to a fixed-term employee: tick fixed-term employment, or leave the date out.")
        return self

    @field_validator("pf_on_actual_wages_from")
    @classmethod
    def election_date_shape(cls, v: Optional[str]) -> Optional[str]:
        return pf_election_domain.clean_effective_from(v)

    @field_validator("pf_on_actual_wages_reference")
    @classmethod
    def election_reference_shape(cls, v: Optional[str]) -> Optional[str]:
        return pf_election_domain.clean_reference(v)

    @model_validator(mode="after")
    def the_relief_date_and_the_disability_agree(self):
        return _relief_date_records_the_disability(self)

    @model_validator(mode="after")
    def the_stated_income_has_its_year(self):
        return _stated_income_has_its_year(self)

    @model_validator(mode="after")
    def the_states_tax_follows_from_the_state(self):
        self.pt_applicable = work_state.charged_unless_said(self.pt_applicable, self.pt_state)
        return self

    @model_validator(mode="after")
    def election_is_consistent(self):
        # The same rule the PATCH door asks of the stored row merged with the
        # request (domain.payroll.pf_wage_election.plan_update): a validator
        # only at the create door is one PATCH from being none.
        found = pf_election_domain.problems(
            pf_applicable=self.pf_applicable,
            election=self.pf_on_actual_wages,
            effective_from=self.pf_on_actual_wages_from,
            reference=self.pf_on_actual_wages_reference)
        if found:
            raise ValueError(" ".join(found))
        return self

    # ── The two employee identifiers whose shape is settled (PAY-30) ────────
    #
    # `EmployeeIn(uan="NOTANUMBER", bank_ifsc="bad")` was accepted and stored.
    # Both patterns already existed twice — `domain/payroll/employee_import.py`
    # refuses a whole FILE on either, and `domain/payroll/ecr.py` refuses a
    # member at file build — so the API was the one door with no check, and a
    # UAN typed on the form wedged the ECR months later, at the moment the CA
    # was trying to file. Imported from `domain.payroll.identity`, which is now
    # the one home for both.
    #
    # THE ESIC NUMBER IS DELIBERATELY NOT CHECKED. Nothing in this codebase
    # validates its format anywhere; `domain/payroll/exceptions.py` checks
    # presence and stops. A length written from memory here would refuse
    # legitimate numbers for every client, which is the wrong direction of
    # error — the same judgement the codebase makes about the EPF
    # establishment code, the LIN and the state PT slabs.
    @field_validator("uan")
    @classmethod
    def uan_format(cls, v: Optional[str]) -> Optional[str]:
        text = (v or "").strip()
        if not text:
            return None
        if not identity_domain.UAN_RE.match(text):
            raise ValueError(
                "UAN must be exactly 12 digits — the EPFO's own format, and "
                "what the ECR refuses at file build.")
        return text

    @field_validator("bank_ifsc")
    @classmethod
    def ifsc_format(cls, v: Optional[str]) -> Optional[str]:
        text = (v or "").strip().upper()
        if not text:
            return None
        if not identity_domain.IFSC_RE.match(text):
            raise ValueError(
                "IFSC must be four letters, then 0, then six letters or "
                "digits — e.g. HDFC0001234 (RBI's format).")
        return text

    @field_validator("aadhaar_last4")
    @classmethod
    def aadhaar_last4_format(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        v = v.strip()
        if not v:
            return None
        # Reject anything other than exactly 4 digits so a full Aadhaar can never
        # be stored even if a caller mistakenly sends one.
        if not re.fullmatch(r"\d{4}", v):
            raise ValueError("aadhaar_last4 must be exactly the last 4 digits.")
        return v

    # task #229: payroll_employees.pan had a DB-level CHECK constraint
    # (migration 112) but no application-level validation — task #223 wired
    # validate_pan into CustomerIn/VendorIn/mca_workspace/tds_workspace but
    # missed this model, so a malformed PAN fell through to a raw, unformatted
    # Postgres constraint-violation error instead of a clean 422.
    @field_validator("pan")
    @classmethod
    def pan_format(cls, v: Optional[str]) -> Optional[str]:
        if not v:
            return v
        v = v.strip().upper()
        err = validate_pan(v)
        if err:
            raise ValueError(err)
        return v

    @field_validator("basic_paise", "other_allowances_paise", "lta_paise",
                     "medical_paise", "special_allowance_paise")
    @classmethod
    def non_negative_paise(cls, v: int) -> int:
        if v < 0:
            raise ValueError("Paise values must be non-negative.")
        return v

    # task #229: hra_percent/da_percent were the only salary-component fields
    # NOT covered by non_negative_paise (they're floats, not paise ints) —
    # a negative value directly subtracts from gross in _compute_slip
    # (services/payroll/slip_engine.py), silently understating gross/net/TDS on every
    # slip for that employee, and posts wrong if the run is finalized.
    @field_validator("hra_percent", "da_percent")
    @classmethod
    def percent_in_range(cls, v: float) -> float:
        if v < 0 or v > 100:
            raise ValueError("Percent fields must be between 0 and 100.")
        return v

    @field_validator("gender")
    @classmethod
    def normalize_gender(cls, v: Optional[str]) -> Optional[str]:
        return _normalize_gender(v)


class EmployeeImportIn(BaseModel):
    """A whole employee file, as one request.

    ROWS, NOT A FILE. The browser parses the CSV or XLSX it already knows how to
    parse (components/CsvImportModal) and posts the cells; this endpoint owns
    every DECISION about them. Parsing a spreadsheet is presentation; deciding
    that a PAN is malformed or that two rows are one person is not.

    `dry_run` is what makes whole-file refusal usable: the CA sees exactly what
    would be created and updated, and every problem, before anything is written.
    """
    client_id: str
    rows: list[dict] = Field(default_factory=list)
    dry_run: bool = False


#: The particulars an employee's edit corrects and never removes (POST-A-399, third slice), with the words a person reads: the PAN is read by the salary
#: TDS statement, the UAN and the ESI number by the PF and ESI returns, and the bank account and IFSC by the salary payment. The route refuses an edit
#: that empties one that is on file, in one sentence. The BANK NAME is not one of them: it is free text a person typed, nothing statutory or the payment
#: reads it (the employee portal shows it), and its column accepts NULL, so an emptied box clears it (an independent review of 17-11-2026 found the
#: refusal's reason, "the statutory returns read it", false of it).
EMPLOYEE_IDENTIFIERS = {"pan": "PAN", "uan": "UAN", "esi_number": "ESI number", "bank_account_no": "bank account number",
                        "bank_ifsc": "IFSC"}
EMPLOYEE_IDENTIFIER_WHY = ("The salary TDS statement, the PF and ESI returns and the salary payment read it, so an employee who has none any more is "
                           "recorded as left or corrected, not left blank.")
#: Two more facts an edit corrects and does not remove (POST-A-399, 12-12-2026), each with its own reason because different things read them: the
#: employee form used to send an emptied code or date of birth as nothing, so the stored one stayed while the form said it was saved.
EMPLOYEE_KEPT_FACTS = {
    "employee_code": ("employee code", "The bulk import matches an employee on it, so a mistaken one is corrected, not left blank."),
    "date_of_birth": ("date of birth", "The salary tax worked out under the old regime reads it to tell a senior citizen, so a mistaken one is "
                                       "corrected, not left blank."),
}


class EmployeeUpdateIn(NamesACostCentre):
    # POST-A-399, third slice. A designation, a department and a bank name are soft particulars a person typed, so an emptied box clears them
    # (written NULL); every other field still reads a null as "not sent", and the identifiers above are refused when emptied over a stored value.
    CLEARABLE: ClassVar[FrozenSet[str]] = frozenset({"designation", "department", "bank_name", "esi_disability_relief_from", "pt_local_body",
                                                 "pt_half_yearly_income_paise", "pt_half_yearly_income_fy", "lwf_left_out_as", "cost_centre_id"})

    name: Optional[str] = None
    employee_code: Optional[str] = None
    date_of_birth: PatchIsoDate = None
    pan: Optional[str] = None
    aadhaar_last4: Optional[str] = None
    gender: Optional[str] = None
    designation: Optional[str] = None
    department: Optional[str] = None
    basic_paise: Optional[int] = None
    hra_percent: Optional[float] = None
    da_percent: Optional[float] = None
    other_allowances_paise: Optional[int] = None
    lta_paise: Optional[int] = None
    medical_paise: Optional[int] = None
    special_allowance_paise: Optional[int] = None
    pf_applicable: Optional[bool] = None
    esi_applicable: Optional[bool] = None
    pt_applicable: Optional[bool] = None
    pt_state: WorkState = None
    pt_local_body: Optional[greater_chennai.LocalBody] = None
    pt_half_yearly_income_paise: Optional[int] = Field(None, ge=0)
    pt_half_yearly_income_fy: OptionalFYLabel = None
    lwf_left_out_as: Optional[lwf.LeftOutAs] = None
    bank_account_no: Optional[str] = None
    bank_ifsc: Optional[str] = None
    bank_name: Optional[str] = None
    uan: Optional[str] = None
    esi_number: Optional[str] = None
    status: Optional[str] = None
    #: Membership of the Employees' Pension Scheme, 2026. FALSE only where para 7(1) of the scheme excludes the member: they joined
    #: EPF on or after 01-09-2014 with pay AT JOINING above the wage ceiling and were still above it on 17-09-2026 (sub-para (iii),
    #: added by G.S.R. 847(E), brings in a member at or below the ceiling that day). Not derivable — the master holds pay today,
    #: and the test is pay then.
    #:
    #: SETTABLE FROM NOWHERE UNTIL NOW (PAY-12 residual). Migration 295 added
    #: the column with `DEFAULT true` and `services/payroll/` reads it as
    #: `emp.get("eps_eligible", True)` at four sites — but it was on neither
    #: model, in no CSV column and on no form, so every employee was EPS-
    #: eligible forever. For a member the scheme excludes, that diverts 8.33%
    #: of the employer's contribution to EPS ON THE ECR, which is a statutory
    #: return, and nothing in the product could correct it.
    eps_eligible: Optional[bool] = None
    eps_deferred_to_60: Optional[bool] = None
    #: Clearable: a date recorded by mistake is taken off by emptying the box (POST-A-746).
    esi_disability_relief_from: OptionalIsoDate = None
    person_with_disability: Optional[bool] = None
    #: Whether gratuity (section 53 of the Code on Social Security, 2020; until 21-11-2025 the Payment of Gratuity Act, 1972, which
    #: reached an establishment by headcount: §1(3), and §1(3A), which kept it applying once it had) reaches this employee's
    #: establishment. How the Code decides which establishments it reaches has not been read for this. Not derived from headcount:
    #: today's count is not the count on the qualifying date.
    #:
    #: Same hole, same shape (migration 298). It decides WHICH limb of IT Act
    #: §10(10) computes the exemption — clause (ii) for a covered employee,
    #: clause (iii) for one who is not, and they are a different formula with a
    #: different divisor — so a wrong value changes money actually paid to a
    #: leaver.
    gratuity_act_covered: Optional[bool] = None
    #: The PF election, on the update door as on the create door (payroll-22,
    #: migration 477; see EmployeeIn). PATCH drops a null, so a BLANK date or
    #: reference arrives as "" and means CLEAR; sending `pf_on_actual_wages:
    #: false` withdraws the election and clears both with it. Whether the
    #: request conflicts with what is STORED (PF switched off beside an
    #: election) is asked in the router, which reads the row —
    #: domain.payroll.pf_wage_election.plan_update.
    pf_on_actual_wages: Optional[bool] = None
    pf_on_actual_wages_from: Optional[str] = None
    pf_on_actual_wages_reference: Optional[str] = None
    #: Fixed-term employment, on the update door as on the create door (POST-A-526, migration 770; see EmployeeIn). Sending
    #: `fixed_term_employment: false` withdraws it and clears the end date with it; whether an end date sent alone lands on an employee
    #: who is on a fixed term is asked in the router, which reads the row.
    fixed_term_employment: Optional[bool] = None
    fixed_term_end_date: PatchIsoDate = None
    # THE DATE OF JOINING, which this model did not carry (PAY-12).
    #
    # components/payroll/AddEmployeeModal.tsx has always sent joining_date on
    # the edit path, and Pydantic ignores unknown keys by default, so the field
    # was dropped in silence:
    #
    #     EmployeeUpdateIn(name="A", joining_date="2026-10-01")
    #         .model_dump(exclude_none=True)          -> {"name": "A"}
    #
    # The router then wrote whatever survived and reported success. A wrong
    # joining date could therefore never be corrected — and it is not cosmetic:
    # it decides gratuity's five years of continuous service (Payment of
    # section 53(1) of the Code, §4(1) of the repealed Gratuity Act), the EPS eligibility test on first joining, and the
    # proportion of the year a leaver is paid for.
    #
    # apps/web/scripts/employee-form-captures-what-filing-needs.test.ts asserts
    # joining_date is on the FORM, and passed throughout.
    joining_date: PatchIsoDate = None

    @field_validator("pf_on_actual_wages_from")
    @classmethod
    def election_date_shape(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        # "" means CLEAR on a PATCH, so it is kept as "" and not turned into
        # None (which exclude_none would drop, leaving the old date in place).
        cleaned = pf_election_domain.clean_effective_from(v)
        return cleaned if cleaned is not None else ""

    @field_validator("pf_on_actual_wages_reference")
    @classmethod
    def election_reference_shape(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = pf_election_domain.clean_reference(v)
        return cleaned if cleaned is not None else ""

    @model_validator(mode="after")
    def the_relief_date_and_the_disability_agree(self):
        return _relief_date_records_the_disability(self)

    @model_validator(mode="after")
    def the_stated_income_has_its_year(self):
        return _stated_income_has_its_year(self)

    @model_validator(mode="after")
    def election_is_consistent_within_the_request(self):
        # Only what the REQUEST alone can contradict. What it says against the
        # stored row is the router's question (plan_update): an omitted
        # election here may still be TRUE in the database.
        if self.pf_on_actual_wages is True and self.pf_applicable is False:
            raise ValueError(" ".join(pf_election_domain.problems(
                pf_applicable=False, election=True,
                effective_from=None, reference=None)))
        if self.pf_on_actual_wages is False and (
                self.pf_on_actual_wages_from or self.pf_on_actual_wages_reference):
            raise ValueError(" ".join(pf_election_domain.problems(
                pf_applicable=self.pf_applicable, election=False,
                effective_from=self.pf_on_actual_wages_from,
                reference=self.pf_on_actual_wages_reference)))
        return self

    # task #229: EmployeeUpdateIn had NO numeric validation at all — not even
    # the non-negative check EmployeeIn applies on create. A PATCH with a
    # negative basic_paise/hra_percent/etc. (typo, bad CSV re-import) would
    # corrupt every payslip _compute_slip computes off that employee from
    # then on, same failure mode as the create-time gap this mirrors.
    @field_validator("basic_paise", "other_allowances_paise", "lta_paise",
                     "medical_paise", "special_allowance_paise")
    @classmethod
    def non_negative_paise(cls, v: Optional[int]) -> Optional[int]:
        if v is not None and v < 0:
            raise ValueError("Paise values must be non-negative.")
        return v

    @field_validator("hra_percent", "da_percent")
    @classmethod
    def percent_in_range(cls, v: Optional[float]) -> Optional[float]:
        if v is not None and (v < 0 or v > 100):
            raise ValueError("Percent fields must be between 0 and 100.")
        return v

    # The same two shapes as EmployeeIn, on the UPDATE path too. A field you
    # can create is a field you can correct, and a validator only at the create
    # door is one PATCH away from being no validator at all — which is what
    # tests/test_a_field_you_can_create_is_a_field_you_can_correct.py is for.
    @field_validator("uan")
    @classmethod
    def uan_format(cls, v: Optional[str]) -> Optional[str]:
        text = (v or "").strip()
        if not text:
            return None
        if not identity_domain.UAN_RE.match(text):
            raise ValueError(
                "UAN must be exactly 12 digits — the EPFO's own format, and "
                "what the ECR refuses at file build.")
        return text

    @field_validator("bank_ifsc")
    @classmethod
    def ifsc_format(cls, v: Optional[str]) -> Optional[str]:
        text = (v or "").strip().upper()
        if not text:
            return None
        if not identity_domain.IFSC_RE.match(text):
            raise ValueError(
                "IFSC must be four letters, then 0, then six letters or "
                "digits — e.g. HDFC0001234 (RBI's format).")
        return text

    @field_validator("name")
    @classmethod
    def name_not_blank(cls, v: Optional[str]) -> Optional[str]:
        # task #229: unlike EmployeeIn.name_not_empty (create-time), nothing
        # stopped PATCH {"name": ""} or {"name": "   "} from silently
        # blanking an employee's name on every future payslip/GL narration —
        # exclude_none in update_employee doesn't exclude an empty string.
        if v is None:
            return v
        v = v.strip()
        if not v:
            raise ValueError("Employee name cannot be blank.")
        return v

    @field_validator("pan")
    @classmethod
    def pan_format(cls, v: Optional[str]) -> Optional[str]:
        if not v:
            return v
        v = v.strip().upper()
        err = validate_pan(v)
        if err:
            raise ValueError(err)
        return v

    @field_validator("gender")
    @classmethod
    def normalize_gender(cls, v: Optional[str]) -> Optional[str]:
        return _normalize_gender(v)

    @field_validator("status")
    @classmethod
    def valid_status(cls, v: Optional[str]) -> Optional[str]:
        # Mirrors the payroll_employees.status CHECK; reject bad values up front
        # rather than letting them hit the DB constraint as an opaque 500.
        if v is None:
            return v
        s = v.strip().lower()
        if s not in ("active", "resigned", "retired", "terminated", "deceased"):
            raise ValueError("status must be one of: active, resigned, retired, terminated, deceased.")
        return s

    @field_validator("aadhaar_last4")
    @classmethod
    def aadhaar_last4_format(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        v = v.strip()
        if not v:
            return None
        if not re.fullmatch(r"\d{4}", v):
            raise ValueError("aadhaar_last4 must be exactly the last 4 digits.")
        return v


class SalaryStructureIn(BaseModel):
    client_id: str
    name: str
    # What the template pays, each said (POST-A-998): a template made on the screen used to keep 5% of leave travel and Rs 1,250 of medical
    # that the form never asked about, and applying it put both in everybody's pay. The special allowance is the remainder and is not stated.
    # Provident fund, ESI and professional tax are the EMPLOYEE's (applying a template never touched them), so a template does not claim any.
    basic_percent: float
    hra_percent: float
    da_percent: float
    lta_percent: float
    medical_paise: int

    @field_validator("name")
    @classmethod
    def name_not_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Structure name cannot be blank.")
        return v.strip()

    # task #229: unlike EmployeeIn's mirrored fields, these had zero numeric
    # validation — for consistency with the fields they mirror (no live
    # computation path reads salary_structures today, but a negative/absurd
    # percent stored here is still bad data quality).
    @field_validator("basic_percent", "hra_percent", "da_percent", "lta_percent")
    @classmethod
    def percent_in_range(cls, v: float) -> float:
        if v < 0 or v > 100:
            raise ValueError("Percent fields must be between 0 and 100.")
        return v

    @field_validator("medical_paise")
    @classmethod
    def non_negative_paise(cls, v: int) -> int:
        if v < 0:
            raise ValueError("Paise values must be non-negative.")
        return v


class PayrollRunIn(BaseModel):
    client_id: str
    month: MonthLabel


class PayrollDisburseIn(BaseModel):
    """Mark a finalized payroll run as paid — records the net-salary payout from a
    bank account. bank_account_id is a bank_accounts row (must be linked to a
    ledger account); payment_date defaults to today if omitted."""
    bank_account_id: str
    payment_date: Optional[str] = None
    payment_reference: Optional[str] = None

    @field_validator("payment_date")
    @classmethod
    def valid_payment_date(cls, v: Optional[str]) -> Optional[str]:
        if v is None or not v.strip():
            return None
        import re
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", v.strip()):
            raise ValueError("payment_date must be YYYY-MM-DD.")
        return v.strip()


# ── Employee income-tax declarations (IT Act §192, Rule 26C / Form 12BB) ──────

class DeclarationItemIn(BaseModel):
    """One Chapter VI-A line on the employee's declaration."""
    section: str
    label: Optional[str] = ""
    amount_declared_paise: int = 0
    # Only a verifier sets these; an employee's own submission leaves them alone.
    amount_verified_paise: Optional[int] = None
    status: Optional[str] = None
    proof_reference: Optional[str] = ""
    # THE DOCUMENT BEHIND THE CLAIM (PAY-26, migration 410). `proof_reference`
    # is the employee's own words about a proof — often all there is for one
    # handed over on paper — and it is kept. This is the evidence half of Rule
    # 26C's Form 12BB, which had nowhere to live, so a verifier set
    # `amount_verified_paise` against a memory of a document.
    #
    # `domain/attachments` is the authority and is asked rather than restated:
    # its scheme vocabulary is CLOSED to http/https because an employee's own
    # portal upload is untrusted input and a stored `javascript:` or `data:`
    # URL is script execution in the app's origin the moment the CA clicks the
    # "receipt"; and an uploaded document stores its id with NO url, because
    # the firm's store hands back a signed url that expires in an hour.
    #
    # DEFAULTS TO None, NOT []. This model is the CREATE door and the VERIFY
    # door both, and on the second an empty list would wipe the proofs an
    # employee uploaded every time a CA saved a verified amount without
    # re-sending them. None is unchanged, [] removes — `journal_entries`'
    # attachments take exactly this shape for exactly this reason.
    proof_attachments: Optional[list[dict]] = None

    @field_validator("proof_attachments")
    @classmethod
    def proof_attachments_are_safe(cls, v):
        if v is None:
            return None
        from domain.attachments import AttachmentError, parse_attachments
        try:
            # Normalised on the way through, so what is stored is the parsed
            # shape rather than whatever was sent. A document-backed attachment
            # carrying a url is REFUSED rather than having the url dropped: the
            # two mean different things and silently keeping an expiring one is
            # the failure the rule exists to prevent.
            return [a.to_dict() for a in parse_attachments(v)]
        except AttachmentError as e:
            raise ValueError(str(e)) from e


class DeclarationIn(BaseModel):
    """The employee's §192 declaration for one financial year.

    `regime` is the intimation to the EMPLOYER under CBDT Circular 04/2023 and
    governs withholding only — it is not the §115BAC(6) election, which is made
    in Form 10-IEA or in the return itself.
    """
    client_id: str
    employee_id: str
    fy: FYLabel
    regime: str = fact("new")

    rent_paid_declared_paise: int = 0
    landlord_name: Optional[str] = ""
    landlord_address: Optional[str] = ""
    landlord_pan: Optional[str] = ""
    rent_is_metro: bool = fact(False)

    lta_declared_paise: int = 0

    home_loan_interest_declared_paise: int = 0
    lender_name: Optional[str] = ""
    lender_pan: Optional[str] = ""

    other_income_declared_paise: int = 0
    house_property_loss_declared_paise: int = 0
    # Tax others have already deducted (never an employer's) or collected in the year (section 192(2B); s.392(4) of the 2025 Act).
    other_tds_declared_paise: int = 0
    other_tcs_declared_paise: int = 0

    items: list[DeclarationItemIn] = []

    @field_validator("landlord_pan", "lender_pan")
    @classmethod
    def _pan_shape(cls, v):
        return _declaration_pan(v)


def _declaration_pan(v):
    """A PAN typed on a declaration: blank stays blank, anything else is upper-cased and must have the shape of one."""
    if not v:
        return ""
    s = str(v).strip().upper()
    if problem := pan_problem(s):
        raise ValueError(problem)
    return s


class EmployeeDeclarationItemIn(BaseModel):
    """One Chapter VI-A line as the EMPLOYEE states it: a head and an amount, nothing else.

    No verified amount, no status and no proof: only a verifier sets those (`DeclarationItemIn` is the staff door's), so
    this model has nowhere to put one and an employee's request cannot carry one in."""
    section: str = Field(max_length=40)
    amount_declared_paise: int = Field(ge=0)


#: The longest a name or an address on Form 12BB may be here. The tab states them as `maxLength` on its boxes.
_NAME_MAX, _ADDRESS_MAX = 200, 500


class EmployeeDeclarationIn(BaseModel):
    """What an employee sends to file their own §192 declaration (Form 12BB, Rule 26C) for a financial year.

    There is no employee, client or firm here: they come from the signed-in principal. The verified columns and the
    verification flag are not here either, so an employee can declare an amount and cannot verify it.

    A refusal names the box it is about ("Landlord's PAN must be ..."): the tab shows the sentences as they come, and a
    bare "PAN must be in the form AAAAA9999A" does not say which of two PANs, or "at most 200 characters" which name."""
    fy: FYLabel
    regime: str = fact("new", max_length=10)

    rent_paid_declared_paise: int = Field(default=0, ge=0)
    landlord_name: Optional[str] = ""
    landlord_address: Optional[str] = ""
    landlord_pan: Optional[str] = ""
    rent_is_metro: bool = fact(False)

    lta_declared_paise: int = Field(default=0, ge=0)

    home_loan_interest_declared_paise: int = Field(default=0, ge=0)
    lender_name: Optional[str] = ""
    lender_pan: Optional[str] = ""

    other_income_declared_paise: int = Field(default=0, ge=0)
    house_property_loss_declared_paise: int = Field(default=0, ge=0)
    other_tds_declared_paise: int = Field(default=0, ge=0)
    other_tcs_declared_paise: int = Field(default=0, ge=0)

    items: list[EmployeeDeclarationItemIn] = Field(default_factory=list, max_length=20)

    @field_validator("landlord_pan", "lender_pan")
    @classmethod
    def _pan_shape(cls, v, info):
        try:
            return _declaration_pan(v)
        except ValueError as wrong:
            label = "Landlord's PAN" if info.field_name == "landlord_pan" else "Lender's PAN"
            if str(wrong) == NOT_THE_SHAPE:
                raise PydanticCustomError("declaration_pan", "{label} must be in the form AAAAA9999A.", {"label": label}) from None
            raise PydanticCustomError("declaration_pan", "{label}: {reason}", {"label": label, "reason": str(wrong)}) from None

    @field_validator("landlord_name", "lender_name", "landlord_address")
    @classmethod
    def _text_length(cls, v, info):
        limit = _ADDRESS_MAX if info.field_name == "landlord_address" else _NAME_MAX
        if v is not None and len(v) > limit:
            label = {"landlord_name": "The landlord's name", "lender_name": "The lender's name",
                     "landlord_address": "The landlord's address"}[info.field_name]
            raise PydanticCustomError("declaration_text_length", "{label} must be at most {limit} characters.",
                                      {"label": label, "limit": limit})
        return v


class EmployeePayslipEmailIn(BaseModel):
    """An employee's own choice about the "your payslip is ready" email (POST-B-158). A yes or a no, never a word read as one."""
    enabled: StrictBool


class DeclarationVerifyIn(BaseModel):
    """The CA's verdict after going through the proofs.

    Amounts here are what the PROOFS support, which may be less than was
    claimed and never more. Anything not named keeps its declared figure and
    stays unverified — so a partial verification cannot silently bless the
    lines nobody looked at.
    """
    client_id: str
    rent_paid_verified_paise: Optional[int] = None
    lta_verified_paise: Optional[int] = None
    home_loan_interest_verified_paise: Optional[int] = None
    items: list[DeclarationItemIn] = []
    # Set once every proof has been through. Until then the declared figures
    # keep working for the first three quarters and stop working in the fourth.
    proofs_verified: bool = False


class StatutoryIdentityIn(BaseModel):
    """The client's own establishment registrations (migration 325).

    Every field is Optional and PATCH-shaped: only what is sent is written, and
    an explicit empty string CLEARS the field. That distinction matters here —
    "leave the TAN alone" and "this client has no TAN" are different edits, and
    a form that always posts every field would silently do the second whenever
    a CA opened the screen to change something else.

    Validation is deliberately asymmetric and domain/payroll/identity.py says
    why: TAN has a settled format and is checked, and so is the ESIC employer
    code, whose 17 digits a stored form states; the EPF code's and the LIN's
    formats are in no text held, so a pattern invented here would refuse valid
    registrations rather than catch typos.
    """
    client_id: str
    tan: Optional[str] = None
    epf_establishment_code: Optional[str] = None
    esic_employer_code: Optional[str] = None
    lin: Optional[str] = None
    note: Optional[str] = None


class PTRegistrationIn(BaseModel):
    """One state's professional-tax registration (migration 325).

    PTRC and PTEC are separate certificates and both are recorded, because
    they authorise different things: the Registration Certificate is the
    employer's authority to DEDUCT professional tax from employees and deposit
    it, and the Enrolment Certificate is the entity's own levy on itself. Only
    the PTRC covers what a payslip has already deducted.
    """
    client_id: str
    state: str
    ptrc_number: Optional[str] = None
    ptec_number: Optional[str] = None
    note: Optional[str] = None
    #: How often the employer files its return in this state, and the year that was read for (migration 907). Both, or both null to
    #: clear: Maharashtra's rule 11(3) turns on the year before and Gujarat's on the number of staff, so an answer belongs to one year and is asked again.
    return_frequency: Optional[Literal["monthly", "quarterly", "annual"]] = None
    return_frequency_fy: OptionalFYLabel = None

    @model_validator(mode="after")
    def _an_answer_names_its_year(self):
        sent = {"return_frequency", "return_frequency_fy"} & self.model_fields_set
        if sent and (self.return_frequency is None) != (self.return_frequency_fy is None):
            raise ValueError("Say how often the return is filed and the financial year that is for, together.")
        return self

    @field_validator("state")
    @classmethod
    def _state_code(cls, v):
        return work_state.code_or_refuse(v) or _no_state()


class AttendanceRowIn(BaseModel):
    """One employee's month.

    `lop_days` is Optional and is DERIVED when omitted — it is the only one of
    the five that is purely a remainder. Sent and inconsistent with the others,
    it is refused rather than corrected: silently replacing a number a CA typed
    is how what is on the screen and what is in the table start to disagree.

    The arithmetic and every refusal live in domain/payroll/attendance.py, not
    here, because the interesting checks are cross-field and per-month (a
    28-day February bounds working_days differently from a 31-day March) and a
    per-field validator cannot see either.
    """
    employee_id: str
    working_days: int
    days_present: float
    casual_leaves: float = 0
    sick_leaves: float = 0
    earned_leaves: float = 0
    other_leaves: float = 0
    lop_days: Optional[int] = None


class AttendanceIn(BaseModel):
    """A client-month's attendance, for the employees named and no others.

    The bulk save this replaces wrote its whole editor — which seeded a
    confident 26/26 default row for every employee in the FIRM that had none.
    One press of Save therefore asserted a full month for people nobody had
    looked at, and payroll_slips.attendance_entered (migration 324) then read
    true for all of them.
    """
    client_id: str
    month: MonthLabel = Field(..., description='Payroll month, e.g. "2026-08"')
    rows: list[AttendanceRowIn]


class LeaveBalanceIn(BaseModel):
    """One employee's leave ALLOTMENT for one calendar year (`leave_balances`, migration 027).

    A box left empty is NULL, "not recorded", and is stored as that (migration 428): it is not an allotment of none, and the
    columns have no default any more that would make it twelve. At least one of the three must be given, because a row of
    three NULLs says "recorded" and holds no entitlement. The columns are INTEGER, so a fractional day is refused here
    instead of failing in the database; the ceiling is a year's days.
    """
    employee_id: str
    year: int = Field(..., ge=2000, le=2100)
    casual_leave_balance: Optional[int] = Field(None, ge=0, le=366)
    sick_leave_balance: Optional[int] = Field(None, ge=0, le=366)
    earned_leave_balance: Optional[int] = Field(None, ge=0, le=366)


class OneTimeEarningIn(BaseModel):
    """One amount paid to one employee in one payroll month that is not a rate.

    The three statutory booleans are REQUIRED and have no default. Each one is a
    different Act asking a different question, and the answers genuinely differ
    between two payments a payslip would print almost identically:

      pf_wages   EPF Act s.2(b) (repealed from 21-11-2025; the Code's s.2(88) defines wages once, POST-A-524) excludes bonus and
                 commission from basic wages; arrears of basic and DA are not excluded.
      esi_wages  ESI Act s.2(22) (likewise repealed) includes additional remuneration paid at
                 intervals not exceeding two months — an INTERVAL test, so the
                 same word means different things at two clients.
      taxable    IT Act s.17(1)(iv). False only for a genuine reimbursement.

    A default would answer one of them silently, and the wrong answer is not
    visible on a payslip — it surfaces months later in an ECR that does not
    reconcile. domain/payroll/one_time_earnings.statutory_defaults() proposes
    them for the screen to prefill; the request has to state them.
    """
    employee_id: str
    kind: str = Field(..., description="incentive | bonus | ex_gratia | arrears | "
                                       "commission | reimbursement | overtime | other")
    amount_paise: Optional[int] = Field(None, description="Integer paise. Signed: a negative amount recovers an earlier overpayment. Left out where "
                                                          "`quantity` and `rate_paise` say it.")
    #: Hours of overtime or number of shifts, and what each is paid (migration 980). `domain/payroll/overtime` says what they may be.
    quantity: Optional[Decimal] = None
    rate_paise: Optional[int] = None
    pf_wages: bool
    esi_wages: bool
    taxable: bool
    label: Optional[str] = None
    payment_interval_months: Optional[int] = None
    note: Optional[str] = None

    @field_validator("quantity")
    @classmethod
    def _quantity(cls, v):
        problem = quantity_violation(v)
        if problem:
            raise ValueError(problem)
        return v


class OneTimeEarningsIn(BaseModel):
    """A client-month's one-time earnings, replacing what is there for the
    employees named and no others.

    Same contract as attendance: only the employees SENT are touched, and the
    request is validated and refused WHOLE. A partial write would leave some of
    a client-month saved and some not, and nothing on the screen would say which.
    """
    client_id: str
    month: MonthLabel = Field(..., description='Payroll month, e.g. "2026-08"')
    rows: list[OneTimeEarningIn]
    #: Employees whose last payment of the month was taken off the screen: theirs are cleared. A name in `rows` need not be here.
    cleared_employee_ids: list[str] = Field(default_factory=list)


class PayrollSettingsIn(BaseModel):
    """Per-client payroll configuration (migration 326).

    PATCH-shaped: only fields present are written, and an explicit null clears
    — a firm saying it has no agreed cut-off with this client, which the read
    reports differently from not having said.
    """
    client_id: str
    inputs_due_day: Optional[int] = Field(
        None, ge=1, le=28,
        description="Day of the month the client sends inputs by. Capped at 28 "
                    "because a cut-off of the 30th does not exist in February.")
    note: Optional[str] = None
    # Migration 861, POST-A-768: which reading of the one-half test the employer follows. An explicit null clears it.
    employer_pf_in_half_test: Optional[bool] = None


class PayrollEnablementIn(BaseModel):
    """Switch payroll on or off for one client (migration 332).

    Its own request model and its own endpoint rather than a field on
    PayrollSettingsIn, because it is a Partner decision and that one is Manager+
    — and because a PATCH-shaped model whose absent fields mean "leave alone"
    is the wrong shape for a switch. `enabled` is REQUIRED: turning payroll on
    and turning it off are both explicit acts, and neither should be reachable
    by omitting a field.
    """
    client_id: str
    enabled: bool
    note: Optional[str] = None


class PTSlabBandIn(BaseModel):
    """One band of a state's professional-tax slab set (migration 327).

    `to_paise` NULL is the top band — "and above". `months` NULL means every
    month; naming months covers a differential month or a half-yearly levy
    without adding a rule engine, which is on this design's
    deliberately-not-built list.
    """
    # The bounds are judged on the SET (`PTSlabSetIn._each_band_says_what_is_wrong_with_it`), which knows which band it is: a
    # `Field(ge=...)` here answered in pydantic's words ("Input should be greater than or equal to 0") naming no band (POST-A-392).
    from_paise: int
    to_paise: Optional[int] = None
    amount_paise: int
    basis: str = fact("monthly")
    months: Optional[list[int]] = None

    @field_validator("basis")
    @classmethod
    def _known_basis(cls, v):
        s = str(v or "monthly").strip().lower()
        if s not in ("monthly", "half_yearly"):
            raise ValueError('basis must be "monthly" or "half_yearly".')
        return s

    @field_validator("months")
    @classmethod
    def _real_months(cls, v):
        if v is None:
            return None
        months = sorted({int(m) for m in v})
        if not months or any(m < 1 or m > 12 for m in months):
            raise ValueError("months must be calendar months, 1 to 12.")
        return months


class PTSlabSetIn(BaseModel):
    """One state's whole slab set, as at one notification.

    THE WHOLE SET IN ONE REQUEST, deliberately. The bands must start at zero and
    meet end to start; a per-band endpoint would let a half-recorded state exist
    between two calls, and during that window a wage in the hole would come out
    as a silent nil — the exact fault the refusals in professional_tax.py exist
    to prevent.

    notification_reference and notification_date are REQUIRED. The only reason a
    hand-entered figure may drive a statutory deduction is that a named person
    read a named notification on a named date.
    """
    state: str
    effective_from: str = Field(..., description="YYYY-MM-DD, when the notification takes effect")
    notification_reference: str = Field(..., min_length=1)
    notification_date: str = Field(..., description="YYYY-MM-DD")
    bands: list[PTSlabBandIn]
    note: Optional[str] = None

    @field_validator("state")
    @classmethod
    def _state_code(cls, v):
        return work_state.code_or_refuse(v) or _no_state()

    @field_validator("bands")
    @classmethod
    def _each_band_says_what_is_wrong_with_it(cls, bands):
        """Each band's own bounds, refused in a sentence that names the band by its place in the set, as the screen numbers them
        (POST-A-392). Whether the bands together cover every wage is the route's question (`bands_cover_every_wage`), asked after."""
        for i, band in enumerate(bands, start=1):
            if band.from_paise < 0:
                raise ValueError(f"Band {i}: the wage it starts from cannot be below zero.")
            if band.to_paise is not None and band.to_paise <= band.from_paise:
                raise ValueError(f"Band {i}: the wage it runs up to must be more than the wage it starts from, or left blank "
                                 f"for the top band.")
            if band.amount_paise < 0:
                raise ValueError(f"Band {i}: the tax cannot be negative.")
        return bands

    @field_validator("effective_from", "notification_date")
    @classmethod
    def _iso_date(cls, v, info):
        """Both are real days (`models/iso_date.a_real_date`, the one rule, with a sentence that names the field the caller sent). The day a notification TAKES EFFECT
        may be ahead (a notice made now for the next April); the day it was ISSUED may not: a notification a person has read has been issued (PRE-A-015, fifteenth slice)."""
        day = a_real_date(v, info.field_name)
        if info.field_name == "notification_date" and _date.fromisoformat(day) > ist_today():
            raise ValueError("The notification date cannot be after today's date in India.")
        return day


class ReleaseIn(BaseModel):
    """A Partner's reason for releasing a run with gaps outstanding (migration 328).

    Optional, because a clean release needs no reason and demanding one would
    teach people to type "ok". Required by the endpoint, and by a CHECK on
    payroll_run_transitions, the moment anything is outstanding — with a
    twenty-character floor that is not a quality bar but a floor under ".",
    which is what a required free-text field collects when nothing asks for
    more.
    """
    override_reason: Optional[str] = None


class StructureAssignmentIn(BaseModel):
    """One employee and the monthly gross the structure is applied to.

    The gross is NAMED, never inferred. Migration 054 calls the structure's
    percentages "% of CTC", which cannot be what they mean: an Indian CTC
    includes the employer's provident fund, itself 12% of basic, so basic as a
    percentage of CTC is circular. See migration 330 and
    domain/payroll/salary_structure.py.
    """
    employee_id: str
    monthly_gross_paise: int = Field(..., gt=0)


class ApplyStructureIn(BaseModel):
    """Apply a named structure to a set of employees from a date.

    Writes a payroll_salary_revisions row each (migration 300), not a live link
    — the run already reads revisions, so one applied from 1 October starts in
    October and does not restate September, which is posted.

    `preview` computes and reports everything and writes nothing, so a CA can
    see what each employee's pay would become — including where a two-decimal
    percentage of basic cannot express the structure's HRA exactly — before
    committing to it.
    """
    client_id: str
    effective_from: str = Field(..., description="YYYY-MM-DD, the first day it applies")
    assignments: list[StructureAssignmentIn]
    reason: Optional[str] = None
    preview: bool = False

    @field_validator("effective_from")
    @classmethod
    def _iso_date(cls, v):
        s = str(v or "").strip()
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", s):
            raise ValueError("effective_from must be YYYY-MM-DD.")
        from datetime import date as _date
        try:
            _date.fromisoformat(s)
        except ValueError as _cause:
            raise ValueError(f"{s!r} is not a real date.") from _cause
        return s


class OpeningPositionIn(BaseModel):
    """What one employee had been paid and had deducted this financial year BEFORE the client's payroll ran on this product
    (migration 641, POST-A-082). Every figure is required: a missing one is not a nil, and the screen has the CA say which."""
    employee_id: str
    first_month_here: MonthLabel = Field(..., description='The first month this product runs payroll for the client, "YYYY-MM"')
    months_paid: int
    gross_paise: int
    tds_paise: int
    pf_employee_paise: int
    pf_employer_paise: int
    esi_employee_paise: int
    esi_employer_paise: int
    pt_paise: int
    esi_contributed_earlier_in_period: Optional[bool] = Field(
        None, description="Whether the employee contributed to ESI earlier in the contribution period the first month falls "
                          "in. Null is not known, and is not read as no.")
    source_note: Optional[str] = Field(None, description="Where the figures were read from (the old system's report, its date)")


class OpeningPositionsIn(BaseModel):
    """One or more positions for one client, refused whole if any is wrong. The financial year of each is the one its first
    month falls in."""
    client_id: str
    rows: list[OpeningPositionIn] = Field(..., min_length=1, max_length=500)


class OtherEmployerSalaryIn(BaseModel):
    """Salary an employee reported from ANOTHER employer in the same year and the tax that employer deducted (migration 901,
    POST-A-084): Form 12B under Rule 26A for a year to FY 2025-26, Form 122 under rule 204 of the Income-tax Rules 2026 after.
    Every figure is required: a missing one is not a nil. Judged by `domain/payroll/other_employer.validate`."""
    client_id: str
    employee_id: str
    financial_year: FYLabel
    employer_name: str
    employer_tan: Optional[str] = None
    period_from: IsoDate
    period_to: IsoDate
    salary_paise: int = Field(..., description="The salary the other employer reported for the year, after the exemptions it "
                                               "allowed and BEFORE the standard deduction and professional tax")
    tds_paise: int
    professional_tax_paise: int
    furnished_on: IsoDate = Field(..., description="The day the employee furnished the particulars; they count from that month")
    # None is unchanged, [] removes: the shape `DeclarationItemIn.proof_attachments` takes, for the reason written there.
    proof_attachments: Optional[list[dict]] = None
    source_note: Optional[str] = None

    @field_validator("proof_attachments")
    @classmethod
    def proof_attachments_are_safe(cls, v):
        if v is None:
            return None
        from domain.attachments import AttachmentError, parse_attachments
        try:
            return [a.to_dict() for a in parse_attachments(v)]
        except AttachmentError as e:
            raise ValueError(str(e)) from e


class OpeningPositionsImportIn(BaseModel):
    """A spreadsheet of opening positions as the browser read its cells (POST-A-082, part 2): one dict of column -> text per row.
    Read and refused whole by `domain/payroll/opening_position_import`."""
    client_id: str
    rows: list[dict] = Field(..., max_length=500)
    dry_run: bool = False
