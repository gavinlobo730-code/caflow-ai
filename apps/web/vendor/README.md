# A library kept here as a file

`xlsx-0.20.3.tgz` is SheetJS Community Edition 0.20.3 (Apache-2.0; its licence is inside), exactly as its publisher serves it at
`https://cdn.sheetjs.com/xlsx-0.20.3/xlsx-0.20.3.tgz`, fetched on 27-12-2026.

- SHA-256 `8dc73fc3b00203e72d176e85b50938627c7b086e607c682e8d3c22c02bb99fe8`
- `pnpm-lock.yaml` holds its SHA-512, and an install refuses a file that does not match it.

**Why it is not taken from the npm registry.** The publisher stopped publishing there at 0.18.5, and that version has two published weaknesses in
reading a file somebody else made: CVE-2023-30533 (fixed in 0.19.3) and CVE-2024-22363 (fixed in 0.20.2). The import dialog reads workbooks people
upload. The publisher's own advice is to keep the file in the repository, which also means a build needs no third site to be up.

**Nothing raises a pull request for a newer version of it**, because the bot that does that reads the registry. The dependency audit still reads its
version from the lock file and fails on a new high advisory. To replace it: fetch the new file, compare its reading of real workbooks with this one's,
put it here, point `package.json` at it, run `pnpm install`, and check that the lock file's other lines did not move.
