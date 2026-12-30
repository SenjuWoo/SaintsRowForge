"""Workspace + transaction helpers. Vanilla game dirs are NEVER written."""
import json
import os

from .receipts import ForgeError, sha256_file


WORKSPACE_DIRS = ["source/jobs", "source", "extracted", "working", "generated",
                  "package", "logs", "receipts", "tests", "release"]


def forge_root():
    """The data folder: SRFORGE_HOME, else %LOCALAPPDATA%/SaintsRowForge, else the checkout."""
    env = os.environ.get("SRFORGE_HOME")
    if env:
        return env
    local = os.environ.get("LOCALAPPDATA")
    if local:
        root = os.path.join(local, "SaintsRowForge")
        try:
            os.makedirs(root, exist_ok=True)
            return root
        except OSError:
            pass
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))


def new_workspace(root, name, game):
    if not name or name in (".", "..") or os.path.basename(name) != name or ":" in name:
        raise ForgeError("SRF-WS-004", f"a workspace needs a plain folder name, not {name!r}",
                         hint="run: srforge mod new <name> --game sriv")
    if game not in ("srtt", "sriv"):
        raise ForgeError("SRF-GAME-001", f"a workspace needs a game, not {game!r}",
                         hint="run: srforge mod new <name> --game sriv")
    ws = os.path.abspath(os.path.join(root, name))
    if os.path.exists(ws):
        raise ForgeError("SRF-WS-001", f"workspace '{name}' already exists at {ws}",
                         hint="choose another name, or move that folder away")
    os.makedirs(ws)
    for d in WORKSPACE_DIRS:
        os.makedirs(os.path.join(ws, d), exist_ok=True)
    project = {
        "name": name,
        "game": game,
        "created": __import__("time").strftime("%Y-%m-%dT%H:%M:%S"),
        "operations": [],
        "status": "new",
    }
    with open(os.path.join(ws, "project.json"), "w", encoding="utf-8") as f:
        json.dump(project, f, indent=2)
    return ws


def load_workspace(path):
    pj = os.path.join(path or "", "project.json")
    if not os.path.isfile(pj):
        raise ForgeError("SRF-WS-002", f"no workspace at {path!r} (project.json is missing)",
                         hint="run: srforge project new <name> --game sriv")
    try:
        with open(pj, "r", encoding="utf-8-sig") as f:
            meta = json.load(f)
        if isinstance(meta, dict):
            return meta
        problem = "it holds no JSON object"
    except ValueError as e:
        problem = f"not valid JSON: {e}"
    raise ForgeError("SRF-WS-005", f"{pj} cannot be read: {problem}",
                     hint='it needs at least {"name": "<name>", "game": "sriv"}')


def save_workspace_meta(path, meta):
    meta["modified"] = __import__("time").strftime("%Y-%m-%dT%H:%M:%S")
    with open(os.path.join(path, "project.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2)


def snapshot_files(paths, snap_dir):
    """Hash + copy originals into workspace before any write. Returns manifest."""
    import shutil
    os.makedirs(snap_dir, exist_ok=True)
    entries = {}
    for src in paths:
        h = sha256_file(src)
        dst = os.path.join(snap_dir, os.path.basename(src))
        if not os.path.exists(dst):  # first snapshot wins; never overwrite
            shutil.copy2(src, dst)
        entries[src] = {"sha256": h, "snapshot": dst}
    return entries


def verify_unchanged(manifest):
    """Every snapshotted file must still hash identically."""
    changed = [p for p, e in manifest.items() if sha256_file(p) != e["sha256"]]
    return changed
