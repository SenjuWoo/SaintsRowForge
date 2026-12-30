"""XTBL engine: parse / query / patch / diff, keeping the content an edit does not name.

Saints Row XTBLs are XML in which a record's identity is its <Name> child and
comments document the fields. The tree keeps comments, attributes and
whitespace; the text around the root element (declaration, file comments) is
kept as it is, because ElementTree drops it. Not kept: the form of empty elements
and quotes, CDATA sections, a DOCTYPE, and mixed line endings.
"""
import math
import re
import xml.etree.ElementTree as ET

_MISC = r"(?:\s|<!--.*?-->|<\?.*?\?>)*"
_PROLOG = re.compile(_MISC, re.S)


class Xtbl:
    def __init__(self, text=None):
        self.prolog = ""
        self.epilog = "\n"
        self.encoding = "utf-8"
        self.newline = "\n"
        self.root = None
        if text is not None:
            self.parse(text)

    def parse(self, text: str):
        text = text.removeprefix("\ufeff")
        self.prolog = _PROLOG.match(text).group()
        parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True, insert_pis=True))
        self.root = ET.fromstring(text, parser=parser)
        after = re.search(rf"</{re.escape(self.root.tag)}\s*>({_MISC})\Z", text, re.S)
        self.epilog = after.group(1) if after else "\n"
        return self

    @classmethod
    def load(cls, path):
        """Read with the encoding the file declares; save() writes it back the same way."""
        with open(path, "rb") as f:
            raw = f.read()
        declared = re.match(rb"(?:\xef\xbb\xbf)?\s*<\?xml[^>]*?encoding=[\"']([\w.-]+)[\"']", raw)
        encoding = declared.group(1).decode("ascii") if declared else "utf-8"
        if raw.startswith(b"\xef\xbb\xbf"):
            encoding = "utf-8-sig"
        elif raw.startswith((b"\xff\xfe", b"\xfe\xff")):
            encoding = "utf-16"
        try:
            text = raw.decode(encoding)
        except LookupError:
            raise ValueError(f"{path}: unknown text encoding {encoding!r}")
        try:
            x = cls(text.replace("\r\n", "\n"))
        except ET.ParseError as e:
            raise ValueError(f"{path} is not valid XML: {e}")
        x.encoding = encoding
        x.newline = "\r\n" if "\r\n" in text else "\n"
        return x

    def tostring(self) -> str:
        return self.prolog + ET.tostring(self.root, encoding="unicode") + self.epilog

    def save(self, path):
        """Write the table, but only if what is written reads back as the same table."""
        text = self.tostring()
        try:
            same = _shape(Xtbl(text).root) == _shape(self.root)
        except ET.ParseError as e:
            raise ValueError(f"the edited table is not valid XML ({e}); nothing was written")
        if not same:
            raise ValueError("the edited table does not read back as it was written; nothing was written")
        data = text.replace("\n", self.newline).encode(self.encoding)
        with open(path, "wb") as f:
            f.write(data)

    def records(self):
        """Record elements. Real XTBLs use two layouts:
        - root/Records/<Record>   (customization_items etc.)
        - root/Table/<ItemType>   (weapons.xtbl: Table/Weapon, templates
                                   live in sibling TableTemplates - excluded)
        """
        recs = self.root.find("Records")
        if recs is None:
            recs = self.root.find("Table")
        if recs is None:
            return []
        return [c for c in recs if isinstance(c.tag, str)]

    def find_record(self, name: str):
        low = name.lower()
        for r in self.records():
            n = r.find("Name")
            if n is not None and text_of(n).strip().lower() == low:
                return r
        return None

    def get_field(self, record_name: str, field_path: str):
        """field_path like 'Damage', 'Physics/Ragdoll_Impulse' or 'Projectile_Info[1]/Speed'
        (the second of two repeated blocks; without a number it is the first)."""
        r = self.find_record(record_name)
        if r is None:
            raise KeyError(f"record {record_name!r} not found")
        el = r
        for part in field_path.split("/"):
            # compared by name, not ElementTree's find(): a field is not an XPath expression
            numbered = re.fullmatch(r"(.+)\[(\d+)\]", part)
            tag, nth = (numbered[1], int(numbered[2])) if numbered else (part, 0)
            same = [c for c in el if c.tag == tag]
            if nth >= len(same):
                raise KeyError(f"field {field_path!r} not found in {record_name!r}")
            el = same[nth]
        return el

    def set_field(self, record_name: str, field_path: str, value):
        el = self.get_field(record_name, field_path)
        inner = [c.tag for c in el if isinstance(c.tag, str)]
        if inner:
            raise ValueError(f"field {field_path!r} holds other fields ({', '.join(inner[:5])}), not a value; "
                             f"name one of them, such as {field_path}/{inner[0]}")
        _set_text(el, _fmt_value(text_of(el), value))

    def multiply_field(self, record_name: str, field_path: str, factor: float):
        self.set_field(record_name, field_path, _to_number(text_of(self.get_field(record_name, field_path))) * factor)

    def add_field(self, record_name: str, field_path: str, amount: float):
        self.set_field(record_name, field_path, _to_number(text_of(self.get_field(record_name, field_path))) + amount)

    def _container(self, record):
        """The element that holds `record`: <Records> in some tables, <Table> in others (weapons.xtbl)."""
        for parent in self.root.iter():
            if any(child is record for child in parent):
                return parent
        raise KeyError("the record is not in this table")

    def clone_record(self, source_name: str, new_name: str) -> bool:
        src = self.find_record(source_name)
        if src is None:
            raise KeyError(source_name)
        if self.find_record(new_name) is not None:
            return False
        import copy
        dup = copy.deepcopy(src)
        name_el = dup.find("Name")
        if name_el is not None:
            _set_text(name_el, new_name)
        box = self._container(src)
        box.insert(list(box).index(src) + 1, dup)
        return True

    def remove_record(self, name: str) -> bool:
        r = self.find_record(name)
        if r is None:
            return False
        self._container(r).remove(r)
        return True

    def validate(self):
        problems = []
        names = []
        for r in self.records():
            n = r.find("Name")
            names.append(text_of(n).strip() if n is not None else None)
        seen = {}
        for i, nm in enumerate(names):
            if nm is None:
                problems.append({"code": "SRF-XTBL-E01", "message": f"record #{i} has no <Name>"})
                continue
            key = nm.lower()
            if key in seen:
                problems.append({"code": "SRF-XTBL-E02",
                                 "message": f"duplicate record Name {nm!r} (rows {seen[key]} and {i})"})
            else:
                seen[key] = i
        try:
            Xtbl(self.tostring())
        except (ET.ParseError, ValueError, TypeError) as e:
            problems.append({"code": "SRF-XTBL-E03", "message": f"the table does not read back: {e}"})
        return problems


