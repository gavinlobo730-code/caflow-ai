"""
The employee bulk import — whole file, one decision.

WHAT IT REPLACES, AND WHY THAT WAS WRONG THREE WAYS

`apps/web/lib/imports/mappers.buildEmployees` validated a spreadsheet in the
BROWSER and the screen then POSTed one employee at a time in a loop. Three
separate problems, and the third is the one that hurt:

  1. It is business logic in the frontend, which the house rules forbid outright.
     PAN's shape, Aadhaar's truncation to four digits, the default HRA of 40% —
     all statutory or near-statutory, all decided in a place the backend cannot
     see and a second client would have to reimplement.

  2. It is one round trip per employee. `apps/api` runs in Singapore and Postgres
     is in Mumbai, so a fifty-row file was fifty cross-region round trips.

  3. IT ACCEPTED PART OF A FILE. Rows that validated were posted; rows that did
     not were listed as errors — and the CA was left with, say, thirty-one of
     fifty employees on the system and no way to tell which nineteen were
     missing except by comparing by hand. Fixing the file and re-importing then
     created a SECOND copy of the thirty-one, because nothing identified an
     employee across two imports.

     A payroll with a duplicated employee pays them twice, reports them twice on
     the ECR under one UAN, and issues two Form 16s.

SO: WHOLE-FILE VALIDATION, WHOLE-FILE REFUSAL

`validate` reads the entire file and returns EVERY problem it found, keyed to
the row the CA can see in their spreadsheet. If there is a single problem,
nothing is written. A spreadsheet is edited and re-uploaded in seconds; a
half-imported payroll is unpicked by hand.

The refusal is deliberately not "strict mode" — there is no lenient mode to
turn on. A partial import of a payroll master is never the outcome anybody
wanted; it is what happens when nobody decided.

AND IDEMPOTENT ON employee_code

Migration 333 added `payroll_employees.employee_code`, unique per client. An
imported row whose code is already on file UPDATES that employee; a row with a
new code, or no code at all, creates one. So re-importing a corrected file is
safe, which is the only way "fix the spreadsheet and upload it again" can be
the answer to a refusal.

AN UPDATE WRITES ONLY WHAT THE FILE SAYS (POST-A-472). A row whose code is on
file is the edit of that employee: a column the file does not carry is not
written, and a blank cell means what an emptied box means on the edit — a
designation, department or bank name is cleared, a PAN, UAN, ESI number, bank
account or IFSC on file refuses the whole file (the router, in the edit's own
sentence), and anything else keeps what is stored. Until then a file of codes,
names and basic pay emptied every matched employee's identifiers.

A file that repeats a code WITHIN itself is refused, because the two rows
disagree about one person and nothing here can know which is meant.

WHAT IT VALIDATES, AND WHAT IT LEAVES ALONE

It checks the things a statutory output will otherwise reject after upload, when
the CA has already lost the round trip: PAN's shape (§139A / Rule 114B), UAN's
twelve digits (the ECR's mandatory field), the IFSC's format, Aadhaar reduced to
its last four digits and never stored whole, a date of birth that is a date and
is in the past.

It does NOT check that a PAN exists, that a UAN belongs to this person, or that
the bank account is real. Those are facts about the world, and a payroll master
is allowed to be built before every one of them is known — which is why the
columns stay nullable and only their SHAPE is enforced.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from types import MappingProxyType
from typing import Iterable, Mapping, Optional

from domain.validators import validate_pan

# ONE COPY, in domain/payroll/identity.py (PAY-30). Both patterns lived here
# and again in ecr.py, and the API validated neither — so a UAN typed on the
# form or sent over the API was stored unchecked and wedged the ECR months
# later. Re-exported under their old names because this module's callers and
# tests use them.
from domain.payroll import esic, greater_chennai, work_state  # noqa: E402
from domain.payroll.identity import IFSC_RE, UAN_RE            # noqa: E402,F401
from core.ist_clock import ist_today, normalise_fy_label

AADHAAR_RE = re.compile(r"^\d{12}$")

#: (column, whether the file must carry it). The header a CA is given.
COLUMNS: list[tuple[str, bool]] = [
    ("employee_code", False),
    ("name", True),
    ("pan", False),
    ("date_of_birth", False),
    ("gender", False),
    ("designation", False),
    ("department", False),
    # POST-A-965, migration 1005: the cost centre this person's pay is charged to, by its code or its name.
    ("cost_centre", False),
    ("joining_date", False),
    ("basic", True),
    ("hra_percent", False),
    ("da_percent", False),
    ("other_allowances", False),
    ("lta", False),
    ("medical", False),
    ("special_allowance", False),
    ("uan", False),
    ("esi_number", False),
    ("aadhaar", False),
    ("pf_applicable", False),
    ("esi_applicable", False),
    ("pt_applicable", False),
    ("pt_state", False),
    # POST-A-885, migration 939: for an employee in Tamil Nadu, whether the tax is the Greater Chennai Corporation's, and the income it is read
    # against where the payslips here do not hold last year's. Blank is "not said".
    ("works_in_greater_chennai", False),
    ("pt_half_yearly_income", False),
    ("pt_half_yearly_income_year", False),
    # BOTH USED TO BE UNSETTABLE (PAY-12 residual) AND BOTH WERE TAKEN TO BE TRUE UNTIL POST-A-998: a new member of the provident fund says the first
    # (`ASKED_OF_A_NEW_EMPLOYEE`), and a blank second is "not recorded".
    # Migration 295 added `eps_eligible` and 298 `gratuity_act_covered`, each
    # deliberately NOT derived — the EPS test
    # is pay AT JOINING and the master holds pay today; the gratuity coverage test
    # (the repealed Act's) is headcount on the qualifying date and not today's. The columns were
    # read at six sites and written by nothing, so the exception could not be
    # recorded from anywhere in the product.
    #
    # An employer with a member the Employees' Pension Scheme excludes therefore diverted 8.33%
    # to EPS on the ECR — a statutory return — and an employee outside the
    # gratuity coverage had their §10(10) exemption computed on clause (ii)'s
    # formula instead of clause (iii)'s, which is money paid.
    ("eps_eligible", False),
    ("gratuity_act_covered", False),
    # POST-B-145, migration 883: recorded by the CA, so the ESI wage limit asked of this employee is Rs 25,000 a month. A blank is
    # "not recorded" (migration 1023), and the run asks where the month's wage is between the two limits.
    ("person_with_disability", False),
    ("bank_account_no", False),
    ("bank_ifsc", False),
    ("bank_name", False),
]

REQUIRED = [c for c, req in COLUMNS if req]

#: The payload field(s) each column of the file writes. An UPDATE row writes only the columns the file carries (POST-A-472).
COLUMN_FIELDS: dict[str, tuple[str, ...]] = {
    "employee_code": ("employee_code",), "name": ("name",), "pan": ("pan",), "date_of_birth": ("date_of_birth",),
    "gender": ("gender",), "designation": ("designation",), "department": ("department",), "joining_date": ("joining_date",),
    "cost_centre": ("cost_centre_id",),
    "basic": ("basic_paise",), "hra_percent": ("hra_percent",), "da_percent": ("da_percent",),
    "other_allowances": ("other_allowances_paise",), "lta": ("lta_paise",), "medical": ("medical_paise",),
    "special_allowance": ("special_allowance_paise",), "uan": ("uan",), "esi_number": ("esi_number",),
    "aadhaar": ("aadhaar_last4",), "pf_applicable": ("pf_applicable",), "esi_applicable": ("esi_applicable",),
    "pt_applicable": ("pt_applicable",), "pt_state": ("pt_state",), "works_in_greater_chennai": ("pt_local_body",),
    # The income and its year are one fact, stored and cleared together, so either column writes both.
    "pt_half_yearly_income": ("pt_half_yearly_income_paise", "pt_half_yearly_income_fy"),
    "pt_half_yearly_income_year": ("pt_half_yearly_income_paise", "pt_half_yearly_income_fy"), "eps_eligible": ("eps_eligible",),
    "gratuity_act_covered": ("gratuity_act_covered",), "person_with_disability": ("person_with_disability",),
    "bank_account_no": ("bank_account_no",),
    "bank_ifsc": ("bank_ifsc",), "bank_name": ("bank_name",),
}

#: AN UPDATE ROW IS THE EDIT OF AN EMPLOYEE, SO A BLANK CELL MEANS WHAT AN EMPTIED BOX MEANS THERE (POST-A-472). The edit
#: (`models.payroll.EmployeeUpdateIn`) clears these soft particulars when they are emptied ...
#: The ESI disability relief date (POST-A-746) is clearable on an edit and has no column in the file today, so a blank never
#: arrives for it here; it is named so the import's rule stays the edit's if a column is added. So is what the Labour Welfare Fund leaves a person out as.
CLEARED_WHEN_BLANK: frozenset[str] = frozenset({"designation", "department", "bank_name", "esi_disability_relief_from", "pt_local_body",
                                                "pt_half_yearly_income_paise", "pt_half_yearly_income_fy", "lwf_left_out_as", "cost_centre_id"})
#: ... refuses emptying these identifiers when one is on file (`models.payroll.EMPLOYEE_IDENTIFIERS`; the salary TDS statement, the ECR, the
#: ESI return and the salary payment read them) ...
IDENTIFIERS: tuple[str, ...] = ("pan", "uan", "esi_number", "bank_account_no", "bank_ifsc")
#: ... and reads every other empty box as "not changed". A test holds the first two equal to the model's own sets.

#: WHAT A FILE MUST SAY OF SOMEBODY NEW, AND WHAT IT ASKS WHERE IT DOES NOT (POST-A-998). HRA used to be taken to be 40% of basic pay, dearness allowance nothing, and both
#: funds to apply, so a file without the columns paid and deducted figures nobody had given. An employee already on file is asked none of it: a blank there changes nothing.
ASKED_OF_A_NEW_EMPLOYEE: dict[str, str] = {
    "hra_percent": "the house rent allowance as a percentage of basic pay, 0 for none",
    "da_percent": "the dearness allowance as a percentage of basic pay, 0 for none",
    "pf_applicable": "yes or no, whether provident fund is deducted",
    "esi_applicable": "yes or no, whether ESI is deducted",
    "eps_eligible": "yes or no, for everybody in the provident fund, whether they are a member of the Employees' Pension Scheme",
}

_TRUE = {"y", "yes", "true", "1", "t"}
_FALSE = {"n", "no", "false", "0", "f"}


@dataclass
class ImportResult:
    """Every problem in the file, and the rows that would be written.

    `problems` empty is the ONLY condition under which anything is written.
    `to_create` / `to_update` are populated regardless, so a dry run can show a
    CA what a clean file would do before they commit to it.
    """
    problems: list[str] = field(default_factory=list)
    to_create: list[dict] = field(default_factory=list)
    to_update: list[tuple[str, dict]] = field(default_factory=list)  # (id, payload)
    #: (row number, employee id, identifiers the row carries as a blank cell) for an UPDATE row: the caller refuses the whole file where the
    #: stored employee has one of them on file (POST-A-472), the way the edit refuses it.
    emptied_identifiers: list[tuple[int, str, list[str]]] = field(default_factory=list)
    #: What was imported as it stands and is worth a second look, keyed to the row (POST-A-937). It stops nothing.
    notices: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems

    def summary(self) -> dict:
        return {
            "ok": self.ok,
            "problems": self.problems,
            "would_create": len(self.to_create),
            "would_update": len(self.to_update),
            "notices": self.notices,
        }


def _text(row: dict, key: str) -> str:
    v = row.get(key)
    return "" if v is None else str(v).strip()


def _bool(row: dict, key: str, default: Optional[bool] = None) -> tuple[Optional[bool], Optional[str]]:
    raw = _text(row, key).lower()
    if not raw:
        return default, None
    if raw in _TRUE:
        return True, None
    if raw in _FALSE:
        return False, None
    return None, f'{key} must be yes or no, got "{_text(row, key)}"'


#: The largest amount the `*_paise` columns hold (a signed 64-bit integer). A cell beyond it is refused with the others, never sent to fail in the
#: middle of a write that has already stored the rows before it.
MAX_PAISE = 9_223_372_036_854_775_807


def code_index(employees: list[dict]) -> dict[str, Optional[str]]:
    """A client's roster as `lower-cased employee_code -> employee id`, with None where two employees' codes differ only by capital letters.

    The database's unique key on (client, employee_code) is case-sensitive, so "EMP001" and "emp001" can both exist, and a spreadsheet matches
    codes without regard to case. A file row naming such a code cannot say which employee is meant, so the importers refuse it (None) instead of
    writing to whichever came last (found by the independent review of POST-A-082's import)."""
    out: dict[str, Optional[str]] = {}
    for e in employees:
        raw = e.get("employee_code")
        if not raw:
            continue
        key = str(raw).strip().lower()
        out[key] = None if key in out else str(e["id"])
    return out


def _ambiguous(code: str, n: int) -> str:
    return (f'Row {n}: employee_code "{code}" matches more than one employee on this client (codes that differ only by capital letters), '
            f"so the file cannot say which is meant; correct the roster first")


def _paise(row: dict, key: str) -> tuple[Optional[int], Optional[str]]:
    """A rupee amount from a spreadsheet cell, as integer paise.

    Digits are CONCATENATED rather than multiplied by 100, for the reason
    apps/web/lib/money/rupeeInput.ts exists: float(x) * 100 on "1145.30" is
    114529.99999999999. Grouping is stripped because a spreadsheet exports
    "1,25,000" and a CA typing Indian amounts groups them — the browser's old
    parseFloat read that as 1.
    """
    raw = _text(row, key).replace(",", "").replace("₹", "").strip()
    if not raw:
        return 0, None
    neg = raw.startswith("-")
    if neg:
        raw = raw[1:]
    if not re.fullmatch(r"\d+(\.\d{0,2})?", raw):
        return None, f'{key} must be an amount in rupees, got "{_text(row, key)}"'
    if "." in raw:
        rupees, paise = raw.split(".")
        paise = (paise + "00")[:2]
    else:
        rupees, paise = raw, "00"
    value = int(rupees or "0") * 100 + int(paise)
    if value > MAX_PAISE:
        return None, f'{key} is too large to record, got "{_text(row, key)}"'
    return (-value if neg else value), None


def _percent(row: dict, key: str) -> tuple[Optional[float], Optional[str]]:
    """A percentage from a spreadsheet cell.

    A COMMA IS A REFUSAL HERE, and that is the difference from `_paise` above.
    An Indian AMOUNT is grouped — "1,25,000" is a real way to write it, so the
    amount parser strips the separators. A percentage is never grouped, so a
    comma in one is a typo, and the only plausible typo is a decimal point typed
    as a comma: "1,0" meant 10 and would otherwise be read as 1.

    That is not a rounding difference. HRA feeds the §10(13A) exemption and
    Annexure II, so 1% where the CA meant 10% is money by the time it reaches
    the payslip. apps/web's bpsFromPercentInput has always refused it; this
    accepted it until the roster's own test caught the gap.
    """
    raw = _text(row, key).replace("%", "").strip()
    if not raw:
        return None, None
    if not re.fullmatch(r"\d+(\.\d+)?", raw):
        return None, f'{key} must be a non-negative percentage, got "{_text(row, key)}"'
    return float(raw), None


def _date(row: dict, key: str) -> tuple[Optional[str], Optional[str]]:
    """An ISO date, or a named problem. Accepts DD/MM/YYYY and DD-MM-YYYY too.

    DAY FIRST, not month first. A spreadsheet in India writes 03/04/1985 for
    3 April, and reading it as 4 March moves a date of birth by a month —
    which, for someone born in March, is exactly the case that decides whether
    they were sixty during the year. ISO is accepted unambiguously and is what
    the column stores.
    """
    raw = _text(row, key)
    if not raw:
        return None, None
    for pattern, order in ((r"^(\d{4})-(\d{2})-(\d{2})$", "ymd"),
                           (r"^(\d{1,2})[/-](\d{1,2})[/-](\d{4})$", "dmy")):
        m = re.match(pattern, raw)
        if not m:
            continue
        a, b, c = m.groups()
        y, mo, d = (a, b, c) if order == "ymd" else (c, b, a)
        try:
            return date(int(y), int(mo), int(d)).isoformat(), None
        except ValueError:
            return None, f'{key} is not a real date: "{raw}"'
    return None, f'{key} must be a date as YYYY-MM-DD or DD/MM/YYYY, got "{raw}"'


def _code_problems(code: str, n: int, seen_codes: dict, existing_by_code: dict) -> list[str]:
    """What is wrong with the employee code on row `n`: the same code on an earlier row, or a code two employees on file hold apart from
    capital letters (None in `existing_by_code`, see `code_index`). Records the code as seen."""
    if not code:
        return []
    key = code.lower()
    out: list[str] = []
    if key in seen_codes:
        out.append(f"Row {n}: employee_code \"{code}\" is also on row {seen_codes[key]} — two rows for one person, and "
                   f"nothing here can know which is meant")
    else:
        seen_codes[key] = n
    if existing_by_code.get(key, "") is None:
        out.append(_ambiguous(code, n))
    return out


def centre_index(centres: Iterable[Mapping]) -> dict[str, str]:
    """{a cost centre's code or name, whatever its capitals: its id}. A code is one centre's alone and wins over another centre's name spelt the same. A name two centres
    have is "" (`code_index` does the same for an employee code): the file has to give the code, because the later of the two would have taken the person."""
    out: dict[str, str] = {}
    for c in centres:
        name = str(c.get("name") or "").strip().lower()
        out[name] = "" if name in out else str(c["id"])
    out |= {str(c.get("code") or "").strip().lower(): str(c["id"]) for c in centres}
    out.pop("", None)
    return out


def _said_of(row: dict, centres: Mapping[str, str]) -> tuple[dict, list[str]]:
    """(the fields a row writes only where it says something of them, what is wrong with them): Greater Chennai's tax, and the cost centre."""
    out, problems = _greater_chennai(row)
    named = _text(row, "cost_centre")
    if named and named.lower() not in centres:
        problems.append(f"cost_centre {named!r} is not one of this client's cost centres in use: give the code or the name of one, or create it first")
    elif named and not centres[named.lower()]:
        problems.append(f"cost_centre {named!r} is the name of more than one of this client's cost centres: give the code of the one you mean")
    elif named:
        out["cost_centre_id"] = centres[named.lower()]
    return out, problems


def _left_unsaid(asked: Mapping[str, list[int]], carried: set[str]) -> list[str]:
    """What the file does not say of somebody new, once for each column however many rows leave it out: a file with no such column is one thing to put right, not fifty."""
    out = []
    for column, rows in asked.items():
        what = f"give {ASKED_OF_A_NEW_EMPLOYEE[column]}"
        if column not in carried:
            out.append(f"The file has no {column} column, and {'an employee in it is' if len(rows) == 1 else f'{len(rows)} employees in it are'} not on file yet: {what}.")
        else:
            out.append(f"Row{'' if len(rows) == 1 else 's'} {', '.join(map(str, rows))}: {column} is blank for somebody not on file yet: {what}.")
    return out


def _flags_of(row: dict) -> tuple[dict[str, Optional[bool]], list[str]]:
    """The yes-or-no columns as the row says them, and what is neither. A blank is None, "not said": a new employee is asked the three the file must say, and the other two are
    stored as not recorded."""
    read = {column: _bool(row, column) for column in ("pf_applicable", "esi_applicable", "eps_eligible", "gratuity_act_covered", "person_with_disability")}
    return {column: value for column, (value, _) in read.items()}, [err for _, err in read.values() if err]


def _unsaid_of(row: dict, new: bool, in_the_fund: Optional[bool], pension_not_said: bool) -> list[str]:
    """The columns this row has to fill and leaves blank. Whether somebody is in the pension scheme is asked of an employee on file too, where the row puts them in the
    provident fund and their record does not say it either."""
    blank = [c for c in ASKED_OF_A_NEW_EMPLOYEE if not _text(row, c)]
    if not new:
        return ["eps_eligible"] if in_the_fund and pension_not_said and "eps_eligible" in blank else []
    return [c for c in blank if c != "eps_eligible" or in_the_fund]


def validate(rows: list[dict], *, existing_by_code: dict, centres: Mapping[str, str] = MappingProxyType({}),
             with_no_state: frozenset[str] = frozenset(), pension_not_said: frozenset[str] = frozenset()) -> ImportResult:
    """Read the whole file and decide once.

    `existing_by_code` maps an employee_code already on file for this client to
    its row id — the caller reads it in ONE query, which is what makes the
    import idempotent without a lookup per row. `centres` is `centre_index` of the client's cost centres.
    `with_no_state` are the employees on file whose State nobody recorded: a State given for the first time brings its professional tax with it.
    `pension_not_said` are those outside the provident fund whose record does not say whether they are in the pension scheme.
    """
    result = ImportResult()
    asked: dict[str, list[int]] = {}
    carried: set[str] = set()
    if not rows:
        result.problems.append("The file has no rows.")
        return result

    seen_codes: dict[str, int] = {}

    for index, raw_row in enumerate(rows):
        # Row 1 is the first DATA row as the CA sees it in their spreadsheet
        # under a header — an off-by-one here sends them to the wrong line.
        n = index + 1
        row = {str(k).strip().lower(): v for k, v in (raw_row or {}).items()}
        carried |= set(row)
        problems: list[str] = []

        name = _text(row, "name")
        if not name:
            problems.append(f"Row {n}: name is required")

        code = _text(row, "employee_code")
        problems.extend(_code_problems(code, n, seen_codes, existing_by_code))

        basic, err = _paise(row, "basic")
        if err:
            problems.append(f"Row {n}: {err}")
        elif basic is not None and basic <= 0:
            problems.append(f"Row {n}: basic must be greater than zero")

        pan = _text(row, "pan").upper() or None
        if pan:
            pan_err = validate_pan(pan)
            if pan_err:
                problems.append(f"Row {n}: {pan_err}")

        uan = _text(row, "uan") or None
        if uan and not UAN_RE.match(uan):
            # The ECR rejects this AFTER upload, by which time the round trip is
            # lost — domain/payroll/ecr.py checks the same thing at file build.
            problems.append(f'Row {n}: UAN must be 12 digits, got "{uan}"')

        ifsc = _text(row, "bank_ifsc").upper() or None
        if ifsc and not IFSC_RE.match(ifsc):
            problems.append(f'Row {n}: bank IFSC must look like HDFC0001234, got "{ifsc}"')

        # Aadhaar is reduced to its last four digits HERE and the full number is
        # never placed on the payload — the same UIDAI rule models/payroll.py
        # enforces on the single-employee path.
        aadhaar_last4 = None
        aadhaar = re.sub(r"\D", "", _text(row, "aadhaar"))
        if aadhaar:
            if not AADHAAR_RE.match(aadhaar):
                problems.append(f"Row {n}: Aadhaar must be 12 digits")
            else:
                aadhaar_last4 = aadhaar[-4:]

        dob, err = _date(row, "date_of_birth")
        if err:
            problems.append(f"Row {n}: {err}")
        elif dob and dob >= ist_today().isoformat():
            problems.append(f"Row {n}: date_of_birth {dob} is not in the past")

        joining, err = _date(row, "joining_date")
        if err:
            problems.append(f"Row {n}: {err}")

        hra, err = _percent(row, "hra_percent")
        if err:
            problems.append(f"Row {n}: {err}")
        da, err = _percent(row, "da_percent")
        if err:
            problems.append(f"Row {n}: {err}")

        amounts: dict[str, int] = {}
        for column, field_name in (("other_allowances", "other_allowances_paise"),
                                   ("lta", "lta_paise"),
                                   ("medical", "medical_paise"),
                                   ("special_allowance", "special_allowance_paise")):
            value, err = _paise(row, column)
            if err:
                problems.append(f"Row {n}: {err}")
            elif value is not None and value < 0:
                problems.append(f"Row {n}: {column} may not be negative")
            else:
                amounts[field_name] = value or 0

        flags, unread = _flags_of(row)
        state, charged, found = _state_of(row)
        said, more = _said_of(row, centres)
        problems.extend(f"Row {n}: {p}" for p in [*unread, *found, *more])
        on_file = existing_by_code.get(code.lower()) if code else None
        unsaid = _unsaid_of(row, not on_file, flags["pf_applicable"], on_file in pension_not_said)
        for column in unsaid:
            asked.setdefault(column, []).append(n)

        result.problems.extend(problems)
        if problems or unsaid:
            continue

        payload = {
            "name": name,
            "employee_code": code or None,
            "pan": pan,
            "date_of_birth": dob,
            "gender": _text(row, "gender").lower() or None,
            "designation": _text(row, "designation") or None,
            "department": _text(row, "department") or None,
            "joining_date": joining,
            "basic_paise": basic or 0,
            "hra_percent": hra,
            "da_percent": da,
            "uan": uan,
            "esi_number": _text(row, "esi_number") or None,
            "aadhaar_last4": aadhaar_last4,
            "pt_state": state,
            "pt_applicable": work_state.charged_unless_said(charged, state),
            **said,
            "bank_account_no": _text(row, "bank_account_no") or None,
            "bank_ifsc": ifsc,
            "bank_name": _text(row, "bank_name") or None,
            **amounts,
            **flags,
        }

        _place(result, n, on_file, row, payload, brings_the_tax=charged is None and on_file in with_no_state)

    # A file that validated row by row can still be refused as a whole: the
    # duplicate-code check above is a FILE-level fact, not a row-level one, and so is a column it does not carry.
    result.problems.extend(_left_unsaid(asked, carried))
    return result


def _greater_chennai(row: dict) -> tuple[dict, list[str]]:
    """(the fields Greater Chennai's professional tax reads that this row says something of, what is wrong with them). A row that says nothing
    names none, so a file without the columns creates an employee exactly as it did."""
    problems: list[str] = []
    out: dict = {}
    if _text(row, "works_in_greater_chennai"):
        inside, err = _bool(row, "works_in_greater_chennai", False)
        if err:
            problems.append(err)
        out["pt_local_body"] = greater_chennai.GREATER_CHENNAI if inside else greater_chennai.ELSEWHERE
    stated, year = _text(row, "pt_half_yearly_income"), _text(row, "pt_half_yearly_income_year")
    if bool(stated) != bool(year):
        problems.append("give pt_half_yearly_income and pt_half_yearly_income_year together: the income is of one financial year")
    if not (stated and year):
        return out, problems
    income, err = _paise(row, "pt_half_yearly_income")
    if err:
        problems.append(err)
    elif income is not None and income < 0:
        problems.append("pt_half_yearly_income may not be negative")
    try:
        out |= {"pt_half_yearly_income_paise": income, "pt_half_yearly_income_fy": normalise_fy_label(year)}
    except ValueError as wrong:
        problems.append(f"pt_half_yearly_income_year: {wrong}")
    return out, problems


def _state_of(row: dict) -> tuple[Optional[str], Optional[bool], list[str]]:
    """The State somebody works in, what the file says of its professional tax (None: nothing, so it follows from the State), and what is wrong with either."""
    problems: list[str] = []
    try:
        state = work_state.code_or_refuse(_text(row, "pt_state"))
    except ValueError as refused:
        state, problems = None, [str(refused)]
    charged = None
    if _text(row, "pt_applicable"):
        charged, err = _bool(row, "pt_applicable", False)
        problems.extend([err] if err else [])
    return state, charged, problems


def _place(result: ImportResult, n: int, existing_id: Optional[str], row: dict, payload: dict, *, brings_the_tax: bool) -> None:
    """A row with a code on file updates that employee with what the file says; any other row creates one with the whole payload. `brings_the_tax`: nobody
    had recorded this employee's State, and the file says nothing of its professional tax, so a State it gives brings that with it."""
    if notice := esic.number_notice(row.get("esi_number")):
        result.notices.append(f"Row {n}: {notice}")
    if not existing_id:
        result.to_create.append(payload)
        return
    update, emptied = _update_payload(row, payload)
    if brings_the_tax and update.get("pt_state"):
        update["pt_applicable"] = True
    result.to_update.append((existing_id, update))
    if emptied:
        result.emptied_identifiers.append((n, existing_id, emptied))


def _update_payload(row: dict, payload: dict) -> tuple[dict, list[str]]:
    """What an UPDATE row writes over the stored employee, and the identifiers it carries as a blank cell (POST-A-472).

    A row whose code is on file used to write the whole payload, so a column the file did not carry and a blank cell both became NULL (or the
    create's default at the time: HRA 40%, PF and ESI on, an allowance of nothing). Re-importing a file of codes, names and basic pay therefore emptied
    every matched employee's PAN, UAN, ESI number and bank details, while the import said "N updated", and the next ECR refused the member.

    Now a column the file does not carry is not written at all, and a blank cell in one it does carry means what an emptied box means on the
    edit of an employee: a designation, a department or a bank name is cleared, an identifier is returned to the caller to refuse where one is
    on file, and anything else is left as stored (type 0 to zero an allowance). A cell that holds a value is written exactly as before.
    """
    update: dict = {}
    emptied: list[str] = []
    for column, fields in COLUMN_FIELDS.items():
        if column not in row:
            continue
        blank = not re.sub(r"\D", "", _text(row, column)) if column == "aadhaar" else not _text(row, column)
        for name in fields:
            if not blank:
                update[name] = payload[name]
            elif name in CLEARED_WHEN_BLANK:
                update[name] = None
            elif name in IDENTIFIERS:
                emptied.append(name)
    return update, emptied


