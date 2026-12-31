"""Collect the sentences the server writes for a person into one file (POST-B-282, the owner, 30-11-2026: prepare only, translate nothing).

    cd apps/api && python -m scripts.collect_wording          -> .wording/server.json: each sentence once, with the modules it stands in

A screen shows words of two kinds: its own, which `apps/web/scripts/wording.ts` collects, and the server's, a refusal, a note under a figure, a caption of a statement.
This is the second kind. A sentence is given whole, with a named gap where the code puts a value in, `{name} is not one of your clients.`, as the screens' are.

WHAT COUNTS. A string of two words or more, unless it stands where a program reads it: a column list, a log line, a comparison, a header, a pattern, a docstring. A single
word ("Filed") is not collected, because here it is nearly always a stored one. The figures' own books are left alone too: nothing here says that a stored narration or a
caption of Schedule III may be translated, and `docs/operations/translating-the-product.md` says which may not.
"""
from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path
from typing import Iterator, Optional

API = Path(__file__).resolve().parents[1]
OUT = API.parents[1] / ".wording" / "server.json"
#: What a person is served from. Tests, migrations, scripts and the seeded demo firm's own data are not wording.
PARTS = ("core", "domain", "models", "repositories", "services", "jobs", "middleware", "routers")

#: The calls whose strings a program or a developer reads.
_READ_BY_A_PROGRAM = frozenset("""select eq neq in_ is_ or_ not_ order filter like ilike match contains rpc table from_ get pop setdefault getenv environ startswith endswith split rsplit partition
    replace strip lstrip rstrip find index count encode decode strftime strptime compile search fullmatch findall finditer sub getLogger debug info warning error exception critical log
    capture_soft_failure capture_message set_tag APIRouter include_router post put patch delete head options add_api_route Header Cookie getattr setattr hasattr isinstance import_module
    ControlLedger Column TypeVar cast NewType ZoneInfo Path open joinpath glob rglob register_font setFont execute isEnabledFor""".split())
#: The arguments and keys by a name that a program reads.
_NAMED_FOR_A_PROGRAM = re.compile(r"^(select|columns?|on_conflict|operation|route|paths?|prefix|headers|media_type|content_type|filename|pattern|regex|tags|key|id|code|kind|type|status|action|"
                                  r"resource|table|event|event_type|source_type|entity_type|reference_no|name_pattern|fontName|locale|tz|role|model|url|system_prompt|prompt|Content-[A-Za-z]+|Authorization|Accept|Prefer)$")
_CODE = re.compile(r"^\s*(?:SELECT|INSERT|UPDATE|DELETE|WITH|CREATE|<\?xml|<!DOCTYPE|<html|<style|<div|<p)\b|%s|%\(|\\[bdswBDSW]|\(\?[:!=P]|^[\w.*!:]+(?:\([\w., *!:()]*\))?(?:,\s*[\w.*!:]+(?:\([\w., *!:()]*\))?)+$|"
                   r"^[\w.-]+/[\w./{}?=&-]+$|^/|\w+\.(?:eq|neq|is|in|gte|lte|lt|gt|ilike)\.|^[\w.{}-]+$|^[A-Za-z]+(?:-[A-Za-z]+)+$")
_TWO_WORDS = re.compile(r"[A-Za-z)][\s,.:;—–-]+[(“\"]?[A-Za-z0-9₹§{]")


