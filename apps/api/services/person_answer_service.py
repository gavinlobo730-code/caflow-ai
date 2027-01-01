"""The answer a firm gives a person who asks what is held about them (POST-A-954): find the records that are that person, let the firm say which are, and lay out the answer.

WHAT THE PRODUCT DOES AND WHAT THE FIRM DOES. The search offers records whose name, e-mail, telephone or PAN agrees with what was asked. Which of them are the person is the firm's
answer, because two people share a name and one person has two. Who the details were shared with is offered line by line with what a record shows, and a line no record can speak to
is the firm's to tick. The document is prepared for the firm to read and send: nothing is sent from here, and the request is closed by the firm in its own words.

WHO MAY. The register's own permission, and for each kind of record the permission its own screens ask (`person_record.Kind.may`): a caller kept from payroll is told that employees
were not looked at, and a document missing them says so. A caller who sees some clients sees the people of those clients. An employee's record read this way is logged as any other
read of one is (`personal_data_access`), before it is shown.
"""
from __future__ import annotations

from html import escape
from typing import Any, Callable, Optional, Sequence

from fastapi import HTTPException

from core import db_provider
from core.authz import effective_client_ids
from core.ist_clock import ist_today
from core.permissions import can_user
from domain.day_text import day_text
from domain.dpdp import person_record as record
from domain.dpdp import rights_notice
from domain.money_sentence import rupee_text
from services import data_rights_service, personal_data_access, tcs_service

#: How many records of one kind a search shows. More than this is a name to narrow, and the answer says so.
SHOWN = 25
_INDIVIDUALS = ("Individual", "Proprietorship", "HUF")

