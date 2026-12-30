"""Full test suite: format round-trips, precedence, failure paths, E2E flow.
Run: python tests/run_tests.py   (no pytest dependency needed)
"""
import contextlib
import hashlib
import io
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import zlib

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from srforge.formats import packfile, vpp, vpp06, xtbl as xtbl_mod, strings, asm as asm_mod
from srforge.formats.crc import crc_volition
from fixtures import make_fixture_game, make_xtbl, make_asm

PASS = []
FAIL = []


def check(name, fn):
    try:
        fn()
        PASS.append(name)
        print(f"  ok  {name}")
    except Exception as e:
        import traceback
        FAIL.append((name, e))
        print(f" FAIL {name}: {e}")
        traceback.print_exc()


# ---------- vpp ----------

def t_vpp_roundtrip_plain():
    d = tempfile.mkdtemp()
    p = os.path.join(d, "a.vpp_pc")
    files = {"one.xtbl": b"<root/>", "dir/two.lua": b"-- hi"}
    vpp.write_packfile(p, files, condensed=False, compressed=False)
    pf = vpp.Packfile.from_file(p)
    got = {e.name: pf.read_entry(e) for e in pf.files()}
    assert got == {"one.xtbl": b"<root/>", "dir/two.lua": b"-- hi"}, got


def t_vpp_roundtrip_condensed_compressed():
    d = tempfile.mkdtemp()
    p = os.path.join(d, "b.vpp_pc")
    payload = (b"AAA" * 4000)  # compressible
    vpp.write_packfile(p, {"x.bin": payload}, condensed=True, compressed=True)
    pf = vpp.Packfile.from_file(p)
    assert pf.is_compressed and pf.is_condensed
    assert pf.get("x.bin") == payload


def t_vpp_str2_style():
    d = tempfile.mkdtemp()
    p = os.path.join(d, "c.str2_pc")
    files = list({f"{i:02}.casm_pc": bytes([i]) * 100 for i in range(5)}.items())
    vpp.write_packfile(p, files, condensed=True, compressed=True)
    pf = vpp.Packfile.from_file(p)
    for n, data in files:
        assert pf.get(n) == data


def t_vpp_header_checksum():
    d = tempfile.mkdtemp()
    p = os.path.join(d, "d.vpp_pc")
    vpp.write_packfile(p, {"f": b"data"}, condensed=False, compressed=False)
    raw = open(p, "rb").read()
    desc, ver, csum = struct.unpack_from("<III", raw, 0)
    assert desc == 0x51890ACE and ver == 0x0A
    calc = crc_volition(raw[0x0C:0x28])
    assert csum == calc, (hex(csum), hex(calc))


def t_vpp_rejects_garbage():
    d = tempfile.mkdtemp()
    p = os.path.join(d, "bad.vpp_pc")
    open(p, "wb").write(b"\x00" * 64)
    try:
        vpp.Packfile.from_file(p)
        raise AssertionError("should have raised")
    except ValueError:
        pass


# ---------- xtbl ----------

XT_A = make_xtbl([("Gun", {"Weapon": {"Damage": "85", "Impulse": "240"}})])
XT_B = make_xtbl([("Gun", {"Weapon": {"Damage": "106.25", "Impulse": "420"}})])


def t_xtbl_diff_semantic():
    changes = xtbl_mod.semantic_diff(xtbl_mod.Xtbl(XT_A), xtbl_mod.Xtbl(XT_B))
    fc = [c for c in changes if c["type"] == "field_changed"]
    assert {(c["field"], c["old"], c["new"]) for c in fc} == \
           {("Weapon/Damage", "85", "106.25"), ("Weapon/Impulse", "240", "420")}, changes


def t_xtbl_duplicate_detection():
    dup = make_xtbl([("A", {"V": "1"}), ("B", {"V": "2"}), ("A", {"V": "3"})])
    probs = xtbl_mod.Xtbl(dup).validate()
    assert any("duplicate" in p["message"] for p in probs), probs


def t_xtbl_missing_record_fails():
    x = xtbl_mod.Xtbl(XT_A)
    try:
        x.set_field("Nope", "Weapon/Damage", 1)
        raise AssertionError("should raise")
    except KeyError:
        pass


# ---------- strings ----------

def t_strings_roundtrip():
    s = strings.StringsFile()
    s.strings[1] = "alpha"
    s.strings[2] = ""
    s.strings[crc_volition("beta")] = "beta text"
    back = strings.StringsFile.parse(s.to_bytes())
    assert back.strings == s.strings


# ---------- asm ----------

def t_asm_parse_0c_and_update():
    d = tempfile.mkdtemp()
    s2 = os.path.join(d, "mycont.str2_pc")
    vpp.write_packfile(s2, {"01.casm_pc": b"x" * 32}, condensed=True, compressed=True,
                       is_str2=True)
    a = make_asm(0x0C, [("mycont.str2_pc", 0x05)])
    ap = os.path.join(d, "test.asm_pc")
    open(ap, "wb").write(a)
    af = asm_mod.AsmFile.parse(a)
    assert af.version == 0x0C and af.containers[0].name == "mycont.str2_pc"
    before = af.containers[0].packfile_base_offset
    c = af.update_container_sizes(s2)
    assert c is not None
    af2 = asm_mod.AsmFile.parse(af.to_bytes())
    c = af2.containers[0]
    prim = c.primitives[0]
    # cpu_size = uncompressed payload size of the single entry (32 bytes)
    assert prim.cpu_size == 32, prim.cpu_size
    assert af.containers[0].packfile_base_offset > 0


def t_asm_missing_container_is_none():
    a = make_asm(0x0C, [("other.str2_pc", 0x05)])
    af = asm_mod.AsmFile.parse(a)
    fake_s2 = os.path.join(tempfile.mkdtemp(), "zzz.str2_pc")
    open(fake_s2, "wb").write(b"junk")
    assert af.update_container_sizes(fake_s2) is None


def t_asm_version_0b_smaller():
    """0x0B parses; 0x0C containers are exactly one byte larger each."""
    b = make_asm(0x0B, [("x.str2_pc", 1)])
    c = make_asm(0x0C, [("x.str2_pc", 1)])
    afb = asm_mod.AsmFile.parse(b)
    assert afb.version == 0x0B
    assert len(c) - len(b) == 1  # the CompressionType byte


# ---------- index / precedence ----------

def t_precedence_patch_wins():
    root = tempfile.mkdtemp(prefix="srfidx_")
    gdir = make_fixture_game(root)
    from srforge.core.index import GameIndex
    idx = GameIndex(gdir, "sriv")
    hit = idx.find("weapons.xtbl")
    assert hit["kind"] == "vpp" and hit["container"].endswith("patch_compressed.vpp_pc"), hit
    origins = idx.origin("weapons.xtbl")
    assert len(origins) >= 2 and origins[0]["wins"] and not origins[1]["wins"]
    # winner content is the PATCHED row set (SMG damage 33)
    from srforge.formats.vpp import Packfile
    pf = Packfile.from_file(hit["container"])
    data = pf.get("weapons.xtbl").decode()
    assert "<Clip_Size>45</Clip_Size>" in data


