"""A company's XBRL file for one year: made from its year-end statements, checked, and written (Companies Act 2013 s.137; POST-C-170).

`domain/income_tax/xbrl_instance` is the rule and `domain/income_tax/xbrl_taxonomy` the names. This reads the books and the company's record and
keeps the package. THE FIGURES ARE THE BOOKS': they are read when a package is made and again at every check, and a file is refused where the
books have moved since the last check, so no file states a figure the statements no longer show. What the books do not hold the CA states, and
that is all a person can put in. Every caller has asked whether the person may see the client before it comes here.

# CA REVIEW REQUIRED — DO NOT AUTO-FILE XBRL to MCA portal
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional
from uuid import uuid4

from fastapi import HTTPException

from core import db_provider
from core.ist_clock import fy_bounds
from domain.income_tax import xbrl_instance as xi
from domain.income_tax.xbrl_taxonomy import BALANCE_SHEET, DEFAULT_TAXONOMY, PROFIT_LOSS, Taxonomy, taxonomy_for, taxonomy_notice
from services import earnings_per_share_service
from services.year_end_financial_service import generate_financial_statements

NOT_FOUND = "XBRL package not found."
BOOKS_MOVED = "The books or the company's record have changed since this package was checked. Run the check again, then make the file."
CHECK_FIRST = "Run the check first. A file is made only from a package that has passed it."

_MOCK_PACKAGES: dict[str, dict] = {}
_NOW = lambda: datetime.now(timezone.utc).isoformat()  # noqa: E731


def _db():
    return db_provider.request_db_or_none()


# ── what the books and the record say ───────────────────────────────────────────────────────────────────────────────────

def _company(db, firm_id: str, client_id: str) -> xi.Company:
    """The client's one company on the MCA register here. With none, or more than one, the CIN is not known and the check says so."""
    if db is None:
        return xi.Company()
    client = (db.table("clients").select("legal_name, pan").eq("id", client_id).eq("firm_id", firm_id).limit(1).execute().data or [{}])[0]
    held = (db.table("mca_companies").select("company_name, cin, incorp_date, registered_office")
            .eq("firm_id", firm_id).eq("client_id", client_id).eq("is_active", True).execute().data) or []
    one = held[0] if len(held) == 1 else {}
    return xi.Company(name=one.get("company_name") or client.get("legal_name"), cin=one.get("cin"), pan=client.get("pan"),
                      registered_office=one.get("registered_office"), incorporated_on=one.get("incorp_date"))


def _per_share(db, *, firm_id: str, client_id: str, start: str, end: str, statements: dict) -> tuple[dict, Optional[str]]:
    if db is None:
        return {}, "Earnings per share is not worked out for this year."
    before = statements.get("comparatives")
    said = earnings_per_share_service.block(
        db, firm_id=firm_id, client_id=client_id, fy_start=start, fy_end=end,
        profit_after_tax_paise=int(statements["profit_loss"]["profit_after_tax_paise"]),
        prior_profit_after_tax_paise=int(before["profit_loss"]["profit_after_tax_paise"]) if before else None)
    rows = {str(r["label"]).lower(): r for r in said.get("rows") or []}
    if not rows:
        return {}, said.get("gap")
    diluted = rows.get("diluted") or {}
    gap = None if diluted.get("paise") is not None else (
        "Diluted earnings per share is not worked out: say on the client's statement of profit and loss whether the company has any potential "
        "equity shares.")
    return {when: {k: (rows.get(k) or {}).get(column) for k in ("basic", "diluted")}
            for when, column in ((xi.THIS, "paise"), (xi.LAST, "prior_paise"))}, gap


def _read(db, *, firm_id: str, client_id: str, financial_year: str, answers: dict) -> xi.Year:
    """The year as the books and the record stand now. A ledger whose balance sheet does not balance is refused in the statements' own words."""
    start, end = (str(d)[:10] for d in fy_bounds(financial_year))
    try:
        statements = generate_financial_statements(db, client_id, firm_id, start, end)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    before = date.fromisoformat(start)
    per_share, gap = _per_share(db, firm_id=firm_id, client_id=client_id, start=start, end=end, statements=statements)
    return xi.Year(financial_year=financial_year, start=start, end=end, previous_start=before.replace(year=before.year - 1).isoformat(),
                   previous_end=(before - timedelta(days=1)).isoformat(), books=xi.from_statements(statements), answers=answers or {},
                   company=_company(db, firm_id, client_id), per_share=per_share, per_share_gap=gap)