# ---------- semantic diff ----------

def semantic_diff(a: "Xtbl", b: "Xtbl"):
    changes = []
    ra = {(_name(r) or f"#row{i}").lower(): r for i, r in enumerate(a.records())}
    rb = {(_name(r) or f"#row{i}").lower(): r for i, r in enumerate(b.records())}
    for k, r in rb.items():
        if k not in ra:
            changes.append({"type": "record_added", "record": k})
            continue
        _diff_elem(ra[k], rb[k], k, "", changes)
    for k in ra:
        if k not in rb:
            changes.append({"type": "record_removed", "record": k})
    return changes


def _diff_elem(ea, eb, rec, path, out):
    """Children are paired by tag, and a repeated tag by position: the second <Projectile_Info>
    of a weapon is Projectile_Info[1]."""
    ca, cb = _slots(ea), _slots(eb)
    repeated = {tag for tag, i in [*ca, *cb] if i}
    for (tag, i), bel in cb.items():
        p = (f"{path}/" if path else "") + tag + (f"[{i}]" if tag in repeated else "")
        ael = ca.get((tag, i))
        if ael is None:
            out.append({"type": "field_added", "record": rec, "field": p,
                        "new": text_of(bel)})
            continue
        at, bt = text_of(ael), text_of(bel)
        if any(isinstance(c.tag, str) for c in [*ael, *bel]):
            _diff_elem(ael, bel, rec, p, out)
            at, bt = at.strip(), bt.strip()  # between fields only stray text counts, not indentation
        if at != bt:
            out.append({"type": "field_changed", "record": rec, "field": p,
                        "old": at, "new": bt})
    for (tag, i), ael in ca.items():
        if (tag, i) not in cb:
            p = (f"{path}/" if path else "") + tag + (f"[{i}]" if tag in repeated else "")
            out.append({"type": "field_removed", "record": rec, "field": p,
                        "old": text_of(ael)})


