# Saints Row Forge: agent contract

Table mods for Saints Row: The Third (2011) and Saints Row IV (legacy) on
Windows: a job file names the edits, the forge extracts the packed table,
patches it, checks that nothing else changed and stages loose tables, packages
and a receipt. Python 3.10+, standard library only. Public repo.

This file is for working **on** the forge. How to **use** it from an agent
(workflow, job format, error contract) is in `AI-INTEGRATION.md`, which ships.
`STATE.md` has the current state and dead ends, `PLAN.md` the open work.

## Start here

- `python src\srforge_cli.py doctor --json`: games, editions, asset index, warnings.
- `python src\srforge_cli.py capabilities --json`: every command and the
  capability matrix. `--version` prints the version.
- Every command takes `--json`. An error is one object: `error {code, message,
  hint}`, `fix`, `next`. Exit codes: 0 ok, 1 forge bug, 2 validation, 3 not
  found, 4 file access or dependency, 5 refused.

## Map

| Path | Holds |
|---|---|
| `src/srforge/__init__.py` | the version, stated once |
| `src/srforge/core/flow.py` | every operation start to finish; CLI and MCP call only this |
| `src/srforge/core/modbuild.py` | the steps: jobs, extract, patch, diff, scope guard, package |
| `src/srforge/core/index.py` | which packfile or loose file wins; `vanilla()` is the packed original |
| `src/srforge/core/discovery.py` | install folder and edition |
| `src/srforge/core/merger.py` | three-way table merge |
| `src/srforge/formats/packfile.py` | opens by version word, writes by game (v06 SRTT, v0A SRIV) |
| `src/srforge/formats/` | `vpp06`, `vpp`, `xtbl`; `asm`, `strings`, `lua` are library only |
| `src/srforge_cli.py`, `mcp_server/server.py` | thin front ends |
| `tests/run_tests.py`, `tests/fixtures.py` | the suite and its synthetic games |
| `knowledge/` | sourced format notes, shipped; never proof of a capability |

## Rules

- Never write to a game folder. Builds go to the workspace only.
- New behaviour goes into `flow.py`, so the CLI and the MCP server get it together.
- A capability row says `native` only when a command reaches the code. No claim
  about in-game loading until someone has seen it in the game.
- `t_v06_and_v0a_match_the_reference_writers` pins hashes of the **reference**
  tools' output. If it fails, the writer is wrong; never paste our own hash in.
- A table is saved through `Xtbl.save()`, which refuses output that does not
  read back.
- No game files, third-party binaries, machine paths, user names or personal
  data in any file, commit or release text.
- The installer list (`$coreItems` in `Install.ps1` and `Update.ps1`) names what
  an install gets; a new shipped top-level file belongs in both.

## Verify

```powershell
python tests\run_tests.py
powershell -NoProfile -ExecutionPolicy Bypass -File tests\Test-Installer.ps1
```

Both are offline, need no game and no admin, and write only to temp folders. CI
(`tests`) runs both on Windows with Python 3.12.

## Release

1. Set `__version__` in `src/srforge/__init__.py`, add `## X.Y.Z - YYYY-MM-DD`
   to `CHANGELOG.md` (a test compares the two), run both gates, update
   `QUALITY.md`, `STATE.md` and `PLAN.md`.
2. Commit, push `main`, wait for `tests` to pass on that exact commit.
3. Tag `vX.Y.Z` on it and build the zip from the tag:

   ```powershell
   git -c core.autocrlf=false archive --format=zip --prefix=SaintsRowForge/ -o SaintsRowForge-vX.Y.Z.zip vX.Y.Z
   ```

   Keep the `-c`: with `core.autocrlf=true` the zip gets CRLF text. This command
   rebuilds the published v0.2.5 zip byte for byte. `.gitattributes` leaves
   the maintainer records out.
4. Write `SaintsRowForge-vX.Y.Z.zip.sha256` holding one line: the lowercase
   SHA-256, two spaces, the zip's file name, LF.
5. Publish a GitHub release for the tag with both files and the CHANGELOG entry
   as its text. Download the zip again and compare the hash.
6. Never move a tag or replace an asset; a mistake gets a new patch version.

Records kept in the repo and out of the zip: `AGENTS.md`, `CLAUDE.md`,
`STATE.md`, `PLAN.md`, `QUALITY.md`, `upstreams.json`.
