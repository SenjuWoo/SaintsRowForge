"""The forge's operations, start to finish. The CLI and the MCP server both call these and only
these, so they cannot drift apart. Every function returns plain data or raises ForgeError."""
import json
import os
import shutil
import tempfile

from . import capabilities, deps, discovery, merger, modbuild
from .index import GameIndex
from .receipts import (ForgeError, check, finish_receipt, new_receipt, save_receipt, sha256_file)
from .workspace import forge_root, load_workspace, new_workspace
from .. import __version__
from ..formats.xtbl import Xtbl, text_of

GAMES = ("srtt", "sriv")
GAME_NAMES = {"srtt": "Saints Row: The Third", "sriv": "Saints Row IV"}


# ---------------------------------------------------------------- game

def discover():
    """{game: install or {"error": ...}} for every game found or misconfigured."""
    found = {}
    for g in GAMES:
        try:
            det = discovery.detect(g)
        except ForgeError as e:
            det = e.envelope()
        if det:
            found[g] = det
    return found


def install_of(game):
    det = discovery.detect(game)
    if not det:
        raise ForgeError("SRF-GAME-002", f"{game} installation not found",
                         hint=f"set {discovery.env_name(game)} to the folder that holds the game's exe",
                         next="srforge discover --json")
    return det["install_path"]


def index_for(game):
    return GameIndex(install_of(game), game)


def doctor():
    report = {"version": __version__, "games": {}, "tools": deps.status(os.path.join(forge_root(), "tools_vault")),
              "capabilities": capabilities.snapshot()}
    found = discover()
    for g in GAMES:
        det = found.get(g)
        entry = {"found": bool(det and "install_path" in det), "warnings": []}
        if det and not entry["found"]:
            entry["warnings"].append(det["error"]["message"])
        if entry["found"]:
            install = det["install_path"]
            ed = discovery.edition(g, install)
            entry.update(install_path=install, found_by=det["found_by"], edition=ed["edition"], exe=ed["exe"])
            if ed["warning"]:
                entry["warnings"].append(ed["warning"])
            idx = GameIndex(install, g)
            entry["asset_index"] = (f"ready ({len(idx.archives)} files in {len(idx.containers)} packfiles)"
                                    if idx.containers else "not usable: no game packfile found in this folder")
            entry["skipped_containers"] = idx.skipped_containers
            entry["loose_overrides"] = sorted(n for n in idx.archives if idx.override(n))
        summary = {}
        for cap, meta in report["capabilities"][g].items():
            summary.setdefault(cap.split(".")[0], set()).add(meta["status"])
        entry["capability_summary"] = {k: sorted(v) for k, v in summary.items()}
        report["games"][g] = entry
    return report


def query(game, table, record, field=None, installed=False):
    """One value (field given) or a record's plain fields. Without a game, table is a path."""
    result = {"record": record, "field": field}
    if game:
        with tempfile.TemporaryDirectory() as td:
            info = modbuild.extract_to(index_for(game), table, td, installed=installed)
            x = Xtbl.load(info["path"])
        result["source"] = info["source"]
        if "warning" in info:
            result["warning"] = info["warning"] + ". Add --installed to read the installed file"
    else:
        x = Xtbl.load(table)
    rec = x.find_record(record)
    if rec is None:
        raise ForgeError("SRF-XTBL-E04", f"record '{record}' not found in {table}",
                         hint="records are named by their <Name>")
    if field:
        try:
            result["value"] = text_of(x.get_field(record, field))
        except KeyError as e:
            raise ForgeError("SRF-XTBL-E05", e.args[0], hint=_paths_hint(rec, field))
    else:
        result["fields"] = {c.tag: text_of(c).strip() for c in rec
                            if isinstance(c.tag, str) and not any(isinstance(g.tag, str) for g in c)}
    return result


