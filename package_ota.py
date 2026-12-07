"""Rebuild an official EVENOTA bundle with a modified main image (for emulator and offline tests).

    python3 package_ota.py bundle.evenota main-ar.bin out.evenota [--version 2.5.0.14]

Only the main component changes: its preamble length/CRC32, component CRC32C and
table entry. Every other component stays byte-identical. Installing the result on
glasses is outside this project's tested scope (see README, Safety).
"""
import argparse
import hashlib
import struct
import zlib
from pathlib import Path

import evenota
from versions import LATEST, VERSIONS

MAIN = "ota/s200_firmware_ota.bin"


def rebuild(bundle, main, version=LATEST):
    spec = VERSIONS[version]
    if hashlib.sha256(bundle).hexdigest() != spec["bundle_sha256"]:
        raise ValueError(f"not the official {version} bundle")
    original = evenota.components(bundle)
    count = struct.unpack_from("<I", bundle, 8)[0]
    entries = [struct.unpack_from("<4I", bundle, 64 + 16 * i) for i in range(count)]
    index = next(i for i, e in enumerate(entries)
                 if bundle[e[1] + 48:e[1] + 128].split(b"\0")[0].decode() == MAIN)
    if index != count - 1:
        raise ValueError("main is not the last component; refusing to move other components")
    old_payload = original[MAIN]
    if main[:8] != old_payload[32:40]:
        raise ValueError("main reset vectors differ from the official image")
    payload = bytearray(old_payload[:32]) + main
    flags = struct.unpack_from("<I", payload, 0)[0] & 0xFF000000
    struct.pack_into("<I", payload, 0, flags | len(payload))
    struct.pack_into("<I", payload, 4, zlib.crc32(payload[8:]))
    crc = evenota.crc32c(payload)
    _, offset, _, _ = entries[index]
    header = bytearray(bundle[offset:offset + 128])
    struct.pack_into("<II", header, 8, len(payload), crc)
    result = bytearray(bundle[:offset]) + header + payload
    type_id = entries[index][0]
    struct.pack_into("<4I", result, 64 + 16 * index, type_id, offset, 128 + len(payload), crc)
    boot, extracted = evenota.boot_and_main(bytes(result))
    if extracted != main or evenota.components(bytes(result)).keys() != original.keys():
        raise AssertionError("round trip failed")
    for name, data in evenota.components(bytes(result)).items():
        if name != MAIN and data != original[name]:
            raise AssertionError(f"{name} changed")
    return bytes(result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("main", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--version", default=LATEST, choices=sorted(VERSIONS))
    args = parser.parse_args()
    data = rebuild(args.bundle.read_bytes(), args.main.read_bytes(), args.version)
    with args.output.open("xb") as stream:
        stream.write(data)
    print(args.output, len(data), hashlib.sha256(data).hexdigest())
