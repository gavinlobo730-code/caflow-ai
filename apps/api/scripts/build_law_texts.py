"""
Cut the stored law into the passages the assistant may quote (POST-C-025).

    cd apps/api && python -m scripts.build_law_texts        (after a text is added to docs/compliance/sources and named in domain/law/catalogue.tsv)
    cd apps/api && python -m scripts.build_law_texts --index  (what the Dockerfile runs: the word index, from the passages already cut)

The texts stay in `docs/compliance/sources`, where each one's provenance is written. The server's image holds only `apps/api`, so the passages are kept there too, one compressed file a text. The same text
always gives the same file, and `tests/test_the_assistant_quotes_only_the_law_that_is_stored.py` cuts them again and compares.
"""
from __future__ import annotations

import hashlib
import json
import lzma
import sys
from pathlib import Path

from domain.law import search
from domain.law.passages import passages_of

# `.parent` and never `parents[3]`: in the server's image this file is /app/scripts/…, three folders up is past the root, and `parents[3]` raises while the module loads.
SOURCES = Path(__file__).resolve().parent.parent.parent.parent / "docs" / "compliance" / "sources"


def cut(document: search.Document) -> dict:
    files = [f.read_text(encoding="utf-8") for f in document.files(SOURCES)]
    return {"sha256": hashlib.sha256("".join(files).encode("utf-8")).hexdigest(), "passages": [[p.where, p.heading, p.text, p.table] for p in passages_of(files, document.kind, document.title)]}


def packed(document: search.Document) -> bytes:
    return lzma.compress(json.dumps(cut(document), ensure_ascii=False, separators=(",", ":")).encode("utf-8"), preset=9)


def main() -> None:
    if "--index" in sys.argv:
        print(f"{search.build(search.BUILT)} passages indexed")
        return
    search.TEXTS.mkdir(exist_ok=True)
    kept = set()
    for document in search.catalogue():
        to = search.TEXTS / f"{document.slug}.json.xz"
        kept.add(to.name)
        new = packed(document)
        if not to.exists() or to.read_bytes() != new:
            to.write_bytes(new)
            print("written", to.name)
    for old in search.TEXTS.glob("*.json.xz"):
        if old.name not in kept:
            old.unlink()
            print("removed", old.name)


if __name__ == "__main__":
    main()
