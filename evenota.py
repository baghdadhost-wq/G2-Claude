"""Minimal, strict EVENOTA reader: verifies every component CRC and extracts boot/main."""
import struct
import zlib

MAIN_BASE = 0x438000
NAMES = {
    "ota/s200_firmware_ota.bin": 0, "ota/s200_bootloader.bin": 1, "firmware/touch.bin": 3,
    "firmware/codec.bin": 4, "firmware/ble_em9305.bin": 5, "firmware/box.bin": 6,
}


class BundleError(ValueError):
    pass


def _crc32c_table():
    # Even's non-reflected CRC32C convention (poly 0x1EDC6F41, init 0, no final xor),
    # the same convention used by g2flash and Blackwall.
    table = []
    for byte in range(256):
        crc = byte << 24
        for _ in range(8):
            crc = ((crc << 1) ^ (0x1EDC6F41 if crc & 0x80000000 else 0)) & 0xFFFFFFFF
        table.append(crc)
    return tuple(table)


_TABLE = _crc32c_table()


def crc32c(data):
    crc = 0
    for byte in data:
        crc = ((crc << 8) & 0xFFFFFFFF) ^ _TABLE[((crc >> 24) ^ byte) & 255]
    return crc


def components(data):
    """Return {name: payload} after checking table bounds, names and CRC32C."""
    if len(data) < 80 or data[:8] != b"EVENOTA\0":
        raise BundleError("EVENOTA header missing")
    count = struct.unpack_from("<I", data, 8)[0]
    if not 1 <= count <= 6:
        raise BundleError("component count invalid")
    result = {}
    expected = None
    for index in range(count):
        _, offset, size, crc = struct.unpack_from("<4I", data, 64 + 16 * index)
        first_ok = offset >= 64 + 16 * count if expected is None else offset == expected
        if not first_ok or size < 129 or offset + size > len(data):
            raise BundleError(f"component {index} bounds invalid (file truncated or modified?)")
        header = data[offset:offset + 128]
        length, inner_crc = struct.unpack_from("<II", header, 8)
        name = header[48:].split(b"\0")[0].decode("ascii", "replace")
        if length != size - 128 or NAMES.get(name) != struct.unpack_from("<I", header, 36)[0]:
            raise BundleError(f"component {index} header invalid")
        payload = data[offset + 128:offset + size]
        if crc != inner_crc or crc32c(payload) != crc:
            raise BundleError(f"{name}: CRC32C mismatch")
        result[name] = payload
        expected = offset + size
    if expected != len(data):
        raise BundleError("components do not end at end of file")
    return result


def boot_and_main(data):
    parts = components(data)
    boot = parts["ota/s200_bootloader.bin"]
    payload = parts["ota/s200_firmware_ota.bin"]
    size = struct.unpack_from("<I", payload)[0] & 0xFFFFFF
    if size != len(payload) or struct.unpack_from("<I", payload, 20)[0] != MAIN_BASE:
        raise BundleError("main preamble invalid")
    if zlib.crc32(payload[8:]) != struct.unpack_from("<I", payload, 4)[0]:
        raise BundleError("main preamble CRC mismatch")
    return boot, payload[32:]
