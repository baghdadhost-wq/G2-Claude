"""Gate 2: from inside the *installed Arabic* 2.5 main, rewrite the whole main
region of MRAM with the official stock 2.5 main, page by page, using the
firmware's own MRAM write callback and its own OTA readback verifier.

Ported from Blackwall's stock-main MRAM probe (tools/run_stock_main_mram_probe.py,
"--boot-restore", which did the same for 2.4's 39-page boot region):

* every 2.4 address in Blackwall's probe model is replaced by its 2.5
  equivalent, each located by a unique relocation-tolerant code window
  (tools/port_addresses.py), listed in RESTORE_PORT below;
* the only modelled part is still the boot-ROM program entry 0x0200ff20; it
  accepts exactly the consecutive page requests declared for this batch;
* the SRAM state is the Arabic main's own state at the end of its emulator
  boot (cadence-after-sram.bin), so the callback, its ops table (0x20000394)
  and the device-info cache are the running firmware's.

The main region is rewritten in batches because the payload has to sit in
SRAM below the firmware's OTA read buffer.  Nothing here touches hardware.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BW = ROOT / "blackwall"
sys.path.insert(0, str(BW / "tools"))
from verify_rom_power_lifecycle import block  # noqa: E402

IMAGE = "ghcr.io/hmmhmmhm/blackwall-renode@sha256:4f5f20c390e8c0d2b6336cdb708023cd2110e98ebaed9ae59f995bc057cbc0f8"
MRAM, MAIN = 0x400000, 0x438000
PAYLOAD, CALLER = 0x20240000, 0x20010000
PAGE = 4096
DELAY = bytes.fromhex("0138fdd17047")

# 2.4.0.24 -> 2.5.0.14 (unique code-window matches; see module docstring).
RESTORE_PORT = {
    0x4F5864: 0x4F9134, 0x488D34: 0x48A334, 0x5C69F8: 0x5D185C, 0x5C6994: 0x5D17F8,
    0x494AAE: 0x4961BE, 0x5C2226: 0x5CD08A, 0x494B00: 0x496210, 0x5791E8: 0x582630,
    0x480DC8: 0x4823C8, 0x446AB4: 0x446AE8, 0x480C14: 0x482214, 0x5C69D0: 0x5D1834,
    0x5C69B2: 0x5D1816, 0x4F5836: 0x4F9106, 0x495ED2: 0x4975E2, 0x495ED6: 0x4975E6,
    0x446B0E: 0x446B42,
}
READ_BUFFER = {"old": 0x203214A0, "new": 0x203220A0}   # literal of the 2.5 verifier
OPS_TABLE = 0x20000394                                  # read callback at +0x18 in both
DELAY_LITERAL = 0x7D9B3E                                # 2.5 copy of the ITCM delay loop


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def class_source(source: str, name: str) -> str:
    start = source.index("    public sealed class " + name)
    brace = source.index("{", start)
    depth, end = 1, brace + 1
    while depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    return "namespace Antmicro.Renode.Peripherals.Miscellaneous\n{\n" + source[start:end] + "\n}\n"


def _sub(text: str, old: str, new: str, count: int = 1) -> str:
    if text.count(old) != count:
        raise ValueError(f"restore port anchor {old!r} found {text.count(old)}x")
    return text.replace(old, new)


def model_source(running_end: int, base_words: int, pages: int) -> str:
    probe = (BW / "tools/renode-stock-main-mram-probe.cs").read_text()
    for old, new in RESTORE_PORT.items():
        probe = probe.replace(f"0x{old:x}", f"0x{new:x}")
    probe = _sub(probe, "pc<0x7bf564", f"pc<0x{running_end:x}")
    probe = _sub(probe, "RomCalls<39 && offset==0x4000+RomCalls*1024",
                 f"RomCalls<{pages} && offset==0x{base_words:x}+RomCalls*1024")
    probe = _sub(probe, f"0x{READ_BUFFER['old']:x}", f"0x{READ_BUFFER['new']:x}")
    for old in RESTORE_PORT:
        if f"0x{old:x}" in probe:
            raise ValueError("unported 2.4 address left in the probe model")
    strict = (BW / "tools/renode-strict-mmio.cs").read_text()
    pos = strict.index("    public sealed class BlackwallChipIdentity")
    chip = strict[strict.rfind("namespace Antmicro.", 0, pos):strict.index("\nnamespace Antmicro.", pos)]
    return ((BW / "tools/renode-recovery-writer-fixture.cs").read_text() + block(strict) + chip
            + class_source(strict, "BlackwallHalStorage") + class_source(strict, "BlackwallMcuClock") + probe)


def caller_source(start: int, pages: int) -> str:
    end = start + pages * PAGE
    return f""".syntax unified
