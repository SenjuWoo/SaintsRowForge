# State

Version 0.2.6. Gate and release path: `AGENTS.md`. Open work: `PLAN.md`.
How good it is: `QUALITY.md`.

## Known good

- Packfiles. The v06 writer (raw and condensed) gives the same bytes as Gibbed's
  SR3 packer, apart from the banner that tool puts in the runtime name fields.
  The v0A writer gives the same bytes as ThomasJepp's `Version0A.Save` in raw,
  condensed and condensed+compressed mode. Both C# sources were compiled and run
  for this on 2026-12-30, at the commits in `upstreams.json`; both also read our
  files, and we read theirs. The raw and condensed hashes are pinned in the tests.
- The whole path (find, query, extract, patch, diff, build, merge) runs for both
  games on synthetic installs, through the CLI and a real MCP stdio process.

## Dead ends and traps

- A round trip through our own reader proves little: the v06 reader trusts the
  offsets our writer wrote, so a writer that aligned to 16 bytes instead of 2048
  and left out the file size passed its self-test for four months.
- Gibbed's VPP unpacker fails on condensed+compressed files, its own packer's
  included. Check that mode with ThomasJepp's reader.
- ThomasJepp's v0A reader walks the names in order and ignores the offsets, so
  the padding between names matters.
- Volition's `file_formats.md` pads files inside a condensed+compressed stream
  to 16 bytes; both C# implementations do not for .vpp_pc files. The forge
  follows the implementations.
- Volition's CRC lowercases names, not raw bytes. Lowercasing the header bytes
  gives a wrong checksum whenever one of them falls in A-Z.
- Files below the install folder but not beside the exe (a `backup` folder) do
  not count as loose overrides.
- `git archive` applies `core.autocrlf`; see the release command.
- Re-Elected is recognised by `sr_hv.exe`, which only crash logs and guides on
  Steam's forum name. No install was available to confirm it.

## Not known

- Whether either game loads a forge build. Neither game was on the machine that
  built 0.2.6.
- Whether a game picks up an extra, unregistered `.vpp_pc`.
