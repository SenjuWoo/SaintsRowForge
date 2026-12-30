"""Core types: errors, receipts, evidence levels."""
import json
import os
import struct
import time
import zlib

from .. import __version__


class ForgeError(Exception):
    """hint says how to fix it; next is a command to run (default: doctor)."""
    def __init__(self, code, message, hint=None, next=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint
        self.next = next or "srforge doctor --json"

    def envelope(self):
        return {"error": {"code": self.code, "message": self.message, "hint": self.hint},
                "fix": self.hint or f"run: {self.next}", "next": self.next}


def as_forge_error(e):
    """Whatever went wrong, as the one error shape the CLI and the MCP server answer with."""
    if isinstance(e, ForgeError):
        return e
    if isinstance(e, KeyError):
        return ForgeError("SRF-DATA-002", f"not found: {e.args[0] if e.args else e}")
    if isinstance(e, (ValueError, SyntaxError, struct.error, zlib.error)):  # bad JSON, XML or packfile bytes
        return ForgeError("SRF-DATA-001", str(e), hint="the file is damaged or not in the expected format")
    if isinstance(e, OSError):
        return ForgeError("SRF-DEP-001", f"cannot use a file or folder: {e}",
                          hint="check that the path exists and is writable")
    return ForgeError("SRF-INTERNAL", f"{type(e).__name__}: {e}",
                      hint="this is a forge bug; please report it with the command you ran")


class ExitCode:
    OK = 0
    GENERIC = 1
    VALIDATION = 2
    NOT_FOUND = 3
    DEPENDENCY = 4
    REFUSED = 5


def sha256_file(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def new_receipt(game, operation, workspace=None):
    return {
        "game": game,
        "operation": operation,
        "workspace": str(workspace) if workspace else None,
        "timestamp": now_iso(),
        "inputs": [],
        "tools": [],
        "tool_versions": {"srforge": __version__},
        "input_hashes": {},
        "outputs": [],
        "output_hashes": {},
        "checks": [],
        "warnings": [],
        "requires_runtime_test": True,
        "status": "generated",
    }


def finish_receipt(receipt, status):
    receipt["status"] = status
    return receipt


def save_receipt(receipt, receipts_dir):
    os.makedirs(receipts_dir, exist_ok=True)
    name = f"{receipt['operation'].replace('.', '-').replace('/', '-')}-{time.strftime('%Y%m%d-%H%M%S')}.json"
    path = os.path.join(receipts_dir, name)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(receipt, f, indent=2)
    return path


def check(receipt, name, ok, detail="", evidence=None):
    receipt["checks"].append({
        "check": name,
        "result": "pass" if ok else "fail",
        "detail": detail,
        "evidence": evidence or ("reopened" if ok else None),
    })
    return ok