.thumb
.cpu cortex-m55
.global _start
.global done
.global page_verified
_start:
 ldr r8, =0x{start:x}
 ldr r9, =0x{PAYLOAD:x}
 ldr r10, =0x{end:x}
 movs r7, #0
page_loop:
 mov r0, r8
 mov r1, r9
 ldr r2, ={PAGE}
 ldr r4, =0x{RESTORE_PORT[0x5C69F8] | 1:x}
 blx r4
 mov r5, r0
 mov r0, r8
 mov r1, r9
 ldr r2, ={PAGE}
 ldr r3, =0x{OPS_TABLE:x}
 ldr r4, =0x{RESTORE_PORT[0x446AB4] | 1:x}
 blx r4
page_verified:
 mov r6, r0
 cmp r0, #0
 bne done
 adds r7, #1
 add.w r8, r8, #{PAGE}
 add.w r9, r9, #{PAGE}
 cmp r8, r10
 bne page_loop
done:
 b done
 .ltorg
"""


BOARD = """cpu: CPU.CortexM @ sysbus
    cpuType: "cortex-m55"
    nvic: nvic
nvic: IRQControllers.NVIC @ sysbus 0xe000e000
    systickFrequency: 1000000
mram: Miscellaneous.BlackwallProtectedMram @ sysbus 0x400000
    size: 0x400000
sram: Memory.MappedMemory @ sysbus 0x20000000
    size: 0x380000
rom: Memory.MappedMemory @ sysbus 0x0200f000
    size: 0x1000
control: Miscellaneous.BlackwallRecoveryMramControl @ sysbus 0x40014000
power: Miscellaneous.BlackwallStockMainMramProbe @ sysbus 0x40020000
    cpu: cpu
    romStatus: 0
    corruptReadback: false
    powerReady: true
    chipProfile: true
    delayProfile: true
    bootRestore: true
chip_id: Miscellaneous.BlackwallStockMainChipIdentity @ sysbus 0xe00fefe0
    owner: power
itcm: Memory.MappedMemory @ sysbus 0x0
    size: 0x400
