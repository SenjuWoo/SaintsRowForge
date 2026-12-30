<div align="center">

![Saints Row Forge: a purple tile with a gold star over a dark fleur mark, with the tagline 'Receipted table mods for Saints Row: The Third and Saints Row IV. Game files stay read-only.' and chips for VPP v06 + v0A, XTBL patch, mod merge, receipts and 13 MCP tools](docs/presentation/hero.png)

[![tests](https://github.com/SenjuWoo/SaintsRowForge/actions/workflows/tests.yml/badge.svg)](https://github.com/SenjuWoo/SaintsRowForge/actions/workflows/tests.yml)
[![Release](https://img.shields.io/github/v/release/SenjuWoo/SaintsRowForge?label=release&color=e8c547&labelColor=140c1c)](https://github.com/SenjuWoo/SaintsRowForge/releases/latest)
[![Python](https://img.shields.io/badge/python-3.10%2B-c4a0e8?labelColor=140c1c)](https://www.python.org/downloads/)
[![Dependencies](https://img.shields.io/badge/runtime%20deps-none-f0abfc?labelColor=140c1c)](src/srforge)
[![License: MIT](https://img.shields.io/badge/license-MIT-c084fc?labelColor=140c1c)](LICENSE)

**[Install](#install)** · **[First mod](#your-first-mod)** · **[Commands](#commands)** · **[Status](#what-works)** · **[Merging](#merging-mods)** · **[MCP](#mcp-server)** · **[How it works](#how-it-works)** · **[Changelog](CHANGELOG.md)**

</div>

Saints Row Forge is a modding workbench for **Saints Row: The Third** (PC) and
**Saints Row IV** (PC) that people and AI agents can both drive. It reads the
game's packfiles (VPP) and the tables in them (XTBL) with its own Python code,
applies your table edits from a small job file, checks that nothing else
changed, and writes the finished tables plus a packed `.vpp_pc` with a SHA-256
receipt. Your game folder is never written. Use it from the CLI or from any
MCP-capable agent (Hermes, Claude Desktop, Codex, ...).

## What you get

- **Native formats, no external tools.** VPP packfiles (SRTT v06 and SRIV v0A, condensed and compressed) and XTBL tables are read and written in pure Python. The library also holds ASM, str2, `le_strings` and Lua helpers that no command uses yet.
- **Edits as data.** A job file says "multiply this field by 1.25" or "set that one to 450". The forge pulls the right table out of the right packfile (patch packfiles win over base ones, as in the game), applies the job and records old and new values.
- **A scope guard.** The semantic diff after every patch must only touch the records and fields the job names. Anything else fails the build instead of shipping.
- **A mod merger.** Two mods that ship their own copy of the same table normally means last one wins. `merge` three-way merges every `.xtbl` against vanilla, keeps both mods' additions and logs real conflicts.
- **Receipts.** Every build reopens its own packages, hashes inputs and outputs, and writes `build-receipt.json`.
- **Honest status.** `doctor` and the capability matrix say `native`, `library_only`, `manual` or `unsupported` per format. Textures, meshes, audio and Workshop are reported as unsupported, not faked.

![Terminal: srforge discover finds the SRIV fixture install and reports SRTT not found; doctor shows SRIV's asset index ready with 6 logical files, vpp, xtbl and asm native, peg and texture unsupported; asset find locates weapons.xtbl in patch_compressed.vpp_pc; xtbl query reads SMG Weapon/Damage as 33 from the patch packfile](docs/presentation/screenshot-discover-query.png)

## Install

**You need:** Windows 10/11, [Python](https://www.python.org/downloads/) 3.10+,
and Saints Row: The Third (the 2011 original) and/or Saints Row IV in its
legacy version ([why](#saints-row-iv-legacy-or-re-elected)).

1. Download the zip from the [latest release](https://github.com/SenjuWoo/SaintsRowForge/releases/latest) and unzip it anywhere.
2. Right-click `Install.ps1` and choose **Run with PowerShell** (no admin needed). It installs to `%LOCALAPPDATA%\SaintsRowForge` and runs `doctor` on the result.
3. Double-click `START-HERE.bat` whenever you want status and help.

`Install.ps1` stages the new code beside the live install, moves the old code to
a timestamped backup and restores it if activation or `doctor` fails.
Workspaces, Inbox, logs and `tools_vault` are never touched by the swap.
`Update.ps1` and `Uninstall.ps1` ship alongside it.

Prefer git? Clone and run straight from source; the commands are the same with
the checkout's `src\srforge_cli.py`:

```bat
git clone https://github.com/SenjuWoo/SaintsRowForge
cd SaintsRowForge
python src\srforge_cli.py doctor
```

The forge finds games through your Steam libraries. For a copy somewhere else,
point it at the folder per game. Each variable only affects its own game and
beats Steam's copy; `discover` says where each path came from:

```bat
set SRFORGE_GAME_SRTT=D:\Games\Saints Row The Third
set SRFORGE_GAME_SRIV=D:\Games\Saints Row IV
```

`SRFORGE_HOME` moves the forge's data folder (Workspaces, Inbox, tools_vault)
away from `%LOCALAPPDATA%\SaintsRowForge`.

There is no `srforge` launcher on PATH: below, `srforge` stands for
`python %LOCALAPPDATA%\SaintsRowForge\src\srforge_cli.py` (installed) or
`python src\srforge_cli.py` (checkout).

### Saints Row IV: legacy or Re-Elected

Since December 2022 Steam installs Saints Row IV **Re-Elected** by default. The
table-mod guides and the Workshop were made for the version before it. Steam
still offers that one as a beta branch:

1. In your Steam library, right-click **Saints Row IV** and choose **Properties**.
2. Open **Betas** and pick `sriv_legacy` (Legacy Version of Saints Row IV).
3. Let Steam download it, then run `srforge doctor`: it should say `Edition: legacy`.

`doctor` tells the two apart by the game's exe and warns on Re-Elected. Players
report mixed results with mods and DLC on that branch, and the forge itself has
not been tested on Re-Elected files.

## Your first mod

One weapon stat, fully receipted:

```bat
set CLI=%LOCALAPPDATA%\SaintsRowForge\src\srforge_cli.py
python %CLI% doctor
python %CLI% mod new MyFirstMod --game sriv
```

Create `%LOCALAPPDATA%\SaintsRowForge\Workspaces\MyFirstMod\source\jobs\weapons.json`:

```json
{"operations": [
  {"operation": "multiply", "file": "weapons.xtbl",
   "record": "SMG-Storm", "field": "Magazine_Size", "value": 1.25}
]}
```

```bat
python %CLI% mod patch --workspace %LOCALAPPDATA%\SaintsRowForge\Workspaces\MyFirstMod
python %CLI% mod diff  --workspace %LOCALAPPDATA%\SaintsRowForge\Workspaces\MyFirstMod
python %CLI% mod build --workspace %LOCALAPPDATA%\SaintsRowForge\Workspaces\MyFirstMod
```

The finished mod is in `Workspaces\MyFirstMod\release\`, read back and SHA-256
receipted. Your game files were never touched.

A job file holds a list of operations: `set`, `multiply`, `add` or
`clone_record` (its `value` is the new record's name). Nested fields use a path
such as `Weapon/Damage`:

```json
{"operations": [
  {"operation": "set", "file": "weapons.xtbl",
   "record": "Pistol-Revolver", "field": "Ragdoll_Force_Shoot", "value": 450},
  {"operation": "multiply", "file": "weapons.xtbl",
   "record": "SMG-Storm", "field": "Magazine_Size", "value": 1.25}
]}
```

`multiply` keeps whole numbers whole, but a fractional result is written as a
decimal (45 x 1.25 = 56.25). Pick factors that suit the field, or use `set`.

![Terminal: mod patch applies two operations, SMG Weapon/Clip_Size 45 to 90 and Pump Shotgun Weapon/Impulse 240 to 400; mod diff reports exactly those two changed fields; mod build reports status verified_static and stages release/weapons.vpp_pc](docs/presentation/screenshot-mod-build.png)

### Installing your finished mod

The forge deliberately never writes your game directory. `release\` holds:

| File | Use |
|---|---|
| `loose\*.xtbl` | the edited tables. Copy them into the folder with the game's exe |
| `INSTALL.txt` | the same steps with your game's folder and any warning for this mod |
| `*.vpp_pc` | the same tables, one package per table. For Saints Row IV Workshop packaging |

The game loads files beside its exe last, so they win over its packfiles. That
is what the [guides for both games](knowledge/07-ONLINE-GUIDE-LINKS.md)
describe. Loading a forge build in the game has not been verified, and no guide
says that a game picks up an extra `.vpp_pc` on its own.

If a loose copy of a table is already installed, the forge still starts from the
packed original and warns you: that file's edits are not in your build. Use
`merge` to combine them, or `--installed` to read it.

## Commands

| Need | Command |
|---|---|
| Find installed games | `srforge discover` |
| Full health report: games, edition, asset index, capabilities, tools | `srforge doctor` |
| Commands and the per-game capability matrix | `srforge capabilities` |
| Which packfile holds a file | `srforge asset find <part> --game sriv` · `asset origin <name> --game sriv` |
| Pull a file into a workspace | `srforge asset extract --name <file> --workspace <ws> --game sriv` |
| Read one table value from the game | `srforge xtbl query --file weapons.xtbl --record <r> --field <f> --game sriv` |
| New workspace | `srforge mod new <name> --game srtt\|sriv` (or `project new`) |
| Check a workspace's jobs | `srforge project validate <ws>` |
| Apply jobs, show the semantic diff, build | `srforge mod patch\|diff\|build --workspace <ws>` |
| Merge mods that share tables | `srforge merge --game sriv <modA> <modB> ...` |
| Register third-party tools | `srforge deps import` · `deps status` |

Exit codes: `0` ok · `1` generic · `2` validation · `3` not found ·
`4` dependency or file access · `5` refused. `--json` works on every command; an
error is then one object with `error`, `fix` and `next` (a command to run).

## What works

The readers were checked on real Steam installs of both games when they were
built. The full path from job to package runs in the tests on synthetic files
in each game's own packfile version; no build has been loaded in a game yet.

| Area | SRTT | SRIV |
|---|---|---|
| Game detection + asset index | ✅ 21k files | ✅ 23k files |
| VPP packfiles | ✅ native v06 reader/writer, same bytes as Gibbed's packer | ✅ native v0A reader/writer, same bytes as ThomasJepp's |
| XTBL parse/query/patch/diff | ✅ | ✅ |
| Cross-mod table **merge** (mod manager) | ✅ | ✅ |
| ASM and str2 (sizes update) | library only, no command | library only, no command |
| le_strings extract/build | library only, no command | library only, no command |
| Lua block check | library only, no command | library only, no command |
| PEG/CPEG textures / meshes / audio / workshop | ❌ not implemented (reported `unsupported`) | ❌ not implemented (reported `unsupported`) |

The capability matrix (`srforge doctor`, `sr_capabilities`) is the source of
truth: its statuses always reflect what this build actually contains.

## Merging mods

Saints Row mods ship full copies of shared tables, so installing two mods that
touch the same table normally means last-one-wins data loss. The forge
three-way merges every `.xtbl` against vanilla instead:

```bat
srforge merge --game sriv "C:\path\to\ModA" "C:\path\to\ModB"
```

- records added by either mod: both survive
- distinct edits to different fields: all applied
- two mods editing the same field: **conflict logged** in `merge-report.json`
  (later-listed mod wins; every value is kept in the report)
- non-table file collisions (`.str2_pc`, `.asm_pc`, ...): flagged, later wins

A "field" here is a direct child element of a record. Two mods that change
different values inside the same parent element (say both under `<Weapon>`)
count as editing the same field, and the conflict is logged. Vanilla archives
are **never written**; every merge builds into a new workspace.

![Terminal: srforge merge of ModA and ModB merges weapons.xtbl with 1 conflict and 2 additions; the merge report lists ModA's Gat Rifle and ModB's Rocket Fist as additions, and the SMG Weapon conflict with ModB as the winner and both values kept](docs/presentation/screenshot-merge.png)

## MCP server

No dependencies; a small stdio JSON-RPC server that runs the same code as the
commands:

```bat
python mcp_server\server.py
```

13 typed tools: `sr_doctor sr_game_detect sr_capabilities sr_knowledge_search
sr_asset_search sr_asset_origin sr_asset_extract sr_xtbl_query sr_project_new
sr_mod_patch sr_mod_diff sr_mod_build sr_conflicts`.

`sr_knowledge_search` queries the additive `knowledge/` reference layer (format
notes, SDK adapter recipes, an upstream source map with provenance). It is
evidence for research, never proof of a capability; the capability matrix stays
authoritative. [AI-INTEGRATION.md](AI-INTEGRATION.md) covers client setup and
[AI-KNOWLEDGE.md](AI-KNOWLEDGE.md) the knowledge layer.

## How it works

```mermaid
flowchart LR
  GAME["Your SRTT / SRIV install (read-only)"] --> IDX["asset index: base and patch packfiles"]
  IDX --> EXT["extract the tables a job names"]
  JOB["source/jobs/*.json"] --> PATCH
  EXT --> PATCH["patch: old and new values recorded"]
  PATCH --> DIFF["semantic diff + scope guard"]
  DIFF --> BUILD["build .vpp_pc, read it back"]
  BUILD --> REC["release/: loose tables, INSTALL.txt, .vpp_pc + build-receipt.json"]
```

- **Standard library only.** No runtime dependencies, no network, no daemon.
- **Precedence like the game.** Loose files beside the exe beat patch packfiles, which beat the rest; `asset origin` shows every copy and which one counts. Edits always start from the packed original.
- **Third-party tools are never redistributed.** Drop downloads into `%LOCALAPPDATA%\SaintsRowForge\Inbox` (or `inbox/` in a checkout) and run `deps import`. Provenance (source URL + SHA-256) is pinned in `tools_vault/manifest.json`, and execution refuses unregistered binaries. See [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).

## Tested

```bat
python tests\run_tests.py
powershell -NoProfile -ExecutionPolicy Bypass -File tests\Test-Installer.ps1
```

The suite runs 38 checks with no pytest and no game assets: format round-trips,
packfile bytes against the reference writers, precedence, failure paths, the
scope guard, the merge engine, and end-to-end CLI and MCP runs against synthetic
fixtures in each game's packfile version (`tests/fixtures.py`). The installer tests cover fresh install, data
preservation, rollback and the uninstalled case. Both run in CI on Windows.
The screenshots above are real runs of 0.2.4 against those fixtures; newer
versions print a little more.

## License

[MIT](LICENSE). Saints Row is a trademark of its owners. This project is unofficial.