# Each table and column is written out where the query is, so the schema and firm-scope guards read them.
_ROWS: dict[str, Callable[[Any, str], Any]] = {
    "employee": lambda db, f: db_provider.privileged_for(db).table("payroll_employees").select("*").eq("firm_id", f),
    "client": lambda db, f: db.table("clients").select("*").eq("firm_id", f),
    "customer": lambda db, f: db.table("customers").select("*").eq("firm_id", f),
    "supplier": lambda db, f: db.table("vendors").select("*").eq("firm_id", f),
    "register": lambda db, f: db_provider.privileged_for(db).table("entities").select("*").eq("firm_id", f),
    "director": lambda db, f: db.table("mca_directors").select("*").eq("firm_id", f),
    "llp_partner": lambda db, f: db_provider.privileged_for(db).table("llp_partners").select("*").eq("firm_id", f),
    "signatory": lambda db, f: db.table("client_tds_signatories").select("*").eq("firm_id", f),
    "payee_of_a_statement": lambda db, f: db_provider.privileged_for(db).table("tds_challan_statement_payees").select("*").eq("firm_id", f),
    "enquiry": lambda db, f: db.table("leads").select("*").eq("firm_id", f),
    "portal_contact": lambda db, f: db.table("client_portal_users").select("*").eq("firm_id", f),
    "member": lambda db, f: db.table("users").select("*").eq("firm_id", f),
    "signature": lambda db, f: db.table("dsc_records").select("*").eq("firm_id", f),
}
_COUNTS: dict[tuple[str, str], Callable[[Any, str, str], Any]] = {
    # A salary slip carries no firm of its own: the employee was read under the firm before anything is counted.
    ("payroll_slips", "employee_id"): lambda db, _f, i: db_provider.privileged_for(db).table("payroll_slips").select("id", count="exact").eq("employee_id", i).limit(1),
    ("payroll_it_declarations", "employee_id"): lambda db, f, i: db_provider.privileged_for(db).table("payroll_it_declarations").select("id", count="exact").eq("firm_id", f).eq("employee_id", i).limit(1),
    ("employee_tax_certificates", "employee_id"): lambda db, f, i: db.table("employee_tax_certificates").select("id", count="exact").eq("firm_id", f).eq("employee_id", i).limit(1),
    ("attendance", "employee_id"): lambda db, f, i: db_provider.privileged_for(db).table("attendance").select("id", count="exact").eq("firm_id", f).eq("employee_id", i).limit(1),
    ("leave_balances", "employee_id"): lambda db, f, i: db_provider.privileged_for(db).table("leave_balances").select("id", count="exact").eq("firm_id", f).eq("employee_id", i).limit(1),
    ("payroll_loans", "employee_id"): lambda db, f, i: db_provider.privileged_for(db).table("payroll_loans").select("id", count="exact").eq("firm_id", f).eq("employee_id", i).limit(1),
    ("payroll_leave_requests", "employee_id"): lambda db, f, i: db_provider.privileged_for(db).table("payroll_leave_requests").select("id", count="exact").eq("firm_id", f).eq("employee_id", i).limit(1),
    ("payroll_leave_openings", "employee_id"): lambda db, f, i: db_provider.privileged_for(db).table("payroll_leave_openings").select("id", count="exact").eq("firm_id", f).eq("employee_id", i).limit(1),
    ("payroll_claims", "employee_id"): lambda db, f, i: db_provider.privileged_for(db).table("payroll_claims").select("id", count="exact").eq("firm_id", f).eq("employee_id", i).limit(1),
    ("payroll_flexible_plans", "employee_id"): lambda db, f, i: db_provider.privileged_for(db).table("payroll_flexible_plans").select("id", count="exact").eq("firm_id", f).eq("employee_id", i).limit(1),
    ("payroll_perquisites", "employee_id"): lambda db, f, i: db_provider.privileged_for(db).table("payroll_perquisites").select("id", count="exact").eq("firm_id", f).eq("employee_id", i).limit(1),
    ("payroll_other_employer_salary", "employee_id"): lambda db, f, i: db_provider.privileged_for(db).table("payroll_other_employer_salary").select("id", count="exact").eq("firm_id", f).eq("employee_id", i).limit(1),
    ("payroll_salary_revisions", "employee_id"): lambda db, f, i: db_provider.privileged_for(db).table("payroll_salary_revisions").select("id", count="exact").eq("firm_id", f).eq("employee_id", i).limit(1),
    ("payroll_settlements", "employee_id"): lambda db, f, i: db_provider.privileged_for(db).table("payroll_settlements").select("id", count="exact").eq("firm_id", f).eq("employee_id", i).limit(1),
    ("payroll_one_time_earnings", "employee_id"): lambda db, f, i: db_provider.privileged_for(db).table("payroll_one_time_earnings").select("id", count="exact").eq("firm_id", f).eq("employee_id", i).limit(1),
    ("client_sales_invoices", "client_id"): lambda db, f, i: db.table("client_sales_invoices").select("id", count="exact").eq("firm_id", f).eq("client_id", i).limit(1),
    ("purchase_bills", "client_id"): lambda db, f, i: db.table("purchase_bills").select("id", count="exact").eq("firm_id", f).eq("client_id", i).limit(1),
    ("journal_entries", "client_id"): lambda db, f, i: db.table("journal_entries").select("id", count="exact").eq("firm_id", f).eq("client_id", i).limit(1),
    ("bank_transactions", "client_id"): lambda db, f, i: db_provider.privileged_for(db).table("bank_transactions").select("id", count="exact").eq("firm_id", f).eq("client_id", i).limit(1),
    ("itr_filings", "client_id"): lambda db, f, i: db.table("itr_filings").select("id", count="exact").eq("firm_id", f).eq("client_id", i).limit(1),
    ("client_documents", "client_id"): lambda db, f, i: db_provider.privileged_for(db).table("client_documents").select("id", count="exact").eq("firm_id", f).eq("client_id", i).limit(1),
    ("engagements", "client_id"): lambda db, f, i: db.table("engagements").select("id", count="exact").eq("firm_id", f).eq("client_id", i).limit(1),
    ("client_sales_invoices", "customer_id"): lambda db, f, i: db.table("client_sales_invoices").select("id", count="exact").eq("firm_id", f).eq("customer_id", i).limit(1),
    ("receipts", "customer_id"): lambda db, f, i: db.table("receipts").select("id", count="exact").eq("firm_id", f).eq("customer_id", i).limit(1),
    ("credit_notes", "customer_id"): lambda db, f, i: db.table("credit_notes").select("id", count="exact").eq("firm_id", f).eq("customer_id", i).limit(1),
    ("sales_debit_notes", "customer_id"): lambda db, f, i: db.table("sales_debit_notes").select("id", count="exact").eq("firm_id", f).eq("customer_id", i).limit(1),
    ("sales_orders", "customer_id"): lambda db, f, i: db.table("sales_orders").select("id", count="exact").eq("firm_id", f).eq("customer_id", i).limit(1),
    ("sales_quotations", "customer_id"): lambda db, f, i: db.table("sales_quotations").select("id", count="exact").eq("firm_id", f).eq("customer_id", i).limit(1),
    ("delivery_challans", "customer_id"): lambda db, f, i: db.table("delivery_challans").select("id", count="exact").eq("firm_id", f).eq("customer_id", i).limit(1),
    ("post_dated_cheques", "customer_id"): lambda db, f, i: db.table("post_dated_cheques").select("id", count="exact").eq("firm_id", f).eq("customer_id", i).limit(1),
    ("customer_statement_deliveries", "customer_id"): lambda db, f, i: db.table("customer_statement_deliveries").select("id", count="exact").eq("firm_id", f).eq("customer_id", i).limit(1),
    ("purchase_bills", "vendor_id"): lambda db, f, i: db.table("purchase_bills").select("id", count="exact").eq("firm_id", f).eq("vendor_id", i).limit(1),
    ("purchase_payments", "vendor_id"): lambda db, f, i: db.table("purchase_payments").select("id", count="exact").eq("firm_id", f).eq("vendor_id", i).limit(1),
    ("tds_deductions", "vendor_id"): lambda db, f, i: db.table("tds_deductions").select("id", count="exact").eq("firm_id", f).eq("vendor_id", i).limit(1),
    ("no_deduction_declarations", "vendor_id"): lambda db, f, i: db.table("no_deduction_declarations").select("id", count="exact").eq("firm_id", f).eq("vendor_id", i).limit(1),
    ("tds_lower_deduction_certificates", "vendor_id"): lambda db, f, i: db.table("tds_lower_deduction_certificates").select("id", count="exact").eq("firm_id", f).eq("vendor_id", i).limit(1),
    ("purchase_orders", "vendor_id"): lambda db, f, i: db.table("purchase_orders").select("id", count="exact").eq("firm_id", f).eq("vendor_id", i).limit(1),
    ("goods_receipt_notes", "vendor_id"): lambda db, f, i: db.table("goods_receipt_notes").select("id", count="exact").eq("firm_id", f).eq("vendor_id", i).limit(1),
    ("delivery_challans", "vendor_id"): lambda db, f, i: db.table("delivery_challans").select("id", count="exact").eq("firm_id", f).eq("vendor_id", i).limit(1),
    ("post_dated_cheques", "vendor_id"): lambda db, f, i: db.table("post_dated_cheques").select("id", count="exact").eq("firm_id", f).eq("vendor_id", i).limit(1),
    ("gst_tds_credits", "customer_id"): lambda db, f, i: db_provider.privileged_for(db).table("gst_tds_credits").select("id", count="exact").eq("firm_id", f).eq("customer_id", i).limit(1),
    ("party_refunds", "customer_id"): lambda db, f, i: db_provider.privileged_for(db).table("party_refunds").select("id", count="exact").eq("firm_id", f).eq("customer_id", i).limit(1),
    ("party_refunds", "vendor_id"): lambda db, f, i: db_provider.privileged_for(db).table("party_refunds").select("id", count="exact").eq("firm_id", f).eq("vendor_id", i).limit(1),
    ("gst_tds_deductions", "vendor_id"): lambda db, f, i: db_provider.privileged_for(db).table("gst_tds_deductions").select("id", count="exact").eq("firm_id", f).eq("vendor_id", i).limit(1),
    ("entity_client_links", "entity_id"): lambda db, f, i: db_provider.privileged_for(db).table("entity_client_links").select("id", count="exact").eq("firm_id", f).eq("entity_id", i).limit(1),
    ("entity_roles", "entity_id"): lambda db, f, i: db_provider.privileged_for(db).table("entity_roles").select("id", count="exact").eq("firm_id", f).eq("entity_id", i).limit(1),
    ("related_party_loans", "entity_id"): lambda db, f, i: db_provider.privileged_for(db).table("related_party_loans").select("id", count="exact").eq("firm_id", f).eq("entity_id", i).limit(1),
    ("proposals", "lead_id"): lambda db, f, i: db.table("proposals").select("id", count="exact").eq("firm_id", f).eq("lead_id", i).limit(1),
    ("engagements", "lead_id"): lambda db, f, i: db.table("engagements").select("id", count="exact").eq("firm_id", f).eq("lead_id", i).limit(1),
    ("time_entries", "user_id"): lambda db, f, i: db.table("time_entries").select("id", count="exact").eq("firm_id", f).eq("user_id", i).limit(1),
    ("login_sessions", "user_id"): lambda db, f, i: db.table("login_sessions").select("id", count="exact").eq("firm_id", f).eq("user_id", i).limit(1),
}


