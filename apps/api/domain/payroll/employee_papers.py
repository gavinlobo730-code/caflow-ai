"""The papers kept with an employee's record: an appointment letter, a proof of identity or of address (POST-A-736, the sixth place). Pure.

WHY THEY ARE NOT THE OTHER RECORDS' PAPERS
    Every other record keeps a paper by naming a document of the client's store, which everyone who works on the client reads. An employee's PAN card is
    the payroll tier's alone, so it is not put in that store: the file goes into a folder of its own and this list, on the employee's own row
    (`payroll_employees.attachments`, migration 922), is the only thing that names it. `domain/attachments` is therefore not used, except for its rule
    about a name, which is the same.

WHAT ONE ENTRY IS
    {id, kind, name, path, size, added_at, added_by}: what it is, what it is called, where the file is and who put it there. `path` never leaves the
    server (`shown`): a link is asked for when somebody opens the paper, and that is recorded.
"""
from __future__ import annotations

from typing import Any, Iterable, Optional

from domain.attachments import MAX_ATTACHMENTS, AttachmentError, _validate_name

#: What a paper is, in the words the screen offers. The key is stored, so a word may be changed and a key may not.
KINDS: dict[str, str] = {
    "appointment_letter": "Appointment letter",
    "identity_proof": "Proof of identity",
    "address_proof": "Proof of address",
    "bank_proof": "Bank account proof",
    "pf_joint_option": "Joint option for provident fund or pension",
    "other": "Other",
}


def stored(raw: Any) -> list[dict]:
    """The entries on the row. One that does not name a file of its own is left out: it could be neither opened nor taken off."""
    return [dict(r) for r in raw if isinstance(r, dict) and r.get("id") and r.get("path")] if isinstance(raw, list) else []


def shown(entry: dict) -> dict:
    return {"id": entry["id"], "kind": entry.get("kind"), "kind_words": KINDS.get(str(entry.get("kind")), KINDS["other"]), "name": entry.get("name"),
            "size": entry.get("size"), "added_at": entry.get("added_at")}


def one(raw: Any, paper_id: str) -> Optional[dict]:
    return next((e for e in stored(raw) if str(e["id"]) == paper_id), None)


def problem(raw: Any, kind: str, name: str) -> Optional[str]:
    """Why a paper cannot be added, in words, or None."""
    if kind not in KINDS:
        return "Say what this paper is: " + ", ".join(w.lower() for w in KINDS.values()) + "."
    if len(raw or []) >= MAX_ATTACHMENTS:
        return f"An employee's record keeps at most {MAX_ATTACHMENTS} papers. Take one off first."
    try:
        _validate_name(name)
    except AttachmentError as exc:
        return str(exc)
    return None


def without(raw: Iterable, paper_id: str) -> list:
    """The list as stored, less one paper. An entry this module cannot read stays where it is."""
    return [e for e in (raw or []) if not (isinstance(e, dict) and str(e.get("id")) == paper_id)]
