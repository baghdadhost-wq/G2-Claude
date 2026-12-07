"""Convert Blackwall's complete-screen.bin (576x288, 8-bit) to PNG; print its
sha256 and, with --b64, a base64 copy for reading from CI logs."""
import base64
import hashlib
import sys
from pathlib import Path

from PIL import Image

raw = Path(sys.argv[1]).read_bytes()
print("SCREEN", sys.argv[1], "sha256", hashlib.sha256(raw).hexdigest(), "bytes", len(raw))
if len(raw) == 576 * 288:
    out = Path(sys.argv[1]).with_suffix(".png")
    # The panel stores 4-bit levels (0..15) per byte; scale to 0..255 to view.
    Image.frombytes("L", (576, 288), raw).point(lambda v: min(255, v * 17)).save(out, optimize=True)
    if "--b64" in sys.argv:
        data = base64.b64encode(out.read_bytes()).decode()
        for i in range(0, len(data), 1000):
            print("PNGB64", data[i:i + 1000])
