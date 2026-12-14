"""Boot stock and Arabic main images of the same official release on Blackwall's pinned board.

    python3 bench.py verify
    python3 bench.py compare --version 2.5.0.14 --boot boot.bin --stock main.bin \
        --candidate main-arabic.bin --output /path/to/new-private-report

The board model, memory fill, scenario and limits come unchanged from the pinned
Blackwall submodule. For releases other than 2.4.0.24 only the main-image
addresses in Blackwall's runtime script are rewritten (emulator/runtime_port.py).
"""
import argparse
import os
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path

from emulator import aes_derive, aes_port
from emulator.runtime_port import port_board, port_runtime
from versions import LATEST, VERSIONS

ROOT = Path(__file__).resolve().parent
BW = ROOT / "blackwall"
HOST_STAGE_SECONDS = 300
PROFILE = BW / "docs/data/original-boot-stock24-profile.json"
PROFILE_HASH = "d12c54784df5da10fdc277c31adc638057299c3a915c719e3da9039d63ba3664"
IMAGE = "ghcr.io/hmmhmmhm/blackwall-renode@sha256:4f5f20c390e8c0d2b6336cdb708023cd2110e98ebaed9ae59f995bc057cbc0f8"
PROFILE_VERSION = "2.4.0.24"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def checked(data, expected, name):
    if digest(data) != expected:
        raise ValueError(f"{name}: SHA-256 mismatch")
    return data


def profile():
    if not PROFILE.exists():
        raise SystemExit("Blackwall missing: run  git submodule update --init")
    spec = json.loads(checked(PROFILE.read_bytes(), PROFILE_HASH, PROFILE.name))
    for name, item in spec["components"].items():
        checked((BW / item["path"]).read_bytes(), item["sha256"], name)
    if spec["assets"]["main"]["sha256"] != VERSIONS[PROFILE_VERSION]["main_sha256"]:
        raise ValueError("Blackwall profile is not the 2.4.0.24 profile this port starts from")
    return spec


