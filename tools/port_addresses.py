"""Re-derive every 2.5.0.14 address in versions.py from the official 2.4.0.24 and 2.5.0.14 mains.

Methods (each result must be unique, otherwise it is reported as unresolved):
  code     relocation-tolerant byte pattern of the 2.4 function (branches and
           PC-relative literal offsets wildcarded)
  callers  majority vote of BL targets at ported 2.4 call sites
  table    function pointer at the same slot of a matched pointer table
  literal  majority vote of RAM literals loaded at ported 2.4 code sites
  vector   main reset vector
  font     unchanged glyph record table, then the descriptor pointing at it

Usage: python3 tools/port_addresses.py OLD_MAIN NEW_MAIN [--check]
"""
import argparse
import collections
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from versions import MAIN_BASE, VERSIONS  # noqa: E402

BASE = MAIN_BASE


def pattern(img, off, n):
    out, i = [], 0
    while i < n:
        hw = struct.unpack_from("<H", img, off + i)[0]
        if hw >> 11 in (0x1D, 0x1E, 0x1F):
            hw2 = struct.unpack_from("<H", img, off + i + 2)[0]
            if hw >> 11 == 0x1E and hw2 & 0x8000:
                out.append(b"...."); i += 4; continue
            if hw & 0xFF7F == 0xF85F:
                out.append(re.escape(img[off + i:off + i + 2]) + b".."); i += 4; continue
            out.append(re.escape(img[off + i:off + i + 4])); i += 4; continue
        if hw >> 11 == 0x09:
            out.append(b"." + re.escape(img[off + i + 1:off + i + 2])); i += 2; continue
        if hw >> 12 == 0xD or hw >> 11 == 0x1C:
            out.append(b".."); i += 2; continue
        out.append(re.escape(img[off + i:off + i + 2])); i += 2
    return re.compile(b"".join(out), re.S)


def unique(old, new, off, size):
    hits = [m.start() for m in pattern(old, off, size).finditer(new) if m.start() % 2 == 0]
    return hits[0] if len(hits) == 1 else None


def by_code(old, new, addr):
    off = (addr & ~1) - BASE
    for size in (48, 64, 96):
        hit = unique(old, new, off, size)
        if hit is not None:
            return hit + BASE + (addr & 1)
    return None


def bl_target(img, off):
    h1, h2 = struct.unpack_from("<HH", img, off)
    if h1 >> 11 != 0x1E or h2 & 0xD000 != 0xD000:
        return None
    s = (h1 >> 10) & 1
    i1, i2 = 1 - (((h2 >> 13) & 1) ^ s), 1 - (((h2 >> 11) & 1) ^ s)
    value = (s << 24) | (i1 << 23) | (i2 << 22) | ((h1 & 0x3FF) << 12) | ((h2 & 0x7FF) << 1)
    return off + BASE + 4 + (value - (1 << 25) if s else value)


def by_callers(old, new, addr):
    votes = collections.Counter()
    for off in range(0, len(old) - 4, 2):
        if old[off + 1] & 0xF8 == 0xF0 and bl_target(old, off) == addr & ~1:
            hit = unique(old, new, off - 24, 52)
            if hit is not None and bl_target(new, hit + 24):
                votes[bl_target(new, hit + 24)] += 1
    return votes.most_common(1)[0][0] if votes else None


def by_table(old, new, addr):
    value = struct.pack("<I", addr | 1)
    refs = [m.start() for m in re.finditer(re.escape(value), old) if m.start() % 4 == 0]
    if len(refs) != 1:
        return None
    ref = refs[0]
    # Match the table slot by its neighbours' shape: small integers equal, pointers wildcarded.
    parts = []
    for k in range(-6, 7):
        word = struct.unpack_from("<I", old, ref + 4 * k)[0]
        parts.append(b"...." if k == 0 or word > 0xFFFF else re.escape(struct.pack("<I", word)))
    hits = [m.start() + 24 for m in re.finditer(b"".join(parts), new, re.S) if m.start() % 4 == 0]
    hits = [h for h in hits if BASE <= struct.unpack_from("<I", new, h)[0] < BASE + len(new)]
    return struct.unpack_from("<I", new, hits[0])[0] & ~1 if len(hits) == 1 else None