def _paths_hint(rec, field):
    last = field.split("/")[-1].split("[")[0].lower()
    found = []

    def walk(e, path):
        for c in e:
            if isinstance(c.tag, str):
                p = f"{path}/{c.tag}" if path else c.tag
                if c.tag.lower() == last and p not in found:
                    found.append(p)
                walk(c, p)
    walk(rec, "")
    return ("nested fields take a path; this record has " + ", ".join(found[:5]) if found
            else "nested fields take a path such as Weapon/Damage")


# ---------------------------------------------------------------- workspace

def workspace_new(name, game):
    return new_workspace(os.path.join(forge_root(), "Workspaces"), name, game)


def _workspace_jobs(ws):
    """(game, operations) of a workspace; raises when there is nothing valid to run."""
    meta = load_workspace(ws)
    if meta.get("game") not in GAMES:
        raise ForgeError("SRF-WS-003", f"project.json in {ws} names no known game",
                         hint='set "game" to srtt or sriv in project.json')
    ops = modbuild.load_jobs(ws)
    if not ops:
        raise ForgeError("SRF-JOB-008", "this workspace has no job operations",
                         hint=f"add a job file such as {os.path.join(ws, 'source', 'jobs', 'main.json')}",
                         next=f'srforge project validate "{ws}" --json')
    problems = [p for op in ops for p in modbuild.op_problems(op)]
    if problems:
        raise ForgeError("SRF-JOB-001", "; ".join(problems), hint="correct the job file",
                         next=f'srforge project validate "{ws}" --json')
    return meta["game"], ops


def validate(ws):
    meta = load_workspace(ws)
    ops = modbuild.load_jobs(ws)
    problems = [p for op in ops for p in modbuild.op_problems(op)] or ([] if ops else ["no job operations yet"])
    return {"workspace": ws, "game": meta.get("game"), "operations": len(ops), "problems": problems}


def _dirs(ws):
    return os.path.join(ws, "extracted"), os.path.join(ws, "working")


def extract(ws):
    """Put the packed original of every table the jobs name into extracted/, replacing what is
    there: patch, diff and build all start here, so nothing else can become the base."""
    game, ops = _workspace_jobs(ws)
    extracted, _ = _dirs(ws)
    files = sorted({op["file"].lower() for op in ops})
    try:
        idx = index_for(game)
    except ForgeError as e:
        if not all(os.path.isfile(os.path.join(extracted, f)) for f in files):
            raise
        return {"game": game, "ops": ops, "files": files, "extracted": [], "install": None,
                "warnings": [f"{e.message}. The tables already in extracted/ were used and could not be "
                             "checked against the game's packed originals"]}
    done = [modbuild.extract_to(idx, f, extracted) for f in files]
    return {"game": game, "ops": ops, "files": files, "extracted": done, "install": idx.install,
            "warnings": [d["warning"] for d in done if "warning" in d]}


def patch(ws):
    """Extract the originals, then apply every job to working/."""
    job = extract(ws)
    results = modbuild.apply_ops(job["ops"], *_dirs(ws))
    return {"patched": len(results), "results": results, "warnings": job["warnings"]}


def diff(ws):
    """Semantic diff of working/ against the originals, held to what the jobs name."""
    _workspace_jobs(ws)
    extracted, working = _dirs(ws)
    if not os.path.isdir(working) or not os.listdir(working):
        raise ForgeError("SRF-DIFF-002", "nothing is patched yet",
                         hint="run patch first", next=f'srforge mod patch --workspace "{ws}" --json')
    job = extract(ws)
    changes = modbuild.semantic_diff_report(extracted, working)
    modbuild.guard_scope(job["ops"], changes)
    _write_diff(ws, changes)
    return {"changed_fields": len(changes), "changes": changes, "warnings": job["warnings"]}


