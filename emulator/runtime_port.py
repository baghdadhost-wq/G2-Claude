"""Derive Blackwall's stock-boot runtime script for another official main image.

The pinned upstream script (MIT, see BLACKWALL-LICENSE.txt) hard-codes 2.4.0.24
main addresses. This rewrites exactly those constants with the values recorded
in versions.py, and refuses to continue if any expected constant is missing or
appears an unexpected number of times. Board model, memory policy, timing and
every other limit are left untouched.
"""
import hashlib
import re

UPSTREAM_SHA256 = "27f18515c2465348ecf36791891fe277d3329089969cba7041c40a9fffa958e4"


def _replacements(old, new, main_bytes):
    eo, en = old["emulator"], new["emulator"]
    pairs = [
        (hex(eo["main_reset"]), hex(en["main_reset"]), 1),
        (hex(eo["ui_dispatch"]), hex(en["ui_dispatch"]), 2),
        (hex(eo["app1_callback"]), hex(en["app1_callback"]), 1),
        (hex(eo["renderer_entry"]), hex(en["renderer_entry"]), 1),
        (hex(eo["connection_poll"]), hex(en["connection_poll"]), 1),
        (str(eo["connection_gate_fn"]), str(en["connection_gate_fn"]), 1),
        (str(eo["connection_gate_ram"]), str(en["connection_gate_ram"]), 2),
        (hex(eo["screen_complete"]), hex(en["screen_complete"]), 1),
        (hex(eo["trim_cache_ram"]), hex(en["trim_cache_ram"]), 1),
        (str(old["main_bytes"]), str(main_bytes or new["main_bytes"]), 2),
    ]
    pairs += [(str(o), str(n), 1) for o, n in zip(eo["ram_globals"], en["ram_globals"])]
    return pairs


def port_runtime(source, old, new, main_bytes=None):
    """main_bytes: length of the image actually loaded (an Arabic build appends data;
    Blackwall's memory guard must cover it, as in its own appended-main experiment)."""
    if hashlib.sha256(source).hexdigest() != UPSTREAM_SHA256:
        raise ValueError("Blackwall runtime script is not the pinned revision")
    text = source.decode()
    if old is new and main_bytes in (None, old["main_bytes"]):
        return source
    for before, after, count in _replacements(old, new, main_bytes):
        if before == after:
            continue
        pattern = r"(?<![0-9A-Za-z_])" + re.escape(before) + r"(?![0-9A-Za-z_])"
        found = len(re.findall(pattern, text))
        if found != count:
            raise ValueError(f"expected {count} x {before} in runtime, found {found}")
        text = re.sub(pattern, after, text)
    return text.encode()


BOARD_SHA256 = "84c94e1e2196e3f29766a07068585f7572aa6c0b5e0fdf78419e3684f4e4f72a"


def port_board(source, old, new):
    """Rewrite the main-image instruction addresses in Blackwall's board.repl.

    The board model gates several peripheral replies on the exact guest PC that
    performs an access (for example the temple-role GPIO read). Each recorded
    2.4.0.24 PC must appear exactly once; nothing else in the model changes."""
    if hashlib.sha256(source).hexdigest() != BOARD_SHA256:
        raise ValueError("Blackwall board.repl is not the pinned revision")
    if old is new:
        return source
    text = source.decode()
    mapping = new["emulator"].get("board_pcs")
    if not mapping:
        raise ValueError("no board PC mapping recorded for this release")
    for before, after in mapping.items():
        pattern = r"(?<![0-9A-Za-z_])0x" + format(before, "x") + r"(?![0-9A-Za-z_])"
        found = len(re.findall(pattern, text, flags=re.I))
        if found != 1:
            raise ValueError(f"expected one 0x{before:x} in board.repl, found {found}")
        text = re.sub(pattern, f"0x{after:x}", text, flags=re.I)
    return text.encode()
