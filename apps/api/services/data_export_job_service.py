"""A books export prepared in the background, for one client or the whole firm, and kept for seven days (POST-A-205, slice 5, migration 836).

The request records a job and returns; the build runs on a thread of its own (started by the request) or, after a restart, on the
scheduler's minute tick, which also marks a job left running by a server that went away as failed and removes files whose seven days
are up. Those three read across firms, so they are the job runner's (`jobs/data_export_job`); this module does one job's work. The build of one client's books is `services/client_books_export_service.build`, unchanged: a whole-firm export is that build
run for each client in turn, its files copied under `clients/<name>-<id>/` in one ZIP with a firm manifest that says, for each client,
what was written, what the build found wrong with itself, or why that client was refused or stopped.

WHAT IS CARRIED FROM THE REQUEST TO THE BUILD: the tiers the person may read (a Partner blocked from a tier on the Team screen is not handed
it by the background build either) and who asked. The audit rows are `audit_log` rows written through the service client, and the request
row is written before the job: if it cannot be written, nothing is queued (`routers/data_export` refuses, as the synchronous export does).

THE FILE is stored in the private bucket `data-exports` under `{firm_id}/exports/{job_id}.zip` through `core/storage_door`, and opened only
through a link the API signs for ten minutes after asking who is asking; the link is a read of every client in the file, so it is recorded
per client before it is handed over (`personal_data_access`). Every statement names the firm.
"""
from __future__ import annotations

import hashlib
import io
import json
import logging
import zipfile
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from fastapi import HTTPException

from core import db_provider
from core.ist_clock import ist_now
from core.storage_door import storage_folder
from domain.reporting.export_document import ExportRefused
from services import audit_service
from services import client_books_export_service as books

_logger = logging.getLogger("caflow.data_export_jobs")

BUCKET = "data-exports"
KEEP_DAYS = 7
LINK_SECONDS = 600
#: How long one client's build may take in the background. The request's ninety seconds was the worker's limit; a background build has
#: no request to keep, but a build that never ends holds the firm's one export slot, so it still stops.
BACKGROUND_DEADLINE_SECONDS = 900
#: A job still running this long after it started belonged to a server that went away.
ABANDONED_AFTER = timedelta(hours=2)

_prod_db = db_provider.service_db_or_none


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _folder(firm_id: str):
    return storage_folder(BUCKET, firm_id, "exports")


def _path(firm_id: str, job_id: str) -> str:
    return f"{firm_id}/exports/{job_id}.zip"


def _public(row: dict, names: dict[str, str]) -> dict:
    cid = row.get("client_id")
    return {"id": row.get("id"), "client_id": cid, "client_name": names.get(str(cid)) if cid else None,
            "scope": "client" if cid else "firm", "status": row.get("status"), "requested_at": row.get("requested_at"),
            "finished_at": row.get("finished_at"), "file_bytes": row.get("file_bytes"), "file_sha256": row.get("file_sha256"),
            "summary": row.get("summary"), "error": row.get("error"), "expires_at": row.get("expires_at")}


def _client_names(db, firm_id: str, ids: set[str]) -> dict[str, str]:
    if not ids:
        return {}
    rows = (db.table("clients").select("id, client_name, legal_name").eq("firm_id", firm_id).in_("id", sorted(ids))
            .execute().data or [])
    return {str(r["id"]): r.get("client_name") or r.get("legal_name") or "A client" for r in rows}


def request(db, current_user: dict, client_id: Optional[str], readable_tiers: frozenset[str]) -> dict:
    """Queue one export. One at a time per firm: a second while one is queued or running is refused in words."""
    firm_id = current_user["firm_id"]
    try:
        written = db.table("data_export_jobs").insert({
            "firm_id": firm_id, "client_id": client_id, "status": "queued", "readable_tiers": sorted(readable_tiers),
            "requested_by": current_user.get("id"),
        }).execute()
    except Exception as exc:  # noqa: BLE001 - the unique index answers a second export while one is in hand
        if "uq_data_export_jobs_one_active_per_firm" in str(exc):
            raise HTTPException(status_code=409, detail="An export for this firm is already being prepared. Wait for it to finish, then ask again.") from exc
        raise
    row = (written.data or [{}])[0]
    names = _client_names(db, firm_id, {str(client_id)} if client_id else set())
    return _public(row, names)