# ── how a package keeps it ──────────────────────────────────────────────────────────────────────────────────────────────

def _stored(year: xi.Year, taxonomy: Taxonomy) -> dict[str, Any]:
    """The columns a package keeps the year in: each statement's own lines, and what was stated and read beside them."""
    statement = {ln.code: ln.statement for ln in taxonomy.lines}

    def half(which: str) -> dict:
        return {when: None if (books := year.books.get(when)) is None else {c: v for c, v in books.items() if statement.get(c) == which}
                for when in (xi.THIS, xi.LAST)}
    return {"balance_sheet_json": half(BALANCE_SHEET), "pnl_json": half(PROFIT_LOSS),
            "notes_json": {"answers": year.answers, "company": vars(year.company), "per_share": year.per_share, "per_share_gap": year.per_share_gap}}


def _year_of(package: dict) -> xi.Year:
    """The year as the package holds it, for a screen: nothing is read from the books."""
    start, end = (str(d)[:10] for d in fy_bounds(package["financial_year"]))
    before = date.fromisoformat(start)
    sheet, result, notes = (package.get(k) or {} for k in ("balance_sheet_json", "pnl_json", "notes_json"))
    books = {when: None if sheet.get(when) is None else {**sheet[when], **(result.get(when) or {})} for when in (xi.THIS, xi.LAST)}
    return xi.Year(financial_year=package["financial_year"], start=start, end=end, previous_start=before.replace(year=before.year - 1).isoformat(),
                   previous_end=(before - timedelta(days=1)).isoformat(), books={**books, xi.THIS: books[xi.THIS] or {}},
                   answers=notes.get("answers") or {}, company=xi.Company(**(notes.get("company") or {})),
                   per_share=notes.get("per_share") or {}, per_share_gap=notes.get("per_share_gap"))


def _summary(package: dict) -> dict:
    """A package on the list. `taxonomy_notice` is added on the way out and never stored, so it cannot go stale when a version is promoted."""
    return {**{k: package.get(k) for k in ("id", "client_id", "financial_year", "taxonomy_version", "status", "created_at", "reviewed_at")},
            "taxonomy_notice": taxonomy_notice(package.get("taxonomy_version"))}


def view(package: dict) -> dict:
    """One package opened: its lines for both years, what is asked, and what the last check found."""
    taxonomy, year = taxonomy_for(package.get("taxonomy_version")), _year_of(package)
    return {**_summary(package), "taxonomy_title": taxonomy.title, "previous_year": year.label(xi.LAST) if xi.LAST in year.years else None,
            "lines": xi.written(year, taxonomy), "questions": xi.questions(year), "company": vars(year.company),
            "validation_errors": package.get("validation_errors") or [], "missing_tags": package.get("missing_tags") or [],
            "not_carried": xi.NOT_CARRIED, "may_make_file": package.get("status") in ("validated", "reviewed")}


def _update(package: dict, values: dict) -> dict:
    values = {**values, "updated_at": _NOW()}
    db = _db()
    if db is None:
        _MOCK_PACKAGES[package["id"]].update(values)
        return dict(_MOCK_PACKAGES[package["id"]])
    done = db.table("xbrl_packages").update(values).eq("id", package["id"]).eq("firm_id", package["firm_id"]).execute().data
    if not done:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return done[0]


# ── what the routes call ────────────────────────────────────────────────────────────────────────────────────────────────

def find(firm_id: str, package_id: str) -> Optional[dict]:
    db = _db()
    if db is None:
        row = _MOCK_PACKAGES.get(package_id)
        return dict(row) if row and row["firm_id"] == firm_id else None
    rows = db.table("xbrl_packages").select("*").eq("id", package_id).eq("firm_id", firm_id).limit(1).execute().data or []
    return rows[0] if rows else None


