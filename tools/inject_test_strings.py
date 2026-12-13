"""Emulator-only test image: put logical-order Arabic UTF-8 in the English
column of a 2.5.0.14 main that renders Arabic itself (e.g. a user build), so
the first screens send real Arabic through its text, shaping and glyph code.
Never for a device: it replaces English UI text."""
import argparse
import hashlib
import json
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import iar_init  # noqa: E402
from versions import VERSIONS  # noqa: E402

MAIN_BASE = 0x438000
STRESS = {  # dashboard lines on the first emulator screen
    "ID_DASHBOARD_NEWS_NO_AVAILABLE_NEWS_1": "مَرْحَبًا بِكُمْ — Even G2 ٢٠٢٦ (اختبار) 123",
    "ID_DASHBOARD_NEWS_NO_AVAILABLE_NEWS_2": "لا إله؛ لأنّ آمنة سألت: «هل المؤتمر شيءٌ مهم؟» نعم، بالتأكيد! ـــ ئ ؤ ة ى 3.14%",
}


def string_at(img, address):
    o = address - MAIN_BASE
    return img[o:img.index(b"\0", o)].decode()


def main():
    a = argparse.ArgumentParser()
    a.add_argument("main", type=Path)
    a.add_argument("out", type=Path)
    a.add_argument("--stress", action="store_true", help="use stress strings on the dashboard lines")
    a.add_argument("--guard", action="store_true",
                   help="also add our NULL-descriptor glyph guard (emulator diagnosis: the external "
                        "resource fonts are not loaded in the emulator)")
    args = a.parse_args()
    lang = VERSIONS["2.5.0.14"]["language"]
    img = bytearray(args.main.read_bytes())
    table, end = lang["init_table"]
    rec_addr, src, packed_len, dst = next(r for r in iar_init.records(bytes(img), table, end, lang["decompressor"])
                                          if r[3] == lang["ram_base"])
    ram = bytearray(iar_init.decompress(bytes(img[src - MAIN_BASE:src - MAIN_BASE + packed_len])))
    base, n = lang["ram_base"], lang["strings"]
    ids = [string_at(img, struct.unpack_from("<I", ram, lang["id_table"] - base + 4 * i)[0]) for i in range(n)]
    tr = json.loads((ROOT / "arabic/translations.json").read_text())
    if args.stress:
        tr.update(STRESS)

    def align(k):
        img.extend(bytes((-len(img)) % k))
        return MAIN_BASE + len(img)

    count = 0
    for i, key in enumerate(ids):
        text = tr.get(key, "@keep")
        if text == "@keep":
            continue
        text = text.removeprefix("@visual:")
        address = align(1)
        img.extend(text.encode() + b"\0")
        struct.pack_into("<I", ram, lang["string_table"] - base + 4 * i, address)  # English column
        count += 1
    if args.guard:
        sys.path.insert(0, str(ROOT))
        from build_arabic_language import thumb_bw
        g = VERSIONS["2.5.0.14"]["glyph_dsc_guard"]
        for at, want in ((g["at"], g["expect"]), (g["resume"], g["resume_expect"]), (g["not_found"], g["not_found_expect"])):
            assert img[at - MAIN_BASE:at - MAIN_BASE + 4].hex() == want, hex(at)
        tramp = align(4)
        img.extend(bytes.fromhex(g["expect"]) + struct.pack("<H", 0xB10F)
                   + thumb_bw(tramp + 6, g["resume"]) + thumb_bw(tramp + 10, g["not_found"]))
        img[g["at"] - MAIN_BASE:g["at"] - MAIN_BASE + 4] = thumb_bw(g["at"], tramp)
    packed = iar_init.compress(bytes(ram))
    assert iar_init.decompress(packed) == bytes(ram)
    packed_address = align(4)
    img.extend(packed)
    align(4)
    struct.pack_into("<iI", img, rec_addr + 4 - MAIN_BASE, packed_address - (rec_addr + 4), len(packed) * 2)
    end_address = MAIN_BASE + len(img)
    assert end_address <= 0x7FE000, hex(end_address)
    args.out.write_bytes(img)
    print("TEST IMAGE", json.dumps({"arabic_strings": count, "end": hex(end_address),
                                    "sha256": hashlib.sha256(img).hexdigest(), "stress": args.stress, "guard": args.guard}))


if __name__ == "__main__":
    main()