def _write_diff(ws, changes):
    with open(os.path.join(ws, "vanilla-diff.json"), "w", encoding="utf-8") as f:
        json.dump({"changed_files": sorted({c["file"] for c in changes}), "changes": changes}, f, indent=2)
    lines = ["# Vanilla Diff", ""]
    for c in changes:
        if c["type"] == "field_changed":
            lines.append(f"- {c['file']} `{c['record']}` {c['field']}: {c['old']} -> {c['new']}")
        elif c["type"] in ("record_added", "record_removed"):
            lines.append(f"- {c['file']} {c['type'].replace('_', ' ')}: {c['record']}")
        else:
            lines.append(f"- {c}")
    with open(os.path.join(ws, "vanilla-diff.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


# ---------------------------------------------------------------- release

def _release(ws, game, install, files, warnings):
    """Build one package per table and stage release/: loose tables, INSTALL.txt, packages."""
    _, working = _dirs(ws)
    pkg_dir, rel_dir = os.path.join(ws, "package"), os.path.join(ws, "release")
    loose_dir = os.path.join(rel_dir, "loose")
    os.makedirs(pkg_dir, exist_ok=True)
    os.makedirs(loose_dir, exist_ok=True)
    packed = [(f, os.path.splitext(f)[0] + ".vpp_pc") for f in files]
    built = [modbuild.build_package(game, working, [f], os.path.join(pkg_dir, pkg)) for f, pkg in packed]
    # all of it built and read back: only now touch release/, and drop what an earlier build left there
    for folder, ext in ((rel_dir, ".vpp_pc"), (loose_dir, ".xtbl")):
        for old in os.listdir(folder):
            if old.lower().endswith(ext):
                os.remove(os.path.join(folder, old))
    packages, loose = [], []
    for f, pkg in packed:
        packages.append(shutil.copy2(os.path.join(pkg_dir, pkg), os.path.join(rel_dir, pkg)))
        loose.append(shutil.copy2(os.path.join(working, f), os.path.join(loose_dir, f)))
    guide = os.path.join(rel_dir, "INSTALL.txt")
    with open(guide, "w", encoding="utf-8") as fh:
        fh.write(_install_text(game, install, files, warnings))
    return {"built": built, "packages": packages, "loose": loose, "install_guide": guide}


def _install_text(game, install, files, warnings):
    target = install or f"the {GAME_NAMES[game]} folder, where the game's exe is"
    lines = [f"How to install this mod in {GAME_NAMES[game]}", "",
             "1. Copy these files from the 'loose' folder:"]
    lines += [f"     {f}" for f in files]
    lines += ["2. Put them beside the game's exe, in:", f"     {target}",
              "3. If a file with the same name is already there, keep a copy of it first.",
              "4. To remove the mod, delete the files again.", "",
              "The game loads files beside its exe after its own packfiles, so they win. This is what the",
              "table-mod guides on saintsrowmods.com describe. This build has not been tested in the game.", "",
              "The .vpp_pc files hold the same tables in packed form."]
    if game == "sriv":
        lines += ["They are for Workshop packaging; they are not needed for the steps above."]
    else:
        lines += ["No guide says the game loads an extra packfile, so use the loose files."]
    if warnings:
        lines += ["", "Before you copy:"] + [f"- {w}" for w in warnings]
    return "\n".join(lines) + "\n"


def _edition_warning(game, install):
    ed = discovery.edition(game, install) if install else None
    return [ed["warning"]] if ed and ed["edition"] == "re-elected" else []


def build(ws):
    """Extract, patch, diff, scope guard, package, stage release/, write the receipt."""
    job = extract(ws)
    game, ops, files = job["game"], job["ops"], job["files"]
    extracted, working = _dirs(ws)
    receipt = new_receipt(game, "mod.build", ws)
    receipt["warnings"] = job["warnings"] + _edition_warning(game, job["install"])
    receipt["input_hashes"] = {f: sha256_file(os.path.join(extracted, f)) for f in files}
    receipt["operations"] = [
        {"op": {k: v for k, v in r["op"].items() if not k.startswith("__")}, "old": r["old"], "new": r["new"]}
        for r in modbuild.apply_ops(ops, extracted, working)]
    changes = modbuild.semantic_diff_report(extracted, working)
    modbuild.guard_scope(ops, changes)
    _write_diff(ws, changes)
    rel = _release(ws, game, job["install"], files, receipt["warnings"])

    receipt["outputs"] = rel["packages"] + rel["loose"]
    receipt["output_hashes"] = {os.path.relpath(p, os.path.join(ws, "release")).replace("\\", "/"): sha256_file(p)
                                for p in receipt["outputs"]}
    check(receipt, "packages_reopened", True, detail=f"{len(files)} package(s) read back byte for byte",
          evidence="reopened")
    check(receipt, "semantic_diff_scoped", True, evidence="syntax_validated",
          detail=f"{len(changes)} changed fields across {len(files)} file(s)")
    finish_receipt(receipt, "verified_static")
    path = save_receipt(receipt, os.path.join(ws, "receipts"))
    shutil.copy2(path, os.path.join(ws, "build-receipt.json"))
    return {"status": receipt["status"], "staged": rel["packages"], "loose": rel["loose"],
            "install_guide": rel["install_guide"], "changed_fields": len(changes), "receipt": path,
            "warnings": receipt["warnings"]}


def merge(game, mods):
    """Three-way merge every table the mod folders share into a new workspace."""
    missing = [m for m in mods if not os.path.isdir(m)]
    if missing or not mods:
        raise ForgeError("SRF-MERGE-004", f"no such mod folder: {', '.join(missing) or '(none given)'}",
                         hint="give the folders that hold the mods' .xtbl files")
    mods = [os.path.abspath(m) for m in mods]
    idx = index_for(game)
    tables = sorted(merger.find_tables(mods))
    if not tables:
        raise ForgeError("SRF-MERGE-005", f"no .xtbl table in: {', '.join(mods)}",
                         hint="give the folders that hold the mods' .xtbl files; unpack a mod's archive first")
    for f in tables:
        idx.vanilla(f)  # a table without an original fails here, before a workspace exists
    ws = workspace_new("merge-" + os.path.basename(mods[-1]), game)
    try:
        return _merge_into(ws, game, mods, tables, idx)
    except BaseException:
        shutil.rmtree(ws, ignore_errors=True)  # made a moment ago; left behind it would block the retry
        raise


def _merge_into(ws, game, mods, tables, idx):
    vanilla = os.path.join(ws, "vanilla")
    for f in tables:
        modbuild.extract_to(idx, f, vanilla)
    warnings = ([f"no .xtbl table in {m}, so it adds nothing to the merge" for m in mods
                 if not merger.find_tables([m])]
                + [modbuild.override_warning(idx.override(f)) for f in tables if idx.override(f)]
                + _edition_warning(game, idx.install))
    report = merger.merge_tables(vanilla, mods, _dirs(ws)[1])
    merged = [e for e in report if e.get("written")]
    rel = _release(ws, game, idx.install, [e["file"] for e in merged], warnings)
    for e, package in zip(merged, rel["packages"]):
        e["package"] = package
    path = os.path.join(ws, "merge-report.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)
    return {"workspace": ws, "tables_merged": [e["file"] for e in merged],
            "conflicts": sum(len(e.get("conflicts", [])) for e in report),
            "additions": sum(len(e.get("additions", [])) for e in report),
            "packages": [b["sha256"][:12] for b in rel["built"]], "loose": rel["loose"],
            "install_guide": rel["install_guide"], "report": path, "warnings": warnings}


def conflicts(ws_a, ws_b):
    """Tables both workspaces' jobs touch."""
    a, b = ({op["file"].lower() for op in _workspace_jobs(ws)[1]} for ws in (ws_a, ws_b))
    return {"conflicts": sorted(a & b)}