def t_index_missing_file_error():
    root = tempfile.mkdtemp()
    gdir = make_fixture_game(root)
    from srforge.core.index import GameIndex
    idx = GameIndex(gdir, "sriv")
    try:
        idx.find("nonexistent.xtbl")
        raise AssertionError("should raise ForgeError")
    except Exception as e:
        assert "SRF-IDX-001" in str(getattr(e, 'code', '')) or "not found" in str(e)


# ---------- modbuild E2E on synthetic game ----------

def _mk_workspace(ws_root, game_dir, game):
    from srforge.core.workspace import new_workspace
    ws = new_workspace(ws_root, "TestMod", game)
    return ws


def t_e2e_extract_patch_build_diff_receipt():
    root = tempfile.mkdtemp(prefix="srfe2e_")
    gdir = make_fixture_game(root)
    ws_root = os.path.join(root, "workspaces")

    # point discovery at fixture via env
    os.environ["SRFORGE_GAME_SRIV"] = gdir
    try:
        import importlib
        from srforge.core import discovery
        importlib.reload(discovery)
        from srforge.core import modbuild
        from srforge.core.index import GameIndex

        ws = _mk_workspace(ws_root, gdir, "sriv")
        jobs = [{"operation": "multiply", "file": "weapons.xtbl",
                 "record": "Pump Shotgun", "field": "Weapon/Impulse",
                 "value": 2.0}]
        jf = os.path.join(ws, "source", "jobs")
        os.makedirs(jf, exist_ok=True)
        json.dump(jobs, open(os.path.join(jf, "main.json"), "w"))

        idx = GameIndex(gdir, "sriv")
        info = modbuild.extract_to(idx, "weapons.xtbl", os.path.join(ws, "extracted"))
        assert info["precedence_order"] == max(
            o for _n, _c, o in [(h["logical"], h["container"], h["precedence_order"])
                                for h in [idx.find("weapons.xtbl")]])

        results = modbuild.apply_ops(jobs, os.path.join(ws, "extracted"),
                                     os.path.join(ws, "working"))
        assert results[0]["old"] == "240" and results[0]["new"] == "480", results

        changes = modbuild.semantic_diff_report(os.path.join(ws, "extracted"),
                                                os.path.join(ws, "working"))
        fields_changed = {c["field"]: c for c in changes if c["type"] == "field_changed"}
        assert set(fields_changed) == {"Weapon/Impulse"}, fields_changed
        modbuild.guard_scope(jobs, changes)

        out = os.path.join(ws, "package", "weapons.vpp_pc")
        modbuild.build_package("sriv", os.path.join(ws, "working"), ["weapons.xtbl"], out)
        assert os.path.isfile(out)
        pf = vpp.Packfile.from_file(out)
        assert [e.name for e in pf.files()] == ["weapons.xtbl"]
        reopened = pf.get("weapons.xtbl").decode()
        assert "<Impulse>480</Impulse>" in reopened
    finally:
        os.environ.pop("SRFORGE_GAME_SRIV", None)


def t_scope_guard_fails_on_unexpected():
    from srforge.core.modbuild import guard_scope
    from srforge.core.receipts import ForgeError
    ops = [{"operation": "multiply", "file": "w.xtbl", "record": "Pump Shotgun",
            "field": "Weapon/Damage", "value": 1.25}]
    changes = [{"type": "field_changed", "record": "Totally Other", "field": "X",
                "old": "1", "new": "2"}]
    try:
        guard_scope(ops, changes)
        raise AssertionError("guard should have failed")
    except ForgeError as e:
        assert "SRF-DIFF-001" in e.code
    changes = [{"type": "field_changed", "record": "pump shotgun", "field": "Weapon[0]/Damage", "old": "1", "new": "2"}]
    assert guard_scope(ops, changes)
    changes.append({"type": "field_changed", "record": "pump shotgun", "field": "Weapon/Impulse", "old": "1", "new": "2"})
    try:
        guard_scope(ops, changes)
        raise AssertionError("another field of the same record must fail too")
    except ForgeError as e:
        assert "Weapon/Impulse" in e.message and "Damage" not in e.message


def _gun(a, b, clip):
    return ("<root><Table><Weapon><Name>Gun</Name>"
            f"<Projectile_Info><Speed>{a}</Speed></Projectile_Info><Projectile_Info><Speed>{b}</Speed></Projectile_Info>"
            f"<Clip>{clip}</Clip></Weapon><Weapon><Name>Other</Name><Clip>1</Clip></Weapon></Table></root>")


def t_repeated_blocks_are_edited_diffed_and_merged_in_place():
    from srforge.core import merger
    from srforge.formats.xtbl import Xtbl
    x = Xtbl(_gun(100, 200, 6))
    x.set_field("Gun", "Projectile_Info[1]/Speed", 777)
    assert xtbl_mod.semantic_diff(Xtbl(_gun(100, 200, 6)), x) == [
        {"type": "field_changed", "record": "gun", "field": "Projectile_Info[1]/Speed", "old": "200", "new": "777"}]
    first = xtbl_mod.semantic_diff(Xtbl(_gun(100, 200, 6)), Xtbl(_gun(101, 200, 6)))
    assert [c["field"] for c in first] == ["Projectile_Info[0]/Speed"], first
    d = tempfile.mkdtemp()
    for name, text in (("van", _gun(100, 200, 6)), ("ModA", _gun(111, 222, 6)), ("ModB", _gun(100, 200, 9))):
        os.makedirs(os.path.join(d, name))
        open(os.path.join(d, name, "weapons.xtbl"), "w", encoding="utf-8").write(text)
    out = os.path.join(d, "out")
    rep = merger.merge_tables(os.path.join(d, "van"), [os.path.join(d, "ModA"), os.path.join(d, "ModB")], out)
    gun = Xtbl.load(os.path.join(out, "weapons.xtbl")).find_record("Gun")
    assert [c.tag for c in gun] == ["Name", "Projectile_Info", "Projectile_Info", "Clip"], [c.tag for c in gun]
    assert [s.text for s in gun.iter("Speed")] == ["111", "222"] and gun.find("Clip").text == "9"
    assert '"conflicts": [{' not in json.dumps(rep, default=str), rep


def t_clone_and_remove_in_a_table_without_records():
    from srforge.formats.xtbl import Xtbl
    x = Xtbl(_gun(100, 200, 6))
    assert x.clone_record("Gun", "Gun 2")
    assert [r.find("Name").text for r in x.records()] == ["Gun", "Gun 2", "Other"]
    assert x.remove_record("Gun") and [r.find("Name").text for r in x.records()] == ["Gun 2", "Other"]


