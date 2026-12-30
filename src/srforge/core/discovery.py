"""Game discovery: the folder named in SRFORGE_GAME_<KEY>, else the Steam libraries."""
import os
import re

from .receipts import ForgeError


def _steam_libraries():
    libs = []
    drives = []
    for c in "CDEFGHIJKLMNOPQRSTUVWXYZ":
        p = f"{c}:\\"
        if os.path.isdir(p):
            drives.append(p)
    candidates = []
    for d in drives:
        candidates += [
            os.path.join(d, "Program Files (x86)", "Steam", "config", "libraryfolders.vdf"),
            os.path.join(d, "Program Files", "Steam", "config", "libraryfolders.vdf"),
            os.path.join(d, "Steam", "config", "libraryfolders.vdf"),
        ]
    # env override
    for env in ("STEAM_PATH", "STEAM_LIBRARY"):
        v = os.environ.get(env)
        if v and os.path.isdir(v):
            libs.append(v)
    for cand in candidates:
        try:
            text = open(cand, "r", encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        root = os.path.dirname(os.path.dirname(cand))  # .../Steam
        libs.append(root)
        for m in re.finditer(r'"path"\s+"([^"]+)"', text):
            libs.append(m.group(1).replace("\\\\", "\\"))
    seen, out = set(), []
    for l in libs:
        k = os.path.normcase(os.path.normpath(l))
        if k not in seen and os.path.isdir(l):
            seen.add(k)
            out.append(l)
    return out


GAME_IDS = {
    "srtt": ("55230", ["Saints Row The Third", "SaintsRowTheThird"]),
    "sriv": ("206420", ["Saints Row IV"])
}


def find_game(game_key, extra_paths=None):
    """Returns dict {game, install_path, source, found_by} or None. A folder the user names
    (extra_paths) beats Steam's copy."""
    for p in extra_paths or []:
        if os.path.isdir(p):
            return {"game": game_key, "install_path": p, "source": "configured", "found_by": env_name(game_key)}
    for lib in _steam_libraries():
        for name in GAME_IDS[game_key][1]:
            path = os.path.join(lib, "steamapps", "common", name)
            if os.path.isdir(path):
                return {"game": game_key, "install_path": path, "source": "steam",
                        "found_by": f"Steam library {lib}"}
    return None


def env_name(game):
    return f"SRFORGE_GAME_{game.upper()}"


def detect(game):
    """The install to work on, or None. Each game only sees its own SRFORGE_GAME_<KEY>, and a
    variable that points nowhere is an error: falling back to Steam's copy would build a mod
    from the wrong files."""
    if game not in GAME_IDS:
        raise ForgeError("SRF-GAME-001", f"unknown game {game!r}", hint="use srtt or sriv")
    named = os.environ.get(env_name(game))
    if named and not os.path.isdir(named):
        raise ForgeError("SRF-GAME-003", f"{env_name(game)} points to a folder that does not exist: {named}",
                         hint=f"correct or clear {env_name(game)}")
    return find_game(game, [named] if named else [])


# exe -> edition. sr_hv.exe is what crash logs and guides on Steam's own forum name for
# Re-Elected; an install that holds it is Re-Elected even if an older exe was left behind.
EDITION_EXES = {
    "srtt": [("saintsrowthethird_dx11.exe", "original"), ("saintsrowthethird.exe", "original")],
    "sriv": [("sr_hv.exe", "re-elected"), ("saintsrowiv.exe", "legacy"), ("saints row iv.exe", "legacy")],
}
LEGACY_STEPS = ("in Steam: right-click Saints Row IV > Properties > Betas, choose the branch "
                "'sriv_legacy' (Legacy Version of Saints Row IV) and let Steam download it")


def edition(game, install):
    """Which edition this folder holds, judged by its exe: {edition, exe, warning}."""
    exes = sorted(f for f in os.listdir(install) if f.lower().endswith(".exe"))
    lower = {f.lower(): f for f in exes}
    for exe, name in EDITION_EXES[game]:
        if exe in lower:
            warning = None
            if name == "re-elected":
                warning = ("this is Saints Row IV Re-Elected, Steam's default since December 2022. The forge and "
                           f"the table-mod guides it links are for the legacy version: {LEGACY_STEPS}")
            return {"edition": name, "exe": lower[exe], "warning": warning}
    return {"edition": "unknown", "exe": None,
            "warning": f"no known game exe in this folder (exes: {', '.join(exes[:5]) or 'none'}), "
                       "so the edition is not known"}
