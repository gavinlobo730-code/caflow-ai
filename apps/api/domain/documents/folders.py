"""The folder a client's document is filed in (POST-A-203).

A folder is a slash path within one client ("Audit 2025-26/Bank"), and None is the client's top level. It is a LABEL on the
record and never a storage path: the file stays at `{firm_id}/{client_id}/...`, which migration 469's Storage policies read,
so moving a document changes this label and nothing in Storage. The rule here is the one migration 834's CHECK
(`client_documents_folder_is_a_path`) holds, so a value this module accepts is one the database stores; the database is the
backstop for a value written some other way.
"""
from __future__ import annotations

import re
from typing import Optional

MAX_LENGTH = 200
MAX_DEPTH = 6
MAX_SEGMENT = 60

#: A control character, or a character that would read as a path of its own (a backslash) inside a segment.
_FORBIDDEN = re.compile(r"[\x00-\x1f\x7f\\]")


class FolderRefused(ValueError):
    """A folder this module will not store, with the sentence that says why."""


def normalise(text: Optional[str]) -> Optional[str]:
    """The folder to store for what a person typed, or None for the top level.

    Each segment is trimmed and runs of spaces are folded to one, so "Audit / Bank" and "Audit/Bank" are one folder. An empty
    segment ("Audit//Bank"), more than six levels, a segment over sixty characters, a whole path over two hundred, a control
    character or a backslash is refused with a sentence, never silently changed into some other folder."""
    if text is None:
        return None
    raw = str(text).strip().strip("/").strip()
    if not raw:
        return None
    if _FORBIDDEN.search(raw):
        raise FolderRefused("A folder name cannot contain a backslash or a control character.")
    segments = [re.sub(r"\s+", " ", part).strip() for part in raw.split("/")]
    if any(not part for part in segments):
        raise FolderRefused("A folder path cannot have an empty level: remove the extra slash.")
    if any(part in (".", "..") for part in segments):
        raise FolderRefused("A folder cannot be named . or ..")
    if len(segments) > MAX_DEPTH:
        raise FolderRefused(f"A folder can be at most {MAX_DEPTH} levels deep.")
    if any(len(part) > MAX_SEGMENT for part in segments):
        raise FolderRefused(f"Each folder name can be at most {MAX_SEGMENT} characters.")
    folder = "/".join(segments)
    if len(folder) > MAX_LENGTH:
        raise FolderRefused(f"A folder path can be at most {MAX_LENGTH} characters.")
    return folder


def in_use(folders: list[Optional[str]]) -> list[str]:
    """Every folder the documents are in, with each parent level listed too ("Audit" for "Audit/Bank"), sorted without case,
    so a screen can draw the tree from this list alone."""
    found: set[str] = set()
    for folder in folders:
        if not folder:
            continue
        parts = folder.split("/")
        for depth in range(1, len(parts) + 1):
            found.add("/".join(parts[:depth]))
    return sorted(found, key=lambda f: (f.lower(), f))
