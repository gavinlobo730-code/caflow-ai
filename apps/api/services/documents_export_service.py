"""The files kept for a client, copied out with an index that says what each one is (POST-A-205, slice 6).

WHICH FILES, IS ASKED OF THE STORAGE SERVICE and not of the rows that point at files (`firm_stored_files`, migration 952): a file whose row is gone, or was never
written, is still the firm's and would otherwise be left behind without a word. The rows are read for what a file is CALLED: its title, type and year.

THE PAPERS OF PAYROLL ARE NOT DOCUMENTS HERE. What is kept with an employee's record and the salary TDS certificates sit in folders of their own, are left out and
counted, and go with the payroll export, which asks the payroll permission.

A FILE THAT CANNOT BE READ IS NAMED in the index and the summary, and the export goes on: one missing file is not a reason to hand over none.
"""
from __future__ import annotations

import csv
import hashlib
import io
import logging
import re
from typing import Callable, Iterator, Optional

from core.db_paging import fetch_all
from core.db_provider import privileged_for
from core.storage_door import FolderStorage, StoragePathRefused, storage_folder
from services.export_parts import Parts

_logger = logging.getLogger("caflow.data_export")

#: The folders under a client that hold payroll's papers (`employee_papers_service.FOLDER`, `routers/salary_tds_certificates.FOLDER`).
PAYROLL_FOLDERS = frozenset({"employee-papers", "salary-tds-certificates"})
COLUMNS = ("file", "part", "title", "type", "financial_year", "added_on", "removed_on", "bytes", "sha256", "stored_as", "problem")

_KEPT_BESIDE = {"notices": "Notices", "accepted": "Accepted by the client", "purchase_bill": "Purchase bills", "debit_note": "Debit notes",
                "scheduled-reports": "Scheduled reports", "employee-papers": "Employee papers", "salary-tds-certificates": "Salary TDS certificates"}
_UUID_PREFIX = re.compile(r"^(mock_)?[0-9a-fA-F]{8}-[0-9a-fA-F-]{27}[_-]?")
_NOT_IN_A_NAME = re.compile(r'[\x00-\x1f<>:"/\\|?*\u202a-\u202e\u2066-\u2069]+')


def safe_name(text: object, otherwise: str = "file") -> str:
    """A file or folder name any computer accepts: no separator, no control or direction character, no trailing dot, at most 120 characters with its ending kept."""
    name = _NOT_IN_A_NAME.sub(" ", str(text or "")).strip(" .")
    name = re.sub(r"\s+", " ", name) or otherwise
    if len(name) > 120:
        stem, dot, end = name.rpartition(".")
        name = f"{stem[:119 - len(end)]}.{end}" if dot and len(end) <= 8 else name[:120]
    return name


def stored(db, firm_id: str, client_id: Optional[str]) -> Iterator[dict]:
    """Every file stored for one client (or, with no client, the firm's own), in name order."""
    after: Optional[str] = None
    while True:
        page = privileged_for(db).rpc("firm_stored_files", {"p_firm_id": firm_id, "p_client_id": client_id, "p_after": after}).execute().data or []
        yield from page
        if len(page) < 1000:
            return
        after = page[-1]["key"]


def _door(bucket: str, firm_id: str, client_id: Optional[str], name: str) -> FolderStorage:
    if client_id is None:
        return storage_folder(bucket, "logos", firm_id)
    return storage_folder(bucket, "shared_reports", client_id) if name.startswith("shared_reports/") else storage_folder(bucket, firm_id, client_id)


