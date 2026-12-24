"""What a person typed, made safe to put inside a search, without losing what they typed.

WHY THIS EXISTS (24 December 2026, found by the browser robot)
    PostgREST reads `or=(name.ilike.*A, B*,code.ilike.*A, B*)` as four conditions, because a comma ends one and a closing bracket ends them all. The
    product and HSN searches got round that by turning every character that is not a letter or a digit into a space, so "Mounting bracket, mild
    steel" and "Welding electrodes 3.15 mm" could not be found by typing their own names; the bank's and the relationship register's passed the
    comma on and were refused.

    A character that would end the condition is therefore sent as `_`, which stands for exactly one character, whatever it is. The name is found
    by its own spelling, and at worst so is one that differs from it by that one mark. A typed `%`, `_` or backslash is matched as itself.
"""
from __future__ import annotations

import re

#: What ends a condition, or groups several, inside PostgREST's `or=(…)`; and `*`, which it reads as "anything at all".
_WOULD_END_IT = re.compile(r'[,()"*]')


def typed(words: str) -> str:
    """`words` for the middle of a like pattern inside `.or_(…)`: put `%` or `*` round it where the text may stand anywhere."""
    escaped = (words or "").strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return _WOULD_END_IT.sub("_", escaped)
