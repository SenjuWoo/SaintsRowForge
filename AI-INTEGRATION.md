# AI-INTEGRATION.md

How an AI agent drives Saints Row Forge end-to-end. Every operation is
deterministic, receipted, and safe-by-construction (vanilla never written).

## Principles the agent can rely on

1. **No silent success.** Builds read their own output back before claiming
   victory; receipts record SHA-256 of inputs and outputs plus what was and
   wasn't verified.
2. **Capability statuses are honest.** Query `sr_capabilities` before
   attempting anything; statuses are `native`, `library_only` (code without a
   command), `external_verified`, `adapter`, `experimental`, `read_only`,
   `manual`, `unsupported`.
   Never assume a status; ask.
3. **Scope guard.** After patching, a semantic diff must match the requested
   operations exactly. Collateral changes abort the build (`SRF-DIFF-*`).
4. **Provenance gate.** External tools execute only if registered in
   `tools_vault/manifest.json` with source URL + SHA-256.

## Canonical workflow (MCP or CLI - both wrap the same core)

```
sr_doctor / sr_game_detect          # where are the games, which edition?
sr_capabilities game=sriv           # what CAN I do?
sr_asset_search game=sriv pattern=weapons.xtbl
sr_xtbl_query game=sriv file=weapons.xtbl record=Pistol-Revolver
sr_project_new name=MyMod game=sriv
# write operations into <ws>/source/jobs/*.json:
#   {"operation":"set"|"multiply"|"add","file","record","field","value"}
#   {"operation":"clone_record","file","record","value":"<new name>"}
sr_mod_patch workspace=<ws>         # extracts the tables it needs first
sr_mod_diff workspace=<ws>          # verify EXACTLY the intended changes
sr_mod_build workspace=<ws>         # release/: loose tables, INSTALL.txt, packages; receipts/
sr_conflicts workspace_a=<a> workspace_b=<b>
```

Hand the user `release/INSTALL.txt`; it names the game folder and repeats any
warning. A `warnings` entry about an installed loose file means that file
overrides the packed table and its edits are not in the build.

CLI mirrors: `srforge doctor|capabilities|asset|xtbl|project|mod|deps` with `--json`.
Cross-mod table merge (mod manager) is CLI-side:
`srforge merge --game sriv ModA/ ModB/` -> unioned pack + merge-report.json
(additions union, distinct edits coexist, same-field conflicts logged,
later-listed mod wins; non-table collisions flagged).

## Receipts

Every build writes `receipts/mod-build-<ts>.json`: game, workspace,
input/output SHA-256 hashes, per-op old→new values recorded from the actual
patched files, verification level (`verified_static` = reopened + semantic
diff clean; it does NOT claim in-game testing).

## Error contract

With `--json` an error is one object on stdout:
`{"error": {code, message, hint}, "fix": ..., "next": "<command to run>"}`. An
MCP tool answers `{error: <code>, message, hint}` with `isError: true`. Codes
include `SRF-GAME-002` (game not found), `SRF-WS-002` (no such workspace),
`SRF-JOB-001` (malformed operation), `SRF-JOB-008` (no operations),
`SRF-DIFF-001` (scope guard), `SRF-PKG-*` (package failures). Exit codes are in
the README.

## Known limits (do not claim more)

- No PEG/CPEG, texture, mesh, or workshop code exists in this build; the
  capability matrix reports these as `unsupported` on purpose.
- Textures/meshes/audio conversion requires external tools (SRIV SDK
  crunchers) which must be imported first — and adapters are not written yet.
- ASM, str2, `le_strings` and the Lua check are library code without a command.
- No build has been loaded in a game. Say so when you hand one over.
- Saints Row IV Re-Elected is untested; `sr_doctor` warns about it.

## External knowledge layer

Before guessing about unsupported formats, load order, SDK behavior, Lua calls, textures, meshes, zones, audio, or Workshop packaging, search the additive knowledge/ layer first:

```powershell
python scripts\KnowledgeSearch.py "<topic>"
```

knowledge/SOURCES.json is the machine-readable upstream map. Runtime evidence and the Forge capability matrix still outrank documentation. External source/tool availability does **not** mean the Forge implements that capability.
