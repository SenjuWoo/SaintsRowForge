"""Mod build steps: read jobs, extract, patch, diff, scope guard, package.

flow.py puts them in order for the CLI and the MCP server. Vanilla sources are
never written.
"""
import json
import math
import os
import shutil
import struct
import zlib

from .receipts import ForgeError, sha256_file
from ..formats import packfile, xtbl as xtbl_mod


def clone_name(op):
    """The new record's name: "value", or "new_name"."""
    return op.get("value") if isinstance(op.get("value"), str) else op.get("new_name")


def _finite(value):
    """A job number: finite, and not true/false. Text such as "1.25" counts."""
    try:
        return not isinstance(value, bool) and math.isfinite(float(value))
    except (TypeError, ValueError, OverflowError):
        return False


def op_problems(op):
    """What is wrong with one job operation, in words. Empty when it can run."""
    if not isinstance(op, dict):
        return [f"an operation must be an object, not {op!r}"]
    shown = json.dumps({k: v for k, v in op.items() if not k.startswith("__")}, default=str)
    where = f"{op.get('__jobfile', 'job')}: {shown}"
    kind, fname = str(op.get("operation") or "").lower(), op.get("file")
    out = []
    if not isinstance(fname, str) or not fname.lower().endswith(".xtbl") or fname != os.path.basename(fname):
        out.append(f"'file' must be the bare name of an .xtbl table in {where}")
    if kind not in ("set", "multiply", "add", "clone_record"):
        out.append(f"'operation' must be set, multiply, add or clone_record in {where}")
    if not isinstance(op.get("record"), str):
        out.append(f"'record' is missing in {where}")
    if kind == "clone_record":
        if not clone_name(op):
            out.append(f"'value' must be the new record's name in {where}")
    elif kind:
        if not isinstance(op.get("field"), str):
            out.append(f"'field' is missing in {where}")
        value = op.get("value")
        if value is None:
            out.append(f"'value' is missing in {where}")
        elif kind in ("multiply", "add") and not _finite(value):
            out.append(f"'value' must be a finite number in {where}")
        elif isinstance(value, (dict, list)) or isinstance(value, float) and not math.isfinite(value):
            out.append(f"'value' must be text or a finite number in {where}")
    return out


def load_jobs(ws):
    """source/jobs/*.json: a list of operations, {"operations": [...]}, or one operation."""
    jobs_dir = os.path.join(ws, "source", "jobs")
    if not os.path.isdir(jobs_dir):
        return []
    out = []
    for f in sorted(os.listdir(jobs_dir)):
        if f.endswith(".json"):
            try:
                with open(os.path.join(jobs_dir, f), "r", encoding="utf-8-sig") as fh:
                    data = json.load(fh)
            except ValueError as e:
                raise ForgeError("SRF-JOB-007", f"job file {f} is not valid JSON: {e}",
                                 hint=f"correct {os.path.join(jobs_dir, f)}")
            if isinstance(data, dict):
                data = data.get("operations", [data])
            if not isinstance(data, list):
                raise ForgeError("SRF-JOB-001", f"job file {f} holds no list of operations",
                                 hint='use {"operations": [ ... ]}')
            out.extend([{"__jobfile": f, **op} if isinstance(op, dict) else op for op in data])
    return out


def override_warning(path):
    return (f"{path} is installed in the game folder and overrides the packed table. The forge starts from the "
            "packed original, so that file's edits are not included; use merge to combine them")


def extract_to(index, logical, dest_dir, installed=False):
    """Extract one file into dest_dir: the packed original, or with installed=True the copy
    the installed game uses (a loose file wins)."""
    hit = index.find(logical) if installed else index.vanilla(logical)
    dst = os.path.join(dest_dir, hit["logical"])
    if os.path.relpath(dst, dest_dir).startswith(".."):
        raise ForgeError("SRF-IDX-003", f"refusing to extract outside the target folder: {hit['logical']}")
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    info = {"logical": hit["logical"], "precedence_order": hit["precedence_order"], "path": dst}
    if hit["kind"] == "vpp":
        try:
            data = packfile.open_packfile(hit["container"]).get(hit["logical"])
        except (ValueError, struct.error, zlib.error) as e:
            raise ForgeError("SRF-DATA-001", f"cannot read {hit['logical']} from {hit['container']}: {e}",
                             hint="the packfile is damaged; let Steam verify the game files")
        with open(dst, "wb") as f:
            f.write(data)
        info["source"] = os.path.basename(hit["container"])
    else:
        shutil.copy2(hit["container"], dst)
        info["source"] = "loose"
    loose = index.override(logical)
    if loose and not installed:
        info["warning"] = override_warning(loose)
    return info


