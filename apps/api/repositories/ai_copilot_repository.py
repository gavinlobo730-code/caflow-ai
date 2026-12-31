"""Repository for Phase 11 AI Copilot Platform.


Tables used:
    ai_conversations, ai_messages, ai_summaries,
    ai_recommendations, ai_feedback  (ai_actions has no writer since 2026-10-01)
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

from repositories.base import BaseRepository
from core import db_provider
from core.db_order import newest_first


def _configured_text_model() -> str:
    """The Groq text model that WROTE the reply being stored — the one place a
    stored row's `model_used` label comes from. That is the model that answered
    the last call in this context (`groq_text.answered_by`), which is the
    configured one unless the gateway fell back to another: a reply a fallback
    wrote must not be recorded under the primary's name. Imported here rather than
    at module level: this is a repository and domain/ai is a leaf it should not
    depend on at import."""
    from domain.ai import groq_text
    return groq_text.answered_by()


_get_db = db_provider.request_db

#: The `ai_summaries.summary_type` of the cached executive dashboard and of a client's cached intelligence report (its `entity_id` is the
#: client). One name for the service that writes and reads each and for the Health screen's calculation, which expires both
#: (`routers/health`) without importing anything that reaches a model: each states the client's health score.
EXECUTIVE_SUMMARY = "executive"


def _write_db():
    """The client every INSERT and UPDATE on the `ai_*` tables goes through: the privileged one (POST-A-250).

    A signed-in session holds no write privilege on these tables (migration 505), so nothing here may write as the
    caller. Reads stay on `_get_db` (the caller's own session, so row security still narrows what is read). The price
    of writing privileged is that row security is no longer the second lock on a write: every write below therefore
    names its firm, and an update addresses a row by firm AND id (a conversation also by its owner where the caller is a
    person), the way the rest of this repository's reads already did."""
    return db_provider.service_db()


def _summary_read_db():
    """The client the READ of `ai_summaries` goes through: the privileged one (POST-A-260, migration 512).

    The table caches the executive dashboard and the compliance summary under a key built from the asker's client scope,
    and a firm-wide (Partner) answer sits in it under no scope at all, so a signed-in member reading it directly would read
    figures and client names the product withholds from them everywhere else. A row policy cannot narrow it (the scope key
    is a digest computed in Python), so no signed-in session may read the table. The API serves the row only after
    `_scope_key` has put the asker's scope into the lookup, and this read names its firm like every other query here."""
    return db_provider.service_db()


def _now() -> str:
    """The instant, as an AWARE UTC string.

    Two reasons it carries an offset rather than being a bare `utcnow()`.
    `expires_at` is compared against this BOTH as a Python string (the mock
    branch) and as a timestamptz (`.gt(...)` over PostgREST), and a string
    comparison is only meaningful where both sides are written the same way —
    the service now writes `expires_at` aware, so this must be too, or the two
    differ by a suffix that sorts before a microsecond dot. And `utcnow()` is
    deprecated from Python 3.12 precisely because it returns a NAIVE datetime
    labelled UTC by convention alone.
    """
    return datetime.now(timezone.utc).isoformat()


def _uid() -> str:
    return str(uuid.uuid4())


class AICopilotRepository(BaseRepository):

    # ── Conversations ─────────────────────────────────────────────────────────

    def list_conversations(
        self,
        firm_id: str,
        user_id: str,
        is_archived: bool = False,
        limit: int = 30,
        context_id: Optional[str] = None,
    ) -> list[dict]:
        """The person's own conversations, newest first; with `context_id`, only those about that client (POST-A-677)."""

        q = (
            _get_db()
            .table("ai_conversations")
            .select("*")
            .eq("firm_id", firm_id)
            .eq("user_id", user_id)
            .eq("is_archived", is_archived)
        )
        if context_id is not None:
            q = q.eq("context_id", context_id)
        result = newest_first(q, "last_message_at").limit(limit).execute()
        return result.data or []

    def get_conversation(
        self, firm_id: str, conversation_id: str, user_id: Optional[str] = None
    ) -> Optional[dict]:
        """One conversation with its messages, or None.

        `user_id`, when given, is the conversation's OWNER: a conversation is one member's own chat, and its stored turns
        are replayed into that member's next prompt, so another member of the firm who knows the id is told it is not
        found (POST-A-250). Left out only by a caller that is not a person (none today)."""

        query = (
            _get_db()
            .table("ai_conversations")
            .select("*")
            .eq("id", conversation_id)
            .eq("firm_id", firm_id)
        )
        if user_id is not None:
            query = query.eq("user_id", user_id)
        result = query.maybe_single().execute()
        conv = result.data
        if conv:
            conv["messages"] = self.list_messages(conversation_id, firm_id=firm_id)
        return conv

    def create_conversation(self, firm_id: str, user_id: str, data: dict) -> dict:
        record = {
            "id": _uid(),
            "firm_id": firm_id,
            "user_id": user_id,
            "title": data.get("title") or "New Conversation",
            "context_type": data.get("context_type", "global"),
            "context_id": data.get("context_id"),
            "message_count": 0,
            "last_message_at": None,
            "is_archived": False,
            "created_at": _now(),
            "updated_at": _now(),
        }

        result = _write_db().table("ai_conversations").insert(record).execute()
        return result.data[0]

    def delete_conversation(self, firm_id: str, conversation_id: str, user_id: str) -> Optional[dict]:
        """Delete a conversation of `user_id`'s and every message in it, or None where it is not theirs (POST-A-645).

        A conversation is its owner's (the AI tables' rule in the tenancy record), so the owner is part of the condition:
        another member's conversation is not found, the same answer as one that does not exist. The messages go by the
        foreign key's ON DELETE CASCADE (migration 069); the answer counts them first, for the audit row."""
        # The count is a read, on the caller's own session like every other read here; the delete is the API's write.
        messages = (_get_db().table("ai_messages").select("id").eq("conversation_id", conversation_id)
                    .eq("firm_id", firm_id).execute().data) or []
        result = (_write_db().table("ai_conversations").delete().eq("id", conversation_id).eq("firm_id", firm_id)
                  .eq("user_id", user_id).execute())
        if not result.data:
            return None
        return {**result.data[0], "messages_deleted": len(messages)}

    def update_conversation_title(
        self, firm_id: str, conversation_id: str, title: str, *, user_id: Optional[str] = None
    ) -> Optional[dict]:
        """Rename a conversation. With `user_id` (a person renaming their own chat, POST-A-677) only that person's row
        is touched, so a conversation id known to someone else renames nothing."""

        q = (
            _write_db()
            .table("ai_conversations")
            .update({"title": title, "updated_at": _now()})
            .eq("id", conversation_id)
            .eq("firm_id", firm_id)
        )
        if user_id is not None:
            q = q.eq("user_id", user_id)
        result = q.execute()
        return result.data[0] if result.data else None

    # ── Messages ──────────────────────────────────────────────────────────────

    def list_messages(self, conversation_id: str, limit: int = 100, *, firm_id: str) -> list[dict]:

        result = (
            _get_db()
            .table("ai_messages")
            .select("*")
            .eq("conversation_id", conversation_id)
            .eq("firm_id", firm_id)
            .order("created_at")
            .limit(limit)
            .execute()
        )
        return result.data or []

    def add_message(
        self,
        firm_id: str,
        conversation_id: str,
        role: str,
        content: str,
        tokens_used: Optional[int] = None,
        metadata: Optional[dict] = None,
        model_used: Optional[str] = None,
    ) -> dict:
        now = _now()
        # WHICH MODEL ANSWERED is recorded as the one actually configured, read at
        # call time — it was the literal "llama-3.3-70b-versatile", the model Groq
        # retired, written against every stored reply (and the column's own default
        # is the same string, so leaving it out would have stored it anyway). A
        # user's message was answered by no model and records none.
        if model_used is None and role == "assistant":
            model_used = _configured_text_model()
        msg = {
            "id": _uid(),
            "conversation_id": conversation_id,
            "firm_id": firm_id,
            "role": role,
            "content": content,
            "tokens_used": tokens_used,
            "model_used": model_used,
            "metadata": metadata or {},
            "feedback_rating": None,
            "created_at": now,
        }

        result = _write_db().table("ai_messages").insert(msg).execute()
        saved = result.data[0]
        # Conversation stats: the RPC atomically increments message_count and
        # stamps last_message_at/updated_at (migration 156), RETURNING the new
        # count. The previous code wrapped this call in a second .update()
        # that wrote the RPC's return value back into message_count — the
        # function returned void then, so `.data or 0` permanently reset the
        # count to 0 on every message (caught by the R2.2 adversarial review).
        # It returns the new count now, which is what lets this branch title
        # the conversation off the first USER message the same way the mock
        # branch always has — production conversations were otherwise stuck
        # at "New Conversation" forever, since nothing else ever called
        # update_conversation_title.
        new_count = (
            _write_db()
            .rpc("increment_message_count", {"conv_id": conversation_id})
            .execute()
            .data
        )
        if role == "user" and new_count == 1:
            title = content[:60] + ("..." if len(content) > 60 else "")
            self.update_conversation_title(firm_id, conversation_id, title)
        return saved

    def get_message(self, firm_id: str, message_id: str) -> Optional[dict]:

        result = (
            _get_db()
            .table("ai_messages")
            .select("*")
            .eq("id", message_id)
            .eq("firm_id", firm_id)
            .maybe_single()
            .execute()
        )
        return result.data

    def rate_message(
        self, firm_id: str, message_id: str, rating: int
    ) -> Optional[dict]:

        result = (
            _write_db()
            .table("ai_messages")
            .update({"feedback_rating": rating})
            .eq("id", message_id)
            .eq("firm_id", firm_id)
            .execute()
        )
        return result.data[0] if result.data else None

    # ── Summaries ─────────────────────────────────────────────────────────────

    def get_summary(
        self,
        firm_id: str,
        summary_type: str,
        entity_id: Optional[str] = None,
    ) -> Optional[dict]:

        query = (
            _summary_read_db()
            .table("ai_summaries")
            .select("*")
            .eq("firm_id", firm_id)
            .eq("summary_type", summary_type)
            .eq("is_stale", False)
            .gt("expires_at", _now())
        )
        if entity_id is not None:
            query = query.eq("entity_id", entity_id)
        else:
            query = query.is_("entity_id", None)
        result = query.order("generated_at", desc=True).limit(1).execute()
        return result.data[0] if result.data else None

    def upsert_summary(
        self,
        firm_id: str,
        summary_type: str,
        entity_id: Optional[str],
        data: dict,
    ) -> dict:

        # Mark old summaries stale
        stale_query = (
            _write_db()
            .table("ai_summaries")
            .update({"is_stale": True})
            .eq("firm_id", firm_id)
            .eq("summary_type", summary_type)
        )
        if entity_id is not None:
            stale_query = stale_query.eq("entity_id", entity_id)
        else:
            stale_query = stale_query.is_("entity_id", None)
        stale_query.execute()

        record = {
            "id": _uid(),
            "firm_id": firm_id,
            "summary_type": summary_type,
            "entity_id": entity_id,
            "is_stale": False,
            "generated_at": _now(),
            **data,
        }
        result = _write_db().table("ai_summaries").insert(record).execute()
        return result.data[0]

    def expire_summaries(self, firm_id: str, summary_type: str) -> None:
        """Mark this firm's cached summaries of this kind stale, whatever scope they were cached under, so the next read recomputes."""
        (_write_db().table("ai_summaries").update({"is_stale": True})
         .eq("firm_id", firm_id).eq("summary_type", summary_type).eq("is_stale", False).execute())

    # ── Recommendations ───────────────────────────────────────────────────────

    def list_recommendations(
        self,
        firm_id: str,
        client_id: Optional[str] = None,
        status: Optional[str] = "pending",
        rec_type: Optional[str] = None,
        priority: Optional[str] = None,
        limit: int = 50,
    ) -> list[dict]:

        query = (
            _get_db()
            .table("ai_recommendations")
            .select("*")
            .eq("firm_id", firm_id)
        )
        if client_id:
            query = query.eq("client_id", client_id)
        if status:
            query = query.eq("status", status)
        if rec_type:
            query = query.eq("recommendation_type", rec_type)
        if priority:
            query = query.eq("priority", priority)
        result = (
            query.order("created_at", desc=True).limit(limit).execute()
        )
        return result.data or []

    def get_recommendation(self, firm_id: str, rec_id: str) -> Optional[dict]:

        result = (
            _get_db()
            .table("ai_recommendations")
            .select("*")
            .eq("id", rec_id)
            .eq("firm_id", firm_id)
            .maybe_single()
            .execute()
        )
        return result.data

    def create_recommendation(self, firm_id: str, data: dict) -> dict:
        record = {
            "id": _uid(),
            "firm_id": firm_id,
            "status": "pending",
            "snoozed_until": None,
            "acted_by": None,
            "acted_at": None,
            "model_used": _configured_text_model(),
            "source_context": {},
            "created_at": _now(),
            "updated_at": _now(),
            **data,
        }

        result = _write_db().table("ai_recommendations").insert(record).execute()
        return result.data[0]

    def update_recommendation_status(
        self,
        firm_id: str,
        rec_id: str,
        status: str,
        user_id: str,
        snooze_until: Optional[str] = None,
    ) -> Optional[dict]:
        updates = {
            "status": status,
            "acted_by": user_id,
            "acted_at": _now(),
            "updated_at": _now(),
        }
        if snooze_until:
            updates["snoozed_until"] = snooze_until

        result = (
            _write_db()
            .table("ai_recommendations")
            .update(updates)
            .eq("id", rec_id)
            .eq("firm_id", firm_id)
            .execute()
        )
        return result.data[0] if result.data else None

    # ── AI Actions — deleted (ai-10) ──────────────────────────────────────────
    #
    # `create_ai_action`, `complete_ai_action` and `fail_ai_action` served only
    # `POST /api/copilot/actions`, which marked a row `executed` and executed
    # nothing. The `ai_actions` table is untouched; a real action runner would
    # write to it and would need a service that performs the action first.

    # ── Feedback ──────────────────────────────────────────────────────────────

    def add_feedback(
        self,
        firm_id: str,
        message_id: str,
        user_id: str,
        rating: int,
        feedback_text: Optional[str] = None,
        tags: Optional[list] = None,
    ) -> dict:
        record = {
            "id": _uid(),
            "firm_id": firm_id,
            "message_id": message_id,
            "user_id": user_id,
            "rating": rating,
            "feedback_text": feedback_text,
            "tags": tags or [],
            "created_at": _now(),
        }

        result = _write_db().table("ai_feedback").insert(record).execute()
        self.rate_message(firm_id, message_id, rating)
        return result.data[0]


ai_copilot_repo = AICopilotRepository()
