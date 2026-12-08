"""The salary TDS certificate as TRACES issued it, uploaded by the firm and shown to the employee it belongs to (POST-B-147,
migration 801).

WHAT THE OWNER DECIDED (1-12-2026)
    The certificate reaches the employee as TRACES issues it: the CA downloads it from TRACES, uploads it here, and the employee
    portal shows it to the right employee. The product never makes a Part B (or a Form 130) of its own.

HOW A FILE FINDS ITS EMPLOYEE
    By the PAN in the file's name: a name that carries exactly one PAN-shaped word, which is the PAN of exactly one of the client's
    employees, is matched to that employee. Anything else (no PAN in the name, two, a PAN no employee carries, a PAN two employees
    carry) is kept and listed as not matched, for a member to assign; a file is never dropped. The PAN is read from the NAME only:
    the certificate's own text is not read.

HELD UNTIL A MEMBER SHOWS IT
    An uploaded certificate is held, and the employee sees nothing until a member who may release payroll shows it (`payroll`
    `finalize`, the pair that releases a run's payslips to the same employees): a certificate matched to the wrong person is another
    person's tax record, so a person looks first. Showing a corrected certificate withdraws the one shown before for that employee
    and year. A shown certificate is withdrawn, never deleted; a held one uploaded by mistake can be deleted with its file.

WHO
    Reading the list and opening a certificate need `payroll` `read` and the client's assignment, and each is recorded in the log
    of who opened a person's payroll record (POST-B-008). Uploading, assigning and deleting a held certificate need `payroll`
    `write`. The table is the API's alone (migration 801 grants the signed-in role nothing); writes go through the privileged
    client labelled with the person, who is also kept on the row.

THE FORM'S NUMBER
    Taken from `domain.tds.vocabulary`, the one place that knows the 2026 fork: Form 16 for a year under the 1961 Act, Form 130
    under the 2025 Act.
"""
from __future__ import annotations

import re
from typing import Annotated, Optional
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field

from core import db_provider
from core.authz import assert_client_access
from core.db_paging import fetch_all
from core.ist_clock import ist_now
from core.observability import capture_soft_failure
from core.permissions import rbac
from core.storage_door import StoragePathRefused, storage_folder
from core.uploads import UploadRejected, accept_upload, safe_path_segment
from domain.tds import vocabulary
from models.common import api_response
from models.fy import FYLabel, OptionalFYLabel
from services import personal_data_access
from services import salary_tds_certificate_service as store
from services.audit_service import log_event

router = APIRouter(prefix="/api/payroll/tax-certificates", tags=["salary_tds_certificates"])

FOLDER = "salary-tds-certificates"
MAX_FILES = 100
MAX_BYTES = 5 * 1024 * 1024
MAX_PAGE = 500
LINK_SECONDS = 300

NOT_FOUND = "That certificate is not in this client's records."
_PAN_WORD = re.compile(r"(?<![A-Z0-9])([A-Z]{5}[0-9]{4}[A-Z])(?![A-Z0-9])")

#: Mock mode's rows, stored files and employees live with the reads the employee portal shares (one set of objects).
_MOCK, _MOCK_FILES, _MOCK_EMPLOYEES = store._MOCK, store._MOCK_FILES, store._MOCK_EMPLOYEES
shown_to_employee, file_bytes, BUCKET = store.shown_to_employee, store.file_bytes, store.BUCKET



def form_for(financial_year: str) -> str:
    """The salary certificate's form number for the year: 16 under the 1961 Act, 130 under the 2025 Act."""
    return vocabulary.certificate_form(vocabulary.SALARY_CERTIFICATE, fy_label=financial_year)


def pan_in_name(file_name: str) -> Optional[str]:
    """The one PAN-shaped word in a file's name, upper-cased, or None where there is none or more than one."""
    found = {m.group(1) for m in _PAN_WORD.finditer((file_name or "").upper())}
    return next(iter(found)) if len(found) == 1 else None


def _now_iso() -> str:
    return ist_now().isoformat()


