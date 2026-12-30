"""Saints Row Forge - MCP server (dependency-free).

Speaks the MCP stdio wire protocol (newline-delimited JSON-RPC 2.0)
directly: initialize / tools/list / tools/call / ping. Works with any
MCP client (Hermes, Claude Desktop, Codex, ...):

    "srforge-mcp": {
        "command": "python",
        "args": ["<forge>/mcp_server/server.py"]
    }

Every tool is a thin wrapper around srforge.core.flow, the same functions the
CLI runs; results are JSON text.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from srforge import __version__
from srforge.core import capabilities, flow, modbuild
from srforge.core.receipts import ForgeError, as_forge_error

# Revisions that open with initialize; newest first. The server only offers tools with text
# results, which is the same in all of them.
PROTOCOL_VERSIONS = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"]
SERVER_INFO = {"name": "saints-row-forge", "version": __version__}
GAME = {"type": "string", "enum": list(flow.GAMES)}
TEXT = {"type": "string"}


# ------------------------------------------------------------------ tools
# name -> (callable(args:dict) -> obj, json-schema, description)

TOOLS = {}


def tool(name, properties, required, desc):
    def deco(fn):
        TOOLS[name] = (fn, {"type": "object", "properties": properties, "required": required}, desc)
        return fn
    return deco


@tool("sr_doctor", {}, [],
      "Full health report: both games, editions, asset indexes, capability statuses.")
def sr_doctor(a):
    return flow.doctor()


@tool("sr_game_detect", {}, [],
      "Detect installed Saints Row games. SRFORGE_GAME_SRTT / SRFORGE_GAME_SRIV beat Steam's copy.")
def sr_game_detect(a):
    found = flow.discover()
    return {g: found.get(g) for g in flow.GAMES}


@tool("sr_capabilities", {"game": GAME}, ["game"],
      "Per-game capability matrix with honest statuses.")
def sr_capabilities(a):
    return capabilities.for_game(a["game"])


@tool("sr_knowledge_search", {"query": TEXT}, ["query"],
      "Search the additive knowledge/ layer (format notes, SDK recipes, "
      "upstream source map). Reference only - never proof of a capability.")
def sr_knowledge_search(a):
    script = Path(__file__).resolve().parents[1] / "scripts" / "KnowledgeSearch.py"
    r = subprocess.run([sys.executable, str(script), a["query"]],
                       capture_output=True, text=True, timeout=30)
    return {"results": (r.stdout + r.stderr)[-4000:]}


@tool("sr_asset_search", {"game": GAME, "pattern": TEXT, "limit": {"type": "integer", "minimum": 1}}, ["game", "pattern"],
      "Find game files by a part of their name; shows the copy the game uses.")
def sr_asset_search(a):
    hits = flow.index_for(a["game"]).search(a["pattern"], a.get("limit", 50))
    return {"matches": hits, "total_shown": len(hits)}


@tool("sr_asset_origin", {"game": GAME, "name": TEXT}, ["game", "name"],
      "Every copy of a game file, best first: which packfile or loose file wins.")
def sr_asset_origin(a):
    return flow.index_for(a["game"]).origin(a["name"])


@tool("sr_asset_extract", {"game": GAME, "name": TEXT, "dest": TEXT, "installed": {"type": "boolean"}},
      ["game", "name", "dest"],
      "Extract one game file to the dest directory: the packed original, or the installed loose file "
      "with installed=true.")
def sr_asset_extract(a):
    return modbuild.extract_to(flow.index_for(a["game"]), a["name"], a["dest"], installed=bool(a.get("installed")))


@tool("sr_xtbl_query",
      {"game": GAME, "file": TEXT, "record": TEXT, "field": TEXT, "installed": {"type": "boolean"}},
      ["game", "file", "record"],
      "Read a record, or one field by its path (Weapon/Damage), from a table in the game's packfiles.")
def sr_xtbl_query(a):
    return flow.query(a["game"], a["file"], a["record"], a.get("field"), installed=bool(a.get("installed")))


@tool("sr_project_new", {"name": TEXT, "game": GAME}, ["name", "game"],
      "Create a mod workspace in the forge's Workspaces folder.")
def sr_project_new(a):
    return {"workspace": flow.workspace_new(a["name"], a["game"])}


@tool("sr_mod_patch", {"workspace": TEXT}, ["workspace"],
      "Extract the tables source/jobs/*.json names if needed, then apply the operations -> working/.")
def sr_mod_patch(a):
    return flow.patch(a["workspace"])


@tool("sr_mod_diff", {"workspace": TEXT}, ["workspace"],
      "Semantic diff extracted vs working + scope guard.")
def sr_mod_diff(a):
    return flow.diff(a["workspace"])


@tool("sr_mod_build", {"workspace": TEXT}, ["workspace"],
      "Patch, check and build: release/ gets the loose tables, INSTALL.txt and packages that were read "
      "back; receipts/ gets the receipt.")
def sr_mod_build(a):
    return flow.build(a["workspace"])


@tool("sr_conflicts", {"workspace_a": TEXT, "workspace_b": TEXT}, ["workspace_a", "workspace_b"],
      "Tables two workspaces both touch (would conflict on install).")
def sr_conflicts(a):
    return flow.conflicts(a["workspace_a"], a["workspace_b"])


# ------------------------------------------------------------------ wire

TYPES = {"string": str, "integer": int, "boolean": bool}


def _checked(name, args):
    """The arguments a tool's schema allows, or a ForgeError that names what is wrong."""
    if not isinstance(name, str) or name not in TOOLS:
        raise ForgeError("SRF-MCP-001", f"unknown tool {name!r}", hint="call tools/list for the tool names")
    if not isinstance(args, dict):
        raise ForgeError("SRF-MCP-001", f"{name}: arguments must be an object")
    schema = TOOLS[name][1]
    args = {k: v for k, v in args.items() if v is not None}
    wrong = [f"{k} is missing" for k in schema["required"] if args.get(k, "") == ""]
    for k, v in args.items():
        rule = schema["properties"].get(k, {})
        if "type" not in rule:
            continue  # an extra argument is ignored
        if not isinstance(v, TYPES[rule["type"]]) or isinstance(v, bool) != (rule["type"] == "boolean"):
            wrong.append(f"{k} must be of type {rule['type']}")
        elif "enum" in rule and v != "" and v not in rule["enum"]:
            wrong.append(f"{k} must be one of {', '.join(rule['enum'])}")
        elif "minimum" in rule and v < rule["minimum"]:
            wrong.append(f"{k} must be at least {rule['minimum']}")
    if wrong:
        raise ForgeError("SRF-MCP-001", f"{name}: {'; '.join(wrong)}", hint="tools/list shows each tool's arguments")
    return args


