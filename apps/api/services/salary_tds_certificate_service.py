"""The salary TDS certificates' reads that the staff routes and the employee portal share (POST-B-147, migration 801).

The routes live in `routers/salary_tds_certificates.py` (the firm's side) and `routers/portal_employee.py` (the employee's); a
router does not import another, so what both read is here: the certificates shown to one portal employee, and a stored file's
bytes through the storage door bound to the row's own firm and client. The ids come from the employee principal, never from a
parameter.
"""
from __future__ import annotations

from core import db_provider
from core.storage_door import storage_folder

BUCKET = "Documents"

#: Mock mode (no database): the rows, and the stored files' bytes by key.
_MOCK: list[dict] = []
_MOCK_FILES: dict[str, bytes] = {}
#: Mock mode's employees, (firm, client) -> rows with id, name, pan, portal_enabled. Tests seed it.
_MOCK_EMPLOYEES: dict[tuple[str, str], list[dict]] = {}


def shown_to_employee(employee: dict) -> list[dict]:
    """The certificates shown to this portal employee, newest year first. The ids are the principal's, never a parameter."""
    db = db_provider.service_db_or_none()
    firm_id, client_id, employee_id = str(employee["firm_id"]), str(employee["client_id"]), str(employee["employee_id"])
    if db is None:
        rows = [dict(r) for r in _MOCK if r["firm_id"] == firm_id and r["client_id"] == client_id
                and r.get("employee_id") == employee_id and r["status"] == "shown"]
    else:
        rows = list((db.table("employee_tax_certificates")
                     .select("id, financial_year, form, file_name, file_size_bytes, shown_at, storage_path")
                     .eq("firm_id", firm_id).eq("client_id", client_id).eq("employee_id", employee_id)
                     .eq("status", "shown").order("financial_year", desc=True).order("id").limit(50).execute().data) or [])
    rows.sort(key=lambda r: (str(r["financial_year"]), str(r["id"])), reverse=True)
    return rows


def file_bytes(firm_id: str, client_id: str, storage_path: str) -> bytes:
    """The stored certificate's bytes, through the door bound to the row's own firm and client."""
    db = db_provider.service_db_or_none()
    if db is None:
        return _MOCK_FILES[storage_path]
    return storage_folder(BUCKET, firm_id, client_id).download(storage_path)
