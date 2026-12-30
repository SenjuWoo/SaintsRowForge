# Plan (open work only)

| Id | Task | Waits for |
|---|---|---|
| P1 | In the game: copy a `release/loose` table beside the exe of Saints Row: The Third and of Saints Row IV (legacy), confirm the change shows, then say so in the README | an install of each game |
| P2 | Run `doctor`, a query and a build on both real installs; confirm the edition check on a legacy and a Re-Elected copy, and which packfile version Re-Elected uses | an install of each game |
| P3 | Take new README screenshots; the current ones show 0.2.4 output | - |
| P4 | Merge stops when a mod brings a table the game does not have (SRF-IDX-001). Decide whether to carry such a table over as it is | - |
| P5 | Merge does not copy non-table files; it only reports collisions. Say so in its result or stage them | - |
| P6 | Language files: commands and MCP tools around `formats/strings.py` | someone who needs it |
| P7 | ASM and str2: a build path that repacks a str2 and updates its ASM, checked against a vanilla pair | an install of each game |
| P8 | Lua check: it reports `if ... end` as an error, because `if` does not open a block. Fix it before giving it a command | - |
| P9 | `formats/vpp.py`: compressed but not condensed v0A output stores raw data with the compressed flag. Nothing uses the mode; fix or refuse it | - |
| P10 | MCP protocol 2026-07-28 (no `initialize`, `server/discover`). Clients fall back to the older handshake today | clients that drop the old handshake |
| P11 | `knowledge/00`, `03` and `SOURCES.json` say the forge already contains the Volition SDK; the public repo does not | - |

## Ideas, not planned

Taken from the former capability roadmap in `knowledge/`; each needs its own
evidence before the matrix changes.

- Textures (PEG, CPEG, CVBM): an adapter around Volition's crunchers first,
  reading back dimensions, format and mip counts. A native encoder later, if at all.
- Meshes, rigs, customization: FBX converter, cruncher, str2 and ASM packaging,
  read back. A cruncher that writes a file is not proof of support.
- Zones (CZN, GZN): a read-only `inspect` command; Volition documents the
  header and SRZoneTools is an independent implementation.
- Lua: an index of the functions in Kinzie's Toy Box `script_actions` and in
  extracted scripts, for search and checks. Saints Row IV differs in places.
- Audio: read-only inventory of `*_media.bnk_pc`, then round trips.
- Workshop packaging for Saints Row IV: small mod tables instead of whole ones.