def literal_sites(img, value):
    packed = struct.pack("<I", value)
    for lit in (m.start() for m in re.finditer(re.escape(packed), img) if m.start() % 4 == 0):
        for p in range(max(0, lit - 1024), lit, 2):
            hw = struct.unpack_from("<H", img, p)[0]
            if hw >> 11 == 9 and ((p + 4) & ~3) + (hw & 0xFF) * 4 == lit:
                yield p
            elif hw == 0xF8DF and ((p + 4) & ~3) + (struct.unpack_from("<H", img, p + 2)[0] & 0xFFF) == lit:
                yield p


def by_literal(old, new, value):
    votes = collections.Counter()
    for site in list(literal_sites(old, value))[:40]:
        for pre in (16, 24, 32):
            hit = unique(old, new, site - pre, 2 * pre)
            if hit is not None:
                break
        if hit is None:
            continue
        q = hit + pre
        hw = struct.unpack_from("<H", new, q)[0]
        lit = ((q + 4) & ~3) + ((hw & 0xFF) * 4 if hw >> 11 == 9 else struct.unpack_from("<H", new, q + 2)[0] & 0xFFF)
        votes[struct.unpack_from("<I", new, lit)[0]] += 1
    if not votes:
        return None
    (best, count), *rest = votes.most_common(2) + [(None, 0)]
    # At least two independent sites, and the winner must dominate any rival value.
    return best if count >= 2 and count > 2 * rest[0][1] else None


def font_descriptor(old, new, old_desc):
    bitmap, records, *_ = struct.unpack_from("<4I2H", old, old_desc - BASE)
    table = old[records - BASE:records - BASE + 103 * 16]
    if new.count(table) != 1:
        return None
    new_records = new.find(table) + BASE
    hits = [o for o in range(0, len(new) - 20, 4) if struct.unpack_from("<I", new, o + 4)[0] == new_records]
    return hits[0] + BASE if len(hits) == 1 else None


def port(old, new, old_spec):
    e = old_spec["emulator"]
    result = {
        "main_reset": struct.unpack_from("<I", new, 4)[0] & ~1,
        "ui_dispatch": by_code(old, new, e["ui_dispatch"]),
        "app1_callback": by_table(old, new, e["app1_callback"]),
        "renderer_entry": by_code(old, new, e["renderer_entry"]),
        "connection_poll": by_callers(old, new, e["connection_poll"]),
        "connection_gate_fn": by_code(old, new, e["connection_gate_fn"]),
        "connection_gate_ram": by_literal(old, new, e["connection_gate_ram"]),
        "screen_complete": by_code(old, new, e["screen_complete"]),
        "ram_globals": [by_literal(old, new, v) for v in e["ram_globals"]],
        "trim_cache_ram": by_literal(old, new, e["trim_cache_ram"]),
    }
    return result, font_descriptor(old, new, old_spec["font_desc"])


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("old", type=Path)
    parser.add_argument("new", type=Path)
    parser.add_argument("--from-version", default="2.4.0.24")
    parser.add_argument("--to-version", default="2.5.0.14")
    parser.add_argument("--check", action="store_true", help="fail unless versions.py agrees")
    args = parser.parse_args()
    old, new = args.old.read_bytes(), args.new.read_bytes()
    emulator, font = port(old, new, VERSIONS[args.from_version])
    target = VERSIONS[args.to_version]
    bad = 0
    for key, value in list(emulator.items()) + [("font_desc", font)]:
        recorded = target["font_desc"] if key == "font_desc" else target["emulator"][key]
        fmt = (lambda v: [hex(x) if x else None for x in v]) if isinstance(value, list) else (lambda v: hex(v) if v else None)
        ok = value == recorded
        bad += not ok
        print(f"{'ok ' if ok else 'BAD'} {key:20} derived {fmt(value)}  recorded {fmt(recorded)}")
    if args.check and bad:
        sys.exit(1)


if __name__ == "__main__":
    main()
