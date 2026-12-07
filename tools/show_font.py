"""For PC samples inside the LVGL glyph-id lookup (2.5: 0x4dc988..0x4dcb02),
print the font (r8 of caller is not live; r0/r4 are) and dump its descriptor
from the SRAM snapshot when it lies in 0x20000000..0x20028000."""
import json
import struct
import sys
from collections import Counter

log, sram_path = sys.argv[1], sys.argv[2]
sram = open(sram_path, "rb").read()
wire = None
for line in open(log, encoding="utf-8", errors="replace"):
    if line.startswith("BLACKWALL_BOOT_WIRE "):
        wire = json.loads(line[len("BLACKWALL_BOOT_WIRE "):])


def words(addr, n=8):
    off = addr - 0x20000000
    if 0 <= off and off + 4 * n <= len(sram):
        return [hex(w) for w in struct.unpack_from("<%dI" % n, sram, off)]
    return "outside snapshot"


hits = Counter()
for r in (wire or {}).get("pc_samples", []):
    if 0x4DC988 <= r[15] < 0x4DCB02:
        hits[r[4]] += 1  # r4 = font->dsc inside the lookup
print("glyph lookup samples by font dsc (r4):", {hex(k): v for k, v in hits.items()})
for dsc in hits:
    print(" dsc", hex(dsc), words(dsc, 6))
print("RAM fonts at end of run (get_dsc, get_bitmap, release, line_h, base, flags, dsc, fallback, user):")
for font in (0x20002988, 0x200029F4, 0x20002A18, 0x20002A3C, 0x20002A60, 0x20005EC8, 0x20005EEC):
    print(" ", hex(font), words(font, 9))
