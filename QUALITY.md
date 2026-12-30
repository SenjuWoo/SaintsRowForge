# Quality assessment

How good the current version really is, scored from evidence. "Done" means the
tasks are finished; this file says whether the result is good. Re-assess after
every release or any change that touches what is scored here.

Version: 0.2.6
Commit: 6185a5abcaed
Date: 2026-12-30
Assessor: maintainer session that wrote 0.2.6; local runs on Windows 11 with Python 3.14 and 3.12, no game installed
Verdict: usable-with-gaps
Bar: Gibbed's Saints Row 3 tools and ThomasJepp's tools for packfiles; a careful hand edit of one table for the result

| Dimension | Score | Evidence |
|---|---|---|
| Works as asked (every requested feature, end to end) | 3 | cmd: `python tests\run_tests.py` 38 passed; it runs find, query, extract, patch, diff, build and merge for both games on synthetic installs in their own packfile version, and the documented MCP order in a real stdio process. Gap: no build has been loaded in either game, and no real install was read for this version |
| Output quality (look, feel, sound, craft against the bar) | 4 | compare: the same files packed by the forge and by the compiled reference tools. v06 raw and condensed equal Gibbed's output outside its banner; v0A raw, condensed and condensed+compressed equal ThomasJepp's. A one-field edit changes only that field's bytes in a table with comments, attributes, CRLF and three encodings (test); empty-element form, quotes, CDATA, DOCTYPE and mixed line endings are normalised. Gap: compressed v06 output is read by the reference but is not byte-equal |
| Robustness (errors, edge cases, bad input, other mods/apps) | 4 | cmd: tests cover 15 failing commands, 19 broken jobs and 12 wrong MCP calls, each answered with a named error; damaged and cut-off packfiles in both versions, an installed loose file in the workspace, a failed merge and its retry, bad bytes on the MCP input. An independent check of the first 0.2.6 commit found six defects here (merge order, values with comments or child fields, damaged archives); all are fixed with tests that fail on that state. Gap: only synthetic input, and that check was not repeated |
| Code and data health (structure, no dead or copied leftovers) | 3 | run: CLI and MCP server call one flow module; two leftover files removed. Gap: ASM, str2, language-file and Lua code has no command, the Lua check misjudges `if ... end`, and `games/adapter.py` has no caller |
| Install, docs and packaging (a stranger can use it) | 3 | run: `tests\Test-Installer.ps1` all passed; the zip built from the commit installs into a sandbox folder, reports 0.2.6 and passes its own tests; the release command rebuilds the published v0.2.5 zip byte for byte. Gap: README screenshots show 0.2.4 output; nobody outside has followed the install guide it writes |
| Evidence (what was really run or seen, not assumed) | 3 | run: everything above was run for this version. Gap: the check of the readers on real installs is from earlier versions, and the Re-Elected check rests on forum reports of the exe's name |

Scores: 1 broken, 2 works in part, 3 works with clear gaps, 4 good with small
gaps, 5 matches the bar. A 4 or 5 needs evidence from running, seeing or
comparing the result, not from reading the code. The verdict can be no better
than the lowest score allows.

## Weakest points

- Nobody has seen a forge build work in a game.
- Edition detection is untested on a real Re-Elected install.

## Not checked

- Loading `release/loose` tables or a `.vpp_pc` in either game.
- Real packfiles of either game with 0.2.6; performance on a full install.
- Python 3.10 and 3.11 (3.10 syntax was checked, not run); CI on this commit.
- `Uninstall.ps1` and `scripts/Fetch-Upstream-References.ps1`.
- ASM updates against a vanilla ASM and str2 pair.

## Next to raise the score

- PLAN P1 and P2: one real install per game, one table edit seen in the game.