def _titles(db, firm_id: str, client_id: str) -> dict[str, dict]:
    """What the client's own records call each stored file, by its key."""
    out: dict[str, dict] = {}
    for r in fetch_all(lambda: privileged_for(db).table("shared_reports").select("id, storage_path, file_name, report_label, financial_year, created_at")
                       .eq("firm_id", firm_id).eq("client_id", client_id), label="documents_export.shared_reports"):
        out[str(r.get("storage_path"))] = {"title": r.get("file_name"), "type": r.get("report_label") or "Shared report", "year": r.get("financial_year"), "added": r.get("created_at")}
    for r in fetch_all(lambda: privileged_for(db).table("employee_tax_certificates").select("id, storage_path, file_name, form, financial_year, created_at, withdrawn_at")
                       .eq("firm_id", firm_id).eq("client_id", client_id), label="documents_export.certificates"):
        out[str(r.get("storage_path"))] = {"title": r.get("file_name"), "type": r.get("form"), "year": r.get("financial_year"), "added": r.get("created_at"),
                                           "removed": r.get("withdrawn_at")}
    for r in fetch_all(lambda: privileged_for(db).table("bill_upload_items").select("id, storage_path, file_name, created_at")
                       .eq("firm_id", firm_id).eq("client_id", client_id), label="documents_export.bill_uploads"):
        out[str(r.get("storage_path"))] = {"title": r.get("file_name"), "type": "Purchase bill", "added": r.get("created_at")}
    for r in fetch_all(lambda: privileged_for(db).table("client_documents").select("id, file_path, file_name, doc_type, financial_year, folder, created_at, deleted_at")
                       .eq("firm_id", firm_id).eq("client_id", client_id), label="documents_export.client_documents"):
        out[str(r.get("file_path"))] = {"title": r.get("file_name"), "type": r.get("doc_type"), "year": r.get("financial_year"), "added": r.get("created_at"),
                                        "removed": r.get("deleted_at"), "folder": r.get("folder")}
    return out


def _place(name: str, known: dict) -> str:
    """The folder a file goes into inside the export: the vault's own, the kind of record it was kept with, or its type."""
    parts = name.split("/")
    beside = next((_KEPT_BESIDE[p] for p in parts[2:-1] if p in _KEPT_BESIDE), None)
    if name.startswith("shared_reports/"):
        beside = "Shared reports"
    return safe_name(known.get("folder") or beside or known.get("type") or "Other", "Other")


def is_payrolls(name: str) -> bool:
    return any(p in PAYROLL_FOLDERS for p in name.split("/")[2:-1])


def add_files(parts: Parts, db, firm_id: str, client_id: Optional[str], folder: str, *, wanted: Callable[[str], bool]) -> dict:
    """Copy one client's files into `folder` with an index beside them. What was written, what was left for another export, and what could not be read."""
    known = _titles(db, firm_id, client_id) if client_id else {}
    index: list[dict] = []
    left = 0
    problems: list[str] = []
    for f in stored(db, firm_id, client_id):
        bucket, name = str(f["bucket"]), str(f["name"])
        if not wanted(name):
            left += 1
            continue
        about = known.get(name, {})
        title = safe_name(about.get("title") or _UUID_PREFIX.sub("", name.rsplit("/", 1)[-1]))
        row = {"file": "", "part": "", "title": about.get("title") or title, "type": about.get("type"), "financial_year": about.get("year"), "added_on": about.get("added"),
               "removed_on": about.get("removed"), "bytes": "", "sha256": "", "stored_as": f"{bucket}/{name}", "problem": ""}
        try:
            content = _door(bucket, firm_id, client_id, name).download(name)
        except StoragePathRefused:
            row["problem"] = "its stored name is not one the product may open"
        except Exception:                                    # noqa: BLE001 — named in the index and the summary, and the rest still go
            _logger.warning("documents export: a stored file could not be read", exc_info=True)
            row["problem"] = "it could not be read from storage"
        else:
            put_as = parts.free_name(f"{folder}{_place(name, about)}/{title}")
            row["file"], row["part"] = put_as, parts.add(put_as, content)
            row["bytes"], row["sha256"] = len(content), hashlib.sha256(content).hexdigest()
        if row["problem"]:
            problems.append(f"{row['title']}: {row['problem']}.")
        index.append(row)
    if index:
        out = io.StringIO()
        writer = csv.DictWriter(out, fieldnames=COLUMNS, lineterminator="\r\n")
        writer.writeheader()
        writer.writerows([{k: _cell(v) for k, v in row.items()} for row in index])
        parts.add(f"{folder}index.csv", out.getvalue().encode("utf-8-sig"))
    return {"files": sum(1 for r in index if r["file"]), "left_for_another_export": left, "problems": problems}


def _cell(value: object) -> str:
    """A cell a spreadsheet does not run: a title is typed by a stranger (the books export's own rule)."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text
