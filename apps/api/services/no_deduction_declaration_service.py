"""The register of no-deduction declarations a client receives as a payer (POST-A-724). Rules: domain/tds/no_deduction_declaration.

Written and read with the API's privileged client only (migration 852 grants a signed-in session nothing), every query naming
the firm and the client. A declaration is withdrawn, never deleted: the payer must produce it for seven years (rule 29C(6);
rule 211(5)). Each refusal is a sentence a CA can act on.
"""
from __future__ import annotations

import uuid
from datetime import date
from typing import NoReturn, Optional

from fastapi import HTTPException

from core import db_provider
from core.ist_clock import ist_now, ist_today
from core.observability import capture_soft_failure
from domain.pan import is_pan
from domain.tds import no_deduction_declaration as rules
from domain.tds.nothing_deducted import Declared

MOCK: dict[str, dict] = {}



def _db():
    db = db_provider.service_db_or_none()
    return db_provider.privileged_for(db) if db is not None else None


def _refuse(sentence: str, status: int = 422) -> NoReturn:
    raise HTTPException(status_code=status, detail=sentence)


def _declared_income(row: dict, of_the_year: list[dict]) -> rules.DeclaredIncome:
    """What the register knows of the incomes this person has declared for in the row's year: the statute adds them all up (POST-A-936). A
    withdrawn declaration is not counted; for a row that is itself withdrawn, the others are left out and it is read as it stood."""
    pan = row.get("declarant_pan")
    others = [] if row.get("withdrawn_at") else [
        o for o in of_the_year if o["id"] != row["id"] and o.get("declarant_pan") == pan and not o.get("withdrawn_at")]
    totals = [o["aggregate_income_paise"] for o in others if o.get("aggregate_income_paise") is not None]
    return rules.DeclaredIncome(
        declared_paise=row.get("declared_amount_paise"), aggregate_paise=row.get("aggregate_income_paise"),
        others_aggregate_paise=max(totals, default=None),
        held_paise=sum(int(o.get("declared_amount_paise") or 0) for o in [row, *others]), held_count=1 + len(others))


def present(row: dict, of_the_year: list[dict]) -> dict:
    """The row with what the register derives from it: the quarter whose statement reports it, the copy's due date, the
    limit reading, and the sentences the screen shows. `of_the_year` is every declaration the client holds for the row's year, which the
    limit test needs because it adds up all of one person's."""
    received = date.fromisoformat(str(row["received_on"])[:10])
    if row["form"] == rules.FORM_TRANSPORTER:
        out = {**row, "quarter": rules.quarter_of(received), "statement_year": rules.fy_of(received), "copy_due_on": None, "copy_overdue": False,
               "limit_applies": None, "limit_paise": None, "limit_sentence": rules.transporter_sentence(row["financial_year"])}
        return _with_the_year_note(out)
    reading = rules.exemption_reading(fy=row["financial_year"], regime=row.get("exemption_regime"),
                                      aged_sixty_or_more=row.get("aged_sixty_or_more"),
                                      income=_declared_income(row, of_the_year))
    copy_due = rules.copy_due_on(received, row["financial_year"])
    out = {**row, "quarter": rules.quarter_of(received), "statement_year": rules.fy_of(received),
           "copy_due_on": copy_due.isoformat(),
           "copy_overdue": row.get("copy_delivered_on") is None and copy_due < ist_today(),
           "limit_applies": reading.applies, "limit_paise": reading.limit_paise, "limit_sentence": reading.sentence}
    return _with_the_year_note(out)


def _with_the_year_note(out: dict) -> dict:
    if out["statement_year"] != out["financial_year"]:
        out["year_note"] = (f"Received in tax year {out['statement_year']} for tax year {out['financial_year']}: the rules report a "
                            "declaration in the statement of the quarter it was received in.")
    return out