# ── reading ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def _employees(firm_id: str, client_id: str) -> list[dict]:
    """Every employee of the client, with the PAN each carries (read in pages: a client may have more than one page of them)."""
    db = db_provider.service_db_or_none()
    if db is None:
        return [dict(e) for e in _MOCK_EMPLOYEES.get((firm_id, client_id), [])]
    return fetch_all(lambda: (db.table("payroll_employees").select("id, name, pan, portal_enabled")
                              .eq("firm_id", firm_id).eq("client_id", client_id)),
                     label="salary_tds_certificates.employees")


def _match(employees: list[dict], pan: Optional[str]) -> tuple[Optional[str], Optional[str]]:
    """(employee id, why not) for a PAN read from a file's name."""
    if not pan:
        return None, "The file's name carries no single PAN."
    carrying = [e for e in employees if (e.get("pan") or "").strip().upper() == pan]
    if not carrying:
        return None, "No employee of this client carries the PAN in the file's name."
    if len(carrying) > 1:
        return None, "More than one employee of this client carries the PAN in the file's name."
    return str(carrying[0]["id"]), None


def window(firm_id: str, client_id: str, financial_year: Optional[str], *, limit: int, offset: int) -> tuple[list[dict], int]:
    """The client's certificates, newest uploaded first, as a window of `limit` from `offset`, with the total."""
    db = db_provider.service_db_or_none()
    if db is None:
        rows = [dict(r) for r in _MOCK if r["firm_id"] == firm_id and r["client_id"] == client_id
                and (financial_year is None or r["financial_year"] == financial_year)]
        rows.sort(key=lambda r: (str(r["created_at"]), str(r["id"])), reverse=True)
        return rows[offset:offset + limit], len(rows)
    q = (db.table("employee_tax_certificates")
         .select("id, client_id, employee_id, financial_year, form, file_name, storage_path, file_size_bytes, pan_in_name, status, "
                 "shown_at, withdrawn_at, uploaded_by, shown_by, withdrawn_by, created_at, updated_at", count="exact")
         .eq("firm_id", firm_id).eq("client_id", client_id))
    if financial_year:
        q = q.eq("financial_year", financial_year)
    res = q.order("created_at", desc=True).order("id").range(offset, offset + limit - 1).execute()
    return list(res.data or []), int(res.count or 0)


def one(firm_id: str, certificate_id: str) -> Optional[dict]:
    db = db_provider.service_db_or_none()
    if db is None:
        return next((dict(r) for r in _MOCK if r["id"] == certificate_id and r["firm_id"] == firm_id), None)
    rows = (db.table("employee_tax_certificates")
            .select("id, firm_id, client_id, employee_id, financial_year, form, file_name, storage_path, file_size_bytes, "
                    "pan_in_name, status, shown_at, withdrawn_at, uploaded_by, shown_by, withdrawn_by, created_at, updated_at")
            .eq("firm_id", firm_id).eq("id", certificate_id).limit(1).execute().data) or []
    return rows[0] if rows else None


def _shown_for(firm_id: str, client_id: str, employee_id: str, financial_year: str) -> list[dict]:
    """The certificates shown to one employee for one year (at most one, by migration 801's index)."""
    db = db_provider.service_db_or_none()
    if db is None:
        return [dict(r) for r in _MOCK if r["firm_id"] == firm_id and r["client_id"] == client_id
                and r.get("employee_id") == employee_id and r["financial_year"] == financial_year and r["status"] == "shown"]
    return list((db.table("employee_tax_certificates").select("id")
                 .eq("firm_id", firm_id).eq("client_id", client_id).eq("employee_id", employee_id)
                 .eq("financial_year", financial_year).eq("status", "shown").limit(5).execute().data) or [])


# ── writing ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def _insert(row: dict) -> dict:
    db = db_provider.service_db_or_none()
    if db is None:
        _MOCK.append(dict(row))
        return dict(row)
    made = db_provider.privileged_for(db).table("employee_tax_certificates").insert({
        "id": row["id"], "firm_id": row["firm_id"], "client_id": row["client_id"], "employee_id": row["employee_id"],
        "financial_year": row["financial_year"], "form": row["form"], "file_name": row["file_name"],
        "storage_path": row["storage_path"], "file_size_bytes": row["file_size_bytes"], "pan_in_name": row["pan_in_name"],
        "status": row["status"], "uploaded_by": row["uploaded_by"]}).execute().data
    return (made or [row])[0]


