"""VPP version 0x06 (Saints Row: The Third PC) packfile reader/writer.

The layout follows three sources that knowledge/SOURCES.json links:
ThomasJepp.SaintsRow Packfiles/Version06 (reader only), Gibbed.Volition
PackageFileV6 + PackerBase (reader and writer) and Volition's own
file_formats.md in Kinzie's Toy Box.

- header 0x17C bytes in a 2048-byte block; descriptor 0x51890ACE, version 6
- 0x008 short name (65 bytes) and 0x049 path (256 bytes): runtime fields
- 0x14C flags (compressed=1, condensed=2) | 0x150 sector | 0x154 num_files |
  0x158 file_size (the whole packfile) | 0x15C dir_size | 0x160 names_size |
  0x164 data_size | 0x168 compressed_data_size (0xFFFFFFFF when not
  compressed) | four runtime pointers, zero on disk
- entries at 0x800, 0x18 bytes each: name offset, sector, start, size,
  compressed_size (0xFFFFFFFF when not compressed), parent
- names at align2048(0x800 + dir_size), NUL-terminated ASCII
- data at align2048(names + names_size):
    raw                    [file, padded to 2048]
    condensed              [file, padded to 16]
    compressed             [zlib(file), padded to 2048]
    condensed + compressed one zlib stream over all files, sync flush per file
  The last file is never padded, and data_size does not count its padding.
- no header checksum
"""
import struct
import zlib

from .vpp import whole

DESCRIPTOR = 0x51890ACE
VERSION = 6
HEADER_SIZE = 0x17C
ENTRIES_OFF = 0x800  # align2048(0x180)
FLAG_COMPRESSED = 0x01
FLAG_CONDENSED = 0x02
NOT_COMPRESSED = 0xFFFFFFFF


def _align(n, a):
    return (n + a - 1) // a * a


class Vpp06Entry:
    __slots__ = ("name", "filename_offset", "sector", "start", "size",
                 "compressed_size", "parent")

    def __init__(self, name="", filename_offset=0, sector=0, start=0,
                 size=0, compressed_size=0xFFFFFFFF, parent=0xFFFFFFFF):
        self.name = name
        self.filename_offset = filename_offset
        self.sector = sector
        self.start = start
        self.size = size
        self.compressed_size = compressed_size
        self.parent = parent


class Vpp06File:
    def __init__(self, raw: bytes):
        self.raw = raw
        if len(raw) < HEADER_SIZE:
            raise ValueError("file too small to be a v06 packfile")
        (descriptor, version) = struct.unpack_from("<2I", raw, 0)
        if descriptor != DESCRIPTOR:
            raise ValueError("not a Volition packfile")
        if version != VERSION:
            raise ValueError(f"not a v06 packfile (version={version:#x})")
        (self.flags, _sector, self.num_files, _pksize, self.directory_size,
         self.filenames_size, self.data_size, self.compressed_data_size,
         _diroff, _fnoff, _dataoff, _opencount) = \
            struct.unpack_from("<12I", raw, 0x14C)
        self.is_compressed = bool(self.flags & FLAG_COMPRESSED)
        self.is_condensed = bool(self.flags & FLAG_CONDENSED)
        # entry table with running-position normalization (mirrors C# ctor)
        self.entries = []
        pos = ENTRIES_OFF
        running = 0
        for i in range(self.num_files):
            (fnoff, sector, start, size, csize,
             parent) = struct.unpack_from("<6I", raw, pos + i * 0x18)
            if self.is_condensed and self.is_compressed:
                start = running
                running += size
            elif self.is_condensed:
                start = running
                running += _align(size, 16)
            elif self.is_compressed:
                start = running
                running += _align(csize, 2048)
            self.entries.append(Vpp06Entry("", fnoff, sector, start, size,
                                           csize, parent))
        names_base = _align(ENTRIES_OFF + self.directory_size, 2048)
        for e in self.entries:
            p = names_base + e.filename_offset
            end = raw.index(b"\x00", p)
            e.name = raw[p:end].decode("ascii", "replace")
        self.data_offset = _align(names_base + self.filenames_size, 2048)
        self._payload = None

    @classmethod
    def from_file(cls, path):
        with open(path, "rb") as f:
            return cls(f.read())

    @classmethod
    def list_entries(cls, path):
        """Header + directory + names only; no payload inflation."""
        with open(path, "rb") as f:
            head = f.read(HEADER_SIZE)
            if len(head) < HEADER_SIZE:
                raise ValueError(f"too small to be a v06 packfile: {path}")
            (flags, _s, num_files, _p, dir_size, filenames_size,
             _ds, _cds, _do, _fo, _da, _oc) = struct.unpack_from("<12I", head,
                                                                 0x14C)
            need = _align(ENTRIES_OFF + dir_size, 2048) + filenames_size
            raw = head + f.read(max(0, need - HEADER_SIZE))
        pf = cls(raw)
        return pf.entries

    def files(self):
        return self.entries

    def read_entry(self, entry: Vpp06Entry) -> bytes:
        if self.is_condensed and self.is_compressed:
            if self._payload is None:
                blob = self.raw[self.data_offset:
                                self.data_offset + self.compressed_data_size]
                # Gibbed's packer (and some vanilla archives) sync-flush the
                # stream and never finish it, so a strict decompress refuses it.
                d = zlib.decompressobj()
                self._payload = d.decompress(blob) + d.flush()
                if len(self._payload) < self.data_size:
                    raise ValueError("decompressed size mismatch")
            return whole(entry, self._payload[entry.start:entry.start + entry.size])
        off = self.data_offset + entry.start
        if self.is_compressed:
            # ponytail: vanilla v06 streams aren't always cleanly terminated;
            # tolerant inflate + exact-length check instead of strict
            # zlib.decompress (upgrade path: none needed, length-checked)
            d = zlib.decompressobj()
            out = d.decompress(self.raw[off:off + entry.compressed_size])
            out += d.flush()
            if len(out) != entry.size:
                raise ValueError(f"entry {entry.name} inflate size mismatch")
            return out
        return whole(entry, self.raw[off:off + entry.size])

    def get(self, name: str) -> bytes:
        low = name.lower()
        for e in self.entries:
            if e.name.lower() == low:
                return self.read_entry(e)
        raise KeyError(name)