# ── finding the records ──────────────────────────────────────────────────────

def _needs(asked: dict[str, Optional[str]]) -> dict[str, str]:
    given = {k: " ".join(str(v or "").split()) for k, v in asked.items()}
    digits = "".join(c for c in given.get("phone", "") if c.isdigit())
    out = {"name": given.get("name", ""), "email": given.get("email", "").lower(), "phone": digits[-10:], "pan": given.get("pan", "").upper()}
    if out["name"] and len(out["name"]) < 3:
        raise HTTPException(status_code=422, detail="Give at least three letters of the name.")
    if out["phone"] and len(out["phone"]) < 6:
        raise HTTPException(status_code=422, detail="Give at least six digits of the telephone number.")
    if not any(out.values()):
        raise HTTPException(status_code=422, detail="Give a name, an e-mail address, a telephone number or a PAN to look for.")
    return out


def _like(text: str) -> str:
    """The text to be found anywhere in a column, with the pattern's own signs taken as the characters they are."""
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _matching(db: Any, firm_id: str, kind: record.Kind, needs: dict[str, str], allowed: Optional[set[str]]) -> tuple[list[dict], bool]:
    """The records of one kind that agree with any of what was given, each with what agreed, and whether there were more than are shown. A telephone number agrees by its digits
    in their order, because one is typed with spaces, dashes and a country code or without."""
    found: dict[str, dict] = {}
    more = False
    tries = ([("name", c, _like(needs["name"])) for c in kind.names if needs["name"]] + [("e-mail", c, needs["email"].replace("_", "\\_").replace("%", "\\%")) for c in kind.emails if needs["email"]]
             + [("telephone", c, f"%{'%'.join(needs['phone'])}%") for c in kind.phones if needs["phone"]] + [("PAN", c, needs["pan"]) for c in kind.pans if needs["pan"]])
    if allowed is not None and _names_a_client(kind) and not allowed:
        return [], False
    for what, column, value in tries:
        q = _ROWS[kind.key](db, firm_id).ilike(column, value)
        if kind.only_individuals:
            q = q.in_("entity_type", list(_INDIVIDUALS))
        if allowed is not None and _names_a_client(kind):
            q = q.in_("id" if kind.key == "client" else "client_id", sorted(allowed))
        rows = q.order("id").limit(SHOWN + 1).execute().data or []
        more = more or len(rows) > SHOWN
        for r in rows[:SHOWN]:
            hit = found.setdefault(str(r["id"]), {"row": r, "on": []})
            if what not in hit["on"]:
                hit["on"].append(what)
    ordered = sorted(found.values(), key=lambda h: (-len(h["on"]), str(h["row"].get(kind.names[0]) or "").lower(), str(h["row"]["id"])))
    return ordered[:SHOWN], more or len(ordered) > SHOWN


