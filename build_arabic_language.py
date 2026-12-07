"""Turn the Italian UI language of an official G2 main image into Arabic.

    python3 build_arabic_language.py main.bin NotoSansArabic-Regular.ttf main-ar.bin \
        [--layout-lib /tmp/layout.so] [--report report.json] [--preview preview.png]

How it works (all data is appended after the end of main; no stock code changes):

1. The firmware keeps one table of 270 string pointers per language in its
   IAR-compressed RAM image. That image is decompressed (iar_init.py), the
   Italian column is pointed at new Arabic strings, and it is recompressed.
2. Arabic text is shaped and put in visual order at build time by the same
   engine that runs on the glasses (arabic/layout.c): joining forms, lam-alef,
   harakat, digits, punctuation, mirrored brackets and mixed Latin.
3. Each shaped Arabic glyph (a letter form together with its harakat) becomes
   one private-use code point U+E500+n with a 4-bit bitmap added to the stock
   UI font that every UI font falls back to. Latin, digits and printf
   placeholders stay ordinary text so the firmware fills them in as before.
"""
import argparse
import ctypes
import hashlib
import json
import struct
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, features

import iar_init
from versions import FONT, LATEST, MAIN_BASE, VERSIONS

ROOT = Path(__file__).resolve().parent
RECORD = struct.Struct("<IHHHHhh")
CMAP = struct.Struct("<IHHIIHBx")
DESCRIPTOR = struct.Struct("<4I2H")
STOCK_GLYPHS = 103
PUA_BASE = 0xE500
FONT_SIZE = 17
MAX_LINE_PX = 340
LANGUAGE = "it"
PLACEHOLDERS = {"%s": "Q", "%d": "Z"}


def arabic_unit(cp):
    return (0x600 <= cp <= 0x6FF) or (0xFB50 <= cp <= 0xFDFF) or (0xFE70 <= cp <= 0xFEFF)


def is_mark(cp):
    return 0x64B <= cp <= 0x652


class Shaper:
    """Calls arabic/layout.c, the engine that also runs on the glasses."""

    def __init__(self, lib=None):
        if lib is None:
            self._tmp = tempfile.TemporaryDirectory()
            lib = Path(self._tmp.name) / "layout.so"
            subprocess.run(["cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-shared", "-fPIC",
                            str(ROOT / "arabic/layout.c"), "-o", str(lib)], check=True)
        self.fn = ctypes.CDLL(str(lib)).arabic_layout
        self.fn.argtypes = [ctypes.c_char_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint]

    def visual(self, line):
        data = line.encode()
        out = (ctypes.c_uint16 * 128)()
        n = self.fn(data, len(data), out, 128)
        if n < 0:
            raise ValueError(f"layout rejected {line!r} ({n})")
        return list(out[:n])


def units(codes):
    """Group visual code units into ('a', base, marks) Arabic glyphs and ('t', char) text."""
    result = []
    for cp in codes:
        if is_mark(cp):
            if not result or result[-1][0] != "a":
                raise ValueError("mark without base")
            kind, base, marks = result[-1]
            result[-1] = (kind, base, marks + (cp,))
        elif arabic_unit(cp):
            result.append(("a", cp, ()))
        else:
            result.append(("t", chr(cp)))
    return result