def write_vpp06(path, files, condensed=True, compressed=True):
    """Build a v06 packfile. files: iterable[(name, bytes)]. Layout: see the module text."""
    names, directory, body = bytearray(), bytearray(), bytearray()
    stream = zlib.compressobj(9) if condensed and compressed else None
    data_size = 0
    for name, data in files:
        if stream:
            start = data_size
            chunk = stream.compress(data) + stream.flush(zlib.Z_SYNC_FLUSH)
            data_size += len(data)
        else:
            pad_to = 16 if condensed else 2048
            body += b"\x00" * (-len(body) % pad_to)
            start = len(body)
            chunk = zlib.compress(data, 9) if compressed else data
            data_size = _align(data_size, pad_to) + len(data)
        body += chunk
        directory += struct.pack("<6I", len(names), 0, start, len(data),
                                 len(chunk) if compressed else NOT_COMPRESSED, 0)
        names += name.encode("ascii") + b"\x00"
    if stream:
        body += stream.flush()

    names_base = _align(ENTRIES_OFF + len(directory), 2048)
    data_off = _align(names_base + len(names), 2048)
    header = bytearray(ENTRIES_OFF)
    struct.pack_into("<2I", header, 0, DESCRIPTOR, VERSION)
    struct.pack_into("<8I", header, 0x14C,
                     (FLAG_COMPRESSED if compressed else 0) | (FLAG_CONDENSED if condensed else 0),
                     0, len(directory) // 0x18, data_off + len(body), len(directory), len(names),
                     data_size, len(body) if compressed else NOT_COMPRESSED)
    with open(path, "wb") as f:
        f.write(header)
        f.write(directory.ljust(names_base - ENTRIES_OFF, b"\x00"))
        f.write(names.ljust(data_off - names_base, b"\x00"))
        f.write(body)


if __name__ == "__main__":  # python -m srforge.formats.vpp06
    import os
    import tempfile
    payload = b"The quick brown fox" * 1000
    files = [("a.xtbl", b"<root/>"), ("big.bin", payload)]
    d = tempfile.mkdtemp()
    for cond in (True, False):
        for comp in (True, False):
            p = os.path.join(d, f"t{int(cond)}{int(comp)}.vpp_pc")
            write_vpp06(p, files, condensed=cond, compressed=comp)
            pf = Vpp06File.from_file(p)
            assert [e.name for e in pf.entries] == ["a.xtbl", "big.bin"]
            assert pf.get("a.xtbl") == b"<root/>"
            assert pf.get("big.bin") == payload, (cond, comp)
    print("vpp06 all four modes round-trip OK")
