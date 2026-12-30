"""A mypy plugin: two things this product knows about its database client that the library's own types do not say (POST-A-035).

1. `.get("x")` ON A DICT NOBODY TYPED IS UNTYPED, NOT "UNTYPED, OR NOTHING". A database row reaches a route or a service as a plain `dict`. For `row.get("client_id")` mypy answers `Any | None`, and then reports every place the value is handed on, although `row["client_id"]`,
which can be null just as easily, passes in silence. Six hundred of those said nothing about the code, so outside `domain/` and `core/` the answer is `Any`, as it is for the bracket. A dict whose
values ARE typed keeps mypy's own answer everywhere, and `domain/` and `core/`, where the money rules are, keep it for every dict.

2. `.maybe_single().execute()` ALWAYS ANSWERS. The library's own answers None where no row was found; `core/supabase_client` replaces it, so every caller here gets an answer whose `data` is
None (`tests/test_maybe_single_answers_an_absent_row_with_no_data.py`). The row itself can still be missing, and that is what a caller asks.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

from mypy.plugin import MethodContext, Plugin
from mypy.types import AnyType, NoneType, Type, UnionType, get_proper_type

GETS = {f"{owner}.get" for owner in ("builtins.dict", "typing.Mapping", "typing.MutableMapping")}
STRICT = {"domain", "core"}


def _untyped_get(ctx: MethodContext) -> Type:
    said = get_proper_type(ctx.default_return_type)
    if STRICT & set(Path(ctx.api.path).parts) or not isinstance(said, UnionType):
        return ctx.default_return_type
    parts = [get_proper_type(t) for t in said.items]
    untyped = next((p for p in parts if isinstance(p, AnyType)), None)
    return untyped if untyped is not None and all(isinstance(p, (AnyType, NoneType)) for p in parts) else ctx.default_return_type


def _always_answers(ctx: MethodContext) -> Type:
    said = get_proper_type(ctx.default_return_type)
    if not isinstance(said, UnionType):
        return ctx.default_return_type
    kept = [t for t in said.items if not isinstance(get_proper_type(t), NoneType)]
    return kept[0] if len(kept) == 1 else ctx.default_return_type


class UntypedRows(Plugin):
    def get_method_hook(self, fullname: str) -> Optional[Callable[[MethodContext], Type]]:
        if fullname.endswith("SyncMaybeSingleRequestBuilder.execute"):
            return _always_answers
        return _untyped_get if fullname in GETS else None


def plugin(version: str) -> type[Plugin]:
    return UntypedRows
