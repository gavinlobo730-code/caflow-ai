"""
Knowledge Base + Client Instructions (Amendment v1.1 FR-KB, Batch 6).

Operational, lightweight (NOT a wiki). Reuses Postgres storage and a substring search (no full-text index, no vectors),
RLS, the role/assignment model, internal_client_service (G1), timeline_service,
and audit_service. Tables (knowledge_articles / knowledge_article_versions /
client_instructions) were created in migration 073; assignment-gated RLS in 079.

Security note: the backend uses the SERVICE_ROLE key (RLS bypassed), so the
visibility helpers here are the PRIMARY control; migration 079 RLS is defense-in-depth.

Validated model:
- Partner: firm-wide. Manager/Executive/Reviewer: the clients assigned to them. Client: none. (A Manager was firm-wide here and nowhere else
  until 877; the owner decided on 01-12-2026 that a Manager sees the articles of their own clients, POST-B-029.)
- Internal practice client KB/instructions: Partner-only (G1).
- Articles authored by Manager+; client instructions by Executive+ (Executive only
  for assigned clients). Reviewer read-only. No acknowledgement/completion.
"""
import os
import logging
from datetime import datetime, timezone
from typing import Optional

from fastapi import HTTPException

from services.internal_client_service import is_internal_client
from services.numbering import is_unique_violation
from core import db_provider
from core.db_paging import fetch_all, fetch_all_in
from core.observability import capture_soft_failure

_USE_MOCK = not os.environ.get("SUPABASE_URL")
_logger = logging.getLogger("caflow.knowledge")

_FIRMWIDE_ROLES = {"partner", "owner"}   # see client-scoped content firm-wide (core.authz's rule, POST-B-029)
_ASSIGNED_ROLES = {"manager", "executive", "staff", "article", "reviewer", "viewer"}   # see their assigned clients' content
_PARTNER_ROLES = {"partner", "owner"}


_db = db_provider.request_db


def _role(current_user: dict) -> str:
    return str(current_user.get("role", "")).strip().lower()


# ── Visibility / authoring helpers (pure; the PRIMARY enforcement) ───────────

def can_view_client_content(current_user: dict, client_id: Optional[str],
                            is_internal: bool, is_assigned: bool) -> bool:
    """Read visibility for a client-scoped article or instruction."""
    role = _role(current_user)
    if is_internal:                       # G1 overrides everything
        return role in _PARTNER_ROLES
    if role in _FIRMWIDE_ROLES:
        return True
    if role in _ASSIGNED_ROLES:
        return is_assigned
    return False                          # Client / unknown: none


def can_write_instruction(current_user: dict, is_internal: bool, is_assigned: bool) -> bool:
    """Write/edit a client instruction (Executive+; Executive only if assigned)."""
    role = _role(current_user)
    if is_internal:
        return role in _PARTNER_ROLES
    if role in _FIRMWIDE_ROLES:
        return True
    if role in ("manager", "executive", "staff", "article"):
        return is_assigned
    return False                          # Reviewer/Viewer/Client: read-only


def next_version(current_version: int) -> int:
    return int(current_version or 0) + 1


# ── Assignment lookup ────────────────────────────────────────────────────────

def is_assigned(firm_id: str, user_id: Optional[str], client_id: Optional[str]) -> bool:
    # M2: delegate to the central authorization engine — single source of truth
    # for client-assignment (no duplicated query logic).
    from core.authz import is_client_assigned
    return is_client_assigned(user_id, client_id, firm_id)


def _assert_client_access(current_user: dict, client_id: str, *, write: bool = False,
                          hide_as: Optional[str] = None) -> None:
    """Refuse a caller who may not act on this client's knowledge.

    `hide_as` is for a row looked up BY ID: when the caller may not even VIEW the client's content, the refusal is a 404 with
    this text, word for word what a row that does not exist answers, so a 403 (or a different 404 body) cannot tell a real
    article id from an invented one (POST-A-017). A caller who can view the row but may not write it still gets the 403: they
    can already read the article, so the refusal discloses nothing."""
    firm_id = current_user.get("firm_id")
    internal = is_internal_client(client_id, firm_id)
    assigned = is_assigned(firm_id, current_user.get("id"), client_id)
    can_view = can_view_client_content(current_user, client_id, internal, assigned)
    ok = can_write_instruction(current_user, internal, assigned) if write else can_view
    if not ok:
        if hide_as is not None and not can_view:
            raise HTTPException(status_code=404, detail=hide_as)
        # 404 for internal client (don't disclose); 403 otherwise.
        raise HTTPException(status_code=404 if internal else 403,
                            detail="Not found" if internal else "Not authorised for this client")
    # A member a Partner made read-only on the client reads its articles and changes none, an article found by its id included: the
    # router guard sees only a client named in the request (POST-A-880).
    from core.authz import assert_may_change_client
    assert_may_change_client(current_user, client_id)


