"""An emptied box on a task template is cleared, and what was not sent stays (POST-A-399, 12-12-2026).

WHAT WAS WRONG
    The Task Templates screen sent an edit as `description: form.description.trim() || undefined` and
    `default_assignee_role: form.default_assignee_role || undefined`, and an emptied estimate as nothing at all, to a PUT door that dropped
    every null from its body. So a person who emptied a template's description, estimate or default role and pressed Save was told it was
    saved, and the old value was still there, and was copied into every task the template made afterwards. The PATCH guard did not see it
    because it scanned `@router.patch` only.

WHAT IS ASSERTED
    * the door clears exactly the three fields `TemplateUpdate.CLEARABLE` names when they are SENT null or blank, and writes NULL;
    * a field that is NOT sent is left as it was, and a null for the name or the priority still reads "not sent";
    * the screen sends an emptied box that had a value on file as null and an untouched empty box as nothing (`lib/forms/editedValue`), and
      no longer `|| undefined` on an edit (the page is read, so this file is one the browser-contract job runs).
"""
from __future__ import annotations

import pathlib

import routers.task_templates as tt
from models.clearable import clearable_fields

FIRM = "firm-tpl-clear"
PARTNER = {"id": "u-p", "firm_id": FIRM, "role": "Partner", "auth_user_id": "a-p", "email": "p@firm.test"}
PAGE = pathlib.Path(__file__).resolve().parents[2] / "web" / "app" / "tasks" / "templates" / "page.tsx"   # apps/web/app/tasks/templates/page.tsx


def _template():
    return {"id": "tpl-1", "firm_id": FIRM, "name": "Monthly close", "description": "Close the books by the 5th",
            "default_priority": "high", "estimated_hours": 6, "tags": ["close"], "default_assignee_role": "Executive"}


def _edit(monkeypatch, **sent):
    held = _template()
    written = {}
    monkeypatch.setattr(tt.task_template_repo, "find_by_id", lambda tid, firm_id=None: dict(held))

    def update(tid, data, firm_id=None):
        written.update(data)
        return {**held, **data}
    monkeypatch.setattr(tt.task_template_repo, "update", update)
    out = tt.update_template("tpl-1", tt.TemplateUpdate(**sent), current_user=PARTNER)
    return out, written


def test_the_three_a_template_may_clear():
    assert clearable_fields(tt.TemplateUpdate()) == {"description", "estimated_hours", "default_assignee_role"}


def test_an_emptied_description_estimate_and_role_are_written_as_null(monkeypatch):
    out, written = _edit(monkeypatch, name="Monthly close", description="  ", estimated_hours=None, default_assignee_role=None)
    assert out["success"] is True
    assert written["description"] is None and written["estimated_hours"] is None and written["default_assignee_role"] is None, written


def test_what_was_not_sent_stays_and_a_null_name_or_priority_reads_not_sent(monkeypatch):
    _out, written = _edit(monkeypatch, name=None, default_priority=None, description="New words")
    assert written == {"description": "New words"}, written


def test_the_screen_sends_an_emptied_box_as_null_on_an_edit_and_never_or_undefined():
    src = PAGE.read_text(encoding="utf-8")
    assert "editedText(" in src and "editedChoice(" in src, "the template screen no longer says which boxes the person emptied"
    # The EDIT branch only: a create has nothing on file, so `|| undefined` there loses nothing.
    edit = src.split("const handleSave", 1)[1].split("if (editingId) {", 1)[1].split("} else {", 1)[0]
    assert "updateTaskTemplate(" in edit, "the edit branch of the template's save was not found"
    assert "|| undefined" not in edit, "the template's edit still drops an emptied box with `|| undefined`"
    assert "onFile?.description" in edit and "onFile?.default_assignee_role" in edit, "the edit no longer judges an emptied box against what was on file"
