"""What each kind of export holds, and who may ask for it (POST-A-205, slice 6).

Five kinds, each a file of its own because each asks a different permission or is for a different reader: the books as data, the statements as a person reads them,
payroll, the documents and the edit log.
A builder is given the clients it is for and a set of parts to write into, and answers what it wrote, for the screen and the job's row. One client's part that is
refused or stopped is named with its reason and the others go on.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Callable, Optional

from core.ist_clock import ist_now
from domain.day_text import day_text
from domain.reporting.export_document import ExportRefused
from services import client_books_export_service as books
from services import documents_export_service as documents
from services import edit_log_export_service as edit_log
from services import export_sections, payroll_export_service, statements_export_service
from services.export_parts import Parts

#: How long one client's build may take in the background. The request's ninety seconds was the worker's limit; a background build has
#: no request to keep, but a build that never ends holds the firm's one export slot, so it still stops.
DEADLINE_SECONDS = 900

PRACTICE = books.Plan(
    title="THE PRACTICE'S RECORDS ABOUT A CLIENT", schema="practicesync-practice-records/1", sections=export_sections.PRACTICE,
    tiers={"client": "the practice's records about its clients"}, scope=f"The practice's own records about one client: letters, tasks, notes, deadlines and hours. {books._EVERY_ROW}",
    not_included=("Only the files listed in manifest.json are here. Any other record in the product is not, whether or not it is named below.",
                  "The client's books, which are in the folder above this one, and payroll, the documents and the edit log, which are exports of their own.",
                  "Codes that sign a letter or open a portal: they are never exported."),
    nothing_for_them="You are blocked from client records for this firm.")
FIRMS_OWN = books.Plan(
    title="THE FIRM'S OWN RECORDS", schema="practicesync-firm-records/1", sections=export_sections.FIRM, tiers={"firm": "the firm's own records"},
    scope=f"The firm's own records: its people, leads, templates, settings and knowledge base. {books._EVERY_ROW}",
    not_included=("Only the files listed in manifest.json are here. Any other record in the product is not, whether or not it is named below.",
                  "Passwords and sign-in codes: the product does not hold a password, and a code is never exported."),
    nothing_for_them="You are blocked from the firm's own records.")

#: Every permission whose `read` decides a part of some export. The job keeps the ones the person holds.
TIERS: tuple[str, ...] = (*books.TIERS, *PRACTICE.tiers, *FIRMS_OWN.tiers, *payroll_export_service.TIERS, "document", "audit")


@dataclass(frozen=True)
class Kind:
    #: What a sentence calls it, for one client and for the firm.
    of_a_client: str
    of_the_firm: str
    #: The permission this kind asks beside the export's own, or None where the parts inside it ask theirs.
    asks: Optional[str]
    #: The word the record of who took whose data uses (`personal_data_access`).
    record_type: str


KINDS: dict[str, Kind] = {
    "books": Kind("A client's books", "The whole firm's books", None, "client_books"),
    "statements": Kind("A client's statements", "The statements of every client", "accounting", "client_statements"),
    "payroll": Kind("A client's payroll", "The payroll of every client", "payroll", "client_payroll"),
    "documents": Kind("A client's documents", "The documents of every client", "document", "client_documents"),
    "edit_log": Kind("A client's edit log", "The firm's edit log", "audit", "edit_log"),
}


@dataclass(frozen=True)
class Ask:
    """One export being built: whose, by whom, and what they may read. `clients` is one client's row, or every client's."""
    db: object
    firm_id: str
    clients: list[dict]
    whole_firm: bool
    exported_by: Optional[str]
    readable: frozenset

    def folder(self, client: dict) -> str:
        if not self.whole_firm:
            return ""
        return f"clients/{books._slug(name_of(client))}-{str(client['id'])[:8]}/"


def name_of(client: dict) -> str:
    return client.get("client_name") or client.get("legal_name") or "client"


def _csv(ask: Ask, client_id: Optional[str], plan: books.Plan) -> books.ExportResult:
    return books.build(ask.db, ask.firm_id, client_id, exported_by=ask.exported_by, readable_tiers=ask.readable, deadline_seconds=DEADLINE_SECONDS,
                       max_entries=books.BACKGROUND_JOURNAL_ENTRIES, max_rows=books.BACKGROUND_ROWS, plan=plan)


def _said(result: books.ExportResult) -> dict:
    files = result.manifest.get("files", [])
    return {"files": len(files), "rows": sum(f.get("rows", 0) for f in files), "problems": list(result.problems)}


def _books(ask: Ask, parts: Parts, client: dict) -> dict:
    result = _csv(ask, str(client["id"]), books.BOOKS)
    parts.add_zip(result.content, ask.folder(client))
    said = _said(result)
    if ask.whole_firm and "client" in ask.readable:
        practice = _csv(ask, str(client["id"]), PRACTICE)
        parts.add_zip(practice.content, f"{ask.folder(client)}practice/")
        said["problems"] += practice.problems
    return said


def _payroll(ask: Ask, parts: Parts, client: dict) -> dict:
    result = _csv(ask, str(client["id"]), payroll_export_service.PLAN)
    said = _said(result)
    papers = documents.add_files(parts, ask.db, ask.firm_id, str(client["id"]), f"{ask.folder(client)}papers/", wanted=documents.is_payrolls)
    said["problems"] += papers["problems"]
    if not said["rows"] and not papers["files"]:
        return {**said, "files": 0, "nothing": "No payroll is recorded for this client."}
    parts.add_zip(result.content, ask.folder(client))
    return {**said, "files": said["files"] + papers["files"]}


def _client_statements(ask: Ask, parts: Parts, client: dict) -> dict:
    return statements_export_service.add_statements(parts, ask.db, ask.firm_id, client, ask.folder(client))


def _documents(ask: Ask, parts: Parts, client: dict) -> dict:
    said = documents.add_files(parts, ask.db, ask.firm_id, str(client["id"]), ask.folder(client), wanted=lambda name: not documents.is_payrolls(name))
    left = said.pop("left_for_another_export")
    if left:
        said["left_out"] = f"{left} payroll {'paper is' if left == 1 else 'papers are'} not here: they are in the payroll export."
    return said if said["files"] or said["problems"] else {**said, "nothing": "No document is kept for this client."}


def _each_client(ask: Ask, parts: Parts, build_one: Callable[[Ask, Parts, dict], dict]) -> list[dict]:
    out = []
    for client in ask.clients:
        entry = {"client_id": str(client["id"]), "client_name": name_of(client), "folder": ask.folder(client)}
        try:
            said = build_one(ask, parts, client)
        except ExportRefused as e:                           # ExportStopped is one too: both are answers in words
            if not ask.whole_firm:
                raise
            out.append({**entry, "status": "left out", "reason": str(e)})
            continue
        out.append({**entry, "status": "nothing kept" if said.get("nothing") else "written", **said})
    return out


def _whole_edit_log(ask: Ask, parts: Parts) -> dict:
    folders = {str(c["id"]): f"{ask.folder(c)}edit-log.csv" for c in ask.clients}
    said = edit_log.add_log(parts, ask.db, ask.firm_id,
                            file_for=lambda cid: folders.get(cid or "") or (edit_log.FIRMS_OWN if ask.whole_firm else None))
    about = (f"{said['no_client']:,} changes in the firm's edit log name no client. " + (f"They are in {edit_log.FIRMS_OWN}." if ask.whole_firm else
             "They are the firm's own (its people, settings and leads, or a record that is gone) and are in the whole firm's edit log.")) if said["no_client"] else ""
    if ask.whole_firm:
        return {"rows": sum(said["rows"].values()), "files": len(said["rows"]), "note": about, "clients": [
            {"client_id": str(c["id"]), "client_name": name_of(c), "folder": ask.folder(c), "status": "written" if (n := said["rows"].get(folders[str(c["id"])], 0)) else
             "nothing kept", "rows": n, **({} if n else {"nothing": "No change about this client is in the log."})} for c in ask.clients]}
    return {"rows": sum(said["rows"].values()), "files": len(said["rows"]), "note": about, "problems": []}


_ABOUT = {
    "books": "Each client's folder holds that client's books with a manifest.json and README.txt of its own, and `practice/` the practice's records about them. `firm/` holds "
             "the firm's own records.",
    "statements": "The statements of each year of the books, as PDF and Excel: the trial balance, profit and loss, balance sheet, cash flow and day book, and for a company its "
                  "Schedule III statements. A year still running is made up to the day of this export. What is unpaid is as at that day.",
    "payroll": "Payroll: what each person earns, their PAN and their bank account. Keep it as you would a salary register. `papers/` holds the papers kept with employees.",
    "documents": "The files kept for each client. index.csv in each folder names every file with its type, year, size and checksum.",
    "edit_log": "Who changed what and when. Times are UTC (India time is 5 hours 30 minutes ahead). `before` and `after` are the record as it stood on each side of the change.",
}


def _read_me(kind: str, ask: Ask, summary: dict, parts: Parts) -> bytes:
    now = ist_now()
    lines = [f"PRACTICESYNC - {(KINDS[kind].of_the_firm if ask.whole_firm else KINDS[kind].of_a_client).upper()}", "", f"Made: {day_text(now.date())}, {now:%H:%M} (India time)",
             "", _ABOUT[kind]]
    if parts.number > 1:
        lines += ["", f"This export is in {parts.number} parts. Extract them all into one folder."]
    lines += [""] + [f"- {c['client_name']}: {c['status']}" + (f" ({c['reason']})" if c.get("reason") else "") for c in summary.get("clients", [])]
    lines += [summary["note"]] if summary.get("note") else []
    return ("\r\n".join(lines) + "\r\n").encode("utf-8")


def build(kind: str, ask: Ask, parts: Parts) -> dict:
    """Write one export into `parts` and answer what it holds. Raises `ExportRefused` where one client was asked for and that client was refused."""
    asks = KINDS[kind].asks
    if asks and asks not in ask.readable:
        raise ExportRefused(f"You are blocked from what this export holds. {KINDS[kind].of_a_client} asks for that permission beside the export's own.")
    if kind == "edit_log":
        summary = _whole_edit_log(ask, parts)
    else:
        each = _each_client(ask, parts, {"books": _books, "statements": _client_statements, "payroll": _payroll, "documents": _documents}[kind])
        summary = {"clients": each} if ask.whole_firm else {k: v for k, v in each[0].items() if k not in ("client_id", "client_name", "folder", "status")}
        if ask.whole_firm and kind == "books" and "firm" in ask.readable:
            own = _csv(ask, None, FIRMS_OWN)
            parts.add_zip(own.content, "firm/")
            summary["firm"] = _said(own)
        if ask.whole_firm and kind == "documents":
            summary["firm"] = documents.add_files(parts, ask.db, ask.firm_id, None, "firm/", wanted=lambda _name: True)
    # One client's books and payroll carry a manifest and README of their own; everything else says what it is here.
    if ask.whole_firm or kind not in ("books", "payroll"):
        if ask.whole_firm:
            manifest = {"schema": f"practicesync-firm-{kind.replace('_', '-')}-export/2", "firm_id": ask.firm_id, "exported_by": ask.exported_by,
                        "prepared_at": ist_now().isoformat(), **summary,
                        "note": summary.get("note") or "A client marked 'left out' was refused or stopped by its own build, for the reason given; nothing of it is here."}
            parts.add("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"))
        parts.add("README.txt", _read_me(kind, ask, summary, parts))
    return summary
