"""Game file index: which packfile or loose file holds a logical file, and who wins.

Precedence (the two load-order guides in knowledge/07-ONLINE-GUIDE-LINKS.md):
loose files beside the exe > patch_compressed / patch_uncompressed > base vpps.
Saints Row IV also reads a mods folder below the exe; a file beside the exe
beats it (ThomasJepp's SRIVInstance looks them up in that order).
"""
import os

from .receipts import ForgeError
from ..formats import packfile

PATCHES = ["patch_compressed.vpp_pc", "patch_uncompressed.vpp_pc"]
# "file" is any other file below the install folder: listed, but the game does not load it by name
PRIORITY = {"loose": 4, "mods": 3, "patch": 2, "base": 1, "file": 0}


class GameIndex:
    def __init__(self, install_path, game):
        self.install = install_path
        self.game = game
        self.scan()

    def _file_place(self, folder):
        rel = os.path.normcase(os.path.relpath(folder, self.install))
        if rel == ".":
            return "loose"
        if rel == "mods" and self.game == "sriv":
            return "mods"
        return "file"

    def scan(self):
        self.entries = []  # (logical name, path of the file or packfile, priority, "loose" | "vpp" | "file")
        for root, _dirs, files in os.walk(self.install):
            place = self._file_place(root)
            for f in files:
                self.entries.append((f.lower(), os.path.join(root, f), PRIORITY[place],
                                     "file" if place == "file" else "loose"))
        patches, bases = [], []
        for base in (self.install,
                     os.path.join(self.install, "packfiles"),
                     os.path.join(self.install, "packfiles", "pc"),
                     os.path.join(self.install, "packfiles", "pc", "cache")):
            if not os.path.isdir(base):
                continue
            patches += [(os.path.join(base, p), PRIORITY["patch"]) for p in PATCHES
                        if os.path.isfile(os.path.join(base, p))]
            bases += [(os.path.join(base, f), PRIORITY["base"]) for f in sorted(os.listdir(base))
                      if f.lower().endswith(".vpp_pc") and not f.lower().startswith("patch_")
                      and os.path.isfile(os.path.join(base, f))]
        self.containers, self.skipped_containers = [], []
        for path, priority in patches + bases:
            try:
                names = [e.name for e in packfile.list_entries(path)]
            except Exception as e:
                # not every *.vpp_pc in an install is a game archive (launcher.vpp_pc);
                # doctor lists what was skipped
                self.skipped_containers.append({"container": os.path.basename(path), "error": str(e)})
                continue
            self.containers.append(path)
            self.entries += [(n.lower(), path, priority, "vpp") for n in names]
        self.resolved = self._winners(self.entries)
        self.archives = self._winners(e for e in self.entries if e[3] == "vpp")

    @staticmethod
    def _winners(entries):
        out = {}
        for e in entries:
            if e[0] not in out or e[2] > out[e[0]][2]:
                out[e[0]] = e
        return out

    @staticmethod
    def _hit(e):
        return {"logical": e[0], "container": e[1], "precedence_order": e[2], "kind": e[3]}

    def find(self, logical_name):
        """The copy the installed game uses, loose files included."""
        e = self.resolved.get(logical_name.lower())
        if not e:
            raise ForgeError("SRF-IDX-001",
                             f"'{logical_name}' is in no packfile or loose file under {self.install}",
                             hint=f"check the spelling: srforge asset find <part> --game {self.game}")
        return self._hit(e)

    def vanilla(self, logical_name):
        """The copy from the game's own packfiles: the base every edit, diff and merge starts from."""
        e = self.archives.get(logical_name.lower())
        if not e:
            loose = self.find(logical_name)  # SRF-IDX-001 when it is nowhere
            raise ForgeError("SRF-IDX-002",
                             f"'{logical_name}' exists only as a loose file ({loose['container']}), so there is "
                             "no original to start from",
                             hint="to read it, add --installed to asset extract or xtbl query")
        return self._hit(e)

    def override(self, logical_name):
        """Path of the installed loose file that beats the packfiles, or None."""
        e = self.resolved.get(logical_name.lower())
        return e[1] if e and e[3] == "loose" else None

    def search(self, part, limit=None):
        hits = [self._hit(self.resolved[n]) for n in sorted(self.resolved) if part.lower() in n]
        return hits[:limit]

    def origin(self, logical_name):
        """Every copy of this name, best first."""
        win = self.find(logical_name)
        hits = sorted((e for e in self.entries if e[0] == win["logical"]), key=lambda e: -e[2])
        return [{"container": c, "precedence_order": o, "kind": k, "wins": c == win["container"]}
                for _n, c, o, k in hits]
