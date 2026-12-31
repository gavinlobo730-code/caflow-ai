"""A copilot conversation can be deleted by its owner, with every message in it, and the deletion is audited (POST-A-645).

The owner asked where a conversation is deleted: nowhere. The server had an archive route and no delete, and the screen offered
neither. A conversation is its owner's (the AI tables' rule in the tenancy record), so another member's is not found; the audit
row says who, when and how many messages, never the words.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

import routers.ai_copilot_v2 as r
from repositories.ai_copilot_repository import ai_copilot_repo
from tests import stores

OWNER = {"id": "u-int-1", "auth_user_id": "auth-1", "firm_id": "F", "role": "Executive", "email": "a@x.test"}
OTHER = {**OWNER, "id": "u-int-2", "auth_user_id": "auth-2", "email": "b@x.test"}


@pytest.fixture
def chats(monkeypatch):
    convs, msgs = list(stores.AI_CONVERSATIONS), list(stores.AI_MESSAGES)
    stores.AI_CONVERSATIONS.clear()
    stores.AI_MESSAGES.clear()
    audited = []
    import services.audit_service as au
    monkeypatch.setattr(au, "log_event", lambda *a, **k: audited.append((a, k)))
    mine = ai_copilot_repo.create_conversation("F", "auth-1", {"context_type": "global"})
    theirs = ai_copilot_repo.create_conversation("F", "auth-2", {"context_type": "global"})
    for text in ("What is due this week?", "And next week?"):
        ai_copilot_repo.add_message("F", mine["id"], "user", text)
    ai_copilot_repo.add_message("F", theirs["id"], "user", "Theirs")
    yield mine, theirs, audited
    stores.AI_CONVERSATIONS[:] = convs
    stores.AI_MESSAGES[:] = msgs


def test_the_owner_deletes_the_conversation_and_its_messages_and_it_is_audited(chats):
    mine, theirs, audited = chats
    out = r.delete_conversation(mine["id"], current_user=OWNER)
    assert out["data"] == {"id": mine["id"], "messages_deleted": 2}
    assert [c["id"] for c in stores.AI_CONVERSATIONS] == [theirs["id"]]
    assert [m["content"] for m in stores.AI_MESSAGES] == ["Theirs"]
    (args, kwargs), = audited
    assert args[:4] == ("F", "ai_conversation", mine["id"], "delete") and kwargs["actor_id"] == "auth-1"
    assert kwargs["old_data"]["messages"] == 2
    assert "What is due" not in repr(kwargs), "the audit row carries no words of the conversation"


def test_another_members_conversation_is_not_found_and_nothing_goes(chats):
    mine, theirs, audited = chats
    with pytest.raises(HTTPException) as e:
        r.delete_conversation(mine["id"], current_user=OTHER)
    assert e.value.status_code == 404
    assert len(stores.AI_CONVERSATIONS) == 2 and len(stores.AI_MESSAGES) == 3 and not audited


def test_a_conversation_is_named_after_its_first_question(chats):
    mine, _, _ = chats
    assert ai_copilot_repo.get_conversation("F", mine["id"], user_id="auth-1")["title"] == "What is due this week?"


def test_the_screen_offers_the_delete_and_asks_first():
    import pathlib
    web = pathlib.Path(__file__).resolve().parents[2] / "web"
    page = (web / "app" / "copilot" / "page.tsx").read_text(encoding="utf-8")
    client = (web / "lib" / "api" / "index.ts").read_text(encoding="utf-8")
    assert "api.copilotV2.deleteConversation(conv.id)" in page and "confirmDialog(" in page
    assert 'request(`/api/copilot/conversations/${id}`, { method: "DELETE" })' in client