def packages(firm_id: str, client_id: str) -> list[dict]:
    db = _db()
    if db is None:
        rows = [p for p in _MOCK_PACKAGES.values() if p["firm_id"] == firm_id and p["client_id"] == client_id]
    else:
        rows = (db.table("xbrl_packages").select("id, client_id, financial_year, taxonomy_version, status, created_at, reviewed_at")
                .eq("firm_id", firm_id).eq("client_id", client_id).order("created_at", desc=True).limit(200).execute().data) or []
    return [_summary(p) for p in rows]


def create(*, firm_id: str, client_id: str, financial_year: str, created_by: str, year_end_engagement_id: Optional[str] = None,
           taxonomy_version: str = DEFAULT_TAXONOMY) -> dict:
    """A package for one year with the year-end statements' figures in it."""
    taxonomy = taxonomy_for(taxonomy_version)      # refused before anything is read or stored
    db = _db()
    year = _read(db, firm_id=firm_id, client_id=client_id, financial_year=financial_year, answers={})
    row = {"firm_id": firm_id, "client_id": client_id, "financial_year": financial_year, "taxonomy_version": taxonomy.version, "status": "draft",
           "year_end_engagement_id": year_end_engagement_id, "created_by": created_by, **_stored(year, taxonomy)}
    if db is None:
        kept = {"id": str(uuid4()), "validation_errors": [], "missing_tags": [], "xbrl_xml": None, "created_at": _NOW(), **row}
        _MOCK_PACKAGES[kept["id"]] = kept
        return view(kept)
    return view(db.table("xbrl_packages").insert(row).execute().data[0])


def answer(package: dict, given: dict[str, dict[str, Optional[int]]]) -> dict:
    """Keep what the CA stated. A package whose facts changed is a draft again, and a file made from the old ones is dropped."""
    notes = package.get("notes_json") or {}
    unknown = sorted(set(given) - set(xi.ANSWERS))
    if unknown:
        raise HTTPException(status_code=422, detail=f"This package does not ask for {', '.join(unknown)}.")
    answers = {**(notes.get("answers") or {}), **given}
    return view(_update(package, {"notes_json": {**notes, "answers": answers}, "status": "draft", "xbrl_xml": None, "validation_errors": [],
                                  "missing_tags": [], "reviewed_by": None, "reviewed_at": None}))


def _now_in_the_books(package: dict) -> xi.Year:
    return _read(_db(), firm_id=package["firm_id"], client_id=package["client_id"], financial_year=package["financial_year"],
                 answers=(package.get("notes_json") or {}).get("answers") or {})


def check(package: dict) -> dict:
    """Read the books again, keep what they say now, and say what is missing and what is wrong."""
    taxonomy, year = taxonomy_for(package.get("taxonomy_version")), _now_in_the_books(package)
    wrong, absent = xi.errors(year, taxonomy), xi.missing(year)
    return view(_update(package, {**_stored(year, taxonomy), "validation_errors": wrong, "missing_tags": absent, "xbrl_xml": None,
                                  "status": "validation_failed" if wrong or absent else "validated", "reviewed_by": None, "reviewed_at": None}))


def make_file(package: dict) -> dict:
    """The XBRL file of a package that has passed the check, from the same facts the check read."""
    if package.get("status") not in ("validated", "reviewed"):
        raise HTTPException(status_code=409, detail=CHECK_FIRST)
    taxonomy, year = taxonomy_for(package.get("taxonomy_version")), _now_in_the_books(package)
    if any(_stored(year, taxonomy)[k] != package.get(k) for k in ("balance_sheet_json", "pnl_json", "notes_json")):
        raise HTTPException(status_code=409, detail=BOOKS_MOVED)
    text = xi.write(year, taxonomy)
    _update(package, {"xbrl_xml": text})
    return {"xbrl_xml": text, "file_name": f"{(year.company.cin or 'company').strip().upper()}-{year.financial_year}.xml",
            "taxonomy_notice": taxonomy_notice(taxonomy.version), "not_carried": xi.NOT_CARRIED, "ca_review_required": True}


def review(package: dict, reviewed_by: str) -> dict:
    """A partner has read it. Only a package that has passed the check can be."""
    if package.get("status") not in ("validated", "reviewed"):
        raise HTTPException(status_code=409, detail=CHECK_FIRST)
    return view(_update(package, {"status": "reviewed", "reviewed_by": reviewed_by, "reviewed_at": _NOW()}))
