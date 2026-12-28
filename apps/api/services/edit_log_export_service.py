"""The edit log as files: who changed what and when, one file for each client (POST-A-205, slice 6).

The proviso to rule 3(1) of the Companies (Accounts) Rules, 2014 asks a company's accounting software for an edit log of each change with its date. The log is the
FIRM's here and holds no client column, so a client's own could not be handed over. `firm_edit_log` (migration 952) says which client a row is about; a row whose
client cannot be told is in a file of its own and counted, never put in a client's by a guess.

The log is read in the order it was written and each client's rows go to a file on disk as they come, so its size is not held in memory.
"""
from __future__ import annotations

import csv
import json
import tempfile
from pathlib import Path
from typing import Callable, Iterator, Optional

from core.db_provider import privileged_for
from services.documents_export_service import _cell
from services.export_parts import Parts

COLUMNS = ("when_utc", "who", "who_id", "kind_of_record", "record_id", "change", "before", "after", "about", "log_id")
#: The name of the file that holds the rows of no client.
FIRMS_OWN = "edit-log-of-the-firm.csv"


def _pages(db, firm_id: str) -> Iterator[list[dict]]:
    at: Optional[str] = None
    row_id: Optional[str] = None
    while True:
        page = privileged_for(db).rpc("firm_edit_log", {"p_firm_id": firm_id, "p_after_at": at, "p_after_id": row_id}).execute().data or []
        if page:
            yield page
        if len(page) < 1000:
            return
        at, row_id = page[-1]["created_at"], page[-1]["id"]


def _json(value: object) -> str:
    return "" if value in (None, {}) else json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _written(row: dict) -> list[str]:
    return [_cell(row.get("created_at")), _cell(row.get("actor_email")), _cell(row.get("actor_id")), _cell(row.get("entity_type")), _cell(row.get("entity_id")),
            _cell(row.get("action")), _json(row.get("old_data")), _json(row.get("new_data")), _json(row.get("metadata")), _cell(row.get("id"))]


def add_log(parts: Parts, db, firm_id: str, *, file_for: Callable[[Optional[str]], Optional[str]]) -> dict:
    """The firm's edit log, each row in the file `file_for(client_id)` names (None: not in this export). The rows written per file, and how many named no client."""
    with tempfile.TemporaryDirectory(prefix="edit-log-") as where:
        rows: dict[str, int] = {}
        on_disk: dict[str, Path] = {}
        no_client = 0
        for page in _pages(db, firm_id):
            batch: dict[str, list[list[str]]] = {}
            for r in page:
                client_id = r.get("client_id")
                no_client += 0 if client_id else 1
                name = file_for(str(client_id) if client_id else None)
                if name:
                    batch.setdefault(name, []).append(_written(r))
            for name, lines in batch.items():
                new = name not in on_disk
                path = on_disk.setdefault(name, Path(where) / f"{len(on_disk)}.csv")
                with path.open("a", encoding="utf-8-sig" if new else "utf-8", newline="") as f:
                    writer = csv.writer(f, lineterminator="\r\n")
                    if new:
                        writer.writerow(COLUMNS)
                    writer.writerows(lines)
                rows[name] = rows.get(name, 0) + len(lines)
        for name, path in on_disk.items():
            parts.add(name, path)
    return {"rows": rows, "no_client": no_client}
