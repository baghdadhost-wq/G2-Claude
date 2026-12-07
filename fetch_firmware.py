"""Download an official G2 bundle from Even's CDN and the pinned font, verify, extract boot/main.

Everything is written to a private directory outside the repository (default
~/.g2-arabic/<version>). Nothing is kept unless every SHA-256 matches.
"""
import argparse
import hashlib
import os
import urllib.request
from pathlib import Path

from evenota import boot_and_main
from versions import FONT, LATEST, VERSIONS


def sha(data):
    return hashlib.sha256(data).hexdigest()


def download(url, limit=8 << 20):
    request = urllib.request.Request(url, headers={"User-Agent": "g2-arabic"})
    with urllib.request.urlopen(request, timeout=120) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"{url}: larger than expected")
    return data


def checked(data, expected, what):
    if sha(data) != expected:
        raise ValueError(f"{what}: SHA-256 mismatch, refusing to continue")
    return data


def prepare(version, out, bundle=None, font=None):
    spec = VERSIONS[version]
    out.mkdir(parents=True, exist_ok=True)
    os.chmod(out, 0o700)
    data = bundle.read_bytes() if bundle else download(spec["bundle_url"])
    if len(data) != spec["bundle_bytes"]:
        raise ValueError(f"bundle is {len(data)} bytes, expected {spec['bundle_bytes']} (incomplete download?)")
    checked(data, spec["bundle_sha256"], f"official {version} bundle")
    boot, main = boot_and_main(data)
    checked(boot, spec["boot_sha256"], "bootloader")
    checked(main, spec["main_sha256"], "main")
    font_data = checked(font.read_bytes() if font else download(FONT["url"]), FONT["sha256"], "font")
    for name, blob in [("bundle.evenota", data), ("boot.bin", boot), ("main.bin", main),
                       ("NotoSansArabic-Regular.ttf", font_data)]:
        (out / name).write_bytes(blob)
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", default=LATEST, choices=sorted(VERSIONS))
    parser.add_argument("--out", type=Path, help="private output directory")
    parser.add_argument("--bundle", type=Path, help="use an already downloaded official bundle")
    parser.add_argument("--font", type=Path, help="use an already downloaded font")
    args = parser.parse_args()
    target = args.out or Path.home() / ".g2-arabic" / args.version
    print(prepare(args.version, target, args.bundle, args.font))
