# Changelog

## 0.2.6 - 2026-12-30

Saints Row: The Third works from query to build.

- Fixed: every command opens version 0x06 packfiles, and mods for Saints Row: The Third are written as 0x06. Before, everything after asset search failed with "unsupported packfile version 0x6", and a build produced a Saints Row IV package.
- Fixed: the v06 writer left out the file size and aligned files to 16 bytes instead of 2048, so other tools could not read its packages. Uncompressed packages now match Gibbed's packer byte for byte.
- Fixed: Saints Row IV packages could carry a wrong header checksum, and names with an odd length were misread by ThomasJepp's tools. They now match his writer byte for byte.
- Fixed: a loose table in the game folder broke every read of that table. Edits start from the packed original, a warning names the loose file, and `--installed` reads it. Patch, diff and build take the original from the game each time, so a file you extracted with `--installed` cannot become the base.
- Fixed: every package of a multi-table mod held all of the mod's tables. Each now holds its own.
- Fixed: the MCP tools failed in the documented order, and `sr_mod_build` left no package or receipt in place. The server now runs the same code as the commands, reports the forge's version and answers in the client's protocol version. Wrong arguments and unreadable input get a proper error instead of an internal one or a crash.
- Fixed: `SRFORGE_GAME_SRTT` / `SRFORGE_GAME_SRIV` lost to a Steam copy. They now win, and one that points to a missing folder is an error.
- Fixed: saving a table dropped the XML declaration, the comments before the first element and attributes on fields, and could write invalid XML. Values, attributes, comments, whitespace and the encoding now stay as they were, and a table that does not read back is not saved. Not kept: `<X></X>` and `<X/>` become `<X />`, attributes come out in double quotes, `&quot;` in a value becomes a plain quote, CDATA becomes escaped text, a DOCTYPE and any comment after it are dropped, and a file with mixed line endings gets CRLF throughout.
- Fixed: `set` on a field that holds other fields mixed text into them and passed the scope guard. It is refused now. On a value that follows a comment, an edit kept the old value beside the new one; it now replaces the value and keeps the comment, and diff and merge see such values too.
- Fixed: `merge` took a folder's files twice when another folder's name began the same way (`Mod` and `ModB`), which could reverse "later mod wins". A merge in which no folder holds a table is an error, a single folder without one is named in a warning, and a merge that fails leaves no workspace behind.
- Fixed: `multiply` and `add` refuse results that are not finite numbers, and very large or very small results are no longer written in a form that lost digits.
- Fixed: a damaged or cut-off packfile is reported as such. Before, a cut-off one could be extracted as a shorter file.
- Fixed: a missing workspace, an empty job list or a missing mod folder counted as success, some errors ended in a traceback, and some hints named commands that do not exist. With `--json` every error is one object with `error`, `fix` and `next`.
- Fixed: the scope guard only compared records. A changed field that no job names now fails the build too, as the README says.
- Added: `release/loose/` with the edited tables and an `INSTALL.txt` for your game folder. The guides describe loose files, not extra packages; loading a build in the game is still unverified.
- Added: `doctor` shows which edition of Saints Row IV is installed and warns on Re-Elected. The README has the Steam steps for the legacy version.
- Added: `srforge capabilities` and `srforge --version`.
- Changed: language files, the Lua check, ASM and str2 are listed as "library only", because no command reaches them.
- Changed: reading one field through MCP takes a path such as `Weapon/Damage`, as in the CLI. A wrong path is an error that names the right one.
- Removed: `APPLY-KNOWLEDGE-PACK.ps1` and the roadmap in `knowledge/`.

## 0.2.5 - 2026-12-29

- Fixed: `merge` lost edits when a record repeats a tag (the two `Projectile_Info` blocks of a weapon). Each edit moved its block to the end, so the next one hit the wrong block and the report showed a conflict of a mod with itself. Blocks now stay where they are.
- Fixed: `clone_record` and `remove_record` crashed on tables without a `Records` element, such as `weapons.xtbl`, the README's own example. A clone is placed right after its source.
- Fixed: the diff and the scope guard did not see a change in the first of two repeated blocks. The diff names it by position, `Projectile_Info[0]/Speed`, and job fields take the same form.

## 0.2.4 - 2026-11-25

- Fixed: `SRFORGE_GAME_SRTT` / `SRFORGE_GAME_SRIV` now reach every CLI command. Before, only `discover` and `doctor` read them, so `asset`, `xtbl query --game`, `mod patch`, `mod build` and `merge` failed with SRF-GAME-002 ("installation not found") for any install outside a Steam library, even though the error's own hint said to set those variables. `discover` and `doctor` also gave one game's folder to both games, so setting only `SRFORGE_GAME_SRIV` made SRTT look installed at the SRIV path. Each variable now applies to its own game only, the same way the MCP server already did it.
- Added a regression test that drives the CLI (`discover`, `xtbl query`, `mod new`, `mod build`) with only `SRFORGE_GAME_SRIV` set (19 checks).
- README rebuilt: cover image, real screenshots from fixture runs, a commands table, install notes for the environment variables, the merge field granularity, and a note that `multiply` can write decimals into whole-number fields.
- Added this changelog.

## 0.2.3 - 2026-11-06

- `Install.ps1` and `Update.ps1` no longer mirror over the live install. The new code is staged beside it, the old code is moved to a timestamped backup, and a failed activation or a failing doctor restores the previous version and exits non-zero. Workspaces, Inbox, logs and tools_vault are never touched by the swap.
- `tests/Test-Installer.ps1` covers fresh install, data preservation, rollback and the uninstalled case, and runs in CI.

## 0.2.2 - 2026-08-22

- Cold-start fixes: `mod patch` extracts the tables it needs, like `mod build`; `mod new` creates `source/jobs`.

## 0.2.1 - 2026-08-22

- Installers replace code on update and ship the knowledge and scripts folders; README install section and five-minute new-user path.

## 0.2.0 - 2026-08-22

- Mod manager: cross-mod XTBL three-way merge (`merge`).
- Knowledge layer (`knowledge/`, `sr_knowledge_search`).

## 0.1.0 - 2026-08-22

- First public release: native VPP/ASM/XTBL/strings engines, transactional builds with receipts, CLI and dependency-free MCP server.
