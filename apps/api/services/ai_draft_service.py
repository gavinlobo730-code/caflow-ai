"""
What a plain sentence asked for, laid out for a person to check and save (POST-B-087). `domain/ai/draft_request` reads the sentence; this finds the client's own customer, item and overdue invoices, and works the
tax out by the invoice's own rules.

IT SAVES NOTHING AND POSTS NOTHING. There is no write in this module and a test holds that. The person presses Save and the browser sends what is shown to the SAME route the invoice form, the Tasks screen and the
Remind button use, one document for one press; that route makes a draft, asks every rule again and records who saved it. Issuing an invoice stays a step of its own.

NOTHING HERE GOES TO THE AI. The customer list, the catalogue and the invoices are matched on the server, after the reply has come back. A name that fits more than one customer is shown as a choice and never picked.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Callable, Optional

from pydantic import ValidationError

from core.authz import member_reaches_client
from core.brand import PRODUCT_NAME
from core.permission_words import refused_sentence
from core.search_text import typed
from domain.ai.draft_request import Asked, AskedLine
from domain.day_text import day_text
from domain.gst import inter_state, place_of_supply
from domain.money_sentence import rupee_text
from domain.money_text import percent_text
from domain.sales import inclusive_price
from domain.spreadsheet_cells import fold_name
from models.invoices import SalesInvoiceIn
from repositories.user_repository import user_repo
from services import collections_service, sales_cycle_service, sales_numbering_service, tax_heads_service
from services.email_service import payment_reminder_words

#: What each kind needs of the person, which is what the route that saves it asks.
NEEDS = {"invoice": ("accounting", "write"), "reminder": ("invoice", "write"), "task": ("task", "write")}
CHOICES = 25
#: Words that name nothing: a customer called "The Traders" is found by "traders".
_COMMON = {"the", "and", "of", "for", "pvt", "ltd", "private", "limited", "llp", "co", "company", "ms", "mr", "mrs", "new", "to", "in", "a", "an", "services", "service", "charges", "fee", "fees"}
NOTHING_SAVED = "Nothing is saved until you press the button."


@dataclass(frozen=True)
class Prepared:
    """What the chat says, and the card under it (None where there is nothing to press)."""
    says: str
    card: Optional[dict]


def prepare(asked: Asked, *, db: Any, current_user: dict, client_id: str, today: date, may: Callable[[str, str], bool]) -> Prepared:
    """The card for what was asked. The caller has asserted the client."""
    resource, action = NEEDS[asked.kind]
    if not may(resource, action):
        return Prepared(refused_sentence(resource, action), None)
    return {"invoice": _an_invoice, "reminder": _a_reminder, "task": _a_task}[asked.kind](asked, db, current_user, client_id, today)


# ── a sales invoice ──────────────────────────────────────────────────────────

def _an_invoice(asked: Asked, db: Any, current_user: dict, client_id: str, today: date) -> Prepared:
    firm_id = current_user["firm_id"]
    customers = _customers_called(db, firm_id, client_id, asked.party)
    customer_id = _the_one(customers, asked.party)
    day = asked.day or today
    lines, notes = [], list(asked.unread)
    for line in asked.lines or (AskedLine(what="", quantity=Decimal(1), amount_paise=None, for_one=True, includes_gst=None, gst_percent=None),):
        items = _items_called(db, firm_id, client_id, line.what)
        item = _the_one(items, line.what) or (items[0]["id"] if len(items) == 1 else None)
        lines.append({"what": line.what, "service_catalogue_id": item, "item_name": next((i["name"] for i in items if i["id"] == item), None), "quantity": str(line.quantity), "amount_paise": line.amount_paise,
                      "for_one": line.for_one, "includes_gst": line.includes_gst, "gst_percent_said": str(line.gst_percent) if line.gst_percent is not None else None})
    if asked.party and not customers:
        notes.append(f"No customer of this client is called anything like “{asked.party}”. Choose one below, or add them under Sales, Customers.")
    elif not asked.party:
        notes.append("You did not say who the invoice is for. Choose the customer below.")
    wanted = {"customer_id": customer_id, "invoice_date": day.isoformat(), "due_date": asked.due.isoformat() if asked.due else None, "invoice_no": asked.number or None, "lines": lines}
    card = {"kind": "invoice", "party_said": asked.party, "customers": [{"id": c["id"], "name": c["name"], "gstin": c.get("gstin")} for c in customers], "notes": notes, **invoice_figures(db, firm_id, client_id, wanted)}
    return Prepared(f"Here is the invoice as {PRODUCT_NAME} read it. Check it, change what is wrong and save it as a draft. {NOTHING_SAVED}", card)


def _not_said_of_an_amount(n: int, amount_paise: int, quantity: Decimal, *, for_one: Optional[bool], includes_gst: Optional[bool], gst_rate_bps: int) -> list[str]:
    """What an amount leaves open, a sentence each: no rate is worked out until it is said (POST-A-998). One unit has one price, and a line at 0% has no GST to be inside it."""
    out = []
    if includes_gst is None and gst_rate_bps:
        out.append(f"Line {n}: say whether {rupee_text(amount_paise)} is before GST or has GST in it.")
    if for_one is None and quantity != 1:
        out.append(f"Line {n}: say whether {rupee_text(amount_paise)} is the price of one or of all {quantity.normalize():f}.")
    return out


def invoice_figures(db: Any, firm_id: str, client_id: str, wanted: dict) -> dict:
    """The invoice as it would be saved, worked out by the invoice's own rules, with what is missing or wrong in `open`, and `save`: the body for the invoice route, None while anything is open.

    The same answer for the first reading and for every change the person makes on the card, so what is added up on the screen is always the server's."""
    open_: list[str] = []
    said: list[str] = []
    customer = _customer(db, firm_id, client_id, wanted.get("customer_id"))
    if customer is None:
        open_.append("Choose the customer.")
    elif customer.get("is_active") is False:
        open_.append(f"{customer['name']} is marked inactive, so no invoice can be raised on them. Make them active under Sales, Customers.")
    client = (db.table("clients").select("gstin, state_code").eq("id", client_id).eq("firm_id", firm_id).limit(1).execute().data or [{}])[0]
    supplier_state = place_of_supply.supplier_state_code(client)
    place, _source = place_of_supply.recipient_place_of_supply(stated=None, customer=customer, supplier_state=supplier_state)
    # An ordinary taxable sale: an export or a supply to an SEZ is made on the invoice form, where its papers are asked for.
    inter, why = inter_state.is_inter_state(gst_treatment=None, supplier_state_code=supplier_state, place_of_supply=place)
    lines = [_a_line(db, firm_id, client_id, n, line, open_, said) for n, line in enumerate(wanted.get("lines") or [], start=1)]
    if not lines:
        open_.append("Add what is being billed.")
    ready = [ln for ln in lines if ln["rate_paise"] is not None]
    if inter is None and customer and tax_heads_service.bears_tax(ready):
        open_.append(why)
    priced, totals = sales_cycle_service.compute_lines([_for_the_rule(ln) for ln in ready], is_inter_state=bool(inter))
    for line, worked in zip(ready, priced, strict=True):
        line.update(taxable_paise=worked["taxable_amount_paise"], tax_paise=worked["cgst_paise"] + worked["sgst_paise"] + worked["igst_paise"])
    number, gap = _the_number(db, firm_id, client_id, wanted)
    if not number:
        open_.append(gap or "Type the invoice number.")
    answer = {"customer_id": wanted.get("customer_id") if customer else None, "customer_name": customer["name"] if customer else None, "invoice_no": number, "invoice_date": wanted["invoice_date"], "due_date": wanted.get("due_date"),
              "lines": lines, "totals": {**totals, "inter_state": inter, "why": why if customer else None}, "said": said, "open": open_, "save": None}
    if not open_:
        answer["save"], problem = _the_body(client_id, answer)
        if problem:
            answer["open"] = [problem]
    return answer


