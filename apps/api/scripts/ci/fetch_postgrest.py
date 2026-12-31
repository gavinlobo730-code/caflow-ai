#!/usr/bin/env python3
"""Fetch the PostgREST the real-database tests run against, prove it is the one named here, and print its path (POST-A-040; `tests/_real_rest.py`).

    export HARNESS_POSTGREST="$(python3 scripts/ci/fetch_postgrest.py)"          # on a computer
    python3 scripts/ci/fetch_postgrest.py --to-github-env                        # in CI: the steps after it have it

It is one file with everything inside, from the project's own release page. The archive is kept in the cache folder and its checksum asked every time, so a second
run fetches nothing and a changed file is refused. To take a newer one, change the two values below together; the checksum is of the archive.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import sys
import tarfile
import urllib.request
from pathlib import Path

VERSION = "14.1"
SHA256 = "bdab6ab3389ca0d6c1f3b8363491674dbca71875c3f30261d92d8fecdde35277"
URL = f"https://github.com/PostgREST/postgrest/releases/download/v{VERSION}/postgrest-v{VERSION}-linux-static-x86-64.tar.xz"
CACHE = Path.home() / ".cache" / f"postgrest-{VERSION}"


class NotTheOneNamed(Exception):
    """The archive is not the one whose checksum is written here."""


def proven(archive: bytes) -> bytes:
    said = hashlib.sha256(archive).hexdigest()
    if said != SHA256:
        raise NotTheOneNamed(f"PostgREST {VERSION}: the archive's checksum is {said}, and {SHA256} was expected")
    return archive


def fetch(folder: Path = CACHE) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    archive, program = folder / "postgrest.tar.xz", folder / "postgrest"
    if not archive.exists():
        with urllib.request.urlopen(URL, timeout=120) as answer:  # noqa: S310 - the address is the constant above
            got = proven(answer.read())
        archive.write_bytes(got)
    proven(archive.read_bytes())
    with tarfile.open(archive, "r:xz") as inside:
        held = inside.extractfile("postgrest")
        assert held is not None, "the archive holds no `postgrest`"
        program.write_bytes(held.read())
    program.chmod(0o755)
    return program


def main() -> int:
    ask = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ask.add_argument("--to-github-env", action="store_true", help="give the path to the steps after this one as HARNESS_POSTGREST")
    said = ask.parse_args()
    program = fetch()
    if said.to_github_env:
        with open(os.environ["GITHUB_ENV"], "a", encoding="utf-8") as env:
            env.write(f"HARNESS_POSTGREST={program}\n")
    print(program)
    return 0


if __name__ == "__main__":
    sys.exit(main())
