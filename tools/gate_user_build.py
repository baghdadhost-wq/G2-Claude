"""Run our safety gates on someone else's 2.5.0.14 OTA bundle.

Checks the container (strict parser, six components, only main may differ),
the patched sites, the end address, then extracts main for the emulator gates.
"""
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import evenota  # noqa: E402
from versions import VERSIONS  # noqa: E402

bundle_path, stock_path, out = map(Path, sys.argv[1:4])
v = VERSIONS["2.5.0.14"]
b, s = bundle_path.read_bytes(), stock_path.read_bytes()
assert hashlib.sha256(s).hexdigest() == v["bundle_sha256"], "stock must be the official 2.5.0.14 bundle"
cb, cs = evenota.components(b), evenota.components(s)
assert list(cb) == list(cs), "component list differs"
changed = [k for k in cs if cb[k] != cs[k]]
boot_b, main_b = evenota.boot_and_main(b)
boot_s, main_s = evenota.boot_and_main(s)
assert boot_b == boot_s, "bootloader changed"
end = 0x438000 + len(main_b)
sites = []
for i in range(len(main_s)):
    if main_s[i] != main_b[i]:
        if not sites or i > sites[-1][1] + 8:
            sites.append([i, i])
        else:
            sites[-1][1] = i
report = {"changed_components": changed, "main_bytes": len(main_b), "end": hex(end),
          "headroom_to_ota_flag": 0x7FE000 - end,
          "patched_sites": [[hex(0x438000 + a), z - a + 1] for a, z in sites],
          "appended_bytes": len(main_b) - len(main_s)}
assert changed == ["ota/s200_firmware_ota.bin"], report
assert end <= 0x7FE000, report
out.mkdir(parents=True, exist_ok=True)
(out / "main.bin").write_bytes(main_b)
(out / "container.json").write_text(json.dumps(report, indent=2))
print("CONTAINER OK", json.dumps(report))