def _a_line(db: Any, firm_id: str, client_id: str, n: int, line: dict, open_: list[str], said: list[str]) -> dict:
    item = _item(db, firm_id, client_id, line.get("service_catalogue_id"))
    out = {**{k: line.get(k) for k in ("what", "quantity", "amount_paise", "for_one", "includes_gst", "gst_percent_said")}, "service_catalogue_id": item["id"] if item else None, "item_name": item["name"] if item else None,
           "description": None, "hsn_sac": None, "unit": None, "gst_rate_bps": None, "is_service": None, "rate_paise": None, "taxable_paise": None, "tax_paise": None}
    if item is None:
        open_.append(f"Choose the product or service for line {n}. Its GST rate and code come from there.")
        return out
    if item.get("gst_rate_bps") is None:
        open_.append(f"{item['name']} has no GST rate in the catalogue. Record it there, 0 where the supply bears none.")
        return out
    bps = int(item["gst_rate_bps"])
    out.update(description=line.get("what") or item.get("description") or item["name"], hsn_sac=item.get("hsn_sac"), unit=item.get("unit"), gst_rate_bps=bps, is_service=item.get("kind") == "service" if item.get("kind") else None)
    if line.get("gst_percent_said") and Decimal(line["gst_percent_said"]) * 100 != bps:
        said.append(f"You said GST of {line['gst_percent_said']}%. {item['name']} is at {percent_text(bps)} in the catalogue, and that is what is charged here.")
    if line.get("amount_paise") is None:
        if not item.get("default_rate_paise"):
            open_.append(f"Type the amount for line {n}.")
            return out
        said.append(f"You gave no amount for {item['name']}, so its price in the catalogue is shown.")
        out["rate_paise"] = int(item["default_rate_paise"])
        return out
    amount, quantity = int(line["amount_paise"]), Decimal(str(line["quantity"]))
    asked = _not_said_of_an_amount(n, amount, quantity, for_one=line.get("for_one"), includes_gst=line.get("includes_gst"), gst_rate_bps=bps)
    if asked:
        open_ += asked
        return out
    out["rate_paise"], problem = _rate_before_gst(amount, quantity, for_one=line.get("for_one") is not False or quantity == 1, includes_gst=line.get("includes_gst") is True, gst_rate_bps=bps, said=said)
    if problem:
        open_.append(f"Line {n}: {problem}")
    return out