def apply_ops(ops, extracted_dir, working_dir):
    """Apply XTBL ops to extracted files; returns per-op results."""
    os.makedirs(working_dir, exist_ok=True)
    results = []
    # group ops by file
    by_file = {}
    for op in ops:
        fname = op.get("file")
        if not fname:
            raise ForgeError("SRF-JOB-001", f"job missing 'file': {op}")
        by_file.setdefault(fname.lower(), []).append(op)
    for fname, fops in by_file.items():
        src = os.path.join(extracted_dir, fname)
        if not os.path.isfile(src):
            raise ForgeError("SRF-JOB-002",
                             f"'{fname}' was not extracted; add an extract step or check spelling")
        dst = os.path.join(working_dir, fname)
        x = xtbl_mod.Xtbl.load(src)
        for op in fops:
            kind = op.get("operation", "").lower()
            rec = op.get("record")
            field = op.get("field")
            try:
                old = None
                if field and op.get("operation") not in ("clone_record",):
                    try:
                        old = xtbl_mod.text_of(x.get_field(rec, field)) if rec else None
                    except KeyError:
                        pass
                if kind == "multiply":
                    x.multiply_field(rec, field, float(op["value"]))
                    results.append({"op": op, "old": old,
                                    "new": xtbl_mod.text_of(x.get_field(rec, field))})
                elif kind == "set":
                    x.set_field(rec, field, op["value"])
                    results.append({"op": op, "old": old,
                                    "new": xtbl_mod.text_of(x.get_field(rec, field))})
                elif kind == "add":
                    x.add_field(rec, field, float(op["value"]))
                    results.append({"op": op, "old": old,
                                    "new": xtbl_mod.text_of(x.get_field(rec, field))})
                elif kind == "clone_record":
                    if not x.clone_record(rec, clone_name(op)):
                        raise ForgeError("SRF-JOB-003",
                                         f"cannot clone '{rec}' -> '{clone_name(op)}': target exists")
                    results.append({"op": op, "old": None, "new": clone_name(op)})
                else:
                    raise ForgeError("SRF-JOB-004", f"unknown operation {kind!r}")
            except KeyError as e:
                raise ForgeError("SRF-JOB-005", f"{fname}: {e}", hint=json.dumps(op))
            except (ValueError, OverflowError) as e:
                raise ForgeError("SRF-JOB-006", f"{fname}: {e}", hint=json.dumps(op))
        probs = x.validate()
        if probs:
            raise ForgeError("SRF-XTBL-E99", f"{fname} failed validation after patch: {probs}",
                             hint="no files were changed outside the workspace")
        x.save(dst)
    return results


def build_package(game, working_dir, names, out_path, asm_update=None):
    """Pack the named files of working_dir into out_path, in the game's packfile version;
    optionally update an ASM. Reopens the result to verify it.
    """
    files = {}
    for name in names:
        with open(os.path.join(working_dir, name), "rb") as fh:
            files[name] = fh.read()
    is_str2 = out_path.lower().endswith(".str2_pc")
    packfile.write_packfile(game, out_path, files, condensed=is_str2, compressed=is_str2)

    asm_note = None
    if is_str2 and asm_update:
        from ..formats import asm as asm_mod
        af = asm_mod.AsmFile.parse(open(asm_update, "rb").read())
        ok = af.update_container_sizes(out_path)
        if not ok:
            raise ForgeError(
                "SRF-ASM-004",
                f"Cannot rebuild package: '{os.path.basename(asm_update)}' has no "
                f"container named '{os.path.splitext(os.path.basename(out_path))[0]}'",
                hint="pass the asm_pc that owns this str2")
        open(asm_update, "wb").write(af.to_bytes())
        asm_note = "updated"

    # reopen verify - a zero exit code is NOT proof of success
    pf = packfile.open_packfile(out_path)
    packed = {e.name: pf.read_entry(e) for e in pf.files()}
    if packed != files:
        raise ForgeError("SRF-PKG-002",
                         f"the package does not read back as built: {sorted(packed)} != {sorted(files)}")
    return {"entries": sorted(packed), "asm": asm_note,
            "sha256": sha256_file(out_path), "size": os.path.getsize(out_path)}


def semantic_diff_report(extracted_dir, working_dir):
    """Compare every patched file against its vanilla twin."""
    changes = []
    for root, _dirs, fs in os.walk(working_dir):
        for f in fs:
            work = os.path.join(root, f)
            van = os.path.join(extracted_dir, f)
            if not os.path.isfile(van):
                changes.append({"type": "file_added", "file": f})
                continue
            if f.lower().endswith(".xtbl"):
                a = xtbl_mod.Xtbl.load(van)
                b = xtbl_mod.Xtbl.load(work)
                changes.extend({"file": f, **c} for c in xtbl_mod.semantic_diff(a, b))
            else:
                if sha256_file(van) != sha256_file(work):
                    changes.append({"type": "file_changed_binary", "file": f})
    return changes


def guard_scope(ops, changes):
    """Fail the build if a record or field changed that no job names."""
    records, fields = set(), set()
    for op in ops:
        rec = str(clone_name(op) if op.get("operation") == "clone_record" else op.get("record") or "").lower()
        records.add(rec)
        fields.add((rec, _field_key(op.get("field"))))
    unexpected = [c for c in changes if "record" in c and (
        c["record"].lower() not in records
        or "field" in c and (c["record"].lower(), _field_key(c["field"])) not in fields)]
    if unexpected:
        names = sorted({c["record"] + (f" {c['field']}" if "field" in c else "") for c in unexpected})
        raise ForgeError(
            "SRF-DIFF-001",
            f"changed without a job naming it: {', '.join(names[:10])}",
            hint="run patch again if the jobs or the game changed since. After removing a job, also delete its "
                 "table from working/: " + ", ".join(sorted({c["file"] for c in unexpected if c.get("file")})))
    return True


def _field_key(field):
    """The diff numbers repeated blocks from [0]; a job may leave that [0] out."""
    return str(field or "").replace("[0]", "")
