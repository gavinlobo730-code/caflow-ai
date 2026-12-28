"""One export written as one or more ZIP files, each small enough to be stored (POST-A-205, slice 6).

The storage service refuses a file over its own limit (50 MB on the plan the product runs on), so an export of a firm's documents, or of a large client's books, was
prepared for minutes and then could not be kept. A part is closed when the next file would take it past `PART_BYTES`, stored, and the next one begun; a file is never
split, so a single file larger than a part sits alone in one. Each part is a complete ZIP that opens by itself, and the last holds the manifest that names every
file and its part.

A part is written to disk and not to memory: the server has little of it, and an export is the one thing here whose size a firm decides.
"""
from __future__ import annotations

import hashlib
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Callable, Optional, Union

PART_BYTES = 40 * 1024 * 1024


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


class Parts:
    """`keep(number, file)` stores a finished part and answers where; it is asked once per part, in order."""

    def __init__(self, keep: Callable[[int, Path], str], limit: int = PART_BYTES):
        self._keep, self._limit = keep, limit
        self._dir = Path(tempfile.mkdtemp(prefix="export-"))
        self._zip: Optional[zipfile.ZipFile] = None
        self._names: set[str] = set()
        self.kept: list[dict] = []

    @property
    def number(self) -> int:
        """The part the next file goes into, unless it does not fit."""
        return len(self.kept) + 1

    def _file(self) -> Path:
        return self._dir / f"part-{self.number}.zip"

    def _room_for(self, size: int) -> zipfile.ZipFile:
        if self._zip is not None and self._zip.namelist() and self._file().stat().st_size + size > self._limit:
            self._close()
        if self._zip is None:
            self._zip = zipfile.ZipFile(self._file(), "w", compression=zipfile.ZIP_DEFLATED)
        return self._zip

    def _close(self) -> None:
        if self._zip is None:
            return
        self._zip.close()
        self._zip = None
        file = self._file()
        entry = {"part": self.number, "bytes": file.stat().st_size, "sha256": sha256_of(file)}
        entry["path"] = self._keep(self.number, file)
        file.unlink()
        self.kept.append(entry)

    def free_name(self, wanted: str) -> str:
        """`wanted`, or `wanted (2)` where a file of that name is already in the export."""
        stem, dot, end = wanted.rpartition(".")
        base, tail = (stem, dot + end) if dot and "/" not in end else (wanted, "")
        name, n = wanted, 1
        while name.lower() in self._names:
            n += 1
            name = f"{base} ({n}){tail}"
        return name

    def add(self, name: str, what: Union[bytes, Path]) -> int:
        """Put one file in, and answer the number of the part it went into."""
        size = len(what) if isinstance(what, bytes) else what.stat().st_size
        archive = self._room_for(size)
        self._names.add(name.lower())
        if isinstance(what, bytes):
            archive.writestr(name, what)
        else:
            archive.write(what, name)
        return self.number

    def add_zip(self, content: bytes, folder: str = "") -> None:
        """Every file of a ZIP already made, one at a time, under `folder`."""
        import io
        with zipfile.ZipFile(io.BytesIO(content)) as inner:
            for member in inner.namelist():
                self.add(folder + member, inner.read(member))

    def finish(self) -> list[dict]:
        self._close()
        return self.kept

    def discard(self) -> None:
        """Remove what is on this server's disk. What was stored is the caller's to remove."""
        if self._zip is not None:
            self._zip.close()
            self._zip = None
        shutil.rmtree(self._dir, ignore_errors=True)
