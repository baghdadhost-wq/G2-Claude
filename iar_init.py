"""Decode and re-encode the IAR LZ-style initialisation records of a G2 main image.

The startup routine (__iar_data_init3) walks a table of {relative function,
args...} records. Copy-with-decompression records are {src_rel, packed_len*2|rw,
dst}; the stream format, recovered from the decompressor in the image, is:

    token = byte; lit = token & 3 (0 -> next byte + 3); match = token >> 4
    (15 -> next byte + 15); copy lit-1 literal bytes; if match: offset = byte +
    (((token >> 2) & 3) or 3 -> next byte) << 8; copy match+2 bytes from out-offset.
"""
import struct

MAIN_BASE = 0x438000


def decompress(stream):
    out = bytearray()
    i = 0
    while i < len(stream):
        tok = stream[i]; i += 1
        lit = tok & 3
        if lit == 0:
            lit = stream[i] + 3; i += 1
        match = tok >> 4
        if match == 15:
            match = stream[i] + 15; i += 1
        out += stream[i:i + lit - 1]; i += lit - 1
        if match == 0:
            continue
        off = stream[i]; i += 1
        hi = (tok >> 2) & 3
        if hi == 3:
            hi = stream[i]; i += 1
        off += hi << 8
        if off == 0 or off > len(out):
            raise ValueError(f"bad back-reference at {i}")
        for _ in range(match + 2):
            out.append(out[-off])
    return bytes(out)


def _emit(out, lits, match=0, off=0):
    """Append one token with `lits` literal bytes (may be empty) and optional match."""
    lit = len(lits) + 1
    hi = off >> 8
    tok_lit = lit if 1 <= lit <= 3 else 0
    tok_hi = hi if hi < 3 else 3
    tok_match = match if match < 15 else 15
    out.append((tok_match << 4) | (tok_hi << 2) | tok_lit)
    if tok_lit == 0:
        out.append(lit - 3)
    if tok_match == 15:
        out.append(match - 15)
    out += lits
    if match:
        out.append(off & 0xFF)
        if tok_hi == 3:
            out.append(hi)


def compress(data, window=0xFFFF):
    """Greedy encoder producing a stream that decompress() and the firmware accept."""
    out = bytearray()
    heads = {}
    i, pending = 0, bytearray()
    n = len(data)
    while i < n:
        best_len, best_off = 0, 0
        if i + 3 <= n:
            key = data[i:i + 3]
            for j in reversed(heads.get(key, [])[-64:]):
                off = i - j
                if off > window:
                    break
                length = 3
                limit = min(n - i, 270 + 2)
                while length < limit and data[j + length] == data[i + length]:
                    length += 1
                if length > best_len:
                    best_len, best_off = length, off
        # match field holds length-2 (max 15+255); offsets need >=1
        if best_len >= 3 and len(pending) <= 257:
            m = min(best_len, 255 + 15 + 2)
            _emit(out, pending, m - 2, best_off)
            pending = bytearray()
            for k in range(i, i + m):
                if k + 3 <= n:
                    heads.setdefault(data[k:k + 3], []).append(k)
            i += m
        else:
            pending.append(data[i])
            if i + 3 <= n:
                heads.setdefault(data[i:i + 3], []).append(i)
            i += 1
            if len(pending) == 257:
                _emit(out, pending)
                pending = bytearray()
    if pending:
        _emit(out, pending)
    return bytes(out)


def records(main, table, end, decompressor):
    """Yield (record_address, src_address, packed_len, dst) for decompression records."""
    a = table
    while a < end:
        fn = (a + struct.unpack_from("<i", main, a - MAIN_BASE)[0]) & 0xFFFFFFFF
        if fn & ~1 == decompressor & ~1:
            src_rel, size2, dst = struct.unpack_from("<iII", main, a + 4 - MAIN_BASE)
            yield a, a + 4 + src_rel, size2 >> 1, dst
            a += 16
        else:
            a += 4
            while struct.unpack_from("<I", main, a - MAIN_BASE)[0] != 0:
                a += 8
            a += 4
