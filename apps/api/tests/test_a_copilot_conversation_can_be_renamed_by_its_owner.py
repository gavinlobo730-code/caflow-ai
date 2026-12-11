"""A chat is named from its first question and its owner can rename it (POST-A-677, the owner's design of 7-12-2026, IST).

A conversation is its owner's (the AI tables' rule in the tenancy record): another member's is not found and is not renamed,
and the repository's update asks whose row it is as well as the route.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

import repositories.ai_copilot_repository as repo_mod
import routers.ai_copilot_v2 as r
from models.ai_copilot import ConversationRenameIn
from repositories.ai_copilot_repository import MOCK_CONVERSATIONS, MOCK_MESSAGES, ai_copilot_repo

OWNER = {"id": "u-int-1", "auth_user_id": "auth-1", "firm_id": "F", "role": "Executive", "email": "a@x.test"}
OTHER = {**OWNER, "id": "u-int-2", "auth_user_id": "auth-2", "email": "b@x.test"}


@pytest.fixture
def chats(monkeypatch):
    monkeypatch.setattr(repo_mod, "_USE_MOCK", True)
    convs, msgs = list(MOCK_CONVERSATIONS), list(MOCK_MESSAGES)
    MOCK_CONVERSATIONS.clear()
    MOCK_MESSAGES.clear()
    mine = ai_copilot_repo.create_conversation("F", "auth-1", {"context_type": "global"})
    theirs = ai_copilot_repo.create_conversation("F", "auth-2", {"context_type": "global"})
    ai_copilot_repo.add_message("F", mine["id"], "user", "What is due this week?")
    yield mine, theirs
    MOCK_CONVERSATIONS[:] = convs
    MOCK_MESSAGES[:] = msgs


def test_the_owner_renames_their_chat_and_the_name_is_one_trimmed_line(chats):
    mine, _ = chats
    out = r.rename_conversation(mine["id"], ConversationRenameIn(title="  GST   dates \n for March "), current_user=OWNER)
    assert out["data"] == {"id": mine["id"], "title": "GST dates for March"}
    assert ai_copilot_repo.get_conversation("F", mine["id"], user_id="auth-1")["title"] == "GST dates for March"


def test_another_members_chat_is_not_found_and_keeps_its_name(chats):
    _, theirs = chats
    with pytest.raises(HTTPException) as e:
        r.rename_conversation(theirs["id"], ConversationRenameIn(title="Mine now"), current_user=OWNER)
    assert e.value.status_code == 404
    assert ai_copilot_repo.get_conversation("F", theirs["id"], user_id="auth-2")["title"] == "New Conversation"


def test_the_repository_renames_only_the_named_persons_row(chats):
    _, theirs = chats
    assert ai_copilot_repo.update_conversation_title("F", theirs["id"], "x", user_id="auth-1") is None


@pytest.mark.parametrize("title", ["", "   ", "x" * 121])
def test_a_blank_or_overlong_name_is_refused(title):
    with pytest.raises(ValidationError):
        ConversationRenameIn(title=title)
