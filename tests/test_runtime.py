"""Host build of arabic/runtime.c (the code injected behind lv_label_set_text)."""
import ctypes
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from build_arabic_language import RT_MARKS, RT_PUA_BASE, runtime_bases, runtime_header  # noqa: E402

BASES = runtime_bases()
CLASSES = [i % 3 for i in range(len(BASES))]   # any class table works for the contract


def build(folder, sanitize=False):
    folder = Path(folder)
    (folder / "runtime_glyphs.h").write_text(runtime_header(BASES, CLASSES))
    lib = folder / "runtime.so"
    flags = ["-O1", "-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=all"] if sanitize else ["-O2"]
    subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-shared", "-fPIC", *flags,
                    f"-I{folder}", f"-I{ROOT / 'arabic'}", str(ROOT / "arabic/runtime.c"),
                    str(ROOT / "arabic/layout.c"), "-o", str(lib)], check=True)
    return lib


class Runtime(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which("cc"):
            raise unittest.SkipTest("no C compiler")
        cls.tmp = tempfile.TemporaryDirectory()
        lib = ctypes.CDLL(str(build(cls.tmp.name)))
        cls.shape_fn = lib.arabic_shape_text
        cls.shape_fn.argtypes = [ctypes.c_char_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint]
        cls.has = lib.arabic_has_letters
        cls.has.argtypes = [ctypes.c_char_p, ctypes.c_uint]
        layout = ctypes.CDLL(str(lib._name)).arabic_layout
        layout.argtypes = [ctypes.c_char_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint]
        cls.layout = layout

    def shape(self, text, cap=4096):
        data = text.encode() if isinstance(text, str) else text
        out = ctypes.create_string_buffer(cap + 8)
        n = self.shape_fn(data, len(data), out, cap)
        return n, out.raw[:max(n, 0)]

    def expected_line(self, line):
        """What the injected code must emit for one chunk: layout.c, then the PUA mapping."""
        data = line.encode()
        if not self.has(data, len(data)):
            return line
        buf = (ctypes.c_uint16 * 128)()
        n = self.layout(data, len(data), buf, 128)
        self.assertGreaterEqual(n, 0, line)
        out, klass = "", 1
        for cp in buf[:n]:
            if cp in RT_MARKS:
                out += chr(RT_PUA_BASE + len(BASES) + RT_MARKS.index(cp) * 3 + klass)
            elif cp in BASES:
                index = BASES.index(cp)
                out += chr(RT_PUA_BASE + index)
                klass = CLASSES[index]
            else:
                out += chr(cp)
                klass = 1
        return out

    def test_latin_is_untouched(self):
        for text in ["", "Hello", "Line 1\nLine 2", "café 12:30 (ok)", "x" * 300]:
            n, out = self.shape(text)
            self.assertEqual(out.decode(), text)

    def test_arabic_is_mapped_to_font_codes(self):
        n, out = self.shape("مرحبا بك")
        text = out.decode()
        self.assertEqual(text, self.expected_line("مرحبا بك"))
        self.assertTrue(all(ord(c) < 0x80 or RT_PUA_BASE <= ord(c) < RT_PUA_BASE + len(BASES) + 3 * len(RT_MARKS) for c in text))

    def test_harakat_follow_their_letter(self):
        for text in ["أُغلِقَت", "الرَّحْمَٰنِ", "سُؤْلٌ", "آمَنَ"]:
            n, out = self.shape(text)
            self.assertEqual(out.decode(), self.expected_line(text))
            self.assertNotIn("?", out.decode(), text)

    def test_lines_and_wrapping(self):
        sentence = "هذه جملة عربية طويلة جدًا لاختبار تقسيم الأسطر في ردود Even AI والترجمة الفورية"
        n, out = self.shape(sentence + "\nسطر ثانٍ\nEnglish line.")
        lines = out.decode().split("\n")
        self.assertEqual(lines[-1], "English line.")             # Latin line keeps LTR order
        self.assertEqual(lines[-2], self.expected_line("سطر ثانٍ"))
        wrapped = lines[:-2]
        self.assertGreater(len(wrapped), 1)
        self.assertTrue(all(len(line) <= 40 for line in wrapped))
        # Rejoining the logical chunks gives back every word in order.
        words = sentence.split(" ")
        chunks, current = [], []
        for word in words:
            if current and len(" ".join(current + [word])) > 40:
                chunks.append(" ".join(current))
                current = [word]
            else:
                current.append(word)
        chunks.append(" ".join(current))
        self.assertEqual(wrapped, [self.expected_line(c) for c in chunks])

    def test_errors_leave_text_to_the_caller(self):
        for bad in ["سلام".encode() + b"\xd8", "سلام\x01".encode(), "َسلام".encode()]:
            n, _ = self.shape(bad)
            self.assertLess(n, 0, bad)
        n, _ = self.shape("سلام عليكم", cap=4)
        self.assertEqual(n, -2)

    def test_detection(self):
        for text, expected in [("hello", 0), ("سلام", 1), ("ـــ", 0), ("١٢٣", 0), ("ﺳﻼﻡ", 0)]:
            data = text.encode()
            self.assertEqual(bool(self.has(data, len(data))), bool(expected), text)


class RuntimeSanitized(unittest.TestCase):
    def test_random_input_under_asan(self):
        if not shutil.which("cc"):
            raise unittest.SkipTest("no C compiler")
        asan = subprocess.run(["cc", "-print-file-name=libasan.so"], capture_output=True, text=True).stdout.strip()
        ubsan = subprocess.run(["cc", "-print-file-name=libubsan.so"], capture_output=True, text=True).stdout.strip()
        if not Path(asan).exists():
            raise unittest.SkipTest("ASAN runtime not available")
        with tempfile.TemporaryDirectory() as folder:
            lib = build(folder, sanitize=True)
            script = f"""
import ctypes, random
fn = ctypes.CDLL({str(lib)!r}).arabic_shape_text
fn.argtypes = [ctypes.c_char_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint]
rng = random.Random(7)
alphabet = "سلام بكَُِّ لا ١٢ AI ok\\n() ?🙂éپ".encode() + bytes(range(0x80, 0xc4))
for _ in range(4000):
    data = bytes(rng.choice(alphabet) for _ in range(rng.randrange(0, 400)))
    cap = rng.choice([0, 3, 64, 2 * len(data) + len(data) // 8 + 16])
    out = ctypes.create_string_buffer(cap + 64)
    ctypes.memset(out, 0xa5, cap + 64)
    n = fn(data, len(data), out, cap)
    assert -2 <= n <= cap, (data, n)
    assert out.raw[cap:] == b"\\xa5" * 64, "wrote past capacity"
print("ok")
"""
            run = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True,
                                 env={"LD_PRELOAD": f"{asan}:{ubsan}", "ASAN_OPTIONS": "detect_leaks=0",
                                      "PATH": "/usr/bin:/bin"})
            self.assertIn("ok", run.stdout, run.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()