def jobs(db, firm_id: str, limit: int = 20) -> list[dict]:
    """The firm's latest exports, newest first."""
    rows = (db.table("data_export_jobs")
            .select("id, client_id, status, requested_at, finished_at, file_bytes, file_sha256, summary, error, expires_at")
            .eq("firm_id", firm_id).order("requested_at", desc=True).order("id", desc=True).limit(limit).execute().data or [])
    names = _client_names(db, firm_id, {str(r["client_id"]) for r in rows if r.get("client_id")})
    return [_public(r, names) for r in rows]


def own_job(db, firm_id: str, job_id: str) -> dict:
    rows = (db.table("data_export_jobs")
            .select("id, firm_id, client_id, status, readable_tiers, requested_by, requested_at, finished_at, file_path, file_bytes, "
                    "file_sha256, summary, error, expires_at")
            .eq("firm_id", firm_id).eq("id", job_id).limit(1).execute().data or [])
    if not rows:
        raise HTTPException(status_code=404, detail="Export not found")
    return rows[0]


def link(db, firm_id: str, job_id: str) -> tuple[dict, str]:
    """(the job, a link to its file for ten minutes). Only a finished export whose seven days are not up has a file."""
    job = own_job(db, firm_id, job_id)
    if job.get("status") != "done":
        raise HTTPException(status_code=409, detail={"queued": "This export has not started yet.", "running": "This export is still being prepared.",
                                                    "failed": "This export failed, so there is no file. Ask for a new one.",
                                                    "expired": "This export's seven days are up and its file was removed. Ask for a new one."}
                            .get(str(job.get("status")), "This export has no file."))
    expires = _parse(job.get("expires_at"))
    if expires is None or expires <= _now():
        raise HTTPException(status_code=409, detail="This export's seven days are up. Ask for a new one.")
    signed = _folder(firm_id).create_signed_url(job["file_path"], LINK_SECONDS)
    url = signed.get("signedURL") or signed.get("signedUrl") if isinstance(signed, dict) else None
    if not url:
        raise HTTPException(status_code=503, detail="The link to this export could not be made just now. Try again in a moment.")
    return job, url


def _parse(value) -> Optional[datetime]:
    if not value:
        return None
    try:
        out = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        # An unreadable stamp is no stamp: the callers treat None as "past" (an export that cannot be dated has no link, and a
        # running job that cannot be dated is treated as abandoned), never as a time still to come.
        return None
    return out if out.tzinfo else out.replace(tzinfo=timezone.utc)


# ── the build ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _say(firm_id: str, job: dict, action: str, detail: dict, actor_auth: Optional[str]) -> None:
    audit_service.log_event(firm_id, "books_export_job", job["id"], action, actor_id=actor_auth, new_data=detail,
                            metadata={"client_id": job.get("client_id"), "scope": "client" if job.get("client_id") else "firm"})


def _auth_id(db, firm_id: str, user_id: Optional[str]) -> Optional[str]:
    if not user_id:
        return None
    rows = db.table("users").select("auth_user_id").eq("firm_id", firm_id).eq("id", user_id).limit(1).execute().data or []
    return (rows[0] if rows else {}).get("auth_user_id")


def _firm_clients(db, firm_id: str) -> list[dict]:
    from core.db_paging import fetch_all
    rows = fetch_all(lambda: db.table("clients").select("id, client_name, legal_name").eq("firm_id", firm_id), "id",
                     label="clients.for_export")
    return sorted(rows, key=lambda r: (str(r.get("client_name") or r.get("legal_name") or "").lower(), str(r["id"])))


def build_firm(db, firm_id: str, clients: list[dict], *, exported_by: Optional[str], readable: frozenset[str],
               build_one: Optional[Callable] = None) -> tuple[bytes, dict]:
    """One ZIP holding each client's books under `clients/<name>-<id8>/`, and a firm manifest naming what happened to each client."""
    build_one = build_one or books.build
    out = io.BytesIO()
    summary: list[dict] = []
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for c in clients:
            name = c.get("client_name") or c.get("legal_name") or "client"
            folder = f"clients/{books._slug(name)}-{str(c['id'])[:8]}/"
            entry = {"client_id": str(c["id"]), "client_name": name, "folder": folder}
            try:
                result = build_one(db, firm_id, str(c["id"]), exported_by=exported_by, readable_tiers=readable,
                                   deadline_seconds=BACKGROUND_DEADLINE_SECONDS)
            except ExportRefused as e:          # ExportStopped is one too: both are answers in words
                entry.update(status="left out", reason=str(e))
                summary.append(entry)
                continue
            with zipfile.ZipFile(io.BytesIO(result.content)) as inner:
                for member in inner.namelist():
                    zf.writestr(folder + member, inner.read(member))
            entry.update(status="written", files=len(result.manifest.get("files", [])),
                         rows=sum(f.get("rows", 0) for f in result.manifest.get("files", [])), problems=result.problems)
            summary.append(entry)
        manifest = {"schema": "practicesync-firm-books-export/1", "firm_id": firm_id, "exported_by": exported_by,
                    "prepared_at": ist_now().isoformat(), "clients": summary,
                    "note": "Each client's folder holds that client's own books export with its own manifest.json and README.txt. "
                            "A client marked 'left out' was refused or stopped by its own build, for the reason given; nothing of it is here."}
        zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"))
        zf.writestr("README.txt", (
            "This is the whole firm's books export.\n\n"
            + "\n".join(f"- {s['client_name']}: {s['status']}" + (f" ({s['reason']})" if s.get("reason") else "") for s in summary)
            + "\n\nEach client's folder carries its own README.txt saying what is and is not in it.\n").encode("utf-8"))
    return out.getvalue(), {"clients": summary}


