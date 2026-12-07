"""Generate the read-only 4-bit Arabic and Latin glyph atlas for render.c."""
import argparse
import hashlib
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
from fontTools.ttLib import TTFont
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from versions import FONT  # noqa: E402

def load(path, digest):
    if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError(f"unexpected font revision: {path}")
    return ImageFont.truetype(str(path), 17, layout_engine=ImageFont.Layout.BASIC), TTFont(path).getBestCmap()


def generate(arabic, latin):
    ar, arabic_map = load(arabic, FONT["sha256"])
    en, latin_map = load(latin, "89c3c497f618fdaa0b2d1e98fef93582f28c71debd2c4a8cdf41f190ced2909d")
    cps = sorted(set(range(32,127)) | set(range(0xfe80,0xfefd)) |
                 set(range(0x64b,0x653)) | set(range(0x660,0x66a)) |
                 set(range(0x6f0,0x6fa)) | {0x640,0x60c,0x61b,0x61f,0x66b,0x66c})
    pixels = bytearray()
    rows = []
    for cp in cps:
        font, cmap = (en,latin_map) if cp < 128 else (ar,arabic_map)
        if cp not in cmap:
            raise ValueError(f"missing U+{cp:04X}")
        char = chr(cp)
        l,t,r,b = font.getbbox(char,anchor="ls")
        im = Image.new("L",(max(1,r-l),max(1,b-t)))
        ImageDraw.Draw(im).text((-l,-t),char,font=font,anchor="ls",fill=255)
        box = im.getbbox()
        if box:
            l += box[0]; t += box[1]
            im = im.crop(box)
        else:
            im = Image.new("L",(1,1))
        w,h = im.size
        rows.append((cp,len(pixels),l,t,w,h,round(font.getlength(char))))
        for y in range(h):
            for x in range(0,w,2):
                pixels.append(round(im.getpixel((x,y))/17)*16 +
                              (round(im.getpixel((x+1,y))/17) if x+1<w else 0))
    if len(pixels)>65535:
        raise ValueError("atlas offsets exceed 16 bits")
    return ("static const struct glyph glyphs[] = {\n"+
            "".join("    {"+", ".join(map(str,r))+"},\n" for r in rows)+"};\n"+
            "static const uint8_t ink[] = {\n"+
            "".join("    "+", ".join(map(str,pixels[i:i+24]))+",\n" for i in range(0,len(pixels),24))+"};\n")


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for arg in ("arabic","latin","output"): p.add_argument(arg,type=Path)
    a=p.parse_args()
    a.output.write_text(generate(a.arabic,a.latin))
