"""Port Blackwall's EM9305 peer to a firmware whose GATT database hash needs a
different number of LE Encrypt (AES-CMAC) blocks.

2.4 hashes its GATT database in 32 blocks; Blackwall hard-codes that count in
the strict peer (commands 22..53, advertising 54..58).  2.5's database is
larger.  Only these exact constants are rewritten; every reply is still
re-verified with AES by Blackwall's own constructor.
"""

from __future__ import annotations

BASE = 32  # blocks in Blackwall's stock-2.4 scenario


def _edits(n: int) -> list[tuple[bytes, bytes]]:
    a, r, c = 22 + n, 23 + n, 27 + n  # first advertising command / reply, limit
    s = lambda v: str(v).encode()
    return [
        (b"var packed=Parse(aesInitializationHex,32*59);", b"var packed=Parse(aesInitializationHex," + s(n) + b"*59);"),
        (b"aesCommands=new byte[32][];aesReplies=new byte[32][];",
         b"aesCommands=new byte[" + s(n) + b"][];aesReplies=new byte[" + s(n) + b"][];"),
        (b"for(var n=0;n<32;n++)\n                {\n                    var request=packed.Skip(n*59)",
         b"for(var n=0;n<" + s(n) + b";n++)\n                {\n                    var request=packed.Skip(n*59)"),
        (b"AesCommandsAccepted=>Math.Min(32,Math.Max(0,CommandsAccepted-22));",
         b"AesCommandsAccepted=>Math.Min(" + s(n) + b",Math.Max(0,CommandsAccepted-22));"),
        (b"AesRepliesConsumed=>Math.Min(32,Math.Max(0,Replies-23));",
         b"AesRepliesConsumed=>Math.Min(" + s(n) + b",Math.Max(0,Replies-23));"),
        (b"AdvertisingCommandsAccepted=>Math.Min(5,Math.Max(0,CommandsAccepted-54));",
         b"AdvertisingCommandsAccepted=>Math.Min(5,Math.Max(0,CommandsAccepted-" + s(a) + b"));"),
        (b"AdvertisingRepliesConsumed=>Math.Min(5,Math.Max(0,Replies-55));",
         b"AdvertisingRepliesConsumed=>Math.Min(5,Math.Max(0,Replies-" + s(r) + b"));"),
        (b"CommandLimit=>HasAdvertisingInitializationScenario?59:HasAesInitializationScenario?54:",
         b"CommandLimit=>HasAdvertisingInitializationScenario?" + s(c) + b":HasAesInitializationScenario?" + s(a) + b":"),
        (b"if(HasAdvertisingInitializationScenario && CommandsAccepted>=54)return advertisingCommands[Math.Min(CommandsAccepted-54,4)];",
         b"if(HasAdvertisingInitializationScenario && CommandsAccepted>=" + s(a) + b")return advertisingCommands[Math.Min(CommandsAccepted-" + s(a) + b",4)];"),
        (b"if(HasAesInitializationScenario && CommandsAccepted>=22)return aesCommands[Math.Min(CommandsAccepted-22,31)];",
         b"if(HasAesInitializationScenario && CommandsAccepted>=22)return aesCommands[Math.Min(CommandsAccepted-22," + s(n - 1) + b")];"),
        (b"if(HasAdvertisingInitializationScenario && CommandsAccepted>=55)return advertisingReplies[Math.Min(CommandsAccepted-55,4)];",
         b"if(HasAdvertisingInitializationScenario && CommandsAccepted>=" + s(r) + b")return advertisingReplies[Math.Min(CommandsAccepted-" + s(r) + b",4)];"),
        (b"if(HasAesInitializationScenario && CommandsAccepted>=23)return aesReplies[Math.Min(CommandsAccepted-23,31)];",
         b"if(HasAesInitializationScenario && CommandsAccepted>=23)return aesReplies[Math.Min(CommandsAccepted-23," + s(n - 1) + b")];"),
    ]


def port_model(strict: bytes, n: int) -> bytes:
    if not 1 <= n <= 255:
        raise ValueError("AES block count out of range")
    if n == BASE:
        return strict
    for old, new in _edits(n):
        if strict.count(old) != 1:
            raise ValueError("aes port anchor must appear exactly once: " + old[:60].decode())
        strict = strict.replace(old, new)
    return strict


def port_fixture(board: bytes, fixture_hex: str) -> bytes:
    """Replace the 2.4 aesInitializationHex with a derived, AES-verified one."""
    key = b'    aesInitializationHex: "'
    if board.count(key) != 1:
        raise ValueError("board must hold exactly one AES fixture")
    start = board.index(key) + len(key)
    end = board.index(b'"', start)
    if len(fixture_hex) % 118 or not all(c in "0123456789abcdef" for c in fixture_hex):
        raise ValueError("fixture must be whole 59-byte request/response pairs")
    return board[:start] + fixture_hex.encode() + board[end:]


def verify_fixture(fixture_hex: str) -> int:
    """Re-check every pair offline exactly as Blackwall's constructor does."""
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    data = bytes.fromhex(fixture_hex)
    if len(data) % 59:
        raise ValueError("partial pair")
    for n in range(len(data) // 59):
        req, rsp = data[n * 59:n * 59 + 36], data[n * 59 + 36:n * 59 + 59]
        if req[:4] != bytes.fromhex("01172020") or rsp[:7] != bytes.fromhex("040e1401172000"):
            raise ValueError(f"pair {n}: not an LE Encrypt request/success")
        enc = Cipher(algorithms.AES(req[4:20][::-1]), modes.ECB()).encryptor()
        if (enc.update(req[20:36][::-1]) + enc.finalize())[::-1] != rsp[7:]:
            raise ValueError(f"pair {n}: reply is not AES of the request")
    return len(data) // 59