def _rate_before_gst(amount_paise: int, quantity: Decimal, *, for_one: bool, includes_gst: bool, gst_rate_bps: int, said: list[str]) -> tuple[Optional[int], Optional[str]]:
    """The rate the invoice line carries, which is the price of one before GST; or a sentence saying why there is none."""
    if includes_gst:
        try:
            worked = inclusive_price.rate_for_inclusive(inclusive_paise=amount_paise, basis="unit" if for_one else "line", quantity=quantity, gst_rate_bps=gst_rate_bps)
        except inclusive_price.CannotWorkBack as why:
            return None, str(why)
        sentence = worked.as_dict().get("sentence")
        if sentence:
            said.append(sentence)
        return worked.as_dict()["rate_paise"], None
    if for_one:
        return amount_paise, None
    rate = Decimal(amount_paise) / quantity
    if rate != int(rate):
        return None, f"{rupee_text(amount_paise)} does not divide into {quantity.normalize():f} equal prices to the paisa. Type the price of one."
    return int(rate), None


def _for_the_rule(line: dict) -> dict:
    return {"description": line["description"], "hsn_sac": line["hsn_sac"], "quantity": line["quantity"], "unit": line["unit"], "rate_paise": line["rate_paise"], "gst_rate_percent": line["gst_rate_bps"] / 100,
            "service_catalogue_id": line["service_catalogue_id"]}


def _the_number(db: Any, firm_id: str, client_id: str, wanted: dict) -> tuple[Optional[str], Optional[str]]:
    if (wanted.get("invoice_no") or "").strip():
        return wanted["invoice_no"].strip(), None
    answer = sales_numbering_service.suggest(db, firm_id, client_id, invoice_date=wanted["invoice_date"])
    return answer["suggested_number"], answer.get("gap")