def _names_a_client(kind: record.Kind) -> bool:
    return bool(kind.of_client) or kind.only_individuals


def _client_names(db: Any, firm_id: str, ids: Sequence[str]) -> dict[str, str]:
    if not ids:
        return {}
    rows = db.table("clients").select("id, client_name").eq("firm_id", firm_id).in_("id", sorted(set(ids))).execute().data or []
    return {str(r["id"]): r["client_name"] for r in rows}


def _split_kinds(current_user: dict) -> tuple[list[record.Kind], list[str]]:
    mine = [k for k in record.KINDS if can_user(current_user, *k.may)]
    return mine, [k.label for k in record.KINDS if k not in mine]


def people(current_user: dict, asked: dict[str, Optional[str]], *, route: str) -> dict:
    """The records that may be the person asked about, for the firm to say which are."""
    needs = _needs(asked)
    mine, not_looked = _split_kinds(current_user)
    db = db_provider.service_db()
    allowed = effective_client_ids(current_user)
    out: list[dict] = []
    more: list[str] = []
    for kind in (mine):
        hits, cut = _matching(db_provider.privileged_for(db), current_user["firm_id"], kind, needs, allowed)
        more += [kind.label] if cut else []
        out += [{"kind": kind.key, "kind_label": kind.label, "id": str(h["row"]["id"]), "name": _name(kind, h["row"]), "client_id": h["row"].get("client_id") if kind.of_client else None,
                 "matched_on": h["on"], "shows": _hint(kind, h["row"])} for h in hits]
    names = _client_names(db_provider.privileged_for(db), current_user["firm_id"], [str(o["client_id"]) for o in out if o["client_id"]])
    for o in out:
        o["client_name"] = names.get(str(o["client_id"])) if o["client_id"] else None
    _log_employees(current_user, [o for o in out if o["kind"] == "employee"], route)
    return {"people": out, "more_of": more, "not_looked_at": not_looked, "not_searched": record.NOT_SEARCHED,
            "narrowed": None if allowed is None else "Only the clients assigned to you were looked in."}


