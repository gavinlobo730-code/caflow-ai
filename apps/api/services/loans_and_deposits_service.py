"""A client's loans and fixed deposits are read and recorded through the API (POST-B-014, the owner's decision of 1-12-2026).

WHAT WAS WRONG
    The Loans and Fixed Deposits screen read `loans` and `fixed_deposits` straight over PostgREST and inserted new rows itself.
    Row security (migration 346's Executive tier and the client-assignment scope) was the only control: `rbac()` never ran, a
    Partner's per-person grid (migration 403) was never asked, and nothing the API judges was asked of what was written. The
    owner's decision named fixed deposits; loans sit on the same screen in the same shape and were moved with them, so that no
    table on the screen is left written by the browser.

WHAT THIS MODULE DOES
    * `list_loans` and `list_deposits` read the firm's rows the caller reaches, newest first, each with its client's name in the
      shape the screen has always read (`clients.name`).
    * `record_loan` and `record_deposit` write one new row, ACTIVE, after the route has asked the permission and the client's
      assignment and the model has bounded every field. The client must be one of the firm's; the screen's own checks (a
      principal above nil, an outstanding amount not below nil, a rate above nil, a deposit maturing after it starts) are asked
      again here, so a writer that is not the screen meets them too.

WHO, AND WHAT IS RECORDED
    The routes ask `accounting:read` to read and `accounting:write` to record (Executive and above, migration 346's tier for both
    tables). Writes go through the privileged client labelled with the person (`core.db_provider.privileged_for`), so the tables'
    audit trigger records them as that person.

WHAT IT DOES NOT DO
    It posts nothing to the books. A deposit's maturity amount is the receipt's as typed, or what the deposit's own terms give
    (`domain/loans/deposit_maturity`), or not known: it is never guessed (POST-A-266).
"""
from __future__ import annotations

from decimal import Decimal
from typing import Iterable, Mapping, Optional
from uuid import uuid4

from core.authz import within_client_scope
from core.db_paging import fetch_all
from domain.loans import deposit_maturity
from services import loan_schedule_service

#: The selects and the inserts below spell out their columns in the call itself, so the column check (tests/_backend_query_parser)
#: can read every one against the real schema.

LOAN_TYPES = ("term_loan", "overdraft", "cc", "home_loan", "vehicle_loan", "personal_loan", "other")

CLIENT_NOT_FOUND = "Client not found."


class RecordRefused(Exception):
    """A loan or deposit that is refused, with the HTTP status and the sentence the screen shows."""

    def __init__(self, status_code: int, sentence: str):
        super().__init__(sentence)
        self.status_code = status_code
        self.sentence = sentence


def _client_names(db, firm_id: str, client_ids: Iterable[str]) -> dict[str, str]:
    ids = sorted({str(c) for c in client_ids if c})
    if not ids:
        return {}
    rows = fetch_all(lambda: db.table("clients").select("id, client_name").eq("firm_id", firm_id).in_("id", ids),
                     label="loans_and_deposits_client_names")
    return {str(r["id"]): r.get("client_name") or "" for r in rows}


def _named(db, firm_id: str, rows: list[dict]) -> list[dict]:
    names = _client_names(db, firm_id, (r.get("client_id") for r in rows))
    out = [{**r, "clients": {"name": names.get(str(r.get("client_id")), "")}} for r in rows]
    return sorted(out, key=lambda r: (str(r.get("created_at") or ""), str(r.get("id") or "")), reverse=True)


def list_loans(db, firm_id: str, *, allowed_client_ids: Optional[set[str]]) -> list[dict]:
    rows = fetch_all(lambda: db.table("loans").select(
        "id, client_id, loan_type, lender_name, account_number, principal_paise, outstanding_paise, interest_rate_percent, "
        "emi_paise, disbursement_date, maturity_date, status, notes, created_at").eq("firm_id", firm_id), label="loans_list")
    rows = within_client_scope(rows, allowed_client_ids)
    owed = loan_schedule_service.owed_today(db, firm_id, [str(r["id"]) for r in rows])
    return _named(db, firm_id, [{**r, "owed_by_schedule_paise": owed.get(str(r["id"]))} for r in rows])


def list_deposits(db, firm_id: str, *, allowed_client_ids: Optional[set[str]]) -> list[dict]:
    rows = fetch_all(lambda: db.table("fixed_deposits").select(
        "id, client_id, bank_name, fd_number, principal_paise, interest_rate_percent, start_date, maturity_date, "
        "maturity_amount_paise, maturity_amount_is_estimate, interest_terms, compounding_months, days_left_terms, is_auto_renewed, tds_applicable, status, notes, created_at").eq("firm_id", firm_id),
                     label="fixed_deposits_list")
    return _named(db, firm_id, within_client_scope(rows, allowed_client_ids))