def _update(firm_id: str, certificate_id: str, change: dict, *, when_status: str) -> Optional[dict]:
    """Change a certificate that is still in `when_status`; None when it is not (somebody changed it first)."""
    db = db_provider.service_db_or_none()
    if db is None:
        for r in _MOCK:
            if r["id"] == certificate_id and r["firm_id"] == firm_id and r["status"] == when_status:
                r.update(change)
                return dict(r)
        return None
    done = (db_provider.privileged_for(db).table("employee_tax_certificates").update(change)
            .eq("firm_id", firm_id).eq("id", certificate_id).eq("status", when_status).execute().data) or []
    return done[0] if done else None


def _store(firm_id: str, client_id: str, path: str, content: bytes, content_type: str) -> None:
    db = db_provider.service_db_or_none()
    if db is None:
        _MOCK_FILES[path] = content
        return
    result = storage_folder(BUCKET, firm_id, client_id).upload(path, content, content_type)
    if getattr(result, "error", None):
        raise HTTPException(status_code=502, detail="The certificate could not be stored. Nothing was saved; try again.")


def _unstore(firm_id: str, client_id: str, path: str) -> None:
    db = db_provider.service_db_or_none()
    if db is None:
        _MOCK_FILES.pop(path, None)
        return
    storage_folder(BUCKET, firm_id, client_id).remove([path])