def _check_fields(fields: dict) -> None:
    """The rules a declaration's own fields must meet, refused in words."""
    problem = rules.form_problem(fields["form"], fields["financial_year"], fields.get("aged_sixty_or_more"))
    if problem:
        _refuse(problem)
    if not is_pan(fields["declarant_pan"]):
        _refuse("The declarant's PAN is ten characters, five letters, four digits and a letter (AAAAA9999A). A declaration "
                "without a valid PAN is not valid (s.206AA(2) of the 1961 Act; s.397(2)(f) of the 2025 Act).")
    if not fields["declarant_name"].strip():
        _refuse("Say who made the declaration.")
    if fields["form"] == rules.FORM_TRANSPORTER and (fields.get("identification_number") or "").strip():
        _refuse("A transporter's declaration has no identification number: the number is a Form 15G, 15H or 121's (rule 29C(3); rule 211(3)).")
    if fields["manner"] not in rules.MANNERS:
        _refuse("Say whether the declaration came on paper or electronically (rule 29C(2); rule 211(2)).")
    if fields.get("exemption_regime") not in (None, *rules.REGIMES):
        _refuse("The regime is old, new, or not recorded.")
    received = fields["received_on"]
    if received > ist_today():
        _refuse("The day it was received has not come yet.")
    if any(fields.get(k) is not None and fields[k] < 0 for k in ("declared_amount_paise", "aggregate_income_paise", "estimated_total_income_paise")):
        _refuse("An amount is not below nil.")
    problem = rules.aggregate_problem(fields.get("declared_amount_paise"), fields.get("aggregate_income_paise"))
    if problem:
        _refuse(problem)
    if fields.get("copy_delivered_on") and fields["copy_delivered_on"] < received:
        _refuse("The copy to the Commissioner cannot have been delivered before the declaration was received.")


def _check_vendor(db, firm_id: str, client_id: str, vendor_id: Optional[str]) -> None:
    if not vendor_id:
        return
    if db is None:
        from routers.vendors import MOCK_VENDORS
        ok = any(v.get("id") == vendor_id and v.get("client_id") == client_id and v.get("firm_id") == firm_id for v in MOCK_VENDORS)
    else:
        ok = bool((db.table("vendors").select("id").eq("firm_id", firm_id).eq("client_id", client_id)
                   .eq("id", vendor_id).limit(1).execute().data))
    if not ok:
        _refuse("That supplier is not one of this client's.")


def _payer_tan(db, firm_id: str, client_id: str) -> tuple[Optional[str], bool]:
    """(the client's own TAN, or None, and whether the read failed). A failed read is not "no TAN recorded"."""
    if db is None:
        from services.mock_statutory_identity import MOCK_IDENTITY
        return (MOCK_IDENTITY.get((firm_id, client_id), {}).get("tan") or None), False
    try:
        rows = (db.table("client_statutory_identity").select("tan").eq("firm_id", firm_id).eq("client_id", client_id)
                .limit(1).execute().data) or []
    except Exception as exc:  # noqa: BLE001 - the register still answers; what could not be read is said and reported
        capture_soft_failure(exc, operation="tds.declarations.payer_tan", firm_id=firm_id, client_id=client_id)
        return None, True
    return ((rows[0].get("tan") or None) if rows else None), False


def _check_number(db, firm_id: str, client_id: str, fy: str, number: str, current_id: Optional[str],
                  recorded: Optional[str] = None) -> None:
    """`recorded` is the number the row being corrected already carries: one typed before its format was held is kept as it is, so a
    correction of something else on the row is not refused for it (POST-A-903)."""
    if not number:
        return
    if number != (recorded or ""):
        problem = rules.number_problem(number, fy, _payer_tan(db, firm_id, client_id)[0])
        if problem:
            _refuse(problem)
    if db is None:
        clash = any(r["firm_id"] == firm_id and r["client_id"] == client_id and r["financial_year"] == fy
                    and (r.get("identification_number") or "") == number and r["id"] != current_id for r in MOCK.values())
    else:
        rows = (db.table("no_deduction_declarations").select("id").eq("firm_id", firm_id).eq("client_id", client_id)
                .eq("financial_year", fy).eq("identification_number", number).limit(2).execute().data) or []
        clash = any(r["id"] != current_id for r in rows)
    if clash:
        _refuse(f"Number {number} is already on another declaration of this client's tax year {fy}; each declaration has its "
                "own (rule 29C(3); rule 211(3)).", status=409)


def _check_return(db, firm_id: str, client_id: str, return_id: Optional[str]) -> None:
    if not return_id or db is None:
        return
    rows = (db.table("tds_returns").select("id").eq("firm_id", firm_id).eq("client_id", client_id)
            .eq("id", return_id).limit(1).execute().data) or []
    if not rows:
        _refuse("That statement is not one of this client's.")


def _number_of(fields: dict) -> str:
    """The number as it is stored: a Form No. 121's in capitals with no spaces, an earlier form's as it was typed."""
    typed = (fields.get("identification_number") or "").strip()
    return rules.clean_number(typed) if rules.is_2025_act_year(fields["financial_year"]) else typed


def _check(firm_id: str, client_id: str, fields: dict, *, current_id: Optional[str] = None,
           recorded_number: Optional[str] = None) -> None:
    _check_fields(fields)
    db = _db()
    _check_vendor(db, firm_id, client_id, fields.get("vendor_id"))
    _check_number(db, firm_id, client_id, fields["financial_year"], _number_of(fields), current_id, recorded_number)
    _check_return(db, firm_id, client_id, fields.get("tds_return_id"))


