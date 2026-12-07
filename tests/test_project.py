"""Project checks. Firmware-dependent tests run when G2_FIRMWARE points at the
directory created by fetch_firmware.py (default ~/.g2-arabic); they skip otherwise.

    python3 -m unittest discover -s tests -v
"""
import hashlib
import os
import struct
import subprocess
import sys
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import evenota  # noqa: E402
from versions import FONT, LATEST, VERSIONS  # noqa: E402

FIRMWARE = Path(os.environ.get("G2_FIRMWARE", Path.home() / ".g2-arabic"))


def firmware(version, name):
    path = FIRMWARE / version / name
    if not path.exists():
        raise unittest.SkipTest(f"{path} missing; run fetch_firmware.py --version {version}")
    return path


def synthetic_bundle(main=b"", boot=b"B" * 200):
    payload = bytearray(32) + (main or struct.pack("<II", 0x2007FB00, 0x438009) + b"\0" * 200)
    struct.pack_into("<I", payload, 0, len(payload))
    struct.pack_into("<I", payload, 20, evenota.MAIN_BASE)
    struct.pack_into("<I", payload, 4, zlib.crc32(payload[8:]))
    parts = [("ota/s200_bootloader.bin", 1, bytes(boot)), ("ota/s200_firmware_ota.bin", 0, bytes(payload))]
    table_end = 64 + 16 * len(parts)
    data = bytearray(b"EVENOTA\0" + struct.pack("<I", len(parts))).ljust(table_end, b"\0")
    for index, (name, type_id, body) in enumerate(parts):
        header = bytearray(128)
        crc = evenota.crc32c(body)
        struct.pack_into("<II", header, 8, len(body), crc)
        struct.pack_into("<I", header, 36, type_id)
        header[48:48 + len(name)] = name.encode()
        struct.pack_into("<4I", data, 64 + 16 * index, type_id, len(data), 128 + len(body), crc)
        data += header + body
    return bytes(data)


class Bundle(unittest.TestCase):
    def test_extracts_boot_and_main(self):
        boot, main = evenota.boot_and_main(synthetic_bundle())
        self.assertEqual(boot, b"B" * 200)
        self.assertEqual(main[:8], struct.pack("<II", 0x2007FB00, 0x438009))

    def test_rejects_damage(self):
        good = synthetic_bundle()
        for damaged in (good[:-1], good[:300] + bytes([good[300] ^ 1]) + good[301:], b"X" + good[1:]):
            with self.assertRaises(evenota.BundleError):
                evenota.boot_and_main(damaged)

    def test_real_bundles(self):
        for version, spec in VERSIONS.items():
            with self.subTest(version=version):
                data = firmware(version, "bundle.evenota").read_bytes()
                boot, main = evenota.boot_and_main(data)
                self.assertEqual(hashlib.sha256(boot).hexdigest(), spec["boot_sha256"])
                self.assertEqual(hashlib.sha256(main).hexdigest(), spec["main_sha256"])


class Versions(unittest.TestCase):
    def test_latest_is_newest(self):
        newest = max(VERSIONS, key=lambda v: tuple(map(int, v.split("."))))
        self.assertEqual(LATEST, newest)

    def test_addresses_rederive_from_firmware(self):
        old, new = firmware("2.4.0.24", "main.bin"), firmware(LATEST, "main.bin")
        run = subprocess.run([sys.executable, str(ROOT / "tools/port_addresses.py"), str(old), str(new), "--check"],
                             capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)


class Emulator(unittest.TestCase):
    def test_runtime_rewrites_only_recorded_constants(self):
        source = ROOT / "blackwall/tools/renode-original-boot-runtime.py"
        if not source.exists():
            raise unittest.SkipTest("run git submodule update --init")
        from emulator.runtime_port import port_runtime
        original = source.read_bytes()
        self.assertEqual(port_runtime(original, VERSIONS["2.4.0.24"], VERSIONS["2.4.0.24"]), original)
        ported = port_runtime(original, VERSIONS["2.4.0.24"], VERSIONS[LATEST]).decode().splitlines()
        changed = [i + 1 for i, (a, b) in enumerate(zip(original.decode().splitlines(), ported)) if a != b]
        self.assertEqual(changed, [9, 16, 21, 80, 93, 188, 192, 211])
        self.assertNotIn("0x4456e8", "\n".join(ported))


class Layout(unittest.TestCase):
    def test_layout_contract_on_host(self):
        import shutil
        import tempfile
        if not shutil.which("cc"):
            raise unittest.SkipTest("no C compiler")
        import test_layout
        with tempfile.TemporaryDirectory() as folder:
            lib = Path(folder) / "layout.so"
            subprocess.run(["cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-shared", "-fPIC",
                            str(ROOT / "arabic/layout.c"), "-o", str(lib)], check=True)
            test_layout.check(test_layout.host_runner(lib))


class ArabicBuild(unittest.TestCase):
    def test_build_keeps_layout_and_stock_glyphs(self):
        from build_arabic_ui import build, DESCRIPTOR, RECORD, STOCK_GLYPHS
        from versions import MAIN_BASE
        for version, spec in VERSIONS.items():
            with self.subTest(version=version):
                stock = firmware(version, "main.bin").read_bytes()
                font = firmware(version, "NotoSansArabic-Regular.ttf")
                self.assertEqual(hashlib.sha256(font.read_bytes()).hexdigest(), FONT["sha256"])
                image, used, limit = build(stock, font, version)
                self.assertEqual((len(image), image[:8]), (len(stock), stock[:8]))
                self.assertLessEqual(used, limit)

                def glyphs(img):
                    bitmap, records, *_ = DESCRIPTOR.unpack_from(img, spec["font_desc"] - MAIN_BASE)
                    out = []
                    for g in range(STOCK_GLYPHS):
                        offset, *metrics = RECORD.unpack_from(img, records - MAIN_BASE + g * RECORD.size)
                        size = (metrics[2] // 2 + 1) * metrics[3]
                        out.append((tuple(metrics), img[bitmap - MAIN_BASE + offset:][:size]))
                    return out
                self.assertEqual(glyphs(image), glyphs(stock))
                self.assertIn("".encode() + b"\0", image)


if __name__ == "__main__":
    unittest.main()