def _name(kind: record.Kind, row: dict) -> str:
    return next((str(row[c]) for c in kind.names if row.get(c)), "No name recorded")


def _hint(kind: record.Kind, row: dict) -> str:
    """Enough to tell two people of one name apart: the e-mail, the telephone and the PAN, the PAN by its last four."""
    bits = [str(row[c]) for c in (*kind.emails, *kind.phones) if row.get(c)] + [f"PAN {record.masked(row[c])}" for c in kind.pans if row.get(c)]
    return " · ".join(dict.fromkeys(bits))


def _log_employees(current_user: dict, employees: list[dict], route: str) -> None:
    personal_data_access.record_for_clients(current_user, [e["client_id"] for e in employees], kind="payroll", what="looked for a person who asked about their data", route=route,
                                            record_type="payroll_employee")


# ── the answer ──────────────────────────────────────────────────────────────

def _shown(held: record.Held, value: Any) -> Optional[str]:
    if value in (None, "", False) and held.how != record.YES_NO or value is None:
        return None
    if held.how == record.MASKED:
        return record.masked(str(value))
    if held.how == record.DAY:
        return day_text(str(value)[:10])
    if held.how == record.RUPEES:
        return rupee_text(int(value)) if int(value) else None
    if held.how == record.YES_NO:
        return "Yes" if value else "No"
    return str(value)


def _read(current_user: dict, chosen: Sequence[dict]) -> list[tuple[record.Kind, dict]]:
    """The records the firm ticked. One that is not the firm's, or of a client or a kind the caller may not see, answers as one that is not there."""
    db = db_provider.privileged_for(db_provider.service_db())
    allowed = effective_client_ids(current_user)
    out = []
    for c in chosen:
        kind = record.BY_KEY.get(str(c.get("kind")))
        rows = (_ROWS[kind.key](db, current_user["firm_id"]).eq("id", str(c.get("id"))).limit(1).execute().data or []) if kind and can_user(current_user, *kind.may) else []
        row = rows[0] if rows else None
        client = None if row is None or kind is None else row["id"] if kind.key == "client" else row.get("client_id")
        if row is None or kind is None or (allowed is not None and _names_a_client(kind) and str(client) not in allowed) or (kind.only_individuals and row.get("entity_type") not in _INDIVIDUALS):
            raise HTTPException(status_code=404, detail="One of those records was not found. Search again.")
        out.append((kind, row))
    return out


def _count(q: Any) -> int:
    res = q.execute()
    return int(res.count if getattr(res, "count", None) is not None else len(res.data or []))


def _filed(n: int, one: str, many: str) -> Optional[str]:
    return None if not n else f"{n} {one if n == 1 else many}"


