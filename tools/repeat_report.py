"""Gate 5: every repeated run must reach the same verdict, the same screen as
stock, and no faults or model violations."""
import hashlib
import json
import sys
from pathlib import Path

ok = True
rows = []
for folder in map(Path, sys.argv[1:]):
    c = json.loads((folder / "comparison.json").read_text())
    shots = {k: hashlib.sha256((folder / k / "complete-screen.bin").read_bytes()).hexdigest()
             if (folder / k / "complete-screen.bin").exists() else None for k in ("stock", "candidate")}
    v = c["verdict"]
    good = (v["emulator_ran"] and v["same_stop_reason"] and v["candidate_clean"]
            and c["candidate"]["stop_reason"] == "wire-complete"
            and shots["stock"] and shots["stock"] == shots["candidate"])
    ok &= bool(good)
    rows.append((folder.name, c["stock"]["stop_reason"], c["candidate"]["stop_reason"], shots["candidate"], good))
for r in rows:
    print("REPEAT", *r)
screens = {r[3] for r in rows}
ok &= len(screens) == 1
print("GATE5", "PASS" if ok else "FAIL", "runs", len(rows), "distinct screens", len(screens))
sys.exit(0 if ok else 1)
