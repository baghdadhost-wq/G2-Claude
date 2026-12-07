"""Summarise one Blackwall run log: first boot phase, wire stages, screen, faults."""
import json
import sys

wire = boot = screen = None
for line in open(sys.argv[1], encoding="utf-8", errors="replace"):
    for tag in ("BLACKWALL_BOOT_WIRE ", "BLACKWALL_BOOT_RESET ", "BLACKWALL_BOOT_SCREEN "):
        if line.startswith(tag):
            try:
                value = json.loads(line[len(tag):])
            except ValueError:
                continue
            if tag.startswith("BLACKWALL_BOOT_WIRE"):
                wire = value
            elif tag.startswith("BLACKWALL_BOOT_RESET"):
                boot = value
            else:
                screen = value
if boot:
    bad = [g for g in boot.get("guards", []) if g.get("accesses")]
    print("boot: stop", boot.get("stop_reason"), "pc", hex(boot.get("pc", 0)), "cfsr", boot.get("cfsr"),
          "hfsr", boot.get("hfsr"), "instructions", boot.get("instructions"), "guards", bad)
if wire:
    print("wire: completed", wire.get("completed"), "error", wire.get("error"))
    for s in wire.get("stages", []):
        print("  stage", s.get("ms"), "fired", s.get("fired"), "clean", s.get("clean"),
              "pc", hex(s["state"]["registers"][15]) if s.get("state") else None,
              "ticks", s.get("state", {}).get("ticks"), "instructions", s.get("state", {}).get("instructions"))
    print("  requests", len(wire.get("requests", [])), "replies", len(wire.get("replies", [])),
          "first_complete_stop", wire.get("first_complete_stop"))
if wire and wire.get("pc_samples"):
    from collections import Counter
    print("  pc samples (pc, lr, r0, r1):")
    for s in wire["pc_samples"]:
        print("   ", " ".join(hex(v) for v in s))
    print("  top pcs:", Counter(hex(s[0]) for s in wire["pc_samples"]).most_common(8))
if screen:
    print("screen:", {k: screen.get(k) for k in ("captures", "has_detail", "nonzero", "fault")})