def t_merge_union_and_conflict():
    """Cross-mod table merge: additions union, distinct edits coexist,
    same-field conflicts logged (later wins), vanilla never touched."""
    import tempfile
    from srforge.core import merger
    from srforge.formats.xtbl import Xtbl

    def _mk(path, records):
        body = "".join(
            f"<Record><Name>{n}</Name><Damage>{d}</Damage></Record>"
            for n, d in records)
        open(path, "w", encoding="utf-8").write(
            f"<Table><Records>{body}</Records></Table>")
        return Xtbl.load(path)

    with tempfile.TemporaryDirectory() as td:
        van = os.path.join(td, "vanilla"); os.makedirs(van)
        m1 = os.path.join(td, "modA"); os.makedirs(m1)
        m2 = os.path.join(td, "modB"); os.makedirs(m2)
        _mk(os.path.join(van, "weapons.xtbl"),
            [("Base", 10), ("Shared", 20)])
        _mk(os.path.join(m1, "weapons.xtbl"),
            [("Base", 15), ("Shared", 22), ("ModA_Gun", 99)])
        _mk(os.path.join(m2, "weapons.xtbl"),
            [("Shared", 25), ("ModB_Gun", 77), ("Base", 12)])

        out = os.path.join(td, "out")
        rep = merger.merge_tables(van, [m1, m2], out)
        merged = Xtbl.load(os.path.join(out, "weapons.xtbl"))
        names = {r.find("Name").text for r in merged.records()}
        assert names == {"Base", "Shared", "ModA_Gun", "ModB_Gun"}, names
        g = lambda n, f: merged.get_field(n, f).text
        assert g("Base", "Damage") == "12"      # A then B edited -> conflict, later wins
        assert g("Shared", "Damage") == "25"    # conflict -> later mod wins
        e = rep[0]
        assert len(e["conflicts"]) >= 2 and any(
            c["record"] == "Shared" for c in e["conflicts"])
        assert any("+ModA_Gun" in a for a in e["additions"])
        assert any("+ModB_Gun" in a for a in e["additions"])

    print("ok t_merge_union_and_conflict")


def t_malformed_job_rejected():
    from srforge.core import modbuild
    root = tempfile.mkdtemp(prefix="srfbad_")
    gdir = make_fixture_game(root)
    ws = os.path.join(root, "ws")
    os.makedirs(os.path.join(ws, "source", "jobs"), exist_ok=True)
    os.makedirs(os.path.join(ws, "extracted"), exist_ok=True)
    json.dump([{"operation": "multiply", "file": "weapons.xtbl",
                "record": "Ghost Gun", "field": "Damage", "value": 2}],
              open(os.path.join(ws, "source", "jobs", "j.json"), "w"))
    from srforge.core.receipts import ForgeError
    try:
        modbuild.apply_ops([{"operation": "multiply", "file": "weapons.xtbl",
                             "record": "Ghost Gun", "field": "Damage", "value": 2}],
                           os.path.join(ws, "extracted"),
                           os.path.join(ws, "working"))
        raise AssertionError("missing extraction should fail")
    except ForgeError as e:
        assert e.code == "SRF-JOB-002", e.code


# ---------- through the CLI and the MCP server ----------

