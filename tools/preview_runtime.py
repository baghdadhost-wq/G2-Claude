"""Show how live Arabic text (Even AI, Translate, notifications) will be drawn by a built image.

    python3 tools/preview_runtime.py main-arabic.bin out.png ["نص عربي" ...]

The text goes through a host build of the same arabic/runtime.c that the build
injects, with the glyph table read back from the image, and is drawn only from
the image's own font records (Latin falls back to a generic font).
"""
import argparse
import ctypes
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from build_arabic_language import (DESCRIPTOR, RECORD, CMAP, RT_PUA_BASE, RT_MARKS,  # noqa: E402
                                   advance_class, runtime_bases, runtime_header)
from versions import LATEST, MAIN_BASE, VERSIONS  # noqa: E402

SAMPLES = [
    "مرحبًا! أنا Even AI. كيف يمكنني مساعدتك اليوم؟",
    "الترجمة: الطقس جميل اليوم، والحرارة 24 درجة مئوية.",
    "تذكير: اجتماع الفريق الساعة 3:30 مساءً (القاعة الكبرى).",
    "بِسْمِ اللَّهِ الرَّحْمَٰنِ الرَّحِيمِ",
    "سطر عربي طويل جدًا يحتاج إلى تقسيم على عدة أسطر حتى يظهر بترتيب صحيح على شاشة النظارة",
]


def font_tables(image, version):
    bitmap, records, maps, _, _, flags = DESCRIPTOR.unpack_from(image, VERSIONS[version]["font_desc"] - MAIN_BASE)
    cmaps = [CMAP.unpack_from(image, maps - MAIN_BASE + i * CMAP.size) for i in range(flags & 511)]
    runtime = next(c for c in cmaps if c[0] == RT_PUA_BASE)
    return bitmap, records, runtime


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("text", nargs="*")
    parser.add_argument("--version", default=LATEST)
    args = parser.parse_args()
    image = args.image.read_bytes()
    bitmap, records, (start, count, first_glyph, *_) = font_tables(image, args.version)
    bases = runtime_bases()

    def record(cp):
        return RECORD.unpack_from(image, records - MAIN_BASE + (first_glyph + cp - start) * RECORD.size)
    classes = [advance_class(record(RT_PUA_BASE + i)[1] / 16) for i in range(len(bases))]
    if count != len(bases) + 3 * len(RT_MARKS):
        raise SystemExit("image was built without the runtime glyphs")

    with tempfile.TemporaryDirectory() as folder:
        d = Path(folder)
        (d / "runtime_glyphs.h").write_text(runtime_header(bases, classes))
        lib = d / "rt.so"
        subprocess.run(["cc", "-std=c11", "-O2", "-shared", "-fPIC", f"-I{d}", f"-I{ROOT / 'arabic'}",
                        str(ROOT / "arabic/runtime.c"), str(ROOT / "arabic/layout.c"), "-o", str(lib)], check=True)
        shape = ctypes.CDLL(str(lib)).arabic_shape_text
        shape.argtypes = [ctypes.c_char_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint]
        texts = []
        for text in args.text or SAMPLES:
            data = text.encode()
            out = ctypes.create_string_buffer(4 * len(data) + 64)
            n = shape(data, len(data), out, 4 * len(data) + 60)
            texts.append(out.raw[:n].decode() if n >= 0 else text)

    latin = ImageFont.load_default(17)
    lines = [line for t in texts for line in t.split("\n") + [""]]
    canvas = Image.new("L", (440, 26 * len(lines) + 10))
    draw = ImageDraw.Draw(canvas)
    for row, line in enumerate(lines):
        baseline, pen = 22 + 26 * row, 8.0
        for ch in line:
            cp = ord(ch)
            if start <= cp < start + count:
                offset, adv, _, w, h, x, y = record(cp)
                data = image[bitmap - MAIN_BASE + offset:]
                g = Image.new("L", (w, h))
                for yy in range(h):
                    for xx in range(w):
                        p = data[yy * ((w + 1) // 2) + xx // 2]
                        g.putpixel((xx, yy), 17 * ((p >> 4) if xx % 2 == 0 else p & 15))
                box = (round(pen) + x, baseline - y - h)
                canvas.paste(Image.composite(g, canvas.crop((*box, box[0] + w, box[1] + h)), g), box)
                pen += adv / 16
            else:
                draw.text((pen, baseline), ch, font=latin, fill=255, anchor="ls")
                pen += latin.getlength(ch)
    canvas.save(args.output)
    print(args.output)


if __name__ == "__main__":
    main()