# ── Knowledge articles (DB CRUD; thin) ───────────────────────────────────────

def create_article(current_user: dict, scope: str, title: str, content: str,
                   department: Optional[str] = None, client_id: Optional[str] = None,
                   tags: Optional[list] = None) -> dict:
    firm_id = current_user.get("firm_id")
    if scope == "client":
        if not client_id:
            raise HTTPException(status_code=422, detail="client_id required for client-scoped article")
        _assert_client_access(current_user, client_id, write=False)  # must be visible to author
        if is_internal_client(client_id, firm_id) and _role(current_user) not in _PARTNER_ROLES:
            raise HTTPException(status_code=404, detail="Not found")  # G1
    if _USE_MOCK:
        return {"id": "mock", "scope": scope, "title": title, "current_version": 1}
    db = _db()
    art = db.table("knowledge_articles").insert({
        "firm_id": firm_id, "scope": scope, "department": department, "client_id": client_id,
        "title": title, "current_version": 1, "tags": tags or [],
        "is_archived": False, "created_by": current_user.get("id"),
    }).execute().data[0]
    db_provider.privileged_for(db).table("knowledge_article_versions").insert({
        "firm_id": firm_id, "article_id": art["id"], "version": 1,
        "content": content or "", "changed_by": current_user.get("id"),
    }).execute()
    _emit_article_event(current_user, art, "kb_article_created", "Knowledge article created")
    return art


#: How many times an edit retries when another editor took the version it was about to write.
_VERSION_ATTEMPTS = 5


def edit_article(current_user: dict, article_id: str, content: str) -> dict:
    """Append a NEW version (never mutate history) and bump current_version.

    TWO EDITORS, ONE VERSION NUMBER (POST-A-216). `knowledge_article_versions` is UNIQUE (article_id, version), so when two
    people save at the same moment one of them writes version N+1 and the other collides on it. That collision used to reach
    the person as a 500, with their text lost. The next version is now read from the highest version actually WRITTEN (the
    article's `current_version` is bumped by a second statement and lags behind it for an instant), and a collision is retried
    with the number re-read, which has moved by then. The loser's text is saved as the version AFTER the winner's, so nothing
    either person typed is dropped; five collisions in a row is not a race and is raised.
    """
    if _USE_MOCK:
        return {"id": article_id, "current_version": 2}
    db = _db()
    art = _load_article_or_404(db, current_user, article_id, write=True)
    v = 0
    for attempt in range(_VERSION_ATTEMPTS):
        written = (db.table("knowledge_article_versions").select("version")
                   .eq("article_id", article_id).order("version", desc=True).limit(1).execute().data) or []
        v = next_version(max([art.get("current_version", 1)] + [int(r["version"]) for r in written]))
        try:
            db_provider.privileged_for(db).table("knowledge_article_versions").insert({
                "firm_id": art["firm_id"], "article_id": article_id, "version": v,
                "content": content or "", "changed_by": current_user.get("id"),
            }).execute()
            break
        except Exception as exc:                                   # noqa: BLE001
            if not is_unique_violation(exc) or attempt == _VERSION_ATTEMPTS - 1:
                raise
    upd = db.table("knowledge_articles").update({
        "current_version": v, "updated_at": _now()}).eq("id", article_id).execute().data[0]
    _emit_article_event(current_user, upd, "kb_article_updated", f"Knowledge article updated (v{v})")
    return upd


def restore_version(current_user: dict, article_id: str, version: int) -> dict:
    """Rollback = write the chosen version's content as a NEW version (non-destructive)."""
    if _USE_MOCK:
        return {"id": article_id, "restored_from": version}
    db = _db()
    _load_article_or_404(db, current_user, article_id, write=True)
    old = (db.table("knowledge_article_versions").select("content")
           .eq("article_id", article_id).eq("version", version).limit(1).execute().data)
    if not old:
        raise HTTPException(status_code=404, detail="Version not found")
    return edit_article(current_user, article_id, old[0]["content"])


def archive_article(current_user: dict, article_id: str) -> dict:
    if _USE_MOCK:
        return {"id": article_id, "is_archived": True}
    db = _db()
    _load_article_or_404(db, current_user, article_id, write=True)
    upd = db.table("knowledge_articles").update({"is_archived": True, "updated_at": _now()}).eq("id", article_id).execute().data[0]
    _emit_article_event(current_user, upd, "kb_article_archived", "Knowledge article archived")
    return upd