@contextlib.contextmanager
def forge(*games, **env):
    """A temp forge home plus one fixture install per game; yields (run, root, {game: folder}).
    run(*argv) returns (exit code, stdout as JSON when it is JSON)."""
    import srforge_cli
    root = tempfile.mkdtemp(prefix="srf cli_")  # with a space, as in real install paths
    dirs = {g: make_fixture_game(root, g) for g in games}
    keys = ("SRFORGE_GAME_SRIV", "SRFORGE_GAME_SRTT", "SRFORGE_HOME", "STEAM_LIBRARY")
    saved = {k: os.environ.pop(k, None) for k in keys}
    os.environ["SRFORGE_HOME"] = os.path.join(root, "home")
    for g, d in dirs.items():
        os.environ[f"SRFORGE_GAME_{g.upper()}"] = d
    os.environ.update(env)

    def run(*argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = srforge_cli.main(list(argv))
        assert "Traceback" not in err.getvalue(), err.getvalue()
        try:
            return rc, json.loads(out.getvalue())
        except ValueError:
            return rc, out.getvalue() + err.getvalue()
    try:
        yield run, root, dirs
    finally:
        for k, v in saved.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v


def _write_jobs(ws, *ops, name="jobs.json"):
    with open(os.path.join(ws, "source", "jobs", name), "w", encoding="utf-8") as fh:
        json.dump({"operations": list(ops)}, fh)


SMG_50 = {"operation": "set", "file": "weapons.xtbl", "record": "SMG", "field": "Weapon/Damage", "value": 50}
HAT_X2 = {"operation": "multiply", "file": "items.xtbl", "record": "Hat", "field": "Price", "value": 2}


def _packed(path):
    pf = packfile.open_packfile(path)
    return {e.name: pf.read_entry(e).decode() for e in pf.files()}


def _norm(p):
    return os.path.normcase(os.path.normpath(p))


def t_cli_env_override_per_game():
    """SRFORGE_GAME_SRIV must reach every CLI command (not just discover) and
    must not make SRTT look installed at the SRIV path."""
    with forge("sriv") as (run, _root, dirs):
        rc, out = run("discover", "--json")
        games = out["games"]
        assert rc == 0 and _norm(games["sriv"]["install_path"]) == _norm(dirs["sriv"]), games
        # a real Steam SRTT may exist on a dev box; it must never be the SRIV fixture
        if "srtt" in games:
            assert _norm(games["srtt"]["install_path"]) != _norm(dirs["sriv"]), games
        rc, out = run("xtbl", "query", "--file", "weapons.xtbl", "--record", "SMG",
                      "--field", "Weapon/Damage", "--game", "sriv", "--json")
        assert rc == 0 and out["value"] == "33", (rc, out)  # patch vpp wins
        ws = run("mod", "new", "EnvMod", "--game", "sriv", "--json")[1]["workspace"]
        _write_jobs(ws, SMG_50)
        rc, res = run("mod", "build", "--workspace", ws, "--json")
        assert rc == 0 and res["changed_fields"] == 1, (rc, res)
        assert os.path.isfile(os.path.join(ws, "release", "weapons.vpp_pc"))


def t_every_command_for_both_games():
    """asset search, query, extract, patch, diff, build and merge on each game's own packfile version."""
    for game, version in (("srtt", 6), ("sriv", 0x0A)):
        with forge(game) as (run, root, dirs):
            def ok(*argv):
                rc, out = run(*argv, "--json")
                assert rc == 0, (game, argv, out)
                return out
            assert struct.unpack_from("<I", open(os.path.join(dirs[game], "tables.vpp_pc"), "rb").read(8), 4)[0] == version
            assert "ready" in ok("doctor")["games"][game]["asset_index"]
            hits = ok("asset", "find", "weapons", "--game", game)["matches"]
            assert [os.path.basename(h["container"]) for h in hits] == ["patch_compressed.vpp_pc"], hits
            assert ok("xtbl", "query", "--file", "weapons.xtbl", "--record", "SMG", "--field", "Weapon/Damage",
                      "--game", game)["value"] == "33"
            ws = ok("mod", "new", "M", "--game", game)["workspace"]
            assert ok("asset", "extract", "--name", "items.xtbl", "--workspace", ws, "--game", game)["source"] == "tables.vpp_pc"
            _write_jobs(ws, SMG_50)
            assert ok("mod", "patch", "--workspace", ws)["patched"] == 1
            assert ok("mod", "diff", "--workspace", ws)["changes"][0]["file"] == "weapons.xtbl"
            package = ok("mod", "build", "--workspace", ws)["staged"][0]
            assert struct.unpack_from("<I", open(package, "rb").read(8), 4)[0] == version
            assert "<Damage>50</Damage>" in _packed(package)["weapons.xtbl"]
            mods = []
            for name, clip, damage in (("ModA", "45", "40"), ("ModB", "60", "33")):
                mods.append(os.path.join(root, name))
                os.makedirs(mods[-1])
                with open(os.path.join(mods[-1], "weapons.xtbl"), "w", encoding="utf-8") as fh:
                    fh.write(make_xtbl([("Pump Shotgun", {"Weapon": {"Damage": "85", "Impulse": "240"}}),
                                        ("SMG", {"Weapon": {"Damage": damage, "Clip_Size": clip}}),
                                        (f"{name} Gun", {"Weapon": {"Damage": "1"}})]))
            merged = ok("merge", "--game", game, *mods)
            assert merged["additions"] == 2 and merged["tables_merged"] == ["weapons.xtbl"], merged
            text = _packed(os.path.join(merged["workspace"], "release", "weapons.vpp_pc"))["weapons.xtbl"]
            assert "ModA Gun" in text and "ModB Gun" in text


def t_v06_and_v0a_match_the_reference_writers():
    """sha256 of what Gibbed's SR3 packer (v06, its banner in the runtime name fields zeroed) and
    ThomasJepp's Version0A.Save wrote for these files. A round trip through our own reader cannot
    see a wrong header field or a wrong alignment; this can."""
    files = [("a.xtbl", b"<root/>"), ("big.bin", bytes(range(256)) * 40), ("odd1.txt", b"x" * 17), ("z.bin", b"tail")]
    path = os.path.join(tempfile.mkdtemp(), "x.vpp_pc")
    for game, condensed, want in (
            ("srtt", False, "01c45d02fa5fa5a227ff3f31e3505a98dfaef507de35d44ab8677af1fef56755"),
            ("srtt", True, "d24b4f927fde515c7641772361ad0335ae623d2a74642cc2cef405ae1cea058c"),
            ("sriv", False, "e2e19e7f81aba24704a4c9b20106f5c1006ab84d66031ae5fb347141e206f677"),
            ("sriv", True, "f77fd6008d712e343e51671a2d42823a7f79a30d5f9fb0fe49054299f8f3b873")):
        packfile.write_packfile(game, path, files, condensed=condensed)
        raw = open(path, "rb").read()
        assert hashlib.sha256(raw).hexdigest() == want, (game, condensed)
        if game == "srtt":
            size, = struct.unpack_from("<I", raw, 0x158)
            assert size == len(raw), "v06 file_size must be the whole packfile"


def t_v06_compressed_modes():
    files = [("a.xtbl", b"<root/>"), ("big.bin", b"abc" * 5000), ("c.xtbl", b"<c/>")]
    path = os.path.join(tempfile.mkdtemp(), "x.vpp_pc")
    for condensed in (False, True):
        packfile.write_packfile("srtt", path, files, condensed=condensed, compressed=True)
        pf = packfile.open_packfile(path)
        assert [(e.name, pf.read_entry(e)) for e in pf.files()] == files
        if not condensed:  # each blob starts on a 2048 boundary, where every reader looks for it
            assert all(e.start % 2048 == 0 for e in pf.files())
            assert zlib.decompress(pf.raw[pf.data_offset + 2048:][:pf.entries[1].compressed_size]) == files[1][1]
    # Gibbed's packer never finishes the stream: cut our own closing bytes off
    raw = bytearray(open(path, "rb").read())
    struct.pack_into("<I", raw, 0x168, struct.unpack_from("<I", raw, 0x168)[0] - 6)
    assert vpp06.Vpp06File(bytes(raw[:-6])).get("c.xtbl") == b"<c/>"


def t_crc_keeps_raw_bytes():
    assert crc_volition("ABC") == crc_volition("abc") != crc_volition(b"ABC")


def t_asm_update_reads_v06():
    path = os.path.join(tempfile.mkdtemp(), "c.str2_pc")
    packfile.write_packfile("srtt", path, [("01.casm_pc", b"x" * 32)], condensed=True, compressed=True)
    af = asm_mod.AsmFile.parse(make_asm(0x0B, [("c.str2_pc", 5)]))
    c = af.update_container_sizes(path)
    assert c.packfile_base_offset == 0x1800 and c.primitives[0].cpu_size == 32


def t_installed_loose_file_does_not_become_the_original():
    with forge("sriv") as (run, _root, dirs):
        loose = os.path.join(dirs["sriv"], "weapons.xtbl")
        with open(loose, "w", encoding="utf-8") as fh:
            fh.write(make_xtbl([("SMG", {"Weapon": {"Damage": "999", "Clip_Size": "45"}})]))
        os.makedirs(os.path.join(dirs["sriv"], "backup"))
        with open(os.path.join(dirs["sriv"], "backup", "items.xtbl"), "w") as fh:
            fh.write("<root/>")  # not beside the exe: the game does not load it
        origin = run("asset", "origin", "weapons.xtbl", "--game", "sriv")[1]
        assert origin[0]["kind"] == "loose" and origin[0]["wins"] and not origin[1]["wins"], origin
        assert run("asset", "origin", "items.xtbl", "--game", "sriv")[1][0]["kind"] == "vpp"
        query = ["xtbl", "query", "--file", "weapons.xtbl", "--record", "SMG", "--field", "Weapon/Damage",
                 "--game", "sriv", "--json"]
        rc, out = run(*query)
        assert rc == 0 and out["value"] == "33" and loose in out["warning"], out
        assert run(*query, "--installed")[1]["value"] == "999"
        ws = run("mod", "new", "L", "--game", "sriv", "--json")[1]["workspace"]
        _write_jobs(ws, SMG_50)
        rc, out = run("mod", "patch", "--workspace", ws, "--json")
        assert rc == 0 and out["results"][0]["old"] == "33" and loose in out["warnings"][0], out
        rc, out = run("mod", "build", "--workspace", ws, "--json")
        assert rc == 0 and loose in open(out["install_guide"], encoding="utf-8").read(), out
        assert run("doctor", "--json")[1]["games"]["sriv"]["loose_overrides"] == ["weapons.xtbl"]
        with open(os.path.join(dirs["sriv"], "new.xtbl"), "w") as fh:
            fh.write("<root/>")
        rc, out = run("xtbl", "query", "--file", "new.xtbl", "--record", "x", "--game", "sriv", "--json")
        assert rc == 3 and out["error"]["code"] == "SRF-IDX-002", out


def t_each_package_holds_its_own_table():
    with forge("sriv") as (run, _root, dirs):
        ws = run("mod", "new", "Two", "--game", "sriv", "--json")[1]["workspace"]
        _write_jobs(ws, SMG_50, HAT_X2)
        rc, out = run("mod", "build", "--workspace", ws, "--json")
        assert rc == 0, out
        rel = os.path.join(ws, "release")
        assert sorted(os.listdir(rel)) == ["INSTALL.txt", "items.vpp_pc", "loose", "weapons.vpp_pc"]
        assert list(_packed(os.path.join(rel, "items.vpp_pc"))) == ["items.xtbl"]
        assert list(_packed(os.path.join(rel, "weapons.vpp_pc"))) == ["weapons.xtbl"]
        # the loose tables are what the guides say the game loads
        assert sorted(os.listdir(os.path.join(rel, "loose"))) == ["items.xtbl", "weapons.xtbl"]
        assert "<Price>200</Price>" in open(os.path.join(rel, "loose", "items.xtbl"), encoding="utf-8").read()
        guide = open(os.path.join(rel, "INSTALL.txt"), encoding="utf-8").read()
        assert dirs["sriv"] in guide and "items.xtbl" in guide and "not been tested in the game" in guide
        receipt = json.load(open(out["receipt"], encoding="utf-8"))
        assert set(receipt["output_hashes"]) == {"items.vpp_pc", "weapons.vpp_pc", "loose/items.xtbl", "loose/weapons.xtbl"}
        # a table that leaves the jobs leaves release/ with the next build
        _write_jobs(ws, HAT_X2)
        os.remove(os.path.join(ws, "working", "weapons.xtbl"))
        assert run("mod", "build", "--workspace", ws, "--json")[0] == 0
        assert os.listdir(os.path.join(rel, "loose")) == ["items.xtbl"] and "weapons.vpp_pc" not in os.listdir(rel)


def t_installed_copy_never_becomes_the_base():
    with forge("sriv") as (run, _root, dirs):
        with open(os.path.join(dirs["sriv"], "weapons.xtbl"), "w", encoding="utf-8") as fh:
            fh.write(make_xtbl([("Pump Shotgun", {"Weapon": {"Damage": "85", "Impulse": "777"}}),
                                ("SMG", {"Weapon": {"Damage": "33", "Clip_Size": "45"}})]))
        ws = run("mod", "new", "B", "--game", "sriv", "--json")[1]["workspace"]
        _write_jobs(ws, SMG_50)
        rc, out = run("asset", "extract", "--name", "weapons.xtbl", "--installed", "--workspace", ws, "--game", "sriv", "--json")
        assert rc == 0 and out["path"] == os.path.join(ws, "installed", "weapons.xtbl"), out
        os.makedirs(os.path.join(ws, "extracted"), exist_ok=True)
        with open(out["path"], "rb") as src, open(os.path.join(ws, "extracted", "weapons.xtbl"), "wb") as dst:
            dst.write(src.read())  # what the MCP tool does with dest=<ws>/extracted
        rc, out = run("mod", "build", "--workspace", ws, "--json")
        text = open(out["loose"][0], encoding="utf-8").read()
        assert rc == 0 and "777" not in text and "<Impulse>240</Impulse>" in text and "not included" in out["warnings"][0], out
        # without the game the extracted tables are all there is, and the result says so
        os.environ["SRFORGE_GAME_SRIV"] = os.path.join(ws, "gone")
        rc, out = run("mod", "build", "--workspace", ws, "--json")
        assert rc == 0 and "could not be checked" in out["warnings"][0], out
        assert "could not be checked" in open(out["install_guide"], encoding="utf-8").read()


def _mod(root, name, damage=None):
    os.makedirs(os.path.join(root, name))
    if damage:
        with open(os.path.join(root, name, "weapons.xtbl"), "w", encoding="utf-8") as fh:
            fh.write(make_xtbl([("Pump Shotgun", {"Weapon": {"Damage": "85", "Impulse": "240"}}),
                                ("SMG", {"Weapon": {"Damage": damage, "Clip_Size": "45"}})]))
    return os.path.join(root, name)


def t_merge_folders():
    with forge("sriv") as (run, root, _dirs):
        mod, modb, empty = _mod(root, "Mod", "40"), _mod(root, "ModB", "60"), _mod(root, "Empty")
        spaces = os.path.join(root, "home", "Workspaces")

        def merge(*mods):
            return run("merge", "--game", "sriv", *mods, "--json")
        for order, winner in (((mod, modb), "60"), ((modb, mod), "40")):
            rc, out = merge(*order)
            entry = json.load(open(out["report"], encoding="utf-8"))[0]
            assert rc == 0 and entry["mods"] == [os.path.basename(m) for m in order], entry
            assert out["conflicts"] == 1 and f"<Damage>{winner}</Damage>" in open(out["loose"][0]).read(), out
        before = sorted(os.listdir(spaces))
        rc, out = merge(empty)
        assert rc == 2 and out["error"]["code"] == "SRF-MERGE-005", out
        bad = _mod(root, "Bad", "9")
        good = open(os.path.join(bad, "weapons.xtbl"), encoding="utf-8").read()
        with open(os.path.join(bad, "weapons.xtbl"), "w") as fh:
            fh.write(good[:-9])
        rc, out = merge(mod, bad)
        assert rc == 2 and os.path.join(bad, "weapons.xtbl") in out["error"]["message"], out
        assert sorted(os.listdir(spaces)) == before, "a failed merge left a workspace"
        with open(os.path.join(bad, "weapons.xtbl"), "w") as fh:
            fh.write(good)
        rc, out = merge(empty, bad)
        assert rc == 0 and empty in out["warnings"][0], out


def t_set_replaces_a_whole_value_or_refuses():
    x = xtbl_mod.Xtbl("<root><Table><W><Name><!-- who -->Gun</Name><P><S>1</S></P><D><!-- n -->85<!-- m --></D><E>1<!-- x -->2</E></W></Table></root>")
    old = xtbl_mod.Xtbl(x.tostring())
    before = x.tostring()
    for change in (lambda: x.set_field("Gun", "P", 5), lambda: x.multiply_field("Gun", "P", 2)):
        try:
            change()
            raise AssertionError("a field that holds fields was given a value")
        except ValueError:
            assert x.tostring() == before
    x.multiply_field("Gun", "D", 2)
    x.set_field("Gun", "E", 7)
    assert "<D><!-- n -->170<!-- m --></D><E>7<!-- x --></E>" in x.tostring(), x.tostring()
    assert [(c["field"], c["old"], c["new"]) for c in xtbl_mod.semantic_diff(old, x)] == [("D", "85", "170"), ("E", "12", "7")]
    from srforge.core import merger
    assert [c["field"] for c in merger.diff_table(old, x)["changed"]] == ["D", "E"]
    x.root.find("Table/W/P").text = "5"  # stray text between fields is a change too
    assert ("P", "", "5") in [(c["field"], c["old"], c["new"]) for c in xtbl_mod.semantic_diff(old, x)]
    for value, want in ((1e300, f"{1e300:.0f}"), (0.00001, "0.00001"), (56.25, "56.25")):
        x.set_field("Gun", "D", value)
        assert xtbl_mod.text_of(x.get_field("Gun", "D")) == want, want
    with forge("sriv") as (run, _root, _dirs):
        ws = run("mod", "new", "V", "--game", "sriv", "--json")[1]["workspace"]
        base = {"operation": "multiply", "file": "weapons.xtbl", "record": "SMG", "field": "Weapon/Damage"}
        for change, code in (({"value": {"a": 1}}, "SRF-JOB-001"), ({"value": [2]}, "SRF-JOB-001"),
                             ({"value": True}, "SRF-JOB-001"), ({"value": "lots"}, "SRF-JOB-001"),
                             ({"value": float("nan")}, "SRF-JOB-001"), ({"value": float("inf")}, "SRF-JOB-001"),
                             ({"value": 10 ** 400}, "SRF-JOB-001"),
                             ({"operation": "set", "value": {"a": 1}}, "SRF-JOB-001"),
                             ({"operation": "set", "value": float("nan")}, "SRF-JOB-001"),
                             ({"operation": "set", "field": "Weapon", "value": 5}, "SRF-JOB-006"),
                             ({"value": 1.7e308}, "SRF-JOB-006"),
                             ({"field": "Weapon[", "value": 2}, "SRF-JOB-005"),
                             ({"field": "Weapon[7]", "value": 2}, "SRF-JOB-005"),
                             ({"field": ".//Damage", "value": 2}, "SRF-JOB-005")):
            _write_jobs(ws, {**base, **change})
            rc, out = run("mod", "build", "--workspace", ws, "--json")
            assert (rc, out.get("error", {}).get("code")) == (2, code), (change, out)
        assert not os.listdir(os.path.join(ws, "release"))
        rc, out = run("xtbl", "query", "--file", "weapons.xtbl", "--record", "SMG", "--field", "Weapon[", "--game", "sriv", "--json")
        assert rc == 2 and out["error"]["code"] == "SRF-XTBL-E05", out
        for text in ("[1]", "{", '"x"'):
            with open(os.path.join(ws, "project.json"), "w") as fh:
                fh.write(text)
            rc, out = run("mod", "build", "--workspace", ws, "--json")
            assert rc == 2 and out["error"]["code"] == "SRF-WS-005", out


def t_damaged_packfiles_are_named():
    for game in ("srtt", "sriv"):
        with forge(game) as (run, _root, dirs):
            path = os.path.join(dirs[game], "patch_compressed.vpp_pc")
            query = ["xtbl", "query", "--file", "weapons.xtbl", "--record", "SMG", "--game", game, "--json"]

            def damaged():
                rc, out = run(*query)
                assert rc == 2 and out["error"]["code"] == "SRF-DATA-001" and path in out["error"]["message"], (game, out)
            raw = bytearray(open(path, "rb").read())
            at = packfile.open_packfile(path).data_offset
            raw[at + 4:at + 40] = b"\xff" * 36
            with open(path, "wb") as fh:
                fh.write(raw)
            damaged()
            table = make_xtbl([("SMG", {"Weapon": {"Damage": "33"}})]).encode()
            for condensed, compressed in ((False, False), (True, False), (True, True)):
                packfile.write_packfile(game, path, {"weapons.xtbl": table}, condensed=condensed, compressed=compressed)
                assert run(*query)[0] == 0
                with open(path, "r+b") as fh:
                    fh.truncate(os.path.getsize(path) - 20)
                damaged()
                ws = run("mod", "new", f"T{condensed}{compressed}", "--game", game, "--json")[1]["workspace"]
                assert run("asset", "extract", "--name", "weapons.xtbl", "--workspace", ws, "--game", game, "--json")[0] == 2
                assert not os.listdir(os.path.join(ws, "extracted")), "a cut-off file was written"


def t_named_folder_beats_steam_and_edition_is_shown():
    with forge("sriv") as (run, root, dirs):
        steam = os.path.join(root, "steamlib")
        copy = os.path.join(steam, "steamapps", "common", "Saints Row IV")
        os.makedirs(copy)
        os.environ["STEAM_LIBRARY"] = steam
        det = run("discover", "--json")[1]["games"]["sriv"]
        assert _norm(det["install_path"]) == _norm(dirs["sriv"]) and det["found_by"] == "SRFORGE_GAME_SRIV", det

        def report():
            return run("doctor", "--json")[1]["games"]["sriv"]
        assert report()["edition"] == "unknown" and "not known" in report()["warnings"][0]
        open(os.path.join(dirs["sriv"], "SaintsRowIV.exe"), "w").close()
        assert report()["edition"] == "legacy" and not report()["warnings"]
        open(os.path.join(dirs["sriv"], "sr_hv.exe"), "w").close()
        assert report()["edition"] == "re-elected" and "sriv_legacy" in report()["warnings"][0]

        os.environ["SRFORGE_GAME_SRIV"] = os.path.join(root, "gone")  # wrong folder: say so, do not use Steam's
        rc, out = run("asset", "find", "weapons", "--game", "sriv", "--json")
        assert rc == 3 and out["error"]["code"] == "SRF-GAME-003", out
        assert not report()["found"] and "does not exist" in report()["warnings"][0]
        del os.environ["SRFORGE_GAME_SRIV"]
        det = run("discover", "--json")[1]["games"]["sriv"]
        assert det["source"] == "steam" and _norm(det["install_path"]) == _norm(copy), det


def t_errors_are_one_envelope():
    with forge("sriv") as (run, root, _dirs):
        ws = run("mod", "new", "E", "--game", "sriv", "--json")[1]["workspace"]
        bad = os.path.join(root, "bad.xtbl")
        with open(bad, "w") as fh:
            fh.write("<root><a></root>")
        cases = [
            (3, "SRF-WS-002", ["mod", "patch", "--workspace", os.path.join(root, "nope")]),
            (3, "SRF-WS-002", ["mod", "diff", "--workspace", os.path.join(root, "nope")]),
            (2, "SRF-JOB-008", ["mod", "patch", "--workspace", ws]),
            (2, "SRF-JOB-008", ["mod", "build", "--workspace", ws]),
            (2, "SRF-WS-004", ["mod", "new"]),
            (2, "SRF-WS-004", ["mod", "new", "../outside", "--game", "sriv"]),
            (3, "SRF-GAME-001", ["mod", "new", "NoGame"]),
            (2, "SRF-CLI-002", ["mod", "patch"]),
            (2, "SRF-CLI-002", ["mod", "explode"]),
            (2, "SRF-CLI-002", ["asset", "find", "--game", "sriv"]),
            (3, "SRF-IDX-001", ["asset", "origin", "nope.xtbl", "--game", "sriv"]),
            (2, "SRF-XTBL-E05", ["xtbl", "query", "--file", "weapons.xtbl", "--record", "SMG", "--field", "Damage",
                                 "--game", "sriv"]),
            (2, "SRF-DATA-001", ["xtbl", "query", "--file", bad, "--record", "x"]),
            (4, "SRF-DEP-001", ["xtbl", "query", "--file", bad + "x", "--record", "x"]),
            (2, "SRF-MERGE-004", ["merge", "--game", "sriv", root, os.path.join(root, "nope")]),
        ]
        for rc_want, code, argv in cases:
            rc, out = run(*argv, "--json")
            assert (rc, out["error"]["code"]) == (rc_want, code), (argv, rc, out)
            assert out["error"]["message"] and out["fix"] and out["next"], out
        assert "Weapon/Damage" in run(*cases[11][2], "--json")[1]["fix"]
        assert "SRF-WS-002" in run(*cases[0][2])[1]  # the same error in words without --json

        def patch_code():
            rc, out = run("mod", "patch", "--workspace", ws, "--json")
            return rc, out["error"]["code"]
        jobs = os.path.join(ws, "source", "jobs", "jobs.json")
        for text, code in (("{ not json", "SRF-JOB-007"), ("[1, 2]", "SRF-JOB-001"),
                           ('{"operations": 5}', "SRF-JOB-001"),
                           ('[{"operation": "set", "file": "weapons.xtbl", "record": "SMG", "field": "Weapon/Damage"}]', "SRF-JOB-001"),
                           ('[{"operation": "set", "file": "../weapons.xtbl", "record": "SMG", "field": "a", "value": 1}]', "SRF-JOB-001")):
            with open(jobs, "w") as fh:
                fh.write(text)
            assert patch_code() == (2, code), (text, patch_code())
        _write_jobs(ws, SMG_50)
        assert run("mod", "diff", "--workspace", ws, "--json")[1]["error"]["code"] == "SRF-DIFF-002"


def t_every_named_command_exists():
    """Each `srforge ...` in a hint, the README or the agent guide must parse."""
    import srforge_cli
    repo = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
    names = ("src", "mcp_server", "README.md", "AI-INTEGRATION.md", "START-HERE.bat", "AGENTS.md")
    paths = []
    for n in names:
        full = os.path.join(repo, n)
        paths += [full] if os.path.isfile(full) else [
            os.path.join(r, f) for r, _d, fs in os.walk(full) for f in fs if f.endswith(".py")]
    seen = 0
    verbs = "discover|doctor|capabilities|asset|xtbl|project|mod|merge|deps"
    for path in paths:
        text = re.sub(r"(?m)^!\[.*$", "", open(path, encoding="utf-8").read())  # image captions are prose
        text = re.sub(r"\^\n\s*", "", text)  # START-HERE.bat continues a line with ^
        for m in re.finditer(rf"srforge ((?:{verbs})\b[^`\n]*)", text):
            cmd = re.split(r"  +|[;|](?!\w)|\)|\"\"\"|'\s*(?:,|$)|\"\s*(?:,|\)|$)|\s\.\.\.|\s->|\.$", m[1])[0]
            cmd = re.sub(r"\{[^}]*\}|<[^>]*>", "X", cmd.replace("{args.op}", "extract")).replace("\\|", "|").replace("^|", "|")
            cmd = cmd.replace("--game X", "--game sriv").replace("srtt|sriv", "sriv")
            words = [w.split("|")[0] for w in re.sub(r"[\"']", "", cmd).split()]
            if words[0] == "asset" and len(words) == 2 or "/" in words[1:2]:
                continue
            try:
                srforge_cli.build_parser().parse_args(words)
            except Exception as e:
                raise AssertionError(f"{os.path.basename(path)}: srforge {m[1]!r} -> {words}: {e}")
            seen += 1
    assert seen > 15, seen


def t_table_round_trip_keeps_its_content():
    text = ('<?xml version="1.0" encoding="utf-8"?>\r\n<!-- file comment -->\r\n<root a="Bonnie &amp; Clyde">\r\n'
            '\t<Table>\r\n\t\t<Weapon><!-- inner --><Name>Gun</Name><Clip unit="rounds">6</Clip><T>a &lt; b</T></Weapon>\r\n'
            '\t</Table>\r\n</root>\r\n<!-- end -->\r\n')
    path = os.path.join(tempfile.mkdtemp(), "t.xtbl")
    for encoding in ("utf-8", "utf-8-sig", "windows-1252"):
        source = text.replace("utf-8", encoding.replace("-sig", "")).replace("inner", "inn\u00e9r").encode(encoding)
        with open(path, "wb") as fh:
            fh.write(source)
        x = xtbl_mod.Xtbl.load(path)
        x.save(path)
        assert open(path, "rb").read() == source, encoding
        x.set_field("Gun", "Clip", 9)
        x.save(path)
        assert open(path, "rb").read() == source.replace(b">6<", b">9<"), encoding
    x.set_field("Gun", "Clip", "\x00")
    before = open(path, "rb").read()
    try:
        x.save(path)
        raise AssertionError("invalid XML was written")
    except ValueError:
        assert x.validate() and open(path, "rb").read() == before


def t_version_and_capabilities():
    from srforge import __version__
    cli = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "srforge_cli.py")
    out = subprocess.run([sys.executable, cli, "--version"], capture_output=True, text=True)
    assert out.returncode == 0 and out.stdout.split() == ["srforge", __version__], out
    with forge() as (run, _root, _dirs):
        caps = run("capabilities", "--json")[1]
        assert caps["version"] == __version__ and {"mod", "merge", "capabilities"} <= set(caps["commands"])
        # no command reaches these modules, so no row may call them native
        for g in ("srtt", "sriv"):
            for cap in ("strings.read", "strings.write", "lua.inspect", "asm.update", "str2.write"):
                assert caps["capabilities"][g][cap]["status"] == "library_only", (g, cap)
        assert "library_only" in run("capabilities", "--game", "srtt")[1]
    log = os.path.join(os.path.dirname(cli), "..", "CHANGELOG.md")
    if os.path.isfile(log):  # not part of an install
        assert re.search(r"^## (\S+)", open(log, encoding="utf-8").read(), re.M)[1] == __version__


