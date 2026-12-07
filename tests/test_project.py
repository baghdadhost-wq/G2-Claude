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
sys.path.insert(0, str(ROOT / "tests"))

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
        grown = port_runtime(original, VERSIONS["2.4.0.24"], VERSIONS[LATEST], 3849988).decode()
        self.assertEqual(grown.count("3849988"), 2)

    def test_compare_uses_each_image_length(self):
        if not (ROOT / "blackwall/tools/renode-original-boot-runtime.py").exists():
            raise unittest.SkipTest("run git submodule update --init")
        import tempfile
        from types import SimpleNamespace
        from unittest.mock import patch
        import bench
        spec = bench.profile()
        release = dict(VERSIONS[LATEST])
        with tempfile.TemporaryDirectory() as root:
            p = Path(root)
            stock = b"vectors!" + b"\0" * 64
            (p / "boot").write_bytes(b"boot")
            (p / "stock").write_bytes(stock)
            (p / "candidate").write_bytes(stock + b"appended")
            release.update(boot_sha256=hashlib.sha256(b"boot").hexdigest(),
                           main_sha256=hashlib.sha256(stock).hexdigest())
            seen = []

            def record(work, ref, boot, out):
                seen.append(((work / "run.py").read_text(), len((ref / "main.bin").read_bytes())))
                return dict(stop_reason="fixture", pc=0, points=[], policy={}, guards=[],
                            system_control_violations=0)
            args = SimpleNamespace(version=LATEST, boot=p / "boot", stock=p / "stock",
                                   candidate=p / "candidate", output=p / "out")
            with patch.dict(bench.VERSIONS, {LATEST: release}), patch.object(bench, "execute", record):
                self.assertEqual(bench.compare(args, spec), 0)
            for script, length in seen:
                self.assertIn(f"m['sysbus.itcm'],{length})", script)
            self.assertEqual([length for _, length in seen], [len(stock), len(stock) + 8])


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


class ArabicLanguage(unittest.TestCase):
    def test_italian_column_becomes_arabic(self):
        import json
        import iar_init
        from build_arabic_language import build, PUA_BASE
        from versions import MAIN_BASE
        spec, lang = VERSIONS[LATEST], VERSIONS[LATEST]["language"]
        stock = firmware(LATEST, "main.bin").read_bytes()
        translations = json.loads((ROOT / "arabic/translations.json").read_text())
        image, report, strings, codes = build(stock, firmware(LATEST, "NotoSansArabic-Regular.ttf"), translations)

        def ram(img):
            rec = next(r for r in iar_init.records(img, *lang["init_table"], lang["decompressor"])
                       if r[3] == lang["ram_base"])
            return iar_init.decompress(img[rec[1] - MAIN_BASE:rec[1] - MAIN_BASE + rec[2]])
        before, after = ram(stock), ram(image)
        n, column = lang["strings"], lang["order"].index("it")
        lo = lang["string_table"] - lang["ram_base"] + 4 * column * n
        changed = [i for i in range(len(before)) if before[i] != after[i]]
        self.assertTrue(changed and all(lo <= i < lo + 4 * n for i in changed), "only the Italian column changes")
        self.assertEqual(len(before), len(after))
        rec = next(r for r in iar_init.records(stock, *lang["init_table"], lang["decompressor"])
                   if r[3] == lang["ram_base"])
        windows = [(spec["font_desc"], 20), (rec[0] + 4, 8),            # descriptor, init record
                   (spec["runtime"]["set_text"], 4),                     # runtime hook B.W
                   (spec["glyph_dsc_guard"]["at"], 4)]                   # NULL-font guard B.W
        original_area = [MAIN_BASE + i for i in range(len(stock)) if stock[i] != image[i]]
        self.assertTrue(original_area)
        self.assertTrue(all(any(a <= x < a + n for a, n in windows) for x in original_area),
                        "only the descriptor, init record, hook and guard sites are patched")
        for i in range(n):
            pointer = struct.unpack_from("<I", after, lo + 4 * i)[0]
            text = image[pointer - MAIN_BASE:image.index(b"\0", pointer - MAIN_BASE)].decode()
            key = struct.unpack_from("<I", after, lang["id_table"] - lang["ram_base"] + 4 * i)[0]
            ident = stock[key - MAIN_BASE:stock.index(b"\0", key - MAIN_BASE)].decode()
            self.assertEqual(text, strings[ident])
            # printf placeholders survive in the same order as the English original.
            en_ptr = struct.unpack_from("<I", before, lang["string_table"] - lang["ram_base"] + 4 * i)[0]
            english = stock[en_ptr - MAIN_BASE:stock.index(b"\0", en_ptr - MAIN_BASE)].decode()
            import re
            self.assertEqual(re.findall(r"%[sd]", text), re.findall(r"%[sd]", english), ident)
            # No Arabic code point is left for the stock fonts: everything Arabic is a built glyph.
            self.assertFalse(any(0x600 <= ord(c) <= 0x6FF or 0xFE70 <= ord(c) <= 0xFEFF for c in text), ident)
            self.assertTrue(all(ord(c) < 0x3000 or PUA_BASE <= ord(c) < PUA_BASE + len(codes) for c in text), ident)
        self.assertEqual(report["translated"] + report["kept_english"], n)

        # Runtime hook: exactly one B.W at lv_label_set_text, and a trampoline that
        # replays the two displaced instructions and returns to set_text + 4.
        from build_arabic_language import thumb_bw
        rt = spec["runtime"]
        hook = report["runtime_hook"]
        entry = int(hook["entry"], 16)
        self.assertEqual(image[rt["set_text"] - MAIN_BASE:rt["set_text"] - MAIN_BASE + 4],
                         thumb_bw(rt["set_text"], entry))
        code = image[entry - MAIN_BASE:entry - MAIN_BASE + hook["code_bytes"]]
        prologue = bytes.fromhex(rt["set_text_prologue"])
        at = code.find(prologue)
        self.assertGreater(at, 0, "trampoline with the displaced prologue")
        tramp = entry + at
        self.assertEqual(code[at + 4:at + 8], thumb_bw(tramp + 4, rt["set_text"] + 4))
        self.assertEqual(code.count(prologue), 1)

    def test_without_runtime_hook(self):
        import json
        from build_arabic_language import build
        stock = firmware(LATEST, "main.bin").read_bytes()
        translations = json.loads((ROOT / "arabic/translations.json").read_text())
        image, report, _, _ = build(stock, firmware(LATEST, "NotoSansArabic-Regular.ttf"), translations,
                                    runtime=False)
        rt = VERSIONS[LATEST]["runtime"]
        self.assertIsNone(report["runtime_hook"])
        from versions import MAIN_BASE
        self.assertEqual(image[rt["set_text"] - MAIN_BASE:][:4], stock[rt["set_text"] - MAIN_BASE:][:4])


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


class Packaging(unittest.TestCase):
    def test_repacking_stock_main_reproduces_the_official_bundle(self):
        import evenota
        import package_ota
        for version in sorted(VERSIONS):
            path = firmware(version, "bundle.evenota")
            if not path.exists():
                continue
            with self.subTest(version=version):
                bundle = path.read_bytes()
                _, main = evenota.boot_and_main(bundle)
                self.assertEqual(package_ota.rebuild(bundle, main, version), bundle)
