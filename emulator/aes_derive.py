"""Derive a firmware's own LE Encrypt (AES) inputs inside the emulator.

Blackwall's EM9305 peer replays 32 LE Encrypt commands captured from 2.4.
2.5 hashes a slightly different GATT database, so its last block differs and
the strict peer stops.  This *derivation-only* patch lets the peer accept the
firmware's own LE Encrypt inputs and answers each with real AES-128-ECB of
those inputs -- exactly what a real Bluetooth controller does, nothing faked.

The captured pairs are then pinned as an ordinary fixed fixture and checked by
Blackwall's own constructor (which re-verifies every reply with AES), so the
final safety runs use the unmodified strict model.
"""

from __future__ import annotations

MARK = b"G2_AES_DERIVED"

CAN_OLD = (b"return Position+length<=chunkSize && written.Count+length<=CurrentCommand.Length"
           b" && Enumerable.Range(0,length).All(i=>(byte)(word>>(8*i))==CurrentCommand[written.Count+i]);")
CAN_NEW = (b"return Position+length<=chunkSize && written.Count+length<=CurrentCommand.Length"
           b" && Enumerable.Range(0,length).All(i=>(byte)(word>>(8*i))==CurrentCommand[written.Count+i]"
           b" || DeriveAes && written.Count+i>=4 || DeriveAdvertising);")

DONE_OLD = b"if(written.Count==CurrentCommand.Length) { accepted.Add(Hex(written));CommandsAccepted++;phase=Phase.ReplyQueued; }"
DONE_NEW = (b"if(written.Count==CurrentCommand.Length) { if(DeriveAes)DeriveAesReply(); if(DeriveAdvertising)DeriveAdvertisingReply(); accepted.Add(Hex(written));"
            b"CommandsAccepted++;phase=Phase.ReplyQueued; }")

ANCHOR = b"        private static string Hex(System.Collections.Generic.IEnumerable<byte> values)"
EXTRA = b"""        // G2_AES_DERIVED: derivation-only, see emulator/aes_derive.py
        private bool DeriveAes=>runtimeWriteKind==0 && HasAesInitializationScenario && CommandsAccepted>=22 && CommandsAccepted<54;
        private bool DeriveAdvertising=>runtimeWriteKind==0 && HasAdvertisingInitializationScenario && CommandsAccepted>=54 && CommandsAccepted<59;
        public string AcceptedHex=>string.Join(",",accepted);
        public string WrittenHex=>Hex(written);
        private void DeriveAdvertisingReply()
        {
            // Observation only: records what the firmware sends; a plain success
            // completion lets the next command show. Never used for a verdict.
            advertisingCommands[CommandsAccepted-54]=written.ToArray();
            advertisingReplies[CommandsAccepted-54]=new byte[]{4,14,4,1,written[1],written[2],0};
        }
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
"""

CUR_OLD = b"if(HasAdvertisingInitializationScenario && CommandsAccepted>=54)return advertisingCommands[Math.Min(CommandsAccepted-54,4)];"
CUR_NEW = b"if(DeriveAdvertising)return written.Count>=4?new byte[4+written[3]]:new byte[255];" + CUR_OLD

HCI_OLD = b"'CommandsAccepted','RuntimeEventPending'"
HCI_NEW = b"'CommandsAccepted','AcceptedHex','WrittenHex','RuntimeEventPending'"


def _once(blob: bytes, old: bytes, new: bytes, what: str) -> bytes:
    if blob.count(old) != 1:
        raise ValueError(f"aes derivation: {what} anchor must appear exactly once")
    return blob.replace(old, new)


def patch_model(strict: bytes) -> bytes:
    if MARK in strict:
        raise ValueError("model already patched")
    strict = _once(strict, CAN_OLD, CAN_NEW, "CanExchange")
    strict = _once(strict, DONE_OLD, DONE_NEW, "command completion")
    strict = _once(strict, CUR_OLD, CUR_NEW, "current command")
    return _once(strict, ANCHOR, EXTRA + ANCHOR, "helper")


def patch_runner(run: bytes) -> bytes:
    return _once(run, HCI_OLD, HCI_NEW, "hci diagnostics")