def t_mcp_documented_order_over_stdio():
    """AI-INTEGRATION.md's workflow through a real server process: patch without an extract step,
    then diff and build, which must leave a package, loose tables and a receipt."""
    from srforge import __version__
    server = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "mcp_server", "server.py")
    with forge("srtt") as (_run, _root, _dirs):
        proc = subprocess.Popen([sys.executable, server], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                text=True, encoding="utf-8")

        def send(obj):
            proc.stdin.write((obj if isinstance(obj, str) else json.dumps(obj)) + "\n")
            proc.stdin.flush()

        def ask(method, **params):
            send({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
            return json.loads(proc.stdout.readline())["result"]

        def call(tool, **args):
            r = ask("tools/call", name=tool, arguments=args)
            return r["isError"], json.loads(r["content"][0]["text"])
        try:
            for asked, want in (("2025-06-18", "2025-06-18"), ("2024-11-05", "2024-11-05"), ("1999-01-01", "2025-11-25")):
                hello = ask("initialize", protocolVersion=asked, capabilities={}, clientInfo={"name": "t", "version": "1"})
                assert hello["protocolVersion"] == want and hello["serverInfo"]["version"] == __version__, hello
            send({"jsonrpc": "2.0", "method": "notifications/initialized"})
            assert len(ask("tools/list")["tools"]) == 13
            assert call("sr_doctor")[1]["games"]["srtt"]["found"]
            assert call("sr_asset_search", game="srtt", pattern="weapons.xtbl")[1]["total_shown"] == 1
            assert call("sr_xtbl_query", game="srtt", file="weapons.xtbl", record="SMG")[0] is False
            ws = call("sr_project_new", name="McpMod", game="srtt")[1]["workspace"]
            assert call("sr_mod_patch", workspace=ws) == (True, {**call("sr_mod_patch", workspace=ws)[1], "error": "SRF-JOB-008"})
            _write_jobs(ws, SMG_50)
            assert call("sr_mod_patch", workspace=ws)[1]["patched"] == 1
            assert call("sr_mod_diff", workspace=ws)[1]["changed_fields"] == 1
            failed, built = call("sr_mod_build", workspace=ws)
            assert not failed and os.path.isfile(built["receipt"]), built
            assert sorted(os.listdir(os.path.join(ws, "release"))) == ["INSTALL.txt", "loose", "weapons.vpp_pc"]
            assert os.path.isfile(os.path.join(ws, "build-receipt.json"))
            assert call("sr_conflicts", workspace_a=ws, workspace_b=ws)[1]["conflicts"] == ["weapons.xtbl"]
            assert call("sr_conflicts", workspace_a=ws, workspace_b=ws + "x")[1]["error"] == "SRF-WS-002"
            for tool, args in (("sr_mod_build", {}), ("sr_mod_build", {"workspace": 5}), ("sr_mod_build", [ws]),
                               ("sr_doctor", "x"), ("sr_nope", {}), (["sr_doctor"], {}),
                               ("sr_asset_search", {"game": "srtt", "pattern": ["w"]}),
                               ("sr_asset_search", {"game": "srtt", "pattern": "w", "limit": "many"}),
                               ("sr_asset_search", {"game": "srtt", "pattern": "w", "limit": True}),
                               ("sr_asset_search", {"game": "srtt", "pattern": "w", "limit": -1}),
                               ("sr_xtbl_query", {"game": "sr2", "file": "w", "record": "r"}),
                               ("sr_xtbl_query", {"game": "srtt", "file": "w", "record": "r", "installed": "yes"})):
                r = ask("tools/call", name=tool, arguments=args)
                assert r["isError"] and json.loads(r["content"][0]["text"])["error"] == "SRF-MCP-001", (tool, args, r)
            proc.stdin.buffer.write(b'{"jsonrpc": "2.0", "id": 1, "method": "p\xffing"}\n')
            proc.stdin.flush()
            assert json.loads(proc.stdout.readline())["error"]["code"] == -32700
            send("[" * 200000)  # deeper than the JSON parser goes
            assert json.loads(proc.stdout.readline())["error"]["code"] == -32700
            send("not json")
            assert json.loads(proc.stdout.readline())["error"]["code"] == -32700
            send('[{"jsonrpc": "2.0", "id": 7, "method": "ping"}, {"jsonrpc": "2.0", "method": "x"}]')
            assert json.loads(proc.stdout.readline()) == [{"jsonrpc": "2.0", "id": 7, "result": {}}]
            send('"a string"')
            assert json.loads(proc.stdout.readline())["error"]["code"] == -32600
            assert ask("ping") == {}
        finally:
            proc.stdin.close()
            proc.stdout.close()
            assert proc.wait(20) == 0


if __name__ == "__main__":
    print("\n== Saints Row Forge test suite ==")
    check("vpp plain round-trip", t_vpp_roundtrip_plain)
    check("vpp condensed+compressed round-trip", t_vpp_roundtrip_condensed_compressed)
    check("str2-style pack", t_vpp_str2_style)
    check("header checksum layout", t_vpp_header_checksum)
    check("garbage vpp rejected", t_vpp_rejects_garbage)
    check("xtbl semantic diff", t_xtbl_diff_semantic)
    check("xtbl duplicate names detected", t_xtbl_duplicate_detection)
    check("xtbl missing record raises", t_xtbl_missing_record_fails)
    check("strings round-trip", t_strings_roundtrip)
    check("asm parse+update (0x0C)", t_asm_parse_0c_and_update)
    check("asm missing container returns None", t_asm_missing_container_is_none)
    check("asm 0x0B parses, size delta sane", t_asm_version_0b_smaller)
    check("patch vpp beats base vpp", t_precedence_patch_wins)
    check("index missing file -> SRF-IDX-001", t_index_missing_file_error)
    check("E2E extract->patch->diff->scope->build", t_e2e_extract_patch_build_diff_receipt)
    check("scope guard rejects collateral damage", t_scope_guard_fails_on_unexpected)
    check("merge union + conflict", t_merge_union_and_conflict)
    check("repeated blocks: edit, diff and merge in place", t_repeated_blocks_are_edited_diffed_and_merged_in_place)
    check("clone and remove without <Records>", t_clone_and_remove_in_a_table_without_records)
    check("malformed job rejected cleanly", t_malformed_job_rejected)
    check("CLI honours SRFORGE_GAME_<KEY> per game", t_cli_env_override_per_game)
    check("every command for both games, v06 and v0A", t_every_command_for_both_games)
    check("packfiles match the reference writers' bytes", t_v06_and_v0a_match_the_reference_writers)
    check("v06 compressed modes and unfinished streams", t_v06_compressed_modes)
    check("CRC keeps raw bytes as they are", t_crc_keeps_raw_bytes)
    check("asm update reads a v06 str2", t_asm_update_reads_v06)
    check("an installed loose file is not the original", t_installed_loose_file_does_not_become_the_original)
    check("each package holds its own table; loose files staged", t_each_package_holds_its_own_table)
    check("an extracted installed copy never becomes the base", t_installed_copy_never_becomes_the_base)
    check("merge folders: order, no tables, clean retry", t_merge_folders)
    check("set replaces a whole value or refuses", t_set_replaces_a_whole_value_or_refuses)
    check("damaged packfiles are named, never extracted", t_damaged_packfiles_are_named)
    check("named folder beats Steam; edition shown", t_named_folder_beats_steam_and_edition_is_shown)
    check("errors are one envelope with an exit code", t_errors_are_one_envelope)
    check("every command a text names exists", t_every_named_command_exists)
    check("table round trip keeps its content", t_table_round_trip_keeps_its_content)
    check("--version and capabilities", t_version_and_capabilities)
    check("MCP: documented order over stdio", t_mcp_documented_order_over_stdio)

    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    sys.exit(1 if FAIL else 0)