def _assert_client_of_firm(db, firm_id: str, client_id: str) -> str:
    """The client's name, if it is one of the firm's; otherwise the fixed words of a client that does not exist."""
    names = _client_names(db, firm_id, [client_id])
    if client_id not in names:
        raise RecordRefused(404, CLIENT_NOT_FOUND)
    return names[client_id]


def _text(value: Optional[str]) -> Optional[str]:
    return (value.strip() or None) if isinstance(value, str) else value


def _rate(value) -> str:
    """NUMERIC(5,2) as text, so no float reaches the column."""
    return str(Decimal(str(value)).quantize(Decimal("0.01")))


def record_loan(db, writer, firm_id: str, fields: Mapping) -> dict:
    client_id = str(fields["client_id"])
    name = _assert_client_of_firm(db, firm_id, client_id)
    if not _text(fields.get("lender_name")):
        raise RecordRefused(422, "Lender name is required.")
    if int(fields["principal_paise"]) <= 0:
        raise RecordRefused(422, "Enter a principal amount above nil.")
    if int(fields["outstanding_paise"]) < 0:
        raise RecordRefused(422, "The outstanding amount cannot be below nil.")
    if Decimal(str(fields["interest_rate_percent"])) <= 0:
        raise RecordRefused(422, "Enter an interest rate above nil.")
    inserted = (writer.table("loans").insert({
        "id": str(uuid4()), "firm_id": firm_id, "client_id": client_id, "loan_type": fields["loan_type"],
        "lender_name": _text(fields["lender_name"]), "account_number": _text(fields.get("account_number")),
        "principal_paise": int(fields["principal_paise"]), "outstanding_paise": int(fields["outstanding_paise"]),
        "interest_rate_percent": _rate(fields["interest_rate_percent"]),
        "emi_paise": None if fields.get("emi_paise") is None else int(fields["emi_paise"]),
        "disbursement_date": fields["disbursement_date"].isoformat(),
        "maturity_date": fields["maturity_date"].isoformat() if fields.get("maturity_date") else None,
        "status": "active", "notes": _text(fields.get("notes")),
    }).execute().data) or []
    return {**dict((inserted or [{}])[0]), "clients": {"name": name}}


def _maturity_amount(fields: Mapping) -> tuple[Optional[int], bool]:
    """(the maturity amount, whether it is the receipt's). The receipt's amount as typed; else what the deposit's own terms give; else None,
    because neither was given and the product does not guess how a bank compounds (POST-A-266)."""
    principal, typed = int(fields["principal_paise"]), fields.get("maturity_amount_paise")
    if typed is not None and not fields.get("maturity_amount_is_estimate"):
        if int(typed) < principal:
            raise RecordRefused(422, "The maturity amount cannot be less than the principal.")
        return int(typed), True
    if not fields.get("interest_terms"):
        return None, False
    try:
        out = deposit_maturity.work_out(principal, Decimal(str(fields["interest_rate_percent"])), fields["start_date"], fields["maturity_date"],
                                        interest_terms=fields["interest_terms"], compounding_months=fields.get("compounding_months"),
                                        days_left=fields.get("days_left_terms"))
    except deposit_maturity.TermNeeded as e:
        raise RecordRefused(422, str(e)) from None
    return out.amount_paise, False


def record_deposit(db, writer, firm_id: str, fields: Mapping) -> dict:
    client_id = str(fields["client_id"])
    name = _assert_client_of_firm(db, firm_id, client_id)
    if not _text(fields.get("bank_name")):
        raise RecordRefused(422, "Bank name is required.")
    if int(fields["principal_paise"]) <= 0:
        raise RecordRefused(422, "Enter a principal amount above nil.")
    if Decimal(str(fields["interest_rate_percent"])) <= 0:
        raise RecordRefused(422, "Enter an interest rate above nil.")
    if fields["maturity_date"] <= fields["start_date"]:
        raise RecordRefused(422, "Maturity date must be after start date.")
    amount, from_receipt = _maturity_amount(fields)
    inserted = (writer.table("fixed_deposits").insert({
        "id": str(uuid4()), "firm_id": firm_id, "client_id": client_id, "bank_name": _text(fields["bank_name"]),
        "fd_number": _text(fields.get("fd_number")), "principal_paise": int(fields["principal_paise"]),
        "interest_rate_percent": _rate(fields["interest_rate_percent"]),
        "start_date": fields["start_date"].isoformat(), "maturity_date": fields["maturity_date"].isoformat(),
        "maturity_amount_paise": amount, "maturity_amount_is_estimate": not from_receipt,
        "interest_terms": fields.get("interest_terms"), "compounding_months": fields.get("compounding_months"),
        "days_left_terms": fields.get("days_left_terms"),
        "is_auto_renewed": bool(fields.get("is_auto_renewed")), "tds_applicable": bool(fields.get("tds_applicable")),
        "status": "active", "notes": _text(fields.get("notes")),
    }).execute().data) or []
    return {**dict((inserted or [{}])[0]), "clients": {"name": name}}