def _seen(db: Any, firm_id: str, kind: record.Kind, row: dict, counts: dict[str, int], seen: str) -> Optional[str]:
    """What a record shows of a sharing, in words, or None. The client is the one whose books the person is in."""
    client = str(row["id"] if kind.key == "client" else row.get("client_id") or "")
    if seen == "always":
        return "True of every record kept here."
    if seen == "mailed":
        sent = kind.key == "member" or bool(row.get("portal_invited_at") or row.get("invited_at") or row.get("payslip_email_enabled")) or counts.get("customer_statement_deliveries", 0) > 0
        return "The product has e-mailed them." if sent else None
    if seen == "pf_return" and row.get("uan"):
        return _filed(_count(db_provider.privileged_for(db).table("epfo_ecr_filings").select("id", count="exact").eq("firm_id", firm_id).eq("client_id", client).is_("deleted_at", "null").limit(1)),
                      "monthly provident fund return of this employer is recorded as sent.", "monthly provident fund returns of this employer are recorded as sent.")
    if seen in ("salary_statement", "deduction_statement", "collection_statement", "any_statement"):
        if seen == "deduction_statement" and not counts.get("tds_deductions"):
            return None
        if seen == "collection_statement" and not tcs_service.was_collected_from(db, firm_id, client, str(row["id"])):
            return None
        q = db.table("tds_returns").select("id", count="exact").eq("firm_id", firm_id).eq("client_id", client).in_("status", ["filed", "revised"])
        forms = {"salary_statement": ["24Q"], "deduction_statement": ["26Q", "27Q"], "collection_statement": [tcs_service.RETURN_TYPE]}.get(seen)
        return _filed(_count((q.in_("return_type", forms) if forms else q).limit(1)), "quarterly statement of this client is recorded as filed.",
                      "quarterly statements of this client are recorded as filed.")
    if seen == "gst_deduction_return" and counts.get("gst_tds_deductions"):
        return _filed(_count(db_provider.privileged_for(db).table("gst_tds_returns").select("id", count="exact").eq("firm_id", firm_id).eq("client_id", client).limit(1)),
                      "GSTR-7 of this client is recorded as filed.", "GSTR-7 returns of this client are recorded as filed.")
    if seen == "return_of_income":
        return _filed(_count(db.table("itr_filings").select("id", count="exact").eq("firm_id", firm_id).eq("client_id", client).not_.is_("acknowledgement_number", "null").limit(1)),
                      "return is recorded as filed.", "returns are recorded as filed.")
    if seen in ("gst_return", "gst_return_naming_them"):
        if seen == "gst_return_naming_them" and not row.get("gstin"):
            return None
        q = db.table("filings").select("id", count="exact").eq("firm_id", firm_id).eq("client_id", client)
        return _filed(_count((q.ilike("filing_type", "GSTR%1%") if seen == "gst_return_naming_them" else q.ilike("filing_type", "%GST%")).limit(1)), "GST return is recorded as filed.",
                      "GST returns are recorded as filed.")
    if seen == "mca_filing":
        return _filed(_count(db.table("mca_filings").select("id", count="exact").eq("firm_id", firm_id).eq("client_id", client).eq("status", "filed").limit(1)),
                      "company form is recorded as filed.", "company forms are recorded as filed.")
    return None


def build(current_user: dict, request: dict, chosen: Sequence[dict], *, route: str) -> dict:
    """The answer to one request over the records the firm ticked, with who each was shared with offered for the firm to say."""
    db, firm_id = db_provider.privileged_for(db_provider.service_db()), current_user["firm_id"]
    read = _read(current_user, chosen)
    names = _client_names(db, firm_id, [str(r["client_id"]) for k, r in read if k.of_client and r.get("client_id")])
    _log_employees(current_user, [r for k, r in read if k.key == "employee"], route)
    records: list = []
    shared: dict = {}
    for kind, row in read:
        counts = {r.table: _count(_COUNTS[(r.table, r.column)](db, firm_id, str(row["id"]))) for r in kind.related}
        client = names.get(str(row.get("client_id"))) if kind.of_client else None
        records.append({"kind": kind.key, "id": str(row["id"]), "title": f"In the records of {client}, {kind.of_client}" if client else kind.label, "client_name": client,
                        "held": [{"label": h.label, "value": v} for h in kind.held if (v := _shown(h, row.get(h.column))) is not None],
                        "also": [f"{counts[r.table]} {r.says}" for r in kind.related if counts[r.table]], "doing": kind.doing})
        for s in (*record.EVERY_RECORD, *kind.shared):
            who = s.who.format(client=client or "The client") if "{client}" in s.who else s.who
            evidence = _seen(db, firm_id, kind, row, counts, s.seen) if s.seen else None
            line = shared.setdefault((s.key, who), {"key": f"{s.key}:{len(shared)}", "who": who, "what": s.what, "evidence": evidence, "ticked": bool(evidence)})
            if evidence and not line["ticked"]:
                line.update(evidence=evidence, ticked=True)
            if s.what not in line["what"]:
                line["what"] += f"; {s.what[:1].lower()}{s.what[1:]}"
    notice = data_rights_service.read_notice(firm_id) or {}
    return {"request": {"id": request["id"], "name": request["requester_name"], "contact": request.get("requester_contact"), "received_on": str(request["received_on"])[:10]},
            "records": records, "shared": list(shared.values()), "contact": notice.get("questions_contact"),
            "gaps": ([] if notice.get("questions_contact") else ["The firm has published no contact who answers questions about a person's data. " + rights_notice.RULE_9_IN_EVERY_RESPONSE
                                                                 + " Fill it in at the top of this page and prepare the answer again."])
            + ([rights_notice.EMPLOYEE_FIDUCIARY_OPEN] if any(k.key == "employee" for k, _ in read) else []),
            "not_looked_at": _split_kinds(current_user)[1], "not_searched": record.NOT_SEARCHED}


