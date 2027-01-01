"""Who signs a client's TDS statements, and the statement file built from the books (POST-B-132).

The file is `domain/tds/statement_file/writer`'s; this module gathers what it asks for. The statement itself is `tds_26q_from_books`' own answer, so
the file and the screen cannot differ. The person responsible is one row a client (`client_tds_signatories`, migration 931), written by the API only.
The token of the last statement furnished is read from the client's own filed returns, and where the product has none the CA says it: a first
statement and one furnished through other software look the same from here, so neither is assumed.

What the statement of payments to non-residents asks of each supplier is on their own record, and `save_supplier_answers` keeps the three facts it asks
that nothing else holds (migration 942).

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. This prepares a file; it transmits nothing.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Optional

from core.db_paging import fetch_all
from core.db_provider import privileged_for
from domain.tds import vocabulary
from domain.tds.deductor import Deductor
from domain.tds.residency import is_non_resident
from domain.tds.statement_file import collected, formats, non_resident, writer
from domain.tds.statement_pack import no_file_because

_KINDS = {"24Q": vocabulary.SALARY, "26Q": vocabulary.RESIDENT_NON_SALARY, "27Q": vocabulary.NON_RESIDENT, "27EQ": vocabulary.TCS}
_FURNISHED = ("filed", "revised")


def form_of(return_type: str, financial_year: str) -> str:
    return vocabulary.statement_form(_KINDS[return_type], fy_label=financial_year)


def signatory(db, firm_id: str, client_id: str) -> Optional[dict]:
    row = (privileged_for(db).table("client_tds_signatories")
           .select("name, designation, pan, address, city, state, pincode, email, mobile, deductor_category")
           .eq("firm_id", firm_id).eq("client_id", client_id).maybe_single().execute())
    return row.data if row and row.data else None


def save_signatory(db, current_user: dict, client_id: str, person: dict) -> dict:
    """Record who signs. `person` is every field of the row, checked by the route's model."""
    from services.audit_service import log_event
    firm_id = current_user["firm_id"]
    was = signatory(db, firm_id, client_id)
    privileged_for(db).table("client_tds_signatories").upsert({
        "firm_id": firm_id, "client_id": client_id, "name": person["name"], "designation": person["designation"], "pan": person["pan"],
        "address": person["address"], "city": person["city"], "state": person["state"], "pincode": person["pincode"], "email": person["email"],
        "mobile": person["mobile"], "deductor_category": person["deductor_category"], "updated_by": current_user.get("id"),
        "updated_at": datetime.now(timezone.utc).isoformat()}, on_conflict="firm_id,client_id").execute()
    if was != person:
        log_event(firm_id, "tds_signatory", client_id, "update" if was else "create", actor_id=current_user.get("auth_user_id"),
                  actor_email=current_user.get("email"), old_data={"changed": sorted(k for k, v in person.items() if (was or {}).get(k) != v)}, new_data=None)
    return person


def _client(db, firm_id: str, client_id: str) -> dict:
    row = (db.table("clients").select("client_name, legal_name, pan, entity_type, address_line1, address_line2, city, state, pincode, email, mobile, phone, gstin")
           .eq("firm_id", firm_id).eq("id", client_id).maybe_single().execute())
    return (row.data if row else None) or {}


def _before(row: dict, financial_year: str, quarter: str) -> bool:
    return (str(row.get("financial_year")), str(row.get("quarter"))) < (financial_year, quarter)


def last_furnished(db, firm_id: str, client_id: str, return_type: str, financial_year: str, quarter: str) -> Optional[dict]:
    """The latest statement of the SAME form number recorded here as furnished before this quarter. The format asks for the last Form 140 on a Form 140
    and the last 26Q on a 26Q, so a 26Q of March 2026 is not the one before the first Form 140."""
    rows = fetch_all(lambda: db.table("tds_returns").select("id, financial_year, quarter, prn, status").eq("firm_id", firm_id)
                     .eq("client_id", client_id).eq("return_type", return_type).in_("status", list(_FURNISHED)), label="tds_statement_file.returns")
    form = form_of(return_type, financial_year)
    earlier = [r for r in rows if _before(r, financial_year, quarter) and form_of(return_type, str(r["financial_year"])) == form]
    if not earlier:
        return None
    last = max(earlier, key=lambda r: (str(r["financial_year"]), str(r["quarter"])))
    return {"financial_year": last["financial_year"], "quarter": last["quarter"], "token": str(last.get("prn") or "").strip()}