class Builder:
    def __init__(self, font_path, shaper):
        self.font = ImageFont.truetype(str(font_path), FONT_SIZE, layout_engine=ImageFont.Layout.RAQM)
        self.latin = ImageFont.load_default(FONT_SIZE)
        self.shaper = shaper
        self.glyphs = {}

    def advance(self, unit):
        if unit[0] == "a":
            return self.font.getlength(chr(unit[1]), direction="rtl")
        if unit[0] == "p":
            return self.latin.getlength("888")
        return self.latin.getlength(unit[1])

    def code(self, unit):
        key = (unit[1], unit[2])
        if key not in self.glyphs:
            self.glyphs[key] = None
        return key

    def shape_line(self, line):
        """Shape one logical line. printf placeholders travel as single Latin letters
        so they stay atomic and in their original order."""
        has_placeholder = any(token in line for token in PLACEHOLDERS)
        if has_placeholder:
            for token, sentinel in PLACEHOLDERS.items():
                if sentinel in line.replace(token, ""):
                    raise ValueError(f"sentinel {sentinel!r} used in {line!r}")
                line = line.replace(token, sentinel)
        result = units(self.shaper.visual(line))
        if not has_placeholder:
            return result
        sentinels = set(PLACEHOLDERS.values())
        return [("p", u[1]) if u[0] == "t" and u[1] in sentinels else u for u in result]

    def wrap(self, line):
        """Split a long logical line at spaces so LVGL never wraps visual-order text."""
        words, lines, current = line.split(" "), [], ""
        for word in words:
            trial = (current + " " + word).strip()
            if current and sum(self.advance(u) for u in self.shape_line(trial)) > MAX_LINE_PX:
                lines.append(current)
                current = word
            else:
                current = trial
        return lines + [current]

    def render(self, text, keep_order=False):
        """Return a list of visual lines, each a list of units."""
        if keep_order:
            out = []
            for part in text.split(" "):
                out += self.shape_line(part) if part else []
                out.append(("t", " "))
            return [out[:-1]]
        lines = []
        for logical in text.split("\n"):
            for piece in self.wrap(logical):
                lines.append(self.shape_line(piece))
        return lines

    def encode(self, lines, codes):
        parts = []
        for line in lines:
            s = ""
            for u in line:
                if u[0] == "a":
                    s += chr(codes[(u[1], u[2])])
                elif u[0] == "p":
                    s += {v: k for k, v in PLACEHOLDERS.items()}[u[1]]
                else:
                    s += u[1]
            parts.append(s)
        return "\n".join(parts).encode()

    def raster(self, base, marks):
        text = chr(base) + "".join(map(chr, marks))
        left, top, right, bottom = self.font.getbbox(text, anchor="ls", direction="rtl")
        width, height = max(1, right - left) | 1, max(1, bottom - top)
        image = Image.new("L", (width, height))
        ImageDraw.Draw(image).text((-left, -top), text, font=self.font, anchor="ls", direction="rtl", fill=255)
        packed = bytearray()
        for y in range(height):
            for x in range(0, width, 2):
                hi = round(image.getpixel((x, y)) / 17)
                lo = round(image.getpixel((x + 1, y)) / 17) if x + 1 < width else 0
                packed.append(hi * 16 + lo)
        adv = round(self.font.getlength(chr(base), direction="rtl") * 16)
        return bytes(packed), (adv, 0, width, height, left, -bottom)


def string_at(img, address):
    o = address - MAIN_BASE
    return img[o:img.index(b"\0", o)].decode()


def build(stock, font_path, translations, version=LATEST, shaper=None, language=LANGUAGE):
    spec = VERSIONS[version]
    lang = spec["language"]
    if hashlib.sha256(stock).hexdigest() != spec["main_sha256"]:
        raise ValueError(f"main is not the official {version} image")
    if hashlib.sha256(font_path.read_bytes()).hexdigest() != FONT["sha256"]:
        raise ValueError("unexpected font file; run fetch_firmware.py")
    if not features.check_feature("raqm"):
        raise ValueError("Pillow was built without RAQM")

    # 1. RAM image with the language tables.
    table, end = lang["init_table"]
    record = next(r for r in iar_init.records(stock, table, end, lang["decompressor"]) if r[3] == lang["ram_base"])
    rec_addr, src, packed_len, _ = record
    ram = bytearray(iar_init.decompress(stock[src - MAIN_BASE:src - MAIN_BASE + packed_len]))
    base, n = lang["ram_base"], lang["strings"]
    column = lang["order"].index(language)

    def table_word(index, col):
        return lang["string_table"] + 4 * (col * n + index) - base

    ids = [string_at(stock, struct.unpack_from("<I", ram, lang["id_table"] - base + 4 * i)[0]) for i in range(n)]
    missing = [i for i in ids if i not in translations]
    extra = [k for k in translations if not k.startswith("_") and k not in ids]
    if missing or extra:
        raise ValueError(f"translations do not match the firmware: missing {missing}, unknown {extra}")

    # 2. Shape every string.
    builder = Builder(font_path, shaper or Shaper())
    shaped = {}
    for i, key in enumerate(ids):
        text = translations[key]
        if text == "@keep":
            continue
        keep = text.startswith("@visual:")
        lines = builder.render(text[len("@visual:"):] if keep else text, keep_order=keep)
        for line in lines:
            for u in line:
                if u[0] == "a":
                    builder.code(u)
        shaped[i] = lines
    codes = {key: PUA_BASE + k for k, key in enumerate(sorted(builder.glyphs))}

    # 3. Append glyphs, font tables, strings and the recompressed RAM image.
    image = bytearray(stock)
    desc = spec["font_desc"] - MAIN_BASE
    bitmap, records, maps, kern, scale, flags = DESCRIPTOR.unpack_from(stock, desc)
    if flags & 511 != 4 or kern:
        raise ValueError("unexpected stock font descriptor")

    def align(k=4):
        image.extend(bytes((-len(image)) % k))
        return MAIN_BASE + len(image)

    rows = [RECORD.unpack_from(stock, records - MAIN_BASE + g * RECORD.size) for g in range(STOCK_GLYPHS)]
    for key in sorted(builder.glyphs):
        pixels, metrics = builder.raster(*key)
        rows.append((align(1) - bitmap, *metrics))
        image.extend(pixels)
    record_address = align()
    image.extend(b"".join(RECORD.pack(*r) for r in rows))
    cmaps = [CMAP.unpack_from(stock, maps - MAIN_BASE + i * CMAP.size) for i in range(4)]
    cmaps.append((PUA_BASE, len(codes), STOCK_GLYPHS, 0, 0, 0, 2))
    map_address = align()
    image.extend(b"".join(CMAP.pack(*c) for c in sorted(cmaps)))

    english = lang["order"].index("en")
    strings = {}
    for i, key in enumerate(ids):
        if i in shaped:
            address = align(1)
            strings[key] = builder.encode(shaped[i], codes).decode()
            image.extend(builder.encode(shaped[i], codes) + b"\0")
        else:
            address = struct.unpack_from("<I", ram, table_word(i, english))[0]
            strings[key] = string_at(stock, address)
        struct.pack_into("<I", ram, table_word(i, column), address)

    packed = iar_init.compress(bytes(ram))
    if iar_init.decompress(packed) != bytes(ram):
        raise AssertionError("recompression round trip failed")
    packed_address = align()
    image.extend(packed)
    align()
    if MAIN_BASE + len(image) > 0x7F8000:
        raise ValueError("main no longer fits the MRAM application region")

    DESCRIPTOR.pack_into(image, desc, bitmap, record_address, map_address, kern, scale, flags + 1)
    struct.pack_into("<iI", image, rec_addr + 4 - MAIN_BASE, packed_address - (rec_addr + 4), len(packed) * 2)
    if image[:8] != stock[:8]:
        raise AssertionError("vectors changed")
    report = {
        "version": version, "language_replaced": language, "strings": n,
        "translated": len(shaped), "kept_english": n - len(shaped), "glyphs": len(codes),
        "main_bytes": len(image), "appended_bytes": len(image) - len(stock),
        "ram_image_packed": {"stock": packed_len, "new": len(packed)},
        "sha256": hashlib.sha256(image).hexdigest(),
    }
    return bytes(image), report, strings, codes


