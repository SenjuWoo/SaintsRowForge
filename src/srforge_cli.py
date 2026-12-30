"""srforge CLI. Every MCP tool has a command here; both call srforge.core.flow.

Exit codes: 0 ok, 1 generic, 2 validation, 3 not found, 4 dependency or file access, 5 refused.
Every command takes --json; an error is then one object with error, fix and next on stdout.
"""
import argparse
import json
import os
import sys

from srforge import __version__
from srforge.core import capabilities, deps, flow, modbuild
from srforge.core.receipts import ExitCode, ForgeError, as_forge_error
from srforge.core.workspace import forge_root, load_workspace


class Parser(argparse.ArgumentParser):
    """Usage errors go the same way as every other error, so --json always answers in JSON."""
    def error(self, message):
        raise ForgeError("SRF-CLI-002", f"{self.prog}: {message}", hint=self.format_usage().strip(),
                         next="srforge capabilities --json")


def _emit(data):
    print(json.dumps(data, indent=2, default=str))


def _need(value, what, usage):
    if not value:
        raise ForgeError("SRF-CLI-002", f"{what} is missing", hint=f"run: {usage}",
                         next="srforge capabilities --json")
    return value


def cmd_discover(args):
    found = flow.discover()
    if args.json:
        _emit({"games": found})
        return ExitCode.OK
    for g in flow.GAMES:
        d = found.get(g)
        if not d:
            print(f"{g}: not found")
        elif "error" in d:
            print(f"{g}: {d['error']['message']}")
        else:
            print(f"{g}: FOUND {d['install_path']} ({d['found_by']})")
    return ExitCode.OK


def cmd_doctor(args):
    report = flow.doctor()
    if args.json:
        _emit(report)
        return ExitCode.OK
    print(f"Saints Row Forge {report['version']}")
    for g, e in report["games"].items():
        print(f"\n{g.upper()}")
        print(f"  Game: {'FOUND ' + e['install_path'] + ' (' + e['found_by'] + ')' if e['found'] else 'not found'}")
        if e["found"]:
            print(f"  Edition: {e['edition']}" + (f" ({e['exe']})" if e["exe"] else ""))
            print(f"  Asset index: {e['asset_index']}")
            for s in e["skipped_containers"]:
                print(f"  skipped packfile: {s['container']} ({s['error']})")
            if e["loose_overrides"]:
                print(f"  loose files that override packed ones: {', '.join(e['loose_overrides'][:10])}")
        for w in e["warnings"]:
            print(f"  WARNING: {w}")
        for k, v in sorted(e["capability_summary"].items()):
            print(f"  {k}: {', '.join(v)}")
    print("\ntools:")
    for t, s in report["tools"].items():
        print(f"  {t}: {s}")
    return ExitCode.OK


def cmd_capabilities(args):
    matrix = {args.game: capabilities.for_game(args.game)} if args.game else capabilities.snapshot()
    commands = [a for a in build_parser()._actions if isinstance(a, argparse._SubParsersAction)][0].choices
    out = {"version": __version__,
           "commands": {n: " ".join(p.format_usage().split()[1:]) for n, p in commands.items()},
           "capabilities": matrix}
    if args.json:
        _emit(out)
        return ExitCode.OK
    print(f"Saints Row Forge {__version__}\n")
    for usage in out["commands"].values():
        print(f"  {usage}")
    for g, caps in matrix.items():
        print(f"\n{g.upper()}")
        for cap, meta in caps.items():
            print(f"  {cap:20} {meta['status']:18} {meta.get('note', '')}".rstrip())
    return ExitCode.OK


def cmd_asset(args):
    if args.op == "find":
        part = _need(args.pattern, "the part of the name to look for", "srforge asset find <part> --game sriv")
        hits = flow.index_for(args.game).search(part)
        if args.json:
            _emit({"matches": hits})
        else:
            for h in hits[:50]:
                print(f"{h['logical']:50} <- {os.path.basename(h['container'])} [{h['kind']}]")
        return ExitCode.OK
    name = _need(args.name or args.pattern, "the file name", f"srforge asset {args.op} --name <file> --game sriv")
    if args.op == "origin":
        _emit(flow.index_for(args.game).origin(name))
        return ExitCode.OK
    load_workspace(_need(args.workspace, "--workspace",
                         "srforge asset extract --name <file> --workspace <ws> --game sriv"))
    # extracted/ is for the packed originals a build starts from; an installed copy goes beside it
    folder = os.path.join(args.workspace, "installed" if args.installed else "extracted")
    _emit(modbuild.extract_to(flow.index_for(args.game), name, folder, installed=args.installed))
    return ExitCode.OK