def _the_body(client_id: str, card: dict) -> tuple[Optional[dict], Optional[str]]:
    """The body the invoice route takes, asked of that route's own model here, so the button is offered only for one it accepts."""
    body = {"client_id": client_id, "customer_id": card["customer_id"], "invoice_no": card["invoice_no"], "invoice_date": card["invoice_date"], "due_date": card["due_date"],
            "lines": [{**_for_the_rule(line), "quantity": float(line["quantity"]), "is_service": line["is_service"]} for line in card["lines"]]}
    try:
        SalesInvoiceIn(**body)
    except ValidationError as why:
        first = why.errors()[0]
        return None, re.sub(r"^Value error, ", "", str(first["msg"]))
    return body, None


# ── a payment reminder ───────────────────────────────────────────────────────

def _a_reminder(asked: Asked, db: Any, current_user: dict, client_id: str, today: date) -> Prepared:
    firm_id = current_user["firm_id"]
    customers = _customers_called(db, firm_id, client_id, asked.party)
    chosen = _the_one(customers, asked.party)
    if not customers or (chosen is None and len(customers) > 1):
        names = ", ".join(c["name"] for c in customers[:8])
        return Prepared((f"“{asked.party}” could be {names}. Say which one." if customers else
                         f"No customer of this client is called anything like “{asked.party}”, so no reminder was prepared." if asked.party else
                         "Say which customer to remind, for example: remind Acme Traders to pay."), None)
    customer = next(c for c in customers if c["id"] == (chosen or customers[0]["id"]))
    overdue = _overdue(db, firm_id, client_id, customer["id"], asked.number, today)
    if not overdue:
        which = f" numbered {asked.number}" if asked.number else ""
        return Prepared(f"{customer['name']} has no overdue invoice{which}, so there is nothing to remind them of. A reminder goes only for an invoice past its due date.", None)
    if not customer.get("email"):
        return Prepared(f"{customer['name']} has no email address on record, so a reminder cannot be sent. Add it under Sales, Customers.", None)
    supplier = collections_service.client_name_on_mails(db, firm_id, client_id)
    invoices = []
    for inv, state in overdue:
        number = int(inv.get("reminder_count") or 0) + 1
        subject, opening = payment_reminder_words(invoice_no=inv["invoice_no"], firm_name=supplier, reminder_number=number)
        invoices.append({"id": inv["id"], "invoice_no": inv["invoice_no"], "due_date": inv.get("due_date"), "days_overdue": state["days_overdue"], "outstanding_paise": state["outstanding_paise"], "reminder_number": number,
                         "last_reminded_at": inv.get("last_reminded_at"), "subject": subject, "opening": opening})
    card = {"kind": "reminder", "customer_name": customer["name"], "customer_email": customer["email"], "from_name": supplier, "invoices": invoices, "notes": list(asked.unread)}
    return Prepared(f"{customer['name']} has {len(invoices)} overdue invoice{'s' if len(invoices) != 1 else ''}. Each reminder goes when you press Send beside it, and not before.", card)


def _overdue(db: Any, firm_id: str, client_id: str, customer_id: str, number: str, today: date) -> list[tuple[dict, dict]]:
    """[(the invoice, what is owed on it)], the oldest first. The database is asked for what is unpaid; whether it is late is the reminder's own rule."""
    rows = (db.table("client_sales_invoices").select("*").eq("firm_id", firm_id).eq("client_id", client_id).eq("customer_id", customer_id).gt("outstanding_paise", 0)
            .order("invoice_date").order("id").limit(200).execute().data or [])
    wanted = re.sub(r"\W", "", number).lower()
    out = [(r, collections_service.assess_invoice(r, today)) for r in rows if not r.get("deleted_at") and re.sub(r"\W", "", str(r.get("invoice_no") or "")).lower().endswith(wanted)]
    return [(r, state) for r, state in out if state["is_overdue"]][:CHOICES]


# ── a task ───────────────────────────────────────────────────────────────────