def _load_article_or_404(db, current_user: dict, article_id: str,
                         *, write: bool = False) -> dict:
    """Fetch an article, firm-scoped, and enforce client visibility on it.

    `write=True` on the paths that MODIFY the article (edit / restore / archive)
    so the client-scope layer asks the same question the operation does.
    can_view_client_content admits Reviewer and Viewer; can_write_instruction
    deliberately does not ("Reviewer/Viewer/Client: read-only"). Today RBAC
    reaches those endpoints only for Partner and Manager, who pass both — so
    this is the two layers agreeing rather than a hole being closed, and it stops
    a future `knowledge.write` grant from quietly handing a read-only role an
    edit button.

    A `client_id` with a non-client scope is not reachable (migration 073 CHECKs
    scope, and client_id is only set for scope='client'), but the condition is on
    client_id alone so a stray row cannot slip past on its scope label.
    """
    firm_id = current_user.get("firm_id")
    res = db.table("knowledge_articles").select("*").eq("id", article_id).eq("firm_id", firm_id).limit(1).execute()
    if not res.data:
        raise HTTPException(status_code=404, detail="Article not found")
    art = res.data[0]
    if art.get("client_id"):
        _assert_client_access(current_user, art["client_id"], write=write, hide_as="Article not found")
    return art


def get_article(current_user: dict, article_id: str) -> dict:
    if _USE_MOCK:
        return {"id": article_id}
    db = _db()
    art = _load_article_or_404(db, current_user, article_id)
    cur = (db.table("knowledge_article_versions").select("content")
           .eq("article_id", article_id).eq("version", art.get("current_version", 1)).limit(1).execute().data)
    art["content"] = cur[0]["content"] if cur else ""
    return art


def list_versions(current_user: dict, article_id: str) -> list[dict]:
    if _USE_MOCK:
        return []
    db = _db()
    _load_article_or_404(db, current_user, article_id)  # enforces visibility
    return (db.table("knowledge_article_versions").select("version, changed_by, changed_at")
            .eq("article_id", article_id).order("version", desc=True).execute().data or [])


def _like_pattern(words: str) -> str:
    """`words` as an ILIKE pattern that finds them anywhere, with a typed `\\`, `%` or `_` matched as itself.

    Without the escapes a search for "50%" matched every article with "50" in it and one for "TDS_" matched "TDSA". PostgREST
    also reads a `*` in a like pattern as `%` and offers no escape for it, so a typed `*` still matches anything: that widens a
    search and never hides an article.
    """
    safe = words.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{safe}%"


#: How many words one search may carry. Each word is two reads (the titles, the versions' text), so the cap bounds a search's cost;
#: a search past it is refused in words rather than cut short, because dropping the ninth word would widen the answer silently.
MAX_SEARCH_WORDS = 8


def search_words(query: Optional[str]) -> list[str]:
    """The distinct words of a search, in the order typed: split on any whitespace, a word repeated in another case kept once.

    More than `MAX_SEARCH_WORDS` is a 422 in words. No words (None, empty, spaces) is the plain list.
    """
    out: list[str] = []
    seen: set[str] = set()
    for word in (query or "").split():
        if word.casefold() not in seen:
            seen.add(word.casefold())
            out.append(word)
    if len(out) > MAX_SEARCH_WORDS:
        raise HTTPException(status_code=422,
                            detail=f"A search takes at most {MAX_SEARCH_WORDS} words; this one has {len(out)}.")
    return out


def _newest_first(rows: list[dict]) -> list[dict]:
    """Last updated first, and articles updated at the same instant in id order, so the list is the same on every request."""
    def updated(r: dict) -> datetime:
        try:
            when = datetime.fromisoformat(str(r.get("updated_at") or ""))
        except ValueError:
            return datetime.min.replace(tzinfo=timezone.utc)
        return when if when.tzinfo else when.replace(tzinfo=timezone.utc)
    by_id = sorted(rows, key=lambda r: str(r.get("id") or ""))
    return sorted(by_id, key=updated, reverse=True)          # a stable sort keeps the id order among equal instants