# ── the document ─────────────────────────────────────────────────────────────

def letter_html(firm_name: str, answer: dict, shared: Sequence[dict]) -> str:
    """The answer as a letter: what is held, what is done with it, who it was shared with and whom to ask. `shared` is only what the firm said yes to.

    It says nothing of how long a record is kept: the section does not ask, and which law keeps it turns on what the client is (the Companies Act keeps a company's books and not a
    partnership's), which this letter would be guessing at."""
    e = escape
    out = [f"<h2>What {e(firm_name)} holds about you</h2>", f"<p>{e(day_text(ist_today().isoformat()))}</p>", f"<p>To {e(answer['request']['name'])}</p>",
           f"<p>You asked on {e(day_text(answer['request']['received_on']))} what personal data we hold about you, what we do with it and who it has been shared with. This is our answer. "
           "Numbers that identify you are shown by their last four characters.</p>"]
    for r in answer["records"]:
        out.append(f"<h3>{e(r['title'])}</h3>")
        out.append("<ul>" + "".join(f"<li>{e(h['label'])}: {e(h['value'])}</li>" for h in r["held"]) + "</ul>")
        if r["also"]:
            out.append(f"<p>Also held with it: {e(', '.join(r['also']))}.</p>")
        out.append(f"<p>What it is used for: {e(r['doing'])}</p>")
    out.append("<h3>Who it has been shared with</h3>")
    out.append("<ul>" + "".join(f"<li>{e(s['who'])}: {e(s['what'])}.</li>" for s in shared) + "</ul>" if shared else "<p>It has been shared with nobody.</p>")
    out.append("<h3>If something is wrong or missing</h3>")
    out.append("<p>Tell us and we will correct or complete it. You may also ask us to erase what no law asks us to keep.</p>")
    out.append(f"<p>Questions about your data: {e(answer['contact'])}</p>" if answer.get("contact") else "")
    out.append(f"<p>For {e(firm_name)}</p>")
    return "".join(out)


def letter(current_user: dict, request: dict, chosen: Sequence[dict], ticked: Sequence[str], others: Sequence[dict], *, route: str) -> tuple[bytes, str]:
    from services.engagement_pdf_service import render_letter_pdf

    answer = build(current_user, request, chosen, route=route)
    known = {s["key"] for s in answer["shared"]}
    if set(ticked) - known:
        raise HTTPException(status_code=422, detail="The list of who it was shared with has changed. Prepare the answer again.")
    shared = [s for s in answer["shared"] if s["key"] in set(ticked)] + [{"who": o["who"], "what": o["what"]} for o in others]
    db = db_provider.privileged_for(db_provider.service_db())
    firm = (db.table("firms").select("id, name").eq("id", current_user["firm_id"]).limit(1).execute().data or [{}])[0]
    return render_letter_pdf(letter_html(firm.get("name") or "This firm", answer, shared)), f"answer-to-a-data-request-{ist_today().isoformat()}.pdf"