def _a_task(asked: Asked, db: Any, current_user: dict, client_id: str, today: date) -> Prepared:
    del today
    firm_id = current_user["firm_id"]
    notes = list(asked.unread)
    person = {"id": current_user.get("id"), "full_name": "you"}
    if asked.who and fold_name(asked.who) not in ("me", "myself"):
        members = [m for m in user_repo.find_all(firm_id=firm_id) if m.get("is_active") is not False]
        fits = [m for m in members if _fits(m.get("full_name") or "", asked.who)]
        reach = [m for m in fits if member_reaches_client(m, client_id, firm_id)]
        if len(reach) == 1:
            person = reach[0]
        elif len(reach) > 1:
            notes.append(f"“{asked.who}” could be {', '.join(m['full_name'] for m in reach[:6])}, so the task is given to you. Change it on the Tasks screen.")
        else:
            notes.append(f"{fits[0]['full_name']} cannot open this client, so the task is given to you." if fits else f"Nobody on the team is called “{asked.who}”, so the task is given to you.")
    save = {"client_id": client_id, "title": asked.title, "priority": asked.priority or "medium", "due_date": asked.due.isoformat() if asked.due else None, "assigned_to": person["id"]}
    by_when = f", due {day_text(save['due_date'])}" if save["due_date"] else ", with no due date"
    return Prepared(f"Here is the task: “{asked.title}”, for {person['full_name']}{by_when}. {NOTHING_SAVED}", {"kind": "task", "assignee": person["full_name"], "notes": notes, "save": save})


# ── finding the client's own ─────────────────────────────────────────────────

def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if w not in _COMMON and len(w) > 1]


def _fits(name: str, said: str) -> bool:
    """Every word that was said begins a word of the name: "acme" fits "Acme Traders Pvt Ltd", and "mehta sons" fits "Mehta & Sons"."""
    held, asked = re.findall(r"[a-z0-9]+", name.lower()), _words(said)
    return bool(asked) and all(any(h.startswith(a) for h in held) for a in asked)


def _four_words(said: str) -> list[str]:
    """The four longest of the words said; the longest again where there are fewer, and nothing where none of them names anything."""
    words = sorted(_words(said), key=len, reverse=True)[:4]
    return words and (words + words[:1] * 4)[:4]


def _closest(rows: list[dict], said: str) -> list[dict]:
    return ([r for r in rows if _fits(r["name"], said)] or rows)[:CHOICES]


def _customers_called(db: Any, firm_id: str, client_id: str, said: str) -> list[dict]:
    """The client's active customers whose name shares a word with what was said, the closest first."""
    words = _four_words(said)
    if not words:
        return []
    a, b, c, d = [typed(w) for w in words]
    return _closest(db.table("customers").select("id, name, gstin, email").eq("firm_id", firm_id).eq("client_id", client_id).eq("is_active", True)
                    .or_(f"name.ilike.*{a}*,name.ilike.*{b}*,name.ilike.*{c}*,name.ilike.*{d}*").order("name").order("id").limit(200).execute().data or [], said)


def _items_called(db: Any, firm_id: str, client_id: str, said: str) -> list[dict]:
    """The client's active products and services whose name shares a word with what was said, the closest first."""
    words = _four_words(said)
    if not words:
        return []
    a, b, c, d = [typed(w) for w in words]
    return _closest(db.table("service_catalogue").select("id, name").eq("firm_id", firm_id).eq("client_id", client_id).eq("is_active", True)
                    .or_(f"name.ilike.*{a}*,name.ilike.*{b}*,name.ilike.*{c}*,name.ilike.*{d}*").order("name").order("id").limit(200).execute().data or [], said)


def _the_one(rows: list[dict], said: str) -> Optional[str]:
    """The row meant, where only one can be: the same name, or the only one the words fit."""
    same = [r for r in rows if fold_name(r["name"]) == fold_name(said)]
    fits = same or [r for r in rows if _fits(r["name"], said)]
    return fits[0]["id"] if len(fits) == 1 else None


def _customer(db: Any, firm_id: str, client_id: str, customer_id: Optional[str]) -> Optional[dict]:
    if not customer_id:
        return None
    rows = (db.table("customers").select(f"id, name, {place_of_supply.CUSTOMER_COLUMNS}, credit_days, is_active")
            .eq("id", customer_id).eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute().data or [])
    return rows[0] if rows else None


def _item(db: Any, firm_id: str, client_id: str, item_id: Optional[str]) -> Optional[dict]:
    if not item_id:
        return None
    rows = (db.table("service_catalogue").select("id, name, description, hsn_sac, gst_rate_bps, default_rate_paise, unit, kind")
            .eq("id", item_id).eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute().data or [])
    return rows[0] if rows else None