def _holding_every_word(db, firm_id: str, articles, words: list[str]) -> list[dict]:
    """The articles of `articles()` that hold every word, each in its title or in its CURRENT text, with `matched_in` (see `search_articles`)."""
    found_rows: dict[str, dict] = {}
    in_title: list[set[str]] = []                      # per word: the articles whose title holds it
    in_text: list[dict[str, set[int]]] = []            # per word: article -> the versions whose text holds it
    for word in words:
        pattern = _like_pattern(word)
        titled = fetch_all(lambda pattern=pattern: articles().ilike("title", pattern),
                           label="knowledge.articles.title", strict=True)
        found_rows.update({str(r.get("id")): r for r in titled})
        in_title.append({str(r.get("id")) for r in titled})
        versions: dict[str, set[int]] = {}
        for v in fetch_all(lambda pattern=pattern: (db.table("knowledge_article_versions").select("id, article_id, version")
                                                    .eq("firm_id", firm_id).ilike("content", pattern)),
                           label="knowledge.versions.text", strict=True):
            versions.setdefault(str(v.get("article_id")), set()).add(int(v.get("version") or 0))
        in_text.append(versions)
    # An article can match only if every word is in its title or in SOME version of its text; whether that version is the
    # current one is asked below, on the article's own row.
    candidates = set.intersection(*[titled | set(versions) for titled, versions in zip(in_title, in_text, strict=True)])
    found_rows.update({str(r.get("id")): r for r in fetch_all_in(
        articles, "id", [a for a in candidates if a not in found_rows], label="knowledge.articles.text")})
    rows = []
    for aid in candidates:
        r = found_rows.get(aid)
        if r is None:
            continue                                   # outside this list: another scope, archived, or not the firm's
        current = int(r.get("current_version") or 1)
        title_hits = [aid in titled for titled in in_title]
        text_hits = [current in versions.get(aid, set()) for versions in in_text]
        if not all(t or x for t, x in zip(title_hits, text_hits, strict=True)):
            continue                                   # a word is only in a version that is no longer current
        rows.append({**r, "matched_in": [where for where, hit in (("title", any(title_hits)), ("text", any(text_hits)))
                                         if hit]})
    return rows


def search_articles(current_user: dict, query: Optional[str] = None, scope: Optional[str] = None,
                    client_id: Optional[str] = None, include_archived: bool = False, every_scope: bool = False) -> list[dict]:
    """The articles the caller may read, last updated first; with `query`, those whose title or CURRENT text holds the words.

    Firm and department articles by default; a scope or one client's articles when asked (a named client is refused outright
    when the caller may not read it), and with `every_scope` those of every client the caller may read as well (the global search). Client-scoped and internal-client content is then filtered per row below.

    WHAT A SEARCH READS (POST-A-216). It searched the title only, with `ilike`, although an article's words are its TEXT,
    which lives in `knowledge_article_versions.content`, one row per version. Now an article is found when EVERY word of the
    search is in its title or in its current text (one word may be in the title and another in the text: "TDS rent" finds
    an article titled "Rent" whose text says "TDS"). For each word it reads, paged so no match is lost to PostgREST's first
    thousand rows, the articles whose title holds the word and the versions whose text holds it. A version counts only when
    it is its article's `current_version`, so words that were in an old version and were edited out do not find the
    article; the articles found by their text are read under the same firm, scope, client and archived filters as the title
    match, and the per-row visibility below applies to all of them. A word is a substring, any case, with no stemming and
    no ranking (the list stays in last-updated order), so a search finds what a person sees on the page. Each row says
    where the words were found, in `matched_in` ("title", "text" or both), because an article found by its text alone has
    nothing in its title to show why it is in the list.
    """
    if _USE_MOCK:
        return []
    db = _db()
    firm_id = current_user.get("firm_id")
    if client_id:
        _assert_client_access(current_user, client_id, write=False)

    def articles():
        q = db.table("knowledge_articles").select("*").eq("firm_id", firm_id)
        if not include_archived:
            q = q.eq("is_archived", False)
        if client_id:
            q = q.eq("client_id", client_id)
        elif scope:
            q = q.eq("scope", scope)
        elif not every_scope:
            q = q.in_("scope", ["firm", "department"])   # firm KB list excludes client-scoped
        return q

    words = search_words(query)
    if not words:
        rows = fetch_all(articles, label="knowledge.articles", strict=True)
    else:
        rows = _holding_every_word(db, firm_id, articles, words)
    out = []
    for r in _newest_first(rows):
        row_client = r.get("client_id")
        internal = is_internal_client(row_client, firm_id)
        # G1 (internal practice client is Partner-only) is NOT a separate filter
        # here: can_view_client_content applies it first thing, and
        # is_internal_client(None, …) is False, so a firm-scoped row can never be
        # internal. A second copy would be one more thing to keep in step, and
        # no test could tell the two apart.
        #
        # M2 client-assignment scope. This used to be skipped entirely whenever
        # no client_id was supplied, and the `elif scope:` branch above made that
        # reachable: `?scope=client` with no client_id returned EVERY client's
        # articles in the firm to anyone with knowledge.read. The docstring said
        # the opposite ("excludes client-scoped ... unless a specific assigned
        # client_id is requested"), so the intent was never in doubt — the branch
        # simply escaped it. Filtering per row is what makes the claim true for
        # every path into this function rather than for the two that were
        # remembered.
        if row_client and not can_view_client_content(
                current_user, row_client, internal,
                is_assigned(firm_id, current_user.get("id"), row_client)):
            continue
        out.append(r)
    return out