def components(spec, version, main_bytes=None):
    files = {}
    for name, item in spec["components"].items():
        files[name] = (BW / item["path"]).read_bytes()
    files["run.py"] = port_runtime(files["run.py"], VERSIONS[PROFILE_VERSION], VERSIONS[version], main_bytes)
    board = next(name for name in files if name.endswith(".repl"))
    files[board] = port_board(files[board], VERSIONS[PROFILE_VERSION], VERSIONS[version])
    # GPU texture sources: Blackwall declares main-image memory up to 0x7c0000,
    # i.e. the 2.4 image end (0x7bf564) rounded up to 64 KiB. Use the same rule
    # for the image actually loaded (2.5 stock already ends at 0x7d9b54).
    length = main_bytes or VERSIONS[version]["main_bytes"]
    bound = min((0x438000 + length + 0xFFFF) & ~0xFFFF, 0x7F8000)
    old_bound = b"(src>=0x438000 && (ulong)src+length<=0x7c0000)"
    if files["strict.cs"].count(old_bound) != 1:
        raise ValueError("GPU texture bound anchor")
    files["strict.cs"] = files["strict.cs"].replace(
        old_bound, b"(src>=0x438000 && (ulong)src+length<=0x%x)" % bound)
    fixture = VERSIONS[version].get("emulator", {}).get("le_encrypt_fixture")
    if fixture and os.environ.get("G2_DERIVE_AES") != "1":
        # Derived GATT-hash LE Encrypt pairs for this release (aes_port.py),
        # re-verified here and again by the strict model's constructor.
        pairs = (ROOT / fixture["path"]).read_text().strip()
        if hashlib.sha256(pairs.encode()).hexdigest() != fixture["sha256"]:
            raise ValueError("LE Encrypt fixture changed")
        n = aes_port.verify_fixture(pairs)
        files["strict.cs"] = aes_port.port_model(files["strict.cs"], n)
        files[board] = aes_port.port_fixture(files[board], pairs)
    # Host wall-clock patience per wire stage (not guest time, not guest state):
    # Blackwall allows 60 s, which a busy renderer on a shared CI runner can
    # exhaust before the guest's 500 ms deadline. Applied equally to stock and
    # candidate; the guest deadline itself is unchanged.
    old_wait = b"end=time.time()+60"
    if files["run.py"].count(old_wait) != 1:
        raise ValueError("runtime host-wait anchor")
    files["run.py"] = files["run.py"].replace(old_wait, b"end=time.time()+HOST_STAGE_SECONDS")
    files["run.py"] = files["run.py"].replace(b"import json,time,clr", b"import json,time,clr\nHOST_STAGE_SECONDS=%d" % HOST_STAGE_SECONDS, 1)
    if os.environ.get("G2_DIAG_PC") == "1":
        # Diagnostic only: split the final 500 ms render stage into 10 ms steps
        # and record the guest PC after each (a coarse execution profile).
        stage = b" advance(500,screen_stop)\n"
        if files["run.py"].count(stage) != 1:
            raise ValueError("render stage anchor")
        files["run.py"] = files["run.py"].replace(stage, (
            b" wire['pc_samples']=[]\n"
            b" for unused in range(150):\n"
            b"  advance(10,screen_stop)\n"
            b"  wire['pc_samples'].append([int(cpu.GetRegister(n).RawValue) for n in range(16)])\n"
            b"  if screen_stop.Stopped:break\n"))
    if os.environ.get("G2_DIAG_GPU") == "1":
        # Diagnostic only: name the texture parameters the GPU model rejects.
        old_msg = b'"Unsupported texture surface");'
        if files["strict.cs"].count(old_msg) != 1:
            raise ValueError("texture message anchor")
        files["strict.cs"] = files["strict.cs"].replace(old_msg, (
            b'"Unsupported texture surface fmt=0x"+textureFormat.ToString("x")+" sampling="+sampling'
            b'+" dstfmt=0x"+(format>>16).ToString("x")+" src=0x"+src.ToString("x")+" sw="+sw+" sh="+sh+" ss="+ss'
            b'+" w="+width+" h="+height+" stride="+stride);'))
    if os.environ.get("G2_DIAG_A8") == "1":
        # Diagnostic only (an assumption, not Blackwall evidence): render NemaGFX
        # format 0x08 as an 8-bit alpha mask filled with the draw colour, the
        # usual A8 glyph semantics. Stock 2.5 never uses it, so Blackwall's
        # model rejects it; this lets us see what a build that does would draw.
        for old_s, new_s in (
                (b"bool a4=textureFormat==0x34,l4=textureFormat==0x35;",
                 b"bool a8=textureFormat==0x08,a4=textureFormat==0x34||a8,l4=textureFormat==0x35;"),
                (b"int sample=(a4 || l4)?((input[sy*(int)ss+sx/2]>>(sx%2==0?4:0))&15)*17:input[sy*(int)ss+sx];",
                 b"int sample=a8?input[sy*(int)ss+sx]:(a4 || l4)?((input[sy*(int)ss+sx/2]>>(sx%2==0?4:0))&15)*17:input[sy*(int)ss+sx];")):
            if files["strict.cs"].count(old_s) != 1:
                raise ValueError("A8 diagnostic anchor")
            files["strict.cs"] = files["strict.cs"].replace(old_s, new_s)
    if os.environ.get("G2_DERIVE_AES") == "1":
        # Derivation run only: never used for a safety verdict (see aes_derive.py).
        files["strict.cs"] = aes_derive.patch_model(files["strict.cs"])
        files[board] = aes_derive.patch_board(files[board])
        files["run.py"] = aes_derive.patch_runner(files["run.py"])
    return files