def _audit(current_user: dict, certificate_id: str, action: str, facts: dict) -> None:
    """Who did what to which certificate, in the firm's audit log. Never the PAN or the employee's name: the row keeps those."""
    log_event(current_user["firm_id"], "employee_tax_certificate", certificate_id, action,
              actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"), new_data=facts)


def _decorate(rows: list[dict], employees: list[dict]) -> list[dict]:
    """Each row with the name of the employee it is matched to and whether they can sign in to the portal yet."""
    by_id = {str(e["id"]): e for e in employees}
    out = []
    for r in rows:
        e = by_id.get(str(r.get("employee_id") or ""))
        out.append({**{k: v for k, v in r.items() if k not in ("storage_path", "firm_id")},
                    "employee_name": e.get("name") if e else None,
                    "employee_in_portal": bool(e.get("portal_enabled")) if e else None})
    return out


# ── the routes ───────────────────────────────────────────────────────────────────────────────────────────────────────

@router.get("")
def list_certificates(
    client_id: str = Query(...),
    financial_year: Annotated[OptionalFYLabel, Query()] = None,
    limit: int = Query(200, ge=1, le=MAX_PAGE),
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(rbac("payroll", "read")),
):
    """The client's uploaded certificates, newest first, as a window with its total; each with whom it is matched to and whether it
    is held, shown or withdrawn."""
    assert_client_access(current_user, client_id)
    firm_id = current_user["firm_id"]
    rows, total = window(firm_id, client_id, financial_year, limit=limit, offset=offset)
    data = _decorate(rows, _employees(firm_id, client_id) if rows else [])
    if data:
        personal_data_access.record(current_user, kind="payroll", what="salary TDS certificates (list)",
                                    route="/api/payroll/tax-certificates", client_id=client_id,
                                    record_type="employee_tax_certificate")
    return api_response(True, {"rows": data, "total": total, "returned": len(data), "offset": offset, "limit": limit,
                               "form": form_for(financial_year) if financial_year else None})


@router.post("")
def upload_certificates(
    client_id: Annotated[str, Form()],
    financial_year: Annotated[FYLabel, Form()],
    files: Annotated[list[UploadFile], File()],
    current_user: dict = Depends(rbac("payroll", "write")),
):
    """Upload the TRACES certificates of a client's employees for a year (PDFs, up to 100 at a time). Each is matched by the PAN in
    its name, or kept as not matched; every one is held until a member shows it. A file that cannot be read is refused on its own
    and the others are kept."""
    assert_client_access(current_user, client_id)
    if not files:
        raise HTTPException(status_code=422, detail="Choose at least one certificate to upload.")
    if len(files) > MAX_FILES:
        raise HTTPException(status_code=422, detail=f"Upload at most {MAX_FILES} certificates at a time.")
    firm_id = current_user["firm_id"]
    form = form_for(financial_year)
    employees = _employees(firm_id, client_id)
    folder = f"{firm_id}/{safe_path_segment(client_id, field='client_id')}/{FOLDER}/{financial_year}"
    kept, refused = [], []
    for upload in files:
        shown_name = (upload.filename or "certificate.pdf")[:200]
        try:
            accepted = accept_upload(upload, max_bytes=MAX_BYTES, allowed=("pdf",),
                                     message="A certificate can be at most 5 MB.")
        except UploadRejected as e:
            refused.append({"file_name": shown_name, "reason": e.detail})
            continue
        pan = pan_in_name(accepted.display_name)
        employee_id, why_not = _match(employees, pan)
        row = {"id": str(uuid4()), "firm_id": firm_id, "client_id": client_id, "employee_id": employee_id,
               "financial_year": financial_year, "form": form, "file_name": accepted.display_name[:200],
               "storage_path": f"{folder}/{uuid4().hex}_{accepted.storage_name}", "file_size_bytes": len(accepted.content),
               "pan_in_name": pan, "status": "held", "shown_at": None, "withdrawn_at": None, "uploaded_by": current_user["id"],
               "shown_by": None, "withdrawn_by": None, "created_at": _now_iso(), "updated_at": _now_iso()}
        _store(firm_id, client_id, row["storage_path"], accepted.content, accepted.content_type)
        try:
            made = _insert(row)
        except Exception:
            # The file is stored and the row could not be written: it must not stay in storage with nothing naming it.
            _unstore(firm_id, client_id, row["storage_path"])
            raise
        kept.append({**made, "why_not_matched": why_not})
        _audit(current_user, row["id"], "upload", {"client_id": client_id, "financial_year": financial_year, "form": form,
                                                   "matched": employee_id is not None})
    data = _decorate(kept, employees)
    for d, k in zip(data, kept, strict=True):
        d["why_not_matched"] = k["why_not_matched"]
    return api_response(True, {"rows": data, "kept": len(data), "matched": sum(1 for d in data if d["employee_id"]),
                               "not_matched": sum(1 for d in data if not d["employee_id"]), "refused": refused, "form": form})


class AssignIn(BaseModel):
    employee_id: Optional[str] = Field(None, description="The employee of the certificate's client it belongs to; null to unassign.")


@router.patch("/{certificate_id}")
def assign_certificate(certificate_id: str, body: AssignIn, current_user: dict = Depends(rbac("payroll", "write"))):
    """Say which of the client's employees a held certificate belongs to (or that it is nobody's yet)."""
    firm_id = current_user["firm_id"]
    found = one(firm_id, certificate_id)
    if not found:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    assert_client_access(current_user, found["client_id"], detail=NOT_FOUND)
    if found["status"] != "held":
        raise HTTPException(status_code=409, detail="Only a held certificate can be assigned: withdraw it and upload it again.")
    if body.employee_id is not None and not any(str(e["id"]) == body.employee_id
                                                for e in _employees(firm_id, found["client_id"])):
        raise HTTPException(status_code=422, detail="That employee is not an employee of this certificate's client.")
    done = _update(firm_id, certificate_id, {"employee_id": body.employee_id, "updated_at": _now_iso()}, when_status="held")
    if not done:
        raise HTTPException(status_code=409, detail="The certificate changed while you were assigning it. Reload and try again.")
    _audit(current_user, certificate_id, "assign", {"assigned": body.employee_id is not None})
    return api_response(True, _decorate([done], _employees(firm_id, found["client_id"]))[0])


class ShowIn(BaseModel):
    certificate_ids: list[str] = Field(..., min_length=1, max_length=MAX_PAGE)


def _register_db():
    """The TDS certificate register (`tds_certificates`, migration 037) is written by the privileged client (migration 593),
    labelled with the person of the request so its edit log names who marked the row (`privileged_for`); None in mock mode. One
    name for it, so a test can point the show door's register write elsewhere."""
    return db_provider.privileged_for(None)

#: The register's type for a salary certificate it can hold. Its type check (migration 037) admits 16, 16A, 16B and 16C and not the
#: 2025 Act's 130, so a year under that Act is said and not marked (the rest of POST-A-623, which needs the check widened first).
REGISTER_SALARY_TYPE = "16"

#: Statuses the register's row may move to issued from: a row already issued or downloaded is left as it is.
REGISTER_OPEN_STATUSES = ("pending", "generated")


def _mark_register_issued(firm_id: str, certificate: dict, pan: Optional[str], when: str) -> dict:
    """The register's row for the certificate just shown (client, the employee's PAN, the year, Form 16) set to issued, with the
    moment (POST-A-623): showing it to the employee is issuing it. What happened is said on the answer, never silently skipped."""
    answer = {"id": certificate["id"], "register": "not_marked", "why": None}
    # Every year's salary certificate is stored under the 1961-Act key "16", Form 130 included: the register translates at the
    # boundary and never rekeys a store (`routers/tds_workspace._certificate_display` names the year's own form), so a year under
    # the 2025 Act is marked like any other. It used to be skipped "until the type check is widened", which it never needed to be
    # (POST-A-623).
    if not pan:
        answer["why"] = "The employee has no PAN on record, so the register's row for the certificate could not be found."
        return answer
    db = _register_db()
    if db is None:
        answer["why"] = "The TDS certificate register is not reachable here, so nothing was marked there."
        return answer
    try:
        marked = (db.table("tds_certificates").update({"status": "issued", "issued_at": when, "updated_at": when})
                  .eq("firm_id", firm_id).eq("client_id", certificate["client_id"]).eq("deductee_pan", pan)
                  .eq("financial_year", certificate["financial_year"]).eq("certificate_type", REGISTER_SALARY_TYPE)
                  .in_("status", list(REGISTER_OPEN_STATUSES)).execute().data) or []
    except Exception as exc:  # the certificate is shown either way; a register write that failed is reported, not hidden
        capture_soft_failure(exc, operation="salary_tds_certificates.register_issued", certificate_id=certificate["id"])
        answer["why"] = "The TDS certificate register could not be updated just now; mark the row issued on the TDS screen."
        return answer
    if marked:
        answer["register"] = "marked"
    else:
        answer["why"] = ("No pending row for this employee and year is in the TDS certificate register, so nothing was marked "
                         "there.")
    return answer


@router.post("/show")
def show_certificates(body: ShowIn, current_user: dict = Depends(rbac("payroll", "finalize"))):
    """Show held, matched certificates to their employees in the portal. A certificate already shown to the same employee for the
    same year is withdrawn first, so the employee sees the newer one. Each certificate that cannot be shown says why, and each one
    shown says whether its row in the TDS certificate register was marked issued (POST-A-623)."""
    firm_id = current_user["firm_id"]
    shown, not_shown, asked = [], [], set()
    register: list[dict] = []
    pans: dict[str, dict[str, str]] = {}
    for certificate_id in dict.fromkeys(body.certificate_ids):
        found = one(firm_id, certificate_id)
        if not found:
            not_shown.append({"id": certificate_id, "reason": NOT_FOUND})
            continue
        if found["client_id"] not in asked:
            assert_client_access(current_user, found["client_id"], detail=NOT_FOUND)
            asked.add(found["client_id"])
        if found["status"] != "held":
            not_shown.append({"id": certificate_id, "reason": "It is not held: it has been shown or withdrawn already."})
            continue
        if not found.get("employee_id"):
            not_shown.append({"id": certificate_id, "reason": "It is not matched to an employee yet: assign it first."})
            continue
        for e in _shown_for(firm_id, found["client_id"], found["employee_id"], found["financial_year"]):
            if e["id"] != certificate_id:
                now = _now_iso()
                if _update(firm_id, e["id"], {"status": "withdrawn", "withdrawn_at": now, "withdrawn_by": current_user["id"],
                                              "updated_at": now}, when_status="shown"):
                    _audit(current_user, e["id"], "withdraw", {"replaced_by": certificate_id})
        now = _now_iso()
        done = _update(firm_id, certificate_id, {"status": "shown", "shown_at": now, "shown_by": current_user["id"],
                                                 "updated_at": now}, when_status="held")
        if not done:
            not_shown.append({"id": certificate_id, "reason": "It changed while it was being shown. Reload and try again."})
            continue
        shown.append(certificate_id)
        _audit(current_user, certificate_id, "show", {"financial_year": found["financial_year"]})
        if found["client_id"] not in pans:
            pans[found["client_id"]] = {str(e["id"]): (e.get("pan") or "").strip().upper()
                                        for e in _employees(firm_id, found["client_id"])}
        register.append(_mark_register_issued(firm_id, found, pans[found["client_id"]].get(str(found["employee_id"])) or None,
                                              now))
    return api_response(True, {"shown": shown, "not_shown": not_shown, "register": register})


@router.post("/{certificate_id}/withdraw")
def withdraw_certificate(certificate_id: str, current_user: dict = Depends(rbac("payroll", "finalize"))):
    """Stop showing a certificate to its employee. It is kept, withdrawn, with when and by whom."""
    firm_id = current_user["firm_id"]
    found = one(firm_id, certificate_id)
    if not found:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    assert_client_access(current_user, found["client_id"], detail=NOT_FOUND)
    if found["status"] != "shown":
        raise HTTPException(status_code=409, detail="Only a certificate that is shown can be withdrawn.")
    now = _now_iso()
    done = _update(firm_id, certificate_id, {"status": "withdrawn", "withdrawn_at": now, "withdrawn_by": current_user["id"],
                                             "updated_at": now}, when_status="shown")
    if not done:
        raise HTTPException(status_code=409, detail="The certificate changed while you were withdrawing it. Reload and try again.")
    _audit(current_user, certificate_id, "withdraw", {})
    return api_response(True, _decorate([done], _employees(firm_id, found["client_id"]))[0])


@router.delete("/{certificate_id}")
def delete_certificate(certificate_id: str, current_user: dict = Depends(rbac("payroll", "write"))):
    """Delete a held certificate uploaded by mistake, with its file. One that has been shown is withdrawn, never deleted."""
    firm_id = current_user["firm_id"]
    found = one(firm_id, certificate_id)
    if not found:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    assert_client_access(current_user, found["client_id"], detail=NOT_FOUND)
    if found["status"] != "held":
        raise HTTPException(status_code=409, detail="A certificate that has been shown is withdrawn, not deleted.")
    db = db_provider.service_db_or_none()
    if db is None:
        _MOCK[:] = [r for r in _MOCK if not (r["id"] == certificate_id and r["status"] == "held")]
        gone = True
    else:
        gone = bool((db_provider.privileged_for(db).table("employee_tax_certificates").delete()
                     .eq("firm_id", firm_id).eq("id", certificate_id).eq("status", "held").execute().data) or [])
    if not gone:
        raise HTTPException(status_code=409, detail="The certificate changed while you were deleting it. Reload and try again.")
    try:
        _unstore(firm_id, found["client_id"], found["storage_path"])
    except Exception as leftover:  # noqa: BLE001 - the row is gone; a file left behind (or a key outside the row's own folder,
        # which names nothing of this client's and is not touched) names nobody, and is reported rather than turned into a 500
        capture_soft_failure(leftover, operation="salary_tds_certificates.delete_file", firm_id=firm_id,
                             certificate_id=certificate_id)
    _audit(current_user, certificate_id, "delete", {"financial_year": found["financial_year"]})
    return api_response(True, {"deleted": certificate_id})


@router.get("/{certificate_id}/download-url")
def certificate_download_url(certificate_id: str, current_user: dict = Depends(rbac("payroll", "read"))):
    """A short-lived link to open an uploaded certificate. Recorded as a read of the employee's payroll record before it leaves."""
    firm_id = current_user["firm_id"]
    found = one(firm_id, certificate_id)
    if not found:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    assert_client_access(current_user, found["client_id"], detail=NOT_FOUND)
    db = db_provider.service_db_or_none()
    if db is None:
        url = None
    else:
        try:
            signed = storage_folder(BUCKET, firm_id, found["client_id"]).create_signed_url(found["storage_path"], LINK_SECONDS)
        except StoragePathRefused as refused:
            raise HTTPException(status_code=404, detail=NOT_FOUND) from refused
        url = signed.get("signedURL") if isinstance(signed, dict) else None
    personal_data_access.record(current_user, kind="payroll", what=f"salary TDS certificate: {found['file_name']}",
                                route="/api/payroll/tax-certificates/{certificate_id}/download-url",
                                client_id=found["client_id"], record_type="employee_tax_certificate", record_id=certificate_id)
    return api_response(True, {"download_url": url})