def cmd_xtbl(args):
    _emit(flow.query(args.game, args.file, args.record, args.field, installed=args.installed))
    return ExitCode.OK


def cmd_project(args):
    if args.op == "new":
        _emit({"workspace": flow.workspace_new(args.name_or_path, args.game)})
        return ExitCode.OK
    result = flow.validate(args.name_or_path)
    _emit(result)
    return ExitCode.VALIDATION if result["problems"] else ExitCode.OK


def cmd_mod(args):
    if args.op == "new":
        _emit({"workspace": flow.workspace_new(args.name, args.game)})
        return ExitCode.OK
    ws = _need(args.workspace or args.name, "--workspace", f"srforge mod {args.op} --workspace <ws>")
    if args.op == "extract":
        job = flow.extract(ws)
        _emit({"extracted": job["extracted"], "warnings": job["warnings"]})
    else:
        _emit({"patch": flow.patch, "diff": flow.diff, "build": flow.build}[args.op](ws))
    return ExitCode.OK


def cmd_merge(args):
    _emit(flow.merge(args.game, args.mods))
    return ExitCode.OK


def cmd_deps(args):
    vault = os.path.join(forge_root(), "tools_vault")
    _emit(deps.import_inbox(os.path.join(forge_root(), "Inbox"), vault) if args.op == "import"
          else deps.status(vault))
    return ExitCode.OK


def build_parser():
    p = Parser(prog="srforge", description="Table mods for Saints Row: The Third and Saints Row IV.")
    p.add_argument("--version", action="version", version=f"srforge {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    def command(name, func, help):
        sp = sub.add_parser(name, help=help, description=help)
        sp.add_argument("--json", action="store_true")
        sp.set_defaults(func=func)
        return sp

    command("discover", cmd_discover, "find installed games")
    command("doctor", cmd_doctor, "health report: games, editions, asset index, capabilities, tools")
    sp = command("capabilities", cmd_capabilities, "commands and the per-game capability matrix")
    sp.add_argument("--game", choices=flow.GAMES)

    sp = command("asset", cmd_asset, "find a game file, show where it comes from, extract it")
    sp.add_argument("op", choices=["find", "origin", "extract"])
    sp.add_argument("pattern", nargs="?")
    sp.add_argument("--game", required=True, choices=flow.GAMES)
    sp.add_argument("--name")
    sp.add_argument("--workspace")
    sp.add_argument("--installed", action="store_true", help="extract the installed loose file into installed/, not the packed original")

    sp = command("xtbl", cmd_xtbl, "read a table value")
    sp.add_argument("op", choices=["query"])
    sp.add_argument("--file", required=True)
    sp.add_argument("--record", required=True)
    sp.add_argument("--field")
    sp.add_argument("--game", choices=flow.GAMES, help="read --file from this game; without it --file is a path")
    sp.add_argument("--installed", action="store_true", help="read the installed loose file, not the packed original")

    sp = command("project", cmd_project, "create a workspace or check its jobs")
    sp.add_argument("op", choices=["new", "validate"])
    sp.add_argument("name_or_path")
    sp.add_argument("--game", choices=flow.GAMES)

    sp = command("mod", cmd_mod, "create a workspace, apply its jobs, build the mod")
    sp.add_argument("op", choices=["new", "extract", "patch", "diff", "build"])
    sp.add_argument("name", nargs="?")
    sp.add_argument("--workspace")
    sp.add_argument("--game", choices=flow.GAMES)

    sp = command("merge", cmd_merge, "merge mods that share tables")
    sp.add_argument("--game", required=True, choices=flow.GAMES)
    sp.add_argument("mods", nargs="+")

    sp = command("deps", cmd_deps, "register third-party tools")
    sp.add_argument("op", choices=["import", "status"])
    return p


# by error code prefix; everything else is 2 (validation)
EXIT_CODES = {"SRF-GAME": ExitCode.NOT_FOUND, "SRF-IDX": ExitCode.NOT_FOUND, "SRF-WS-002": ExitCode.NOT_FOUND,
              "SRF-DEP": ExitCode.DEPENDENCY, "SRF-CAP": ExitCode.REFUSED, "SRF-INTERNAL": ExitCode.GENERIC}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    try:
        args = build_parser().parse_args(argv)
        return args.func(args)
    except Exception as raw:
        e = as_forge_error(raw)
        if "--json" in argv:
            _emit(e.envelope())
        else:
            print(f"\n{e.code}\n\n{e.message}\n", file=sys.stderr)
            if e.hint:
                print(f"Hint: {e.hint}", file=sys.stderr)
        return next((v for k, v in EXIT_CODES.items() if e.code.startswith(k)), ExitCode.VALIDATION)


if __name__ == "__main__":
    sys.exit(main())
