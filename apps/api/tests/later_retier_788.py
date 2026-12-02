"""Migration 788's one edit, for the tests that compare a definition with an earlier migration's text (POST-B-349).

Migration 788 moved `accounting` `write` from Manager to Executive by rewriting the LIVE definition of each ledger function and each
row-security policy that names the pair, one string changed in each, rather than by restating them. So a database built from every
migration carries 788's tier, while the text of the migration that last DEFINED a function still says Manager.

Two kinds of test meet that, and each has one rule, the one this repository already follows for migration 546's block:
  * a test that compares a function's live text with the text an earlier migration wrote undoes 788's edit first (`before_788`);
  * a test that replays an earlier migration over the head database (a rollback and re-apply, a second run) re-applies 788 after it
    (`MIGRATION_788`), because a database at the head carries 788 and 788 rewrites from whatever is live.
"""
from __future__ import annotations

from pathlib import Path

MIGRATION_788 = Path(__file__).resolve().parents[1] / "migrations" / "788_an_executive_raises_and_posts_the_day_to_day_documents.sql"

_EDITS = (
    ('["accounting","write","Executive"]', '["accounting","write","Manager"]'),
    ("-- accounting:write is Executive and above (migration 788);", "-- accounting:write is Manager;"),
    ("my_permission('accounting'::text, 'write'::text, 'Executive'::text)",
     "my_permission('accounting'::text, 'write'::text, 'Manager'::text)"),
)


def before_788(text: str) -> str:
    """The text as it read before migration 788 re-tiered `accounting` `write` (a function body or an accounting-pair policy)."""
    for now, before in _EDITS:
        text = text.replace(now, before)
    return text