def _call(params):
    try:
        args = _checked(params.get("name"), params.get("arguments") or {})
        out, failed = TOOLS[params["name"]][0](args), False
    except Exception as raw:  # noqa: BLE001 - a failed tool must not end the server
        e = as_forge_error(raw)
        out, failed = {"error": e.code, "message": e.message, "hint": e.hint}, True
    return {"content": [{"type": "text", "text": json.dumps(out, indent=2, default=str)}], "isError": failed}


def handle(req):
    if not isinstance(req, dict):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "invalid request"}}
    method, rid = req.get("method"), req.get("id")
    params = req["params"] if isinstance(req.get("params"), dict) else {}
    if rid is None:
        return None  # notification (e.g. notifications/initialized)
    if method == "initialize":
        asked = params.get("protocolVersion")
        result = {"protocolVersion": asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
                  "capabilities": {"tools": {}}, "serverInfo": SERVER_INFO}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": [{"name": n, "description": d, "inputSchema": s}
                            for n, (_fn, s, d) in sorted(TOOLS.items())]}
    elif method == "tools/call":
        result = _call(params)
    else:
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"method not found: {method}"}}
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def answer(line):
    try:
        req = json.loads(line.decode("utf-8"))
    except (ValueError, RecursionError) as e:  # a bad byte counts as a parse error too
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"parse error: {e}"}}
    if isinstance(req, list) and req:  # a batch (protocol 2025-03-26)
        return [r for r in map(handle, req) if r is not None] or None
    return handle(req)


def main():
    for line in sys.stdin.buffer:  # bytes: MCP is UTF-8 whatever the console's code page is
        if not line.strip():
            continue
        resp = answer(line)
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
