"""One way in and out of packfiles, whatever their version.

Saints Row: The Third ships version 0x06, Saints Row IV version 0x0A. Reading
goes by the version word in the file, writing by the game it is for.
"""
import struct

from . import vpp, vpp06

READERS = {vpp06.VERSION: vpp06.Vpp06File, vpp.VERSION: vpp.VppFile}
GAME_VERSION = {"srtt": vpp06.VERSION, "sriv": vpp.VERSION}


def _reader(head: bytes):
    if len(head) < 8:
        raise ValueError("file too small to be a packfile")
    descriptor, version = struct.unpack_from("<2I", head, 0)
    if descriptor != vpp.DESCRIPTOR:
        raise ValueError(f"not a Volition packfile (descriptor 0x{descriptor:08X})")
    if version not in READERS:
        raise ValueError(f"unsupported packfile version 0x{version:X}")
    return READERS[version]


def _reader_for(path):
    with open(path, "rb") as f:
        return _reader(f.read(8))


def parse_packfile(data: bytes):
    return _reader(data)(data)


def open_packfile(path):
    return _reader_for(path).from_file(path)


def list_entries(path):
    """Directory and names only; no payload is read."""
    return _reader_for(path).list_entries(path)


def write_packfile(game, path, files, condensed=False, compressed=False):
    if isinstance(files, dict):
        files = list(files.items())
    if game not in GAME_VERSION:
        raise ValueError(f"no packfile version known for game {game!r}")
    write = vpp06.write_vpp06 if GAME_VERSION[game] == vpp06.VERSION else vpp.write_packfile
    write(path, files, condensed=condensed, compressed=compressed)
