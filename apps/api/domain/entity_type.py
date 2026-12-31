"""How two spellings of a client's entity type are compared."""
from __future__ import annotations

import re
from typing import Optional


def normalise_entity_type(entity_type: Optional[str]) -> str:
    """The comparison key for clients.entity_type.

    Runs of whitespace AND underscores fold to a single space, and the whole
    thing lower-cases, so 'Private Limited', 'private_limited' and
    'PRIVATE  LIMITED' are one value. The underscore fold is not decoration:
    the income-tax page renders entity types with `.replace(/_/g, " ")`, so
    underscored spellings have been seen in this data, and the bug this
    replaces was a title-case value tested against an underscored constant.
    """
    return re.sub(r"[\s_]+", " ", str(entity_type or "")).strip().lower()