"""

RUNTIME = """import json,time
from System.IO import File
from Antmicro.Renode.Core import EmulationManager
m=monitor.Machine;cpu=m['sysbus.cpu'];p=m['sysbus.power'];b=m.SystemBus
p.ObserveVerified(VERIFIED)
p.Start(0x20010000,DONE)
EmulationManager.Instance.CurrentEmulation.StartAll();deadline=time.time()+900
while not cpu.IsHalted and not m.IsPaused and time.time()<deadline:time.sleep(0.01)
m.Pause()
File.WriteAllBytes('/work-output/final-mram.bin',b.ReadBytes(0x400000,0x400000,True))
File.WriteAllBytes('/work-output/verified-pages.bin',p.ReadbackBytes.ToArray())
answer=dict(pages_verified=int(cpu.GetRegister(7).RawValue),rows=[[int(v) for v in r] for r in p.VerificationRows],completed=bool(p.Completed),rom_calls=int(p.RomCalls),rom_attempts=int(p.RomAttempts),programmed_bytes=int(p.ProgrammedBytes),delay_calls=int(p.DelayCalls),delay_returns=int(p.DelayReturns),info_returned=bool(p.InfoReturned),info_mram_size=int(p.InfoMramSize),primask=int(cpu.GetRegister(28).RawValue),stack=int(cpu.GetRegister(13).RawValue),cfsr=int(b.ReadDoubleWord(0xe000ed28)),hfsr=int(b.ReadDoubleWord(0xe000ed2c)),violations=int(p.Violations),failure=str(p.Failure),failure_address=int(p.FailureAddress),hits=dict((hex(int(x.Key)),int(x.Value)) for x in p.Hits),pc=int(cpu.PC.RawValue))
File.WriteAllText('/work-output/result.json',json.dumps(answer))
"""


def run_batch(work: Path, mram: bytes, sram: bytes, payload: bytes, start: int, running_end: int) -> tuple[dict, bytes]:
    pages = len(payload) // PAGE
    work.mkdir(parents=True)
    out = work / "exports"
    out.mkdir()
    out.chmod(0o777)
    (work / "model.cs").write_text(model_source(running_end, (start - MRAM) // 4, pages))
    (work / "caller.S").write_text(caller_source(start, pages))
    (work / "caller.ld").write_text("ENTRY(_start)\nSECTIONS { . = 0x20010000; .text : { *(.text*) } }\n")
    subprocess.run(["clang", "--target=arm-none-eabi", "-mcpu=cortex-m55", "-mthumb", "-nostdlib",
                    "-fuse-ld=lld", "-Wl,-T," + str(work / "caller.ld"), str(work / "caller.S"),
                    "-o", str(work / "caller.elf")], check=True)
    subprocess.run(["llvm-objcopy", "-O", "binary", str(work / "caller.elf"), str(work / "caller.bin")], check=True)
    syms = {line.split()[-1]: int(line.split()[0], 16) for line in subprocess.run(
        ["llvm-nm", str(work / "caller.elf")], check=True, capture_output=True, text=True).stdout.splitlines()}
    (work / "board.repl").write_text(BOARD)
    (work / "run.py").write_text(RUNTIME.replace("DONE", hex(syms["done"])).replace("VERIFIED", hex(syms["page_verified"])))
    (work / "payload.bin").write_bytes(payload)
    (work / "delay.bin").write_bytes(DELAY)
    (work / "mram.bin").write_bytes(mram)
    (work / "sram.bin").write_bytes(sram)
    (work / "probe.resc").write_text(
        'include @/work/model.cs\nmach create "g2-restore"\nmachine LoadPlatformDescription @/work/board.repl\n'
        'sysbus LoadBinary @/work/mram.bin 0x400000\nsysbus LoadBinary @/work/sram.bin 0x20000000\n'
        f'sysbus LoadBinary @/work/payload.bin 0x{PAYLOAD:x}\nsysbus LoadBinary @/work/caller.bin 0x{CALLER:x}\n'
        'sysbus LoadBinary @/work/delay.bin 0x40\ninclude @/work/run.py\nquit\n')
    for f in work.iterdir():
        f.chmod(0o755 if f.is_dir() else 0o644)
    out.chmod(0o777)
    with (work / "renode.log").open("wb") as log:
        subprocess.run(["docker", "run", "--rm", "--platform", "linux/arm64", "--network", "none",
                        "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                        "--volume", f"{work}:/work:ro", "--volume", f"{out}:/work-output:rw",
                        IMAGE, "--disable-gui", "--console", "-p", "-e", "quit", "/work/probe.resc"],
                       stdout=log, stderr=subprocess.STDOUT, check=False, timeout=1800)
    result = json.loads((out / "result.json").read_text()) if (out / "result.json").exists() else {"error": "no result"}
    final = (out / "final-mram.bin").read_bytes() if (out / "final-mram.bin").exists() else b""
    return result, final


def main() -> int:
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument("--boot", type=Path, required=True)
    a.add_argument("--stock", type=Path, required=True, help="official 2.5 main to restore")
    a.add_argument("--installed", type=Path, required=True, help="Arabic main currently installed")
    a.add_argument("--sram", type=Path, required=True, help="cadence-after-sram.bin of the installed main's boot")
    a.add_argument("--output", type=Path, required=True)
    a.add_argument("--batch", type=int, default=200)
    args = a.parse_args()
    from versions import VERSIONS
    v = VERSIONS["2.5.0.14"]
    boot, stock, installed = args.boot.read_bytes(), args.stock.read_bytes(), args.installed.read_bytes()
    if sha(boot) != v["boot_sha256"] or sha(stock) != v["main_sha256"]:
        raise ValueError("official 2.5 boot and main required")
    if stock[DELAY_LITERAL - MAIN:DELAY_LITERAL - MAIN + 6] != DELAY or installed[:8] != stock[:8]:
        raise ValueError("unexpected main images")
    sram = args.sram.read_bytes()
    if len(sram) != 0x380000:
        raise ValueError("full SRAM snapshot required")
    if struct.unpack_from("<I", sram, OPS_TABLE + 0x18 - 0x20000000)[0] != RESTORE_PORT[0x5C69D0] | 1:
        raise ValueError("SRAM snapshot does not hold the 2.5 OTA ops table")
    max_pages = (READ_BUFFER["new"] - PAYLOAD) // PAGE
    if not 1 <= args.batch <= max_pages:
        raise ValueError(f"batch must be 1..{max_pages} pages")

    # Initial MRAM: bootloader + installed Arabic main (rest zero: undefined bytes
    # outside the official bundle are not guessed).
    mram = bytearray(0x400000)
    mram[0x10000:0x10000 + len(boot)] = boot
    mram[MAIN - MRAM:MAIN - MRAM + len(installed)] = installed
    # Restore target: stock main, then zeros over whatever the Arabic build appended.
    span = max(len(stock), len(installed))
    span = (span + PAGE - 1) // PAGE * PAGE
    target = stock + bytes(span - len(stock))
    expected = bytearray(mram)
    expected[MAIN - MRAM:MAIN - MRAM + span] = target
    running_end = MAIN + len(installed)

    args.output.mkdir(parents=True, exist_ok=False)
    report = {"pages": span // PAGE, "batches": [], "installed_sha256": sha(installed),
              "stock_sha256": sha(stock), "sram_sha256": sha(sram)}
    current = bytes(mram)
    ok = True
    for first in range(0, span // PAGE, args.batch):
        count = min(args.batch, span // PAGE - first)
        start = MAIN + first * PAGE
        payload = target[first * PAGE:(first + count) * PAGE]
        result, final = run_batch(args.output / f"batch-{first:04d}", current, sram, payload, start, running_end)
        rows = result.get("rows", [])
        good = (bool(final) and result.get("completed") and result.get("pages_verified") == count
                and len(rows) == count and all(r[2:] == [0, 0, 0] for r in rows)
                and result.get("violations") == 0 and result.get("cfsr") == 0 and result.get("hfsr") == 0
                and result.get("rom_calls") == count and result.get("programmed_bytes") == count * PAGE
                and final[start - MRAM:start - MRAM + count * PAGE] == payload
                and final[:start - MRAM] == current[:start - MRAM]
                and final[start - MRAM + count * PAGE:] == current[start - MRAM + count * PAGE:])
        report["batches"].append({"first_page": first, "pages": count, "ok": bool(good),
                                  **{k: result.get(k) for k in ("pages_verified", "rom_calls", "violations",
                                                                 "failure", "failure_address", "cfsr", "hfsr",
                                                                 "delay_calls", "info_mram_size", "pc", "error")}})
        print("RESTORE batch", first, count, "ok" if good else "FAIL", {k: result.get(k) for k in (
            "pages_verified", "rom_calls", "violations", "failure", "failure_address", "pc", "error")}, flush=True)
        if not good:
            ok = False
            break
        current = final
    restored = current[MAIN - MRAM:MAIN - MRAM + len(stock)]
    report.update(main_equals_stock=restored == stock, mram_equals_expected=current == bytes(expected), passed=ok and current == bytes(expected))
    (args.output / "report.json").write_text(json.dumps(report, indent=2))
    print("GATE2", "PASS" if report["passed"] else "FAIL", "pages", span // PAGE,
          "main_equals_stock", report["main_equals_stock"], flush=True)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    raise SystemExit(main())