def preview(image, version, strings, keys, out, font_path):
    """Draw strings from the built image's own font tables (Arabic) plus a Latin fallback."""
    spec = VERSIONS[version]
    bitmap, records, maps, *_ = DESCRIPTOR.unpack_from(image, spec["font_desc"] - MAIN_BASE)
    latin = ImageFont.load_default(FONT_SIZE)

    def glyph(cp):
        index = STOCK_GLYPHS + cp - PUA_BASE
        offset, adv, _, w, h, x, y = RECORD.unpack_from(image, records - MAIN_BASE + index * RECORD.size)
        data = image[bitmap - MAIN_BASE + offset:]
        g = Image.new("L", (w, h))
        pitch = (w + 1) // 2
        for yy in range(h):
            for xx in range(w):
                p = data[yy * pitch + xx // 2]
                g.putpixel((xx, yy), 17 * ((p >> 4) if xx % 2 == 0 else p & 15))
        return g, adv / 16, x, y

    lines = [(k, line) for k in keys for line in strings[k].split("\n")]
    canvas = Image.new("L", (420, 26 * len(lines) + 10))
    draw = ImageDraw.Draw(canvas)
    for row, (key, text) in enumerate(lines):
        baseline, pen = 20 + 26 * row, 8.0
        for ch in text:
            cp = ord(ch)
            if PUA_BASE <= cp < 0xF000:
                g, adv, x, y = glyph(cp)
                canvas.paste(255, (round(pen) + x, baseline - y - g.height), g)
                pen += adv
            else:
                draw.text((pen, baseline), ch, font=latin, fill=255, anchor="ls")
                pen += latin.getlength(ch)
    canvas.save(out)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("stock", type=Path)
    parser.add_argument("font", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--version", default=LATEST, choices=[v for v in VERSIONS if "language" in VERSIONS[v]])
    parser.add_argument("--translations", type=Path, default=ROOT / "arabic/translations.json")
    parser.add_argument("--layout-lib", type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--preview", type=Path)
    parser.add_argument("--language", default=LANGUAGE, help="column to replace; 'en' is only for an "
                        "emulator check, because Blackwall boots with the default (English) setting")
    args = parser.parse_args()
    translations = json.loads(args.translations.read_text())
    image, report, strings, _ = build(args.stock.read_bytes(), args.font, translations, args.version,
                                      Shaper(args.layout_lib) if args.layout_lib else None, args.language)
    with args.output.open("xb") as stream:
        stream.write(image)
    if args.report:
        args.report.write_text(json.dumps({**report, "text": strings}, ensure_ascii=False, indent=1))
    if args.preview:
        keys = [k for k in strings if translations[k] != "@keep"]
        preview(image, args.version, strings, keys, args.preview, args.font)
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