def _slots(e) -> dict:
    seen, out = {}, {}
    for c in e:
        if isinstance(c.tag, str):
            i = seen.get(c.tag, 0)
            seen[c.tag] = i + 1
            out[(c.tag, i)] = c
    return out


# ---------- helpers ----------

def _name(r):
    n = r.find("Name")
    return text_of(n).strip() if n is not None else None


def text_of(e):
    """An element's own text. ElementTree keeps what follows a comment in the comment's tail,
    so <D><!-- n -->85</D> has no .text."""
    return (e.text or "") + "".join(c.tail or "" for c in e)


def _set_text(e, new):
    """Replace the whole value, comments kept: it goes where the old one stood."""
    holders = [(e, "text")] + [(c, "tail") for c in e]
    old = next((h for h in holders if (getattr(*h) or "").strip()), holders[0])
    for h in holders:
        if h is old or (getattr(*h) or "").strip():
            setattr(*h, new if h is old else None)


_NUM_RE = re.compile(r"^-?\d+(\.\d+)?$")

def _to_number(text):
    t = (text or "").strip()
    if not _NUM_RE.match(t):
        raise ValueError(f"value {text!r} is not numeric")
    f = float(t)
    return int(f) if f.is_integer() and "." not in t else f


def _fmt_value(old_text, new_value):
    """Keep float formatting sane: avoid 106.25000000000001-style artifacts."""
    if isinstance(new_value, float):
        if not math.isfinite(new_value):
            raise ValueError(f"the result is not a finite number ({new_value})")
        if old_text and "." not in old_text and new_value.is_integer():
            return str(int(new_value))
        return f"{new_value:.6f}".rstrip("0").rstrip(".")
    return str(new_value)


def _shape(e):
    return (e.tag, e.attrib, e.text or "", [(_shape(c), c.tail or "") for c in e])


if __name__ == "__main__":
    sample = """<?xml version="1.0"?>
<root><!-- top comment -->
<Table_Name>Weapons</Table_Name>
	<Records>
		<Record><!-- dmg -->
			<Name>Pump Shotgun</Name>
			<Weapon>
				<Damage>85</Damage>
				<Impulse>240</Impulse>
				<Flags />
			</Weapon>
		</Record>
	</Records>
</root>"""
    x = Xtbl(sample)
    x.multiply_field("Pump Shotgun", "Weapon/Damage", 1.25)
    x.set_field("Pump Shotgun", "Weapon/Impulse", 420)
    out = x.tostring()
    assert out.startswith('<?xml version="1.0"?>') and "<!-- dmg -->" in out and "<!-- top comment -->" in out
    y = Xtbl(out)
    d = semantic_diff(Xtbl(sample), y)
    kinds = {(c["type"], c["record"]) for c in d}
    assert ("field_changed", "pump shotgun") in kinds, d
    assert len([c for c in d if c["type"] == "field_changed"]) == 2, d
    probs = y.validate()
    assert not probs, probs
    print("xtbl round-trip + semantic diff OK")
