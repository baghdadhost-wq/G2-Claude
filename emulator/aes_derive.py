"""Derive a firmware's own LE Encrypt (AES) inputs inside the emulator.

Blackwall's EM9305 peer replays 32 LE Encrypt commands captured from 2.4
(the AES-CMAC hash of the GATT database).  2.5's database is larger, so the
strict peer stops.  This *derivation-only* patch lets the peer accept up to
MAX LE Encrypt commands and answers each with real AES-128-ECB of the
firmware's own inputs -- exactly what a real Bluetooth controller does.
Derivation ends at the first non-LE-Encrypt command (word mismatch).

The captured requests are then pinned as an ordinary fixture (emulator/
aes_port.py) and re-verified by Blackwall's own constructor, so safety runs
use the strict model.  A derivation run is never a safety verdict.
"""

from __future__ import annotations

from emulator import aes_port

MAX = 64
MARK = b"G2_AES_DERIVED"

CAN_OLD = (b"return Position+length<=chunkSize && written.Count+length<=CurrentCommand.Length"
           b" && Enumerable.Range(0,length).All(i=>(byte)(word>>(8*i))==CurrentCommand[written.Count+i]);")
CAN_NEW = (b"return Position+length<=chunkSize && written.Count+length<=CurrentCommand.Length"
           b" && Enumerable.Range(0,length).All(i=>(byte)(word>>(8*i))==CurrentCommand[written.Count+i]"
           b" || DeriveAes && written.Count+i>=4);")

DONE_OLD = b"if(written.Count==CurrentCommand.Length) { accepted.Add(Hex(written));CommandsAccepted++;phase=Phase.ReplyQueued; }"
DONE_NEW = (b"if(written.Count==CurrentCommand.Length) { if(DeriveAes)DeriveAesReply(); accepted.Add(Hex(written));"
            b"CommandsAccepted++;phase=Phase.ReplyQueued; }")

ANCHOR = b"        private static string Hex(System.Collections.Generic.IEnumerable<byte> values)"
EXTRA = b"""        // G2_AES_DERIVED: derivation-only, see emulator/aes_derive.py
        private bool DeriveAes=>runtimeWriteKind==0 && HasAesInitializationScenario && CommandsAccepted>=22 && CommandsAccepted<22+%d;
        public string AcceptedHex=>string.Join(",",accepted);
        public string WrittenHex=>Hex(written);
        private void DeriveAesReply()
        {
            var request=written.ToArray();
            using(var aes=System.Security.Cryptography.Aes.Create())
            {
                aes.Mode=System.Security.Cryptography.CipherMode.ECB;aes.Padding=System.Security.Cryptography.PaddingMode.None;
                aes.Key=request.Skip(4).Take(16).Reverse().ToArray();
                using(var encryptor=aes.CreateEncryptor())
                {
                    var cipher=encryptor.TransformFinalBlock(request.Skip(20).Take(16).Reverse().ToArray(),0,16).Reverse();
                    aesCommands[CommandsAccepted-22]=request;
                    aesReplies[CommandsAccepted-22]=new byte[]{4,14,20,1,23,32,0}.Concat(cipher).ToArray();
                }
            }
        }
""" % MAX

HCI_OLD = b"'CommandsAccepted','RuntimeEventPending'"
HCI_NEW = b"'CommandsAccepted','AcceptedHex','WrittenHex','RuntimeEventPending'"


def _once(blob: bytes, old: bytes, new: bytes, what: str) -> bytes:
    if blob.count(old) != 1:
        raise ValueError(f"aes derivation: {what} anchor must appear exactly once")
    return blob.replace(old, new)


def patch_model(strict: bytes) -> bytes:
    if MARK in strict:
        raise ValueError("model already patched")
    strict = aes_port.port_model(strict, MAX)
    strict = _once(strict, CAN_OLD, CAN_NEW, "CanExchange")
    strict = _once(strict, DONE_OLD, DONE_NEW, "command completion")
    return _once(strict, ANCHOR, EXTRA + ANCHOR, "helper")


def patch_board(board: bytes) -> bytes:
    """Placeholder fixture of MAX valid pairs (pair 0 repeated); each slot is
    overwritten by the firmware's own request and its real AES reply."""
    key = b'    aesInitializationHex: "'
    start = board.index(key) + len(key)
    first = board[start:start + 118].decode()
    return aes_port.port_fixture(board, first * MAX)


def patch_runner(run: bytes) -> bytes:
    return _once(run, HCI_OLD, HCI_NEW, "hci diagnostics")