#: What belongs to the forms a declaration of income is made in, and to no transporter's: the incomes, the age, the regime and the copy.
_OF_A_FORM = ("income_nature", "declared_amount_paise", "aggregate_income_paise", "estimated_total_income_paise", "aged_sixty_or_more", "exemption_regime",
              "copy_delivered_on")


def _row(firm_id: str, client_id: str, fields: dict) -> dict:
    if fields["form"] == rules.FORM_TRANSPORTER:
        fields = {**fields, **dict.fromkeys(_OF_A_FORM)}
    return {
        "firm_id": firm_id, "client_id": client_id, "vendor_id": fields.get("vendor_id"),
        "declarant_name": fields["declarant_name"].strip(), "declarant_pan": fields["declarant_pan"],
        "form": fields["form"], "financial_year": fields["financial_year"], "received_on": fields["received_on"].isoformat(),
        "manner": fields["manner"], "identification_number": _number_of(fields) or None,
        "income_nature": (fields.get("income_nature") or "").strip() or None,
        "declared_amount_paise": fields.get("declared_amount_paise"), "aggregate_income_paise": fields.get("aggregate_income_paise"),
        "estimated_total_income_paise": fields.get("estimated_total_income_paise"),
        "aged_sixty_or_more": fields.get("aged_sixty_or_more"), "exemption_regime": fields.get("exemption_regime"),
        "copy_delivered_on": fields["copy_delivered_on"].isoformat() if fields.get("copy_delivered_on") else None,
        "tds_return_id": fields.get("tds_return_id"), "note": (fields.get("note") or "").strip() or None,
    }


def record(firm_id: str, client_id: str, actor_internal_id: Optional[str], fields: dict) -> dict:
    _check(firm_id, client_id, fields)
    row = {"id": str(uuid.uuid4()), **_row(firm_id, client_id, fields), "created_by": actor_internal_id,
           "created_at": ist_now().isoformat(), "updated_at": ist_now().isoformat(), "withdrawn_at": None}
    db = _db()
    if db is None:
        MOCK[row["id"]] = row
        return _shown(None, dict(row))
    made = (db.table("no_deduction_declarations").insert({
        "id": row["id"], "firm_id": row["firm_id"], "client_id": row["client_id"], "vendor_id": row["vendor_id"],
        "declarant_name": row["declarant_name"], "declarant_pan": row["declarant_pan"], "form": row["form"],
        "financial_year": row["financial_year"], "received_on": row["received_on"], "manner": row["manner"],
        "identification_number": row["identification_number"], "income_nature": row["income_nature"],
        "declared_amount_paise": row["declared_amount_paise"], "aggregate_income_paise": row["aggregate_income_paise"],
        "estimated_total_income_paise": row["estimated_total_income_paise"],
        "aged_sixty_or_more": row["aged_sixty_or_more"], "exemption_regime": row["exemption_regime"],
        "copy_delivered_on": row["copy_delivered_on"], "tds_return_id": row["tds_return_id"], "note": row["note"],
        "created_by": row["created_by"],
    }).execute().data) or [row]
    return _shown(db, made[0])


def _get(firm_id: str, client_id: str, declaration_id: str) -> dict:
    db = _db()
    if db is None:
        row = MOCK.get(declaration_id)
        found = row if row and row["firm_id"] == firm_id and row["client_id"] == client_id else None
    else:
        rows = (db.table("no_deduction_declarations")
                .select("id, firm_id, client_id, vendor_id, declarant_name, declarant_pan, form, financial_year, received_on, "
                        "manner, identification_number, income_nature, declared_amount_paise, aggregate_income_paise, "
                        "estimated_total_income_paise, "
                        "aged_sixty_or_more, exemption_regime, copy_delivered_on, tds_return_id, note, created_by, created_at, "
                        "updated_at, withdrawn_at")
                .eq("firm_id", firm_id).eq("client_id", client_id).eq("id", declaration_id).limit(1).execute().data) or []
        found = rows[0] if rows else None
    if not found:
        _refuse("That declaration was not found.", status=404)
    return found


