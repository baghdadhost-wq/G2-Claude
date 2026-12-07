"""Replace fixed English UI labels in an official G2 main image with Arabic glyph runs.

Each Arabic label is shaped by RAQM and rasterised once into a single private-use
glyph (U+E400 + n) appended to the stock UI font. The stock string is overwritten
in place by that 3-byte code point, so the image keeps its length and vectors.
"""
import argparse
import hashlib
import struct
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, features

from versions import FONT, LABELS, LATEST, MAIN_BASE, VERSIONS

RECORD = struct.Struct("<IHHHHhh")
CMAP = struct.Struct("<IHHIIHBx")
DESCRIPTOR = struct.Struct("<4I2H")
STOCK_GLYPHS = 103
PRIVATE_BASE = 0xE400


def raster(font, text):
    left, top, right, bottom = font.getbbox(text, direction="rtl", anchor="ls")
    width, height = (right - left) | 1, bottom - top
    image = Image.new("L", (width, height))
    ImageDraw.Draw(image).text((-left, -top), text, font=font, anchor="ls", direction="rtl", fill=255)
    packed = bytearray()
    for y in range(height):
        for x in range(0, width, 2):
            high = round(image.getpixel((x, y)) / 17)
            low = round(image.getpixel((x + 1, y)) / 17) if x + 1 < width else 0
            packed.append(high * 16 + low)
    return packed, (round(font.getlength(text) * 16), 0, width, height, left, -bottom)


def find_label(stock, english, floor):
    original = english.encode() + b"\0"
    start = stock.find(original, floor)
    if start < 1 or start % 4 or stock[start - 1]:
        raise ValueError(f"label {english!r} not found as an aligned string")
    return start, original


def build(stock, font_path, version=LATEST):
    spec = VERSIONS[version]
    if hashlib.sha256(stock).hexdigest() != spec["main_sha256"]:
        raise ValueError(f"main is not the official {version} image")
    if hashlib.sha256(font_path.read_bytes()).hexdigest() != FONT["sha256"]:
        raise ValueError("unexpected font file; run fetch_firmware.py")
    if not features.check_feature("raqm"):
        raise ValueError("Pillow was built without RAQM; Arabic shaping is unavailable")
    image = bytearray(stock)
    desc = spec["font_desc"] - MAIN_BASE
    bitmap, records, maps, kern, scale, flags = DESCRIPTOR.unpack_from(stock, desc)
    if flags & 511 != 4 or kern != 0:
        raise ValueError("font descriptor does not match the expected stock font")
    pool = bytearray()

    def store(data, alignment=1):
        pool.extend(bytes((-len(pool)) % alignment))
        offset = len(pool)
        pool.extend(data)
        return offset

    rows, limit = [], 0
    for i in range(STOCK_GLYPHS):
        offset, advance, reserved, width, height, x, y = RECORD.unpack_from(
            stock, records - MAIN_BASE + i * RECORD.size)
        size = (width // 2 + 1) * height
        pixels = stock[bitmap - MAIN_BASE + offset:bitmap - MAIN_BASE + offset + size]
        limit = max(limit, offset + size)
        # Identical stock bitmaps share storage; every glyph keeps its metrics.
        position = pool.find(pixels)
        if position < 0:
            position = store(pixels)
        rows.append((position, advance, reserved, width, height, x, y))

    font = ImageFont.truetype(str(font_path), 17)
    floor = spec["label_floor"] - MAIN_BASE
    for i, (english, arabic) in enumerate(LABELS):
        pixels, metrics = raster(font, arabic)
        rows.append((store(pixels), *metrics))
        start, original = find_label(stock, english, 0 if i < 2 else floor)
        image[start:start + len(original)] = chr(PRIVATE_BASE + i).encode().ljust(len(original), b"\0")

    cmaps = [CMAP.unpack_from(stock, maps - MAIN_BASE + i * CMAP.size) for i in range(flags & 511)]
    cmaps.append((PRIVATE_BASE, len(LABELS), STOCK_GLYPHS, 0, 0, 0, 2))
    map_address = bitmap + store(b"".join(CMAP.pack(*m) for m in sorted(cmaps)), 4)
    record_address = bitmap + store(b"".join(RECORD.pack(*r) for r in rows), 4)
    if len(pool) > limit:
        raise ValueError(f"font needs {len(pool)} bytes, only {limit} available")
    image[bitmap - MAIN_BASE:bitmap - MAIN_BASE + len(pool)] = pool
    DESCRIPTOR.pack_into(image, desc, bitmap, record_address, map_address, kern, scale, flags + 1)
    if len(image) != len(stock) or image[:8] != stock[:8]:
        raise AssertionError("length or vectors changed")
    return bytes(image), len(pool), limit


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stock", type=Path)
    parser.add_argument("font", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--version", default=LATEST, choices=sorted(VERSIONS))
    args = parser.parse_args()
    result, used, limit = build(args.stock.read_bytes(), args.font, args.version)
    with args.output.open("xb") as stream:
        stream.write(result)
    digest = hashlib.sha256(result).hexdigest()
    expected = VERSIONS[args.version]["arabic_main_sha256"]
    print(f"{args.output}: sha256 {digest}, font pool {used}/{limit} bytes")
    if expected and digest != expected:
        print("note: differs from the recorded build (different Pillow/FreeType/RAQM raster)")
