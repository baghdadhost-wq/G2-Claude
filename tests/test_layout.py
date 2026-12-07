"""Layout contract on the host build of arabic/layout.c (and optionally a Thumb build in Unicorn).

    cc -std=c11 -O2 -Wall -Wextra -Werror -shared -fPIC arabic/layout.c -o /tmp/layout.so
    python3 tests/test_layout.py /tmp/layout.so [--thumb /tmp/layout.bin]
"""
import argparse
import ctypes
import random
import struct
from pathlib import Path

R = ord("?")
CASES = [
    # Behaviour carried over unchanged from G2-Hardware-Bench.
    ("", []), ("ب", [0xfe8f]), ("باب", [0xfe8f, 0xfe8e, 0xfe91]),
    ("ببب", [0xfe90, 0xfe92, 0xfe91]), ("لا", [0xfefb]),
    ("بلا", [0xfefc, 0xfe91]), ("سلام", [0xfee1, 0xfefc, 0xfeb3]),
    ("بَب", [0xfe90, 0xfe91, 0x64e]),
    ("مرحبا G2", [71, 50, 32, 0xfe8e, 0xfe92, 0xfea3, 0xfeae, 0xfee3]),
    ("س ١٢", [0x661, 0x662, 32, 0xfeb1]),
    ("١٢ ٣٤", [0x663, 0x664, 32, 0x661, 0x662]),
    ("س Even G2", [*map(ord, "Even G2"), 32, 0xfeb1]),
    ("س G2 12", [*map(ord, "G2 12"), 32, 0xfeb1]),
    ("س ١٢٫٥", [0x661, 0x662, 0x66b, 0x665, 32, 0xfeb1]),
    ("س 12:35", [*map(ord, "12:35"), 32, 0xfeb1]),
    ("سلام!", [33, 0xfee1, 0xfefc, 0xfeb3]),
    ("س ۱۲", [0x6f1, 0x6f2, 32, 0xfeb1]),
    ("ب" * 64, [0xfe90] + [0xfe92] * 62 + [0xfe91]),
    # New: characters that used to reject the whole notification.
    ("س🙂", [R, 0xfeb1]),                                   # emoji -> '?'
    ("س?", [R, 0xfeb1]),                                    # ASCII question mark
    ("ب (س)", [ord("("), 0xfeb1, ord(")"), 32, 0xfe8f]),    # brackets mirrored in RTL
    ("س @ab", [*map(ord, "ab"), ord("@"), 32, 0xfeb1]),     # '@' resolves RTL like UBA
    ("س\tب", [0xfe8f, 32, 0xfeb1]),                         # tab -> space
    ("س پ", [R, 32, 0xfeb1]),                               # Persian letter -> '?'
    ("س é", [0xe9, 32, 0xfeb1]),                            # Latin-1 letters are kept (LTR)
    ("س «ب»", [0xab, 0xfe8f, 0xbb, 32, 0xfeb1]),            # guillemets mirrored in RTL
    ("س…", [0x2026, 0xfeb1]),                               # ellipsis kept
    ("س ✓", [R, 32, 0xfeb1]),                               # unknown symbol -> '?'
    ("رَحْمَٰن", [0xfee6, 0xfee4, 0x64e, 0x670, 0xfea3, 0x652, 0xfead, 0x64e]),  # dagger alef
    ("A (b)", [*map(ord, "A (b)")]),                         # Latin pair after Latin stays LTR (UBA N0)
    ("س (A)", [ord("("), ord("A"), ord(")"), 32, 0xfeb1]),  # Latin pair after Arabic is RTL, mirrored
    ("س (", [ord(")"), 32, 0xfeb1]),                        # unmatched bracket: neutral -> RTL
    ("🙂" * 64, [R] * 64),                                  # 4-byte limit still fits 64 chars
]
ERRORS = [
    (b"\xd8", 64, -1), ("َ".encode(), 64, -1), (b"A" * 65, 64, -2),
    ("باب".encode(), 2, -2), (b"\x01", 64, -1),
    (b"\xc0\xaf", 64, -1),          # overlong
    (b"\xed\xa0\x80", 64, -1),      # surrogate
    (b"\xf4\x90\x80\x80", 64, -1),  # above U+10FFFF
    (b"\xf0\x9f\x99", 64, -1),      # truncated 4-byte sequence
    (b"\x7f", 64, -1), (("🙂" * 65).encode(), 64, -2),
]
CANARY = b"\xa5" * 132


def host_runner(path):
    fn = ctypes.CDLL(str(path.resolve())).arabic_layout
    fn.argtypes = [ctypes.c_char_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint]

    def run(data, capacity):
        storage = ctypes.create_string_buffer(CANARY)
        rc = fn(data, len(data), ctypes.byref(storage, 2), capacity)
        return rc, storage.raw[:len(CANARY)]
    return run


def thumb_runner(path):
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS
    from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP,
                                   UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    start, ram = 0x438000, 0x20000000
    cpu.mem_map(start, 0x4000)
    cpu.mem_write(start, path.read_bytes())
    cpu.mem_map(ram, 0x4000)

    def run(data, capacity):
        cpu.mem_write(ram, data or b"\0")
        cpu.mem_write(ram + 0x400, CANARY)
        stop = start + 0x3ffc
        for reg, val in [(UC_ARM_REG_R0, ram), (UC_ARM_REG_R1, len(data)), (UC_ARM_REG_R2, ram + 0x402),
                         (UC_ARM_REG_R3, capacity), (UC_ARM_REG_SP, ram + 0x4000), (UC_ARM_REG_LR, stop | 1)]:
            cpu.reg_write(reg, val)
        cpu.emu_start(start | 1, stop, count=200000)
        assert cpu.reg_read(UC_ARM_REG_PC) == stop and cpu.reg_read(UC_ARM_REG_SP) == ram + 0x4000
        return ctypes.c_int32(cpu.reg_read(UC_ARM_REG_R0)).value, bytes(cpu.mem_read(ram + 0x400, len(CANARY)))
    return run


def check(run):
    for text, expected in CASES:
        rc, data = run(text.encode(), 64)
        target = struct.pack("<" + "H" * len(expected), *expected)
        assert rc == len(expected) and data == CANARY[:2] + target + CANARY[2 + len(target):], (text, rc)
    for bad, cap, expected in ERRORS:
        assert run(bad, cap) == (expected, CANARY), bad
    # Random input never writes past the declared result or reports an impossible length.
    rng = random.Random(1)
    alphabet = "سلامب لاَ١٢ 12:() ?@🙂éپ«»…\t".encode() + bytes(range(0x80, 0xc4))
    for _ in range(3000):
        data = bytes(rng.choice(alphabet) for _ in range(rng.randrange(0, 90)))
        rc, out = run(data, 64)
        assert -2 <= rc <= 64, (data, rc)
        written = 2 * max(rc, 0)
        assert out[:2] == CANARY[:2] and out[2 + written:] == CANARY[2 + written:], data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", type=Path)
    parser.add_argument("--thumb", type=Path)
    args = parser.parse_args()
    check(host_runner(args.host))
    if args.thumb:
        check(thumb_runner(args.thumb))
    print(len(CASES) + len(ERRORS), "vectors + 3000 random inputs passed per backend")