def details(db, firm_id: str, client_id: str, return_type: str, financial_year: str, quarter: str) -> dict[str, Any]:
    """What the screen shows before a file is built: who signs, what kind of deductor the client is, and the last statement furnished."""
    client = _client(db, firm_id, client_id)
    return {
        "form": form_of(return_type, financial_year),
        "built": no_file_because(return_type, financial_year, quarter) is None,
        "asks_about_addresses": writer.layout_for(financial_year) is formats.ACT_1961,
        "person": signatory(db, firm_id, client_id),
        "category_from_record": formats.CATEGORY_OF_ENTITY.get(str(client.get("entity_type") or "")),
        "categories": [{"code": k, "label": v} for k, v in formats.CATEGORIES.items()],
        "states": [s.title().replace(" And ", " and ") for s in formats.STATE_CODES],
        "last_furnished": last_furnished(db, firm_id, client_id, return_type, financial_year, quarter),
        "checked_as_far_as": writer.CHECKED_AS_FAR_AS,
    }


def _party(name: str, pan: str, row: dict, *, phone: str, address: tuple[str, ...]) -> writer.Party:
    return writer.Party(name=name, pan=pan, address=address, city=str(row.get("city") or ""), state=str(row.get("state") or ""),
                        pincode=str(row.get("pincode") or ""), email=str(row.get("email") or ""), phone=phone,
                        designation=str(row.get("designation") or ""))


_OF_A_SUPPLIER = ("id, pan, non_resident_payee_class, country_of_residence, tax_identification_number, email, phone, address, city, state, pincode, "
                  "tds_statement_status, tds_opts_out_of_new_regime, tds_grossed_up")


def _with_their_records(db, firm_id: str, client_id: str, statement: dict) -> dict:
    """The statement of payments to non-residents, each row carrying what its supplier's record says of them. The statement itself is not changed."""
    ids = sorted({str(d["vendor_id"]) for d in statement["deductees"] if d.get("vendor_id")})
    rows = fetch_all(lambda: db.table("vendors").select(_OF_A_SUPPLIER).eq("firm_id", firm_id).eq("client_id", client_id).in_("id", ids),
                     label="tds_statement_file.suppliers") if ids else []
    about = {str(v["id"]): {
        "payee_class": v.get("non_resident_payee_class"), "status": v.get("tds_statement_status"), "opts_out": v.get("tds_opts_out_of_new_regime"),
        "grossed_up": v.get("tds_grossed_up"), "country": str(v.get("country_of_residence") or "").upper(), "tin": v.get("tax_identification_number"),
        "email": v.get("email"), "phone": v.get("phone"),
        "address": ", ".join(str(v[k]).strip() for k in ("address", "city", "state", "pincode") if str(v.get(k) or "").strip())} for v in rows}
    return {**statement, "deductees": [{**d, "about": about.get(str(d.get("vendor_id")), {})} for d in statement["deductees"]]}


def _with_the_buyers_records(db, firm_id: str, client_id: str, statement: dict) -> dict:
    """The statement of tax collected, each row carrying what its customer's record says of them."""
    ids = sorted({str(d["customer_id"]) for d in statement["deductees"] if d.get("customer_id")})
    rows = fetch_all(lambda: db.table("customers").select("id, tcs_statement_status, tcs_opts_out_of_new_regime").eq("firm_id", firm_id).eq("client_id", client_id)
                     .in_("id", ids), label="tds_statement_file.customers") if ids else []
    about = {str(c["id"]): {"status": c.get("tcs_statement_status"), "opts_out": c.get("tcs_opts_out_of_new_regime")} for c in rows}
    return {**statement, "deductees": [{**d, "about": about.get(str(d.get("customer_id")), {})} for d in statement["deductees"]]}


