#!/usr/bin/env python3
"""Keep the counts in docs/open-items/README.md true.

The open-items ledger (docs/open-items/) is six files of one-line items (the BACKLOG), a file of NEW FINDINGS (everything found from 6 November 2026 on, kept apart so
the backlog's number shows progress on its own) and a parked file. The README states how many items each file holds, so a person closing an item has two things to do:
delete its line, and make the counts agree. This script does the second. Parked items are counted on their own and are not part of the open total; the new findings are
counted on their own too, beside the backlog's total and not inside it. Run it after closing or adding an item:

    python3 scripts/open_items_counts.py            # rewrite the block in README.md
    python3 scripts/open_items_counts.py --check    # exit 1 if the block is out of date (the test does this)

Only the text between the two marker comments is generated; everything else in the README is prose.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEDGER = ROOT / "docs" / "open-items"
START = "<!-- counts:start -->"
END = "<!-- counts:end -->"

SECTIONS = [
    ("pre-demo-A-mine.md", "before the demo: Claude can do alone, with no one's help"),
    ("pre-demo-B-ours.md", "before the demo: owner decides first, or supplies something, or a live session; includes Claude's own builds that wait on the owner"),
    ("pre-demo-C-yours.md", "before the demo: only the owner can do"),
    ("post-demo-A-mine.md", "after the demo: Claude can do alone, with no one's help"),
    ("post-demo-B-ours.md", "after the demo: owner decides first, or supplies something, or a live session, then Claude builds; includes Claude's own builds that wait on the owner"),
    ("post-demo-C-yours.md", "after the demo: only the owner or outsiders can do"),
]
NEW_FINDINGS = ("new-findings.md", "everything found from 6 November 2026 on, kept apart from the backlog above; worked after the backlog's Claude-alone items (the rule is at its head); NOT counted in the backlog's total")
#: The owner's set-aside groups: money, and marketing and website (30-11-2026), a lawyer's (8-12-2026), and ideas from Instagram (1-1-2027). Each holds lines of any letter, with their ids; they are counted on their own and are NOT
#: part of the open numbers, and nothing in them is worked or asked about until the owner says.
LATER = [
    ("money-later.md", "SET ASIDE: every item that is a spend, for later, when the owner says; NOT counted in the open numbers"),
    ("marketing-website-later.md", "SET ASIDE: everything about the public website and marketing, for later, when the owner says; NOT counted in the open numbers"),
    ("lawyer-later.md", "SET ASIDE: every item that waits on a lawyer's reading or drafting, for later, when the owner engages one; NOT counted in the open numbers"),
    ("insta-ideas.md", "SET ASIDE: ideas from Instagram for the future that have no line elsewhere, and a table answering every tip so far; NOT counted in the open numbers"),
]
#: The owner's group of 14-12-2026 (IST): every item that waits on a document or a file the owner sends. Any letter and phase, ids unchanged,
#: and COUNTED in the open numbers, as a column of its own, because it is open work that waits only on the document.
DOCUMENTS = ("documents-to-receive.md", "documents and files the owner sends: every item that waits on a text, a form, a file format or a real file the owner fetches or supplies; counted in the open numbers as its own column")
#: The owner's group of 27-12-2026 (IST): every item that needs somebody signed in to a government portal. Any letter and phase, ids unchanged, and COUNTED in the open
#: numbers as a column of its own; nobody is asked for one until a login exists.
LOGINS = ("needs-a-login.md", "official logins: every item that needs somebody signed in to a government portal (a deductor, an employer, a GST-registered business, a company or a taxpayer); nobody is asked until a login exists; counted in the open numbers as its own column")
PARKED = ("post-demo-parked.md", "after the demo: parked until someone asks or the work is sized down; NOT counted as open")
OTHERS = [
    ("decisions-and-strategy.md", "the 15 owner decisions with the items each gates, what was parked until after the demo (now ordinary items), the 30 Sep strategy and staged roadmap"),
    ("checked-closed.md", "what the sweep tested and found already done, answered or moot, with evidence, so nobody reopens it"),
    ("deletion-plan.md", "which audit and plan documents can be deleted, which must stay and why, and what must be done first"),
    ("progress.md", "the day by day numbers: the backlog open and closed, the new findings found and fixed (IST days)"),
    ("coming-soon.md", "the register of every statement a person is shown that something is planned, coming or not switched on: where, its exact words, what gates it, who acts and the ledger id"),
]

ITEM = re.compile(r"^- \*\*(?P<id>(?:PRE|POST)-[ABC]-\d{3,4})\*\* · `(?P<theme>[a-z\-]+)` · (?P<prio>high|normal|low)\b")


def read_items(path: Path):
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("- **"):
            yield line, ITEM.match(line)


#: Marks a line lettered A (Claude alone) that cannot be built until the owner answers a question that is theirs to supply
#: (a statutory reading, a document). It is the header token `UNSURE` and `live session` are: the question is written in
#: owner-list.md and the line stays lettered A, because ids are never renumbered.
WAITS_ON_OWNER = " · waits on owner"
#: A line lettered A that Claude cannot finish alone because it needs the owner's hands: a real Firefox, Safari or phone, a step on
#: the live database, a program this container is refused, a working session with the owner, or rehearsals only the owner can hold. It is the existing `live session`
#: token; the line stays lettered A because ids are never renumbered.
NEEDS_HANDS = " · live session"
#: A line lettered A that the owner has told Claude to leave until later (until the demo is final, or until a firm asks), or that waits for a client who needs it or for
#: an outside event (a notification, a government service). The owner, 25-12-2026: such a line is not one Claude can do alone.
HELD = " · held"
#: A line born B whose question the owner has ANSWERED with build (30-11-2026 on). It is no longer waiting for the owner to decide: it is Claude's, and it is alone
#: unless one of the three tokens above says something else is still needed (a document, a reading, a registration, money, a working session).
DECIDED = " · decided"


#: An item that carries a POST- or new-finding id but is before the demo. Ids are never renumbered, so the 15 items triaged on
#: 2 October 2026 are the PRE- ids and every item moved before the demo since carries this header token instead.
BEFORE_DEMO = " · before demo"


def is_before_demo(name: str, head: str) -> bool:
    return name.startswith("pre-") or head.startswith("- **PRE-") or BEFORE_DEMO in head


def kind_of_a_line(head: str) -> str:
    """The one reason a line lettered A is not buildable by Claude alone right now, or "alone". The kinds are disjoint and a
    document wins over hands, hands over held, so the four counts always add up to the lines lettered A."""
    if WAITS_ON_OWNER in head:
        return "documents"
    if NEEDS_HANDS in head:
        return "hands"
    if HELD in head:
        return "held"
    return "alone"


#: The file that lists the Claude-alone items that cannot be started yet (they wait on time, another item or an owner's choice).
DEPENDS = "depends-on-something.md"
_ID = re.compile(r"^- \*\*((?:PRE|POST)-[A-Z]-\d+)\*\*")


def depends_on_something(ledger: Path = LEDGER) -> set[str]:
    """The ids listed as rows in depends-on-something.md. An item lettered A and carrying no marker is counted as one that "needs no help
    and can be built now" by `kind_of_a_line`, which reads only the line; this file is the other half of the answer (POST-A-586: the count said
    51 and 14 of them could not be started)."""
    path = ledger / DEPENDS
    if not path.exists():
        return set()
    return set(re.findall(r"^\|\s*((?:PRE|POST)-[A-Z]-\d+)\s*\|", path.read_text(encoding="utf-8"), re.M))


def bucket_of(name: str, head: str) -> str:
    """Where a line stands NOW, one of four, decided by the file it sits in (and, in the one mixed file, by its tokens) and never by its id's letter, because ids
    are never renumbered: a line born `POST-A` may sit in a B file because it waits on someone, and a line born `POST-B` may sit in an A file because the owner has
    decided and nothing more is needed. `alone` is the only bucket that needs no one's help:

        alone     the A files; and, in the new findings, a line lettered A, or lettered B and `decided`, that carries none of the three help tokens
        own       Claude's own build that waits on the owner for a document, a reading, a decision, a registration, money or a working session, or is held:
                  a line born A in a B file, or a line born B with the `decided` token still waiting on something
        decide    lettered B and not yet decided by the owner
        yours     lettered C: only the owner or someone outside this container can do it
    """
    id_letter = re.search(r"-([ABC])-", head)[1]
    decided = DECIDED in head
    if name == NEW_FINDINGS[0]:
        if id_letter == "A" or (id_letter == "B" and decided):
            return "alone" if kind_of_a_line(head) == "alone" else "own"
        return "decide" if id_letter == "B" else "yours"
    file_letter = re.search(r"-([ABC])-", name)[1]
    if file_letter == "A":
        return "alone"
    if file_letter == "B":
        return "own" if (id_letter == "A" or decided) else "decide"
    return "yours"


def a_file_problems(ledger: Path = LEDGER) -> list[str]:
    """Lines in an A file that are not Claude-alone: a help token on the header. The A files hold only what Claude can do with no one's help (the owner's rule of
    30-11-2026); an id born B may be there once the owner decided and nothing else is needed, and an id born C once it is found to need no one (the owner's re-check of
    24-12-2026). The test fails a line that does not fit."""
    bad = []
    for name in ("pre-demo-A-mine.md", "post-demo-A-mine.md"):
        for line, m in read_items(ledger / name):
            head = line.split(" — **", 1)[0]
            if kind_of_a_line(head) != "alone":
                bad.append(f"{name}: {head[:40]} carries a token that says it waits on someone: it belongs in the B file")
    return bad


def render_block(ledger: Path = LEDGER) -> str:
    waiting = depends_on_something(ledger)
    zero = lambda: {"alone": 0, "own": 0, "docs": 0, "login": 0, "decide": 0, "yours": 0}  # noqa: E731
    back, new, before, docs, login = zero(), zero(), zero(), zero(), zero()
    alone_ids: set[str] = set()
    rows, total, pre, high, unsure = [], 0, 0, 0, 0
    for name, desc in SECTIONS:
        n = 0
        for line, m in read_items(ledger / name):
            n += 1
            head = line.split(" — **", 1)[0]
            b = bucket_of(name, head)
            back[b] += 1
            if m and m["prio"] == "high" and name.startswith("post-"):
                high += 1
            if " · UNSURE" in head:
                unsure += 1
            if b == "alone" and _ID.match(head):
                alone_ids.add(_ID.match(head)[1])
            if is_before_demo(name, head):
                pre += 1
                before[b] += 1
        total += n
        rows.append(f"| [{name}]({name}) | {n} | {desc} |")
    new_total, new_pre, new_high, new_unsure = 0, 0, 0, 0
    new_alone_ids: set[str] = set()
    for line, m in read_items(ledger / NEW_FINDINGS[0]):
        new_total += 1
        head = line.split(" — **", 1)[0]
        b = bucket_of(NEW_FINDINGS[0], head)
        new[b] += 1
        if is_before_demo(NEW_FINDINGS[0], head):
            new_pre += 1
            before[b] += 1
        if m and m["prio"] == "high":
            new_high += 1
        if " · UNSURE" in head:
            new_unsure += 1
        if b == "alone" and _ID.match(head):
            new_alone_ids.add(_ID.match(head)[1])
    for group, row, key in ((DOCUMENTS, docs, "docs"), (LOGINS, login, "login")):
        for line, _m in read_items(ledger / group[0]):
            row[key] += 1
            if is_before_demo(group[0], line.split(" — **", 1)[0]):
                before[key] += 1
    docs_total, login_total = docs["docs"], login["login"]
    queued, new_queued = len(alone_ids & waiting), len(new_alone_ids & waiting)
    alone = back["alone"] + new["alone"]
    queued_all = queued + new_queued
    both = {k: back[k] + new[k] + docs[k] + login[k] for k in back}
    every = total + new_total + docs_total + login_total
    rows.append(f"| [{NEW_FINDINGS[0]}]({NEW_FINDINGS[0]}) | {new_total} | {NEW_FINDINGS[1]} |")
    rows.append(f"| [{DOCUMENTS[0]}]({DOCUMENTS[0]}) | {docs_total} | {DOCUMENTS[1]} |")
    rows.append(f"| [{LOGINS[0]}]({LOGINS[0]}) | {login_total} | {LOGINS[1]} |")
    later_counts = {}
    for lname, ldesc in LATER:
        later_counts[lname] = sum(1 for _ in read_items(ledger / lname))
        rows.append(f"| [{lname}]({lname}) | {later_counts[lname]} | {ldesc} |")
    parked = sum(1 for _ in read_items(ledger / PARKED[0]))
    parked_text = PARKED[1] if parked else "retired on 18 November 2026: every item that was parked is now an ordinary item in its own letter file"
    rows.append(f"| [{PARKED[0]}]({PARKED[0]}) | {parked} | {parked_text} |")
    for name, desc in OTHERS:
        rows.append(f"| [{name}]({name}) | — | {desc} |")

    def table_row(label: str, d: dict) -> str:
        return f"| {label} | {d['alone']} | {d['own']} | {d['docs']} | {d['login']} | {d['decide']} | {d['yours']} | {sum(d.values())} |"

    lines = [START, "", "| file | items | what it holds |", "|---|---|---|", *rows, "",
             f"**THE BACKLOG: {total} open items** ({pre} before the demo, {total - pre} after); {high} after-demo items are `high` priority; {unsure} are UNSURE. "
             + (f"A further **{parked} items are parked** (not counted above)." if parked else "Nothing is parked.")
             + f" The owner's four groups, kept apart and shown below, are for later and are not in these active numbers.",
             "",
             f"**WHAT CLAUDE CAN DO ALONE, WITH NO ONE'S HELP: {alone} of the {every} open items** ({back['alone']} in the backlog, {new['alone']} in the new findings). "
             f"Only these are in the A files: a line that waits on anyone is not there. {alone - queued_all} can be started today and {queued_all} wait their turn behind something else "
             f"(listed in [depends-on-something.md](depends-on-something.md)). **The other {every - alone} need the owner**: {both['docs']} wait on a document or a file the owner sends "
             f"(all in [{DOCUMENTS[0]}]({DOCUMENTS[0]})), {both['login']} need somebody signed in to a government portal (all in [{LOGINS[0]}]({LOGINS[0]}), and nobody is asked until a login exists), {both['own']} are Claude's own builds that start the moment "
             f"the owner supplies a working session, a setting, a decision or a registration (the questions are in [owner-list.md](owner-list.md)), {both['decide']} wait for the owner to decide "
             f"or approve a spend first, and {both['yours']} only the owner or someone outside this container can do.",
             "",
             "| open items | Claude alone | Claude's own, waiting on the owner | documents and files the owner sends | an official login | the owner decides first | only the owner | all |",
             "|---|---:|---:|---:|---:|---:|---:|---:|",
             table_row("backlog", back), table_row("new findings", new), table_row("documents group", docs), table_row("official logins", login), table_row("**all**", both), "",
             "| set aside by the owner, for later, when he says | items |",
             "|---|---:|",
             f"| Money | {later_counts['money-later.md']} |",
             f"| Marketing and website | {later_counts['marketing-website-later.md']} |",
             f"| With a lawyer | {later_counts['lawyer-later.md']} |",
             f"| Ideas from Instagram | {later_counts['insta-ideas.md']} |",
             f"| **all four groups** | {sum(later_counts.values())} |", "",
             f"**All together the ledger holds {every + sum(later_counts.values())} items**: {every} active (the table above) and {sum(later_counts.values())} set aside in the four groups.",
             "",
             f"**NEW FINDINGS: {new_total} open** ({new_pre} before the demo, {new_total - new_pre} after; {new_high} `high` priority; {new_unsure} UNSURE), counted apart from the backlog "
             f"and worked after the backlog's Claude-alone items. The day by day numbers are in [progress.md](progress.md).",
             "",
             f"**BEFORE THE DEMO (the list to start from).** {sum(before.values())} open items are before the demo ({pre} of the backlog, {new_pre} of the new findings, {before['docs'] + before['login']} in the documents and login groups; "
             f"the 15 triaged on 2 October 2026 carry a `PRE-` id and every item moved before the demo since carries the header token `before demo`, because ids are never renumbered). "
             f"Of these, **{before['alone']} Claude can do alone**, {before['own']} are Claude's own builds waiting on the owner for a reading or a working session, {before['docs']} wait on a document the owner sends, {before['login']} need an official login, "
             f"{before['decide']} need the owner to decide first and {before['yours']} only the owner or someone outside this container can do. "
             f"To list them: every line of the three `pre-demo-` files, and `grep -n \"· before demo\" docs/open-items/post-demo-*.md docs/open-items/new-findings.md docs/open-items/documents-to-receive.md docs/open-items/needs-a-login.md`.",
             "", END]
    return "\n".join(lines)


def apply(readme_text: str, block: str) -> str:
    if START not in readme_text or END not in readme_text:
        raise SystemExit(f"README.md must contain {START} and {END}")
    head, rest = readme_text.split(START, 1)
    _, tail = rest.split(END, 1)
    return head + block + tail


def main(argv: list[str]) -> int:
    readme = LEDGER / "README.md"
    text = readme.read_text(encoding="utf-8")
    new = apply(text, render_block())
    if "--check" in argv:
        if new != text:
            print("docs/open-items/README.md counts are out of date: run python3 scripts/open_items_counts.py")
            return 1
        return 0
    if new != text:
        readme.write_text(new, encoding="utf-8")
        print("README.md counts updated")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