def build_and_store(db, job: dict) -> str:
    """Build one claimed export, store its file and mark it done, or mark it failed in words. Never raises; returns the job's id.
    The claim (moving it from queued to running only while it is still queued) is the job runner's (`jobs/data_export_job`)."""
    firm_id = job["firm_id"]
    actor = _auth_id(db, firm_id, job.get("requested_by"))
    readable = frozenset(job.get("readable_tiers") or []) & frozenset(books.TIERS)
    try:
        if job.get("client_id"):
            result = books.build(db, firm_id, str(job["client_id"]), exported_by=actor, readable_tiers=readable,
                                 deadline_seconds=BACKGROUND_DEADLINE_SECONDS)
            content = result.content
            summary = {"files": len(result.manifest.get("files", [])),
                       "rows": sum(f.get("rows", 0) for f in result.manifest.get("files", [])), "problems": result.problems}
        else:
            content, summary = build_firm(db, firm_id, _firm_clients(db, firm_id), exported_by=actor, readable=readable)
        path = _path(firm_id, job["id"])
        stored = _folder(firm_id).upload(path, content, "application/zip")
        if getattr(stored, "error", None):
            raise RuntimeError("the file could not be stored")
        sha = hashlib.sha256(content).hexdigest()
        finished = _now()
        db.table("data_export_jobs").update({
            "status": "done", "finished_at": finished.isoformat(), "file_path": path, "file_bytes": len(content), "file_sha256": sha,
            "summary": summary, "expires_at": (finished + timedelta(days=KEEP_DAYS)).isoformat(),
        }).eq("id", job["id"]).eq("firm_id", firm_id).execute()
        _say(firm_id, job, "export_completed", {"bytes": len(content), "zip_sha256": sha}, actor)
    except ExportRefused as e:
        _fail(db, job, str(e), actor)
    except Exception as e:  # noqa: BLE001 - a failed build is recorded on the job in words, never left running
        _logger.error("caflow.data_export_jobs: job %s failed: %s", job["id"], e, exc_info=True)
        _fail(db, job, "The export failed while it was being prepared. It has been logged; ask for a new one.", actor)
    return job["id"]


def remove_expired_file(db, job: dict) -> bool:
    """Remove one export's file whose seven days are up and mark it expired. False when the file could not be removed (the row stays
    done and the next tick tries again)."""
    try:
        if job.get("file_path"):
            _folder(job["firm_id"]).remove([job["file_path"]])
    except Exception:  # noqa: BLE001 - a file not removed now is tried again on the next tick, so the row stays done
        _logger.warning("caflow.data_export_jobs: could not remove the file of job %s", job["id"], exc_info=True)
        return False
    db.table("data_export_jobs").update({"status": "expired", "file_path": None}).eq("id", job["id"]).eq("firm_id", job["firm_id"]).execute()
    return True


def _fail(db, job: dict, reason: str, actor: Optional[str]) -> None:
    try:
        db.table("data_export_jobs").update({"status": "failed", "finished_at": _now().isoformat(), "error": reason[:2000]}) \
            .eq("id", job["id"]).eq("firm_id", job["firm_id"]).execute()
    except Exception:  # noqa: BLE001 - the tick's abandoned-job sweep catches a row this could not mark
        _logger.warning("caflow.data_export_jobs: could not mark job %s failed", job["id"], exc_info=True)
    _say(job["firm_id"], job, "export_failed", {"reason": reason}, actor)