# ── Client instructions (DB CRUD; thin) ──────────────────────────────────────

def list_client_instructions(current_user: dict, client_id: str) -> list[dict]:
    _assert_client_access(current_user, client_id, write=False)
    if _USE_MOCK:
        return []
    # Live instructions only. An archived one is kept (migration 430 added the
    # column the archive endpoint had been writing without it existing) and is
    # hidden here, or archiving would change nothing anybody can see.
    return (_db().table("client_instructions").select("*")
            .eq("firm_id", current_user.get("firm_id")).eq("client_id", client_id)
            .eq("is_archived", False)
            .order("is_pinned", desc=True).order("created_at", desc=True).execute().data or [])


def create_instruction(current_user: dict, client_id: str, title: str, body: str,
                       is_pinned: bool = False) -> dict:
    _assert_client_access(current_user, client_id, write=True)
    if _USE_MOCK:
        return {"id": "mock", "client_id": client_id, "title": title}
    row = _db().table("client_instructions").insert({
        "firm_id": current_user.get("firm_id"), "client_id": client_id,
        "title": title, "body": body or "", "is_pinned": is_pinned,
        "created_by": current_user.get("id"),
    }).execute().data[0]
    _emit_instruction_event(current_user, row, "client_instruction_created", f"Client instruction added: {title}")
    return row


def update_instruction(current_user: dict, client_id: str, instruction_id: str, fields: dict) -> dict:
    _assert_client_access(current_user, client_id, write=True)
    allowed = {k: v for k, v in fields.items() if k in ("title", "body", "is_pinned", "is_archived")}
    if _USE_MOCK:
        return {"id": instruction_id, **allowed}
    allowed["updated_at"] = _now()
    row = (_db().table("client_instructions").update(allowed)
           .eq("id", instruction_id).eq("firm_id", current_user.get("firm_id"))
           .eq("client_id", client_id).execute().data)
    if not row:
        raise HTTPException(status_code=404, detail="Instruction not found")
    evt = "client_instruction_archived" if allowed.get("is_archived") else "client_instruction_updated"
    _emit_instruction_event(current_user, row[0], evt, "Client instruction updated")
    return row[0]


# ── Timeline / audit wiring ──────────────────────────────────────────────────

def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _emit_article_event(current_user: dict, art: dict, event_type: str, title: str) -> None:
    """Client-scoped article events -> client Timeline; firm/department -> audit_log."""
    try:
        if art.get("scope") == "client" and art.get("client_id"):
            from services.timeline_service import timeline_service
            timeline_service.log(art["client_id"], "ai", title, art.get("title", ""), "info",
                                 firm_id=current_user.get("firm_id", ""),
                                 entity_type="knowledge_article", entity_id=art.get("id"),
                                 actor_id=current_user.get("auth_user_id"))   # the timeline's actor is the sign-in id (POST-A-377)
        else:
            from services.audit_service import log_event
            log_event(current_user.get("firm_id", ""), "knowledge_article", str(art.get("id", "")),
                      event_type, actor_id=current_user.get("auth_user_id"),
                      actor_email=current_user.get("email"), new_data={"title": art.get("title")})
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="knowledge.article_event", firm_id=current_user.get("firm_id"), article_id=art.get("id"))


def _emit_instruction_event(current_user: dict, row: dict, event_type: str, title: str) -> None:
    try:
        from services.timeline_service import timeline_service
        timeline_service.log(row["client_id"], "ai", title, row.get("title", ""), "info",
                             firm_id=current_user.get("firm_id", ""),
                             entity_type="client_instruction", entity_id=row.get("id"),
                             actor_id=current_user.get("auth_user_id"))   # the timeline's actor is the sign-in id (POST-A-377)
    except Exception as swallowed:
        capture_soft_failure(swallowed, operation="knowledge.instruction_event", firm_id=current_user.get("firm_id"), instruction_id=row.get("id"))
