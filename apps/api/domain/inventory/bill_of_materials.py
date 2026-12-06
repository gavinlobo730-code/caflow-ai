"""What a finished good is made of: the rules of a bill of materials (POST-B-217, migration 812). Pure.

WHAT A RECIPE IS
    A finished item, a name for the recipe (a client may keep more than one for the same item), the quantity of the finished
    item the recipe makes (`output_quantity`, in the item's own stock unit), and one line per component: an item and the quantity
    of it that goes into `output_quantity`. A recipe for a batch of 100 kg is written as it is made, and is not divided down to one
    unit, because dividing is where a rounding error would enter a quantity the CA wrote.

    A recipe values nothing and posts nothing. What a production run costs is decided when it runs, from the client's own cost
    formula (AS-2 paragraph 16) and the conversion costs recorded on the run (AS-2 paragraphs 8 to 10); that is the production
    voucher's job, in the next slice.

WHAT IS REFUSED HERE, IN A PERSON'S WORDS
    * a recipe with no component, or more than `MAX_COMPONENTS`;
    * a quantity that is not a positive number the stock ledger can keep (three decimals, below `QUANTITY_LIMIT`), on the output
      or on a line, naming the line;
    * a component that is the recipe's own finished item;
    * the same component on two lines (one line, with the total quantity, is the only reading of a recipe that cannot disagree
      with itself);
    * a loop through other recipes: A made of B where B (or something B is made of) is made of A. `cycle_through` finds the
      chain, and the sentence names it.

    That the items are the client's own goods is a fact about the catalogue, asked by the service before it writes and held by the
    database (migration 812's trigger) as the second lock.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Iterable, Mapping, Optional, Sequence

from domain.quantity import QUANTITY_DECIMALS, quantity_violation

#: How many components one recipe may have. The database holds line numbers 1 to 500, which is this figure.
MAX_COMPONENTS = 500

#: The largest quantity NUMERIC(10,3) keeps: seven digits before the point and three after.
QUANTITY_LIMIT = Decimal("9999999.999")

NAME_LIMIT = 120
NOTES_LIMIT = 2000
LINE_NOTES_LIMIT = 500


def quantity_problem(value, what: str) -> Optional[str]:
    """Why `value` cannot be kept as the quantity `what` describes ("The quantity the recipe makes", "Line 3's quantity"),
    or None. Positive, at most three decimals (the column's own rule, `domain/quantity`), and within NUMERIC(10,3)."""
    if value is None or isinstance(value, bool):
        return f"{what} is missing."
    problem = quantity_violation(value)
    if problem:
        return f"{what}: {problem}"
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):  # pragma: no cover - quantity_violation has refused it already
        return f"{what} must be a number."
    if d <= 0:
        return f"{what} must be more than zero."
    if d > QUANTITY_LIMIT:
        return f"{what} is larger than the stock ledger keeps ({QUANTITY_LIMIT:,} at most)."
    return None


def _text(value) -> str:
    return str(value).strip() if value is not None else ""


def problems(*, name, finished_item_id, output_quantity, notes, components: Sequence[Mapping]) -> list[str]:
    """Every reason this recipe cannot be saved, as sentences a person can act on, in the order a person reads the form. Empty
    when it can be. `components` are mappings with `component_item_id`, `quantity` and optional `notes`, in the order written."""
    out: list[str] = []
    if not _text(name):
        out.append("Give the recipe a name, for example Standard.")
    elif len(_text(name)) > NAME_LIMIT:
        out.append(f"The recipe's name is longer than {NAME_LIMIT} characters.")
    if not _text(finished_item_id):
        out.append("Choose the item this recipe makes.")
    q = quantity_problem(output_quantity, "The quantity the recipe makes")
    if q:
        out.append(q)
    if notes is not None and len(str(notes)) > NOTES_LIMIT:
        out.append(f"The recipe's notes are longer than {NOTES_LIMIT} characters.")
    lines = list(components or [])
    if not lines:
        out.append("A recipe needs at least one component.")
        return out
    if len(lines) > MAX_COMPONENTS:
        out.append(f"A recipe holds at most {MAX_COMPONENTS} components; this one has {len(lines)}.")
        return out
    finished = _text(finished_item_id).lower()
    seen: dict[str, int] = {}
    for n, line in enumerate(lines, 1):
        item = _text(line.get("component_item_id")).lower()
        if not item:
            out.append(f"Line {n} names no item.")
        elif finished and item == finished:
            out.append(f"Line {n} is the item the recipe makes. A recipe cannot use what it makes.")
        elif item in seen:
            out.append(f"Lines {seen[item]} and {n} name the same item. Write it once, with the total quantity.")
        else:
            seen[item] = n
        q = quantity_problem(line.get("quantity"), f"Line {n}'s quantity")
        if q:
            out.append(q)
        if line.get("notes") is not None and len(str(line.get("notes"))) > LINE_NOTES_LIMIT:
            out.append(f"Line {n}'s note is longer than {LINE_NOTES_LIMIT} characters.")
    return out


def cycle_through(finished_item_id: str, component_ids: Iterable[str],
                  made_of: Mapping[str, Iterable[str]]) -> Optional[list[str]]:
    """The chain of items through which the finished item would come to be made of itself, or None.

    `made_of` maps each item that has a live recipe (other than the one being saved) to the components across its live recipes.
    The chain starts at the finished item and ends at it again: [A, B, C, A] means A is made of B, B of C and C of A. Only items
    with a recipe can close a loop, so the walk is over `made_of` and nothing else; the first loop found is the one returned, in
    the order the components were written."""
    # Compared without regard to case (a uuid column answers in lower case and a request may not); answered as given.
    given: dict[str, str] = {}

    def key(value) -> str:
        text = _text(value)
        given.setdefault(text.lower(), text)
        return text.lower()

    component_ids = [key(c) for c in component_ids]
    target = key(finished_item_id)
    graph = {key(k): [key(c) for c in v] for k, v in made_of.items()}
    graph.pop(target, None)                      # the recipe being saved replaces what the item is made of
    done: set[str] = set()                       # explored to the end without meeting the finished item
    for start in component_ids:
        if start in done:
            continue
        path = [target, start]
        stack = [(start, iter(graph.get(start, ())))]
        on_path = {start}
        while stack:
            node, children = stack[-1]
            child = next(children, None)
            if child is None:
                stack.pop()
                on_path.discard(node)
                done.add(node)
                path.pop()
                continue
            if child == target:
                return [given[i] for i in path + [target]]
            if child in on_path or child in done or child not in graph:
                continue
            on_path.add(child)
            path.append(child)
            stack.append((child, iter(graph[child])))
    return None


def cycle_sentence(chain: Sequence[str], names: Mapping[str, str]) -> str:
    """The refusal for a loop, naming each item: "This recipe would make Widget out of itself: Widget is made of Gear, and Gear
    is made of Widget." An item with no name is called by its id, which is what a person can look up."""
    def name(i: str) -> str:
        return names.get(i) or names.get(i.lower()) or i
    steps = [f"{name(a)} is made of {name(b)}" for a, b in zip(chain, chain[1:], strict=False)]
    joined = steps[0] if len(steps) == 1 else ", ".join(steps[:-1]) + f", and {steps[-1]}"
    return f"This recipe would make {name(chain[0])} out of itself: {joined}."


__all__ = ["MAX_COMPONENTS", "QUANTITY_LIMIT", "NAME_LIMIT", "NOTES_LIMIT", "LINE_NOTES_LIMIT", "QUANTITY_DECIMALS",
           "quantity_problem", "problems", "cycle_through", "cycle_sentence"]