def save_customer_answers(db, current_user: dict, client_id: str, customer_id: str, answers: dict) -> bool:
    """Keep what the CA said about a buyer. False where this client has no such customer."""
    firm_id = current_user["firm_id"]
    row = (db.table("customers").select("id, tcs_statement_status, tcs_opts_out_of_new_regime").eq("firm_id", firm_id).eq("client_id", client_id)
           .eq("id", customer_id).maybe_single().execute())
    if row is None or not row.data:
        return False
    was = row.data
    privileged_for(db).table("customers").update({
        "tcs_statement_status": was.get("tcs_statement_status") if answers.get("status") is None else answers["status"],
        "tcs_opts_out_of_new_regime": was.get("tcs_opts_out_of_new_regime") if answers.get("opts_out") is None else answers["opts_out"],
    }).eq("firm_id", firm_id).eq("client_id", client_id).eq("id", customer_id).execute()
    return True


def save_supplier_answers(db, current_user: dict, client_id: str, vendor_id: str, answers: dict) -> bool:
    """Keep what the CA said about a supplier. False where this client has no such non-resident supplier."""
    firm_id = current_user["firm_id"]
    row = (db.table("vendors").select("residential_status, tds_statement_status, tds_opts_out_of_new_regime, tds_grossed_up")
           .eq("firm_id", firm_id).eq("client_id", client_id).eq("id", vendor_id).maybe_single().execute())
    was = (row.data if row else None) or {}
    if not is_non_resident(was.get("residential_status")):
        return False
    kept = lambda key, column: was.get(column) if answers.get(key) is None else answers[key]  # noqa: E731
    privileged_for(db).table("vendors").update({
        "tds_statement_status": kept("status", "tds_statement_status"), "tds_opts_out_of_new_regime": kept("opts_out", "tds_opts_out_of_new_regime"),
        "tds_grossed_up": kept("grossed_up", "tds_grossed_up")}).eq("firm_id", firm_id).eq("client_id", client_id).eq("id", vendor_id).execute()
    return True


def build(db, firm_id: str, client_id: str, statement: dict, block: Deductor, *, return_type: str, filed_before: Optional[bool],
          previous_token: str, deductor_moved: Optional[bool], responsible_moved: Optional[bool], today: date) -> dict[str, Any]:
    """The file for a statement the books have just produced, or the sentences that stop it."""
    client, person = _client(db, firm_id, client_id), signatory(db, firm_id, client_id) or {}
    fy, quarter = str(statement["financial_year"]), str(statement["quarter"])
    last = last_furnished(db, firm_id, client_id, return_type, fy, quarter)
    if last and filed_before is None:
        filed_before, previous_token = True, previous_token or last["token"]
    if non_resident.is_one(statement["form"]):
        statement = _with_their_records(db, firm_id, client_id, statement)
    if collected.is_one(statement["form"]):
        statement = _with_the_buyers_records(db, firm_id, client_id, statement)
    out = writer.build(
        statement,
        deductor=_party(block.name, block.pan, client, phone=str(client.get("mobile") or client.get("phone") or ""),
                        address=(str(client.get("address_line1") or ""), str(client.get("address_line2") or ""))),
        person=_party(str(person.get("name") or ""), str(person.get("pan") or ""), person, phone=str(person.get("mobile") or ""),
                      address=(str(person.get("address") or ""),)),
        filing=writer.Filing(category=person.get("deductor_category") or None, filed_before=filed_before, previous_token=previous_token,
                             deductor_moved=deductor_moved, responsible_moved=responsible_moved, gstin=str(client.get("gstin") or "")),
        entity_type=client.get("entity_type"), today=today)
    return {"filename": out.filename, "text": out.text, "stops": out.stops, "notes": out.notes, "asks": out.asks, "challans": out.challans, "rows": out.rows,
            "form": statement["form"], "checked_as_far_as": writer.CHECKED_AS_FAR_AS}