def correct(firm_id: str, client_id: str, declaration_id: str, fields: dict) -> dict:
    current = _get(firm_id, client_id, declaration_id)
    if current.get("withdrawn_at"):
        _refuse("A withdrawn declaration is kept as it stood and is not corrected.", status=409)
    _check(firm_id, client_id, fields, current_id=declaration_id, recorded_number=current.get("identification_number"))
    row = _row(firm_id, client_id, fields)
    db = _db()
    if db is None:
        MOCK[declaration_id] = {**current, **row, "updated_at": ist_now().isoformat()}
        return _shown(None, dict(MOCK[declaration_id]))
    made = (db.table("no_deduction_declarations").update({
        "vendor_id": row["vendor_id"], "declarant_name": row["declarant_name"], "declarant_pan": row["declarant_pan"],
        "form": row["form"], "financial_year": row["financial_year"], "received_on": row["received_on"], "manner": row["manner"],
        "identification_number": row["identification_number"], "income_nature": row["income_nature"],
        "declared_amount_paise": row["declared_amount_paise"], "aggregate_income_paise": row["aggregate_income_paise"],
        "estimated_total_income_paise": row["estimated_total_income_paise"],
        "aged_sixty_or_more": row["aged_sixty_or_more"], "exemption_regime": row["exemption_regime"],
        "copy_delivered_on": row["copy_delivered_on"], "tds_return_id": row["tds_return_id"], "note": row["note"],
        "updated_at": ist_now().isoformat(),
    }).eq("firm_id", firm_id).eq("client_id", client_id).eq("id", declaration_id).execute().data) or [{**current, **row}]
    return _shown(db, made[0])


def withdraw(firm_id: str, client_id: str, declaration_id: str) -> dict:
    current = _get(firm_id, client_id, declaration_id)
    if current.get("withdrawn_at"):
        return _shown(_db(), current)
    now = ist_now().isoformat()
    db = _db()
    if db is None:
        MOCK[declaration_id] = {**current, "withdrawn_at": now, "updated_at": now}
        return _shown(None, dict(MOCK[declaration_id]))
    made = (db.table("no_deduction_declarations").update({"withdrawn_at": now, "updated_at": now})
            .eq("firm_id", firm_id).eq("client_id", client_id).eq("id", declaration_id).execute().data) or [current]
    return _shown(db, made[0])


def _of_the_year(db, firm_id: str, client_id: str, fy: str) -> list[dict]:
    """The client's declarations for one tax year, received order. A register is small (a payer's depositors for a year), so it is read whole,
    a page at a time by the shared pager, and never cut short silently."""
    if db is None:
        rows = [dict(r) for r in MOCK.values() if r["firm_id"] == firm_id and r["client_id"] == client_id and r["financial_year"] == fy]
    else:
        from core.db_paging import fetch_all
        rows = fetch_all(lambda: (db.table("no_deduction_declarations")
                                  .select("id, firm_id, client_id, vendor_id, declarant_name, declarant_pan, form, financial_year, "
                                          "received_on, manner, identification_number, income_nature, declared_amount_paise, "
                                          "aggregate_income_paise, estimated_total_income_paise, aged_sixty_or_more, exemption_regime, "
                                          "copy_delivered_on, tds_return_id, note, created_by, created_at, updated_at, withdrawn_at")
                                  .eq("firm_id", firm_id).eq("client_id", client_id).eq("financial_year", fy)),
                         label="no_deduction_declarations")
    return sorted(rows, key=lambda r: (str(r["received_on"]), r["id"]))


def in_force_for(firm_id: str, client_id: str, fy: str) -> list[Declared]:
    """The client's declarations for a tax year that were not withdrawn, for the statement built from the books (POST-A-940). Read with the
    privileged client like everything here: a signed-in session has no grant on the table."""
    return [Declared(form=r["form"], pan=str(r["declarant_pan"] or "").upper(), financial_year=r["financial_year"],
                     received_on=str(r["received_on"])[:10], number=r.get("identification_number") or None)
            for r in _of_the_year(_db(), firm_id, client_id, fy) if not r.get("withdrawn_at")]


def _shown(db, row: dict) -> dict:
    """One row as the register shows it, read with the rest of its year because the limit test adds up all of one person's."""
    return present(row, _of_the_year(db, row["firm_id"], row["client_id"], row["financial_year"]))


def listing(firm_id: str, client_id: str, fy: str) -> dict:
    """The client's declarations for one tax year, with what each needs."""
    db = _db()
    rows = _of_the_year(db, firm_id, client_id, fy)
    items = [present(r, rows) for r in rows]
    tan, unread = _payer_tan(db, firm_id, client_id) if rules.is_2025_act_year(fy) else (None, False)
    return {"financial_year": fy, "forms": list(rules.forms_for_year(fy)), "declarations": items,
            "next_number": rules.next_number((r.get("identification_number") for r in rows), fy, tan),
            "number_format_note": rules.number_note(fy, tan, unread), "reporting_note": f"{rules.REPORTING} {rules.copy_rule(fy)}"}