def execute(work, reference, boot, result):
    result.mkdir()
    # The Renode image runs as an unprivileged user whose UID differs from the
    # host's (e.g. GitHub runners); it must be able to write its reports here.
    result.chmod(0o777)
    cmd = ["docker", "run", "--rm", "--platform", "linux/arm64",
           "--network", "none", "--cap-drop", "ALL", "--security-opt", "no-new-privileges"]
    for path, target, writable in [(work, "/work", False), (reference, "/reference", False),
                                   (boot, "/input-boot.bin", False), (result, "/work-output", True)]:
        cmd += ["--volume", f"{path}:{target}:{'rw' if writable else 'ro'}"]
    cmd += [IMAGE, "--disable-gui", "--console", "-p", "-e", "quit", "/work/probe.resc"]
    with (result / "renode.log").open("wb") as log:
        subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, check=False, timeout=1800)
    report = result / "boot-reset.json"
    return json.loads(report.read_text()) if report.exists() else {"stop_reason": "no report (see renode.log)"}


def compare(args, spec):
    release = VERSIONS[args.version]
    boot = checked(args.boot.read_bytes(), release["boot_sha256"], "bootloader")
    stock = checked(args.stock.read_bytes(), release["main_sha256"], f"stock {args.version} main")
    candidate = args.candidate.read_bytes()
    if len(candidate) < len(stock) or candidate[:8] != stock[:8]:
        raise ValueError("candidate must keep the stock reset vectors and may only grow")
    if len(candidate) > 0x7F8000 - 0x438000:
        raise ValueError("candidate exceeds the MRAM application region")
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    rows = {}
    with tempfile.TemporaryDirectory() as folder:
        base = Path(folder).resolve()
        work, ref = base / "work", base / "reference"
        work.mkdir()
        ref.mkdir()
        for name in ("itcm", "sram"):
            info = spec["assets"][name]
            (ref / (name + "-fill.bin")).write_bytes(checked(bytes([0xa5]) * info["bytes"], info["sha256"], name))
        boot_path = base / "boot.bin"
        boot_path.write_bytes(boot)
        for label, data in [("stock", stock), ("candidate", candidate)]:
            for name, blob in components(spec, args.version, len(data)).items():
                (work / name).write_bytes(blob)
            (ref / "main.bin").write_bytes(data)
            trace = execute(work, ref, boot_path, out / label)
            rows[label] = {"sha256": digest(data), **{k: trace.get(k) for k in (
                "stop_reason", "pc", "points", "policy", "guards", "system_control_violations")}}
    ran = all(isinstance(rows[k].get("pc"), int) for k in ("stock", "candidate"))
    same_stop = ran and rows["stock"]["stop_reason"] == rows["candidate"]["stop_reason"]
    clean = not rows["candidate"].get("system_control_violations") and \
        not (rows["candidate"].get("policy") or {}).get("violations")
    rows["verdict"] = {"version": args.version, "emulator_ran": ran, "same_stop_reason": same_stop,
                       "candidate_clean": ran and clean,
                       "derivation_only": os.environ.get("G2_DERIVE_AES") == "1"
                       or os.environ.get("G2_DIAG_PC") == "1" or os.environ.get("G2_DIAG_GPU") == "1"
                       or os.environ.get("G2_DIAG_A8") == "1"}
    (out / "comparison.json").write_text(json.dumps(rows, indent=2))
    print(json.dumps(rows["verdict"]))
    if rows["verdict"]["derivation_only"]:
        return 1  # a derivation run is never a safety pass
    return 0 if ran and same_stop and clean else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("verify")
    run = commands.add_parser("compare")
    run.add_argument("--version", default=LATEST, choices=sorted(VERSIONS))
    for name in ("boot", "stock", "candidate", "output"):
        run.add_argument("--" + name, required=True, type=Path)
    args = parser.parse_args()
    spec = profile()
    if args.command == "verify":
        for version in VERSIONS:
            components(spec, version)
        print(spec["profile_id"], "verified; runtime derived for", ", ".join(sorted(VERSIONS)))
        return 0
    return compare(args, spec)


if __name__ == "__main__":
    raise SystemExit(main())