def _name_of(node: ast.expr) -> Optional[str]:
    """What to call the value in a gap: the last name in it."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Subscript):
        return node.slice.value if isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str) and node.slice.value.isidentifier() else _name_of(node.value)
    if isinstance(node, ast.Call):
        first = node.args[0] if node.args else None
        if isinstance(node.func, ast.Attribute) and node.func.attr == "get" and isinstance(first, ast.Constant) and isinstance(first.value, str) and first.value.isidentifier():
            return first.value
        return _name_of(first) if first is not None and not isinstance(first, ast.Constant) else _name_of(node.func.value) if isinstance(node.func, ast.Attribute) else None
    if isinstance(node, ast.BoolOp):
        return _name_of(node.values[0])
    return None


class _Gaps:
    def __init__(self) -> None:
        self.names: list[str] = []

    def of(self, node: ast.expr) -> str:
        base = _name_of(node) or str(len(self.names) + 1)
        name = base if base not in self.names else next(f"{base}{'_' if base[-1].isdigit() else ''}{n}" for n in range(2, 99) if f"{base}{'_' if base[-1].isdigit() else ''}{n}" not in self.names)
        self.names.append(name)
        return "{" + name + "}"


def _spoken(node: ast.expr, gaps: _Gaps) -> Optional[str]:
    """A string, an f-string or a sum of them, as one sentence. None where it is something else."""
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else None
    if isinstance(node, ast.JoinedStr):
        return "".join(str(v.value) if isinstance(v, ast.Constant) else gaps.of(v.value) for v in node.values if isinstance(v, (ast.Constant, ast.FormattedValue)))
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add) and (_has_string(node.left) or _has_string(node.right)):
        left = _spoken(node.left, gaps)
        left = gaps.of(node.left) if left is None else left
        right = _spoken(node.right, gaps)
        return left + (gaps.of(node.right) if right is None else right)
    return None


def _has_string(node: ast.expr) -> bool:
    return (isinstance(node, ast.Constant) and isinstance(node.value, str)) or isinstance(node, ast.JoinedStr) or (
        isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add) and (_has_string(node.left) or _has_string(node.right)))


def _read_by_a_program(node: ast.AST, parent: dict[ast.AST, ast.AST]) -> bool:
    """Whether the string stands where a program reads it."""
    at, own = parent.get(node), node
    while isinstance(at, (ast.BoolOp, ast.IfExp, ast.List, ast.Tuple, ast.Set, ast.Starred, ast.JoinedStr, ast.FormattedValue, ast.BinOp)):
        if isinstance(at, ast.IfExp) and at.test is own:
            return True
        at, own = parent.get(at), at
    if isinstance(at, (ast.Expr, ast.Compare, ast.Subscript, ast.arg, ast.Assert, ast.MatchValue)) or at is None:
        return True                                             # a docstring, a test of a stored word, a key
    if isinstance(at, ast.Dict):
        if own in at.keys:
            return True
        key = at.keys[at.values.index(own)] if isinstance(own, ast.expr) and own in at.values else None
        return isinstance(key, ast.Constant) and isinstance(key.value, str) and bool(_NAMED_FOR_A_PROGRAM.match(key.value))
    if isinstance(at, ast.keyword):
        call = parent.get(at)
        return bool(_NAMED_FOR_A_PROGRAM.match(at.arg or "")) or (isinstance(call, ast.Call) and _called(call) in _READ_BY_A_PROGRAM)
    if isinstance(at, ast.Call):
        return _called(at) in _READ_BY_A_PROGRAM
    if isinstance(at, (ast.Assign, ast.AnnAssign)):
        names = [t.id for t in (at.targets if isinstance(at, ast.Assign) else [at.target]) if isinstance(t, ast.Name)]
        return any(re.search(r"(?i)columns?$|_cols$|select|_sql$|pattern|regex|_re$|prompt|^__", n) for n in names) or (isinstance(at, ast.AnnAssign) and at.annotation is own)
    return False


def _called(call: ast.Call) -> str:
    return call.func.attr if isinstance(call.func, ast.Attribute) else call.func.id if isinstance(call.func, ast.Name) else ""


def sentences_of(source: str) -> Iterator[str]:
    """Every sentence for a person in one module."""
    tree = ast.parse(source)
    parent = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    for node in ast.walk(tree):
        if not isinstance(node, ast.expr) or not _has_string(node):
            continue
        above = parent.get(node)
        if isinstance(above, ast.JoinedStr) or (isinstance(above, ast.BinOp) and _has_string(above)):
            continue                                            # a piece of a longer one, said with it
        said = _spoken(node, _Gaps())
        if said is None or not _TWO_WORDS.search(said) or _CODE.search(said) or _read_by_a_program(node, parent):
            continue
        yield " ".join(said.split())


def catalogue() -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for part in PARTS:
        for path in sorted((API / part).rglob("*.py")):
            where = path.relative_to(API).as_posix()
            if where.startswith("domain/demo/"):
                continue                                        # the made-up practice's own names and narrations
            for said in sentences_of(path.read_text(encoding="utf-8")):
                files = out.setdefault(said, [])
                if where not in files:
                    files.append(where)
    return dict(sorted(out.items()))


def main() -> int:
    found = catalogue()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("{\n" + ",\n".join(f"{json.dumps(k, ensure_ascii=False)}: {json.dumps(v)}" for k, v in found.items()) + "\n}\n", encoding="utf-8")
    print(f"{len(found)} sentences the server writes, in .wording/server.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
