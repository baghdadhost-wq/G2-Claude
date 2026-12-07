"""Print the HCI commands the EM9305 peer accepted in a derivation run."""
import re
import sys

text = open(sys.argv[1], encoding="utf-8", errors="replace").read()
found = re.findall(r'"AcceptedHex": "([0-9a-f,]*)"', text)
commands = found[-1].split(",") if found else []
print("DERIVED", sys.argv[2], "commands:", len(commands))
for n, c in enumerate(commands):
    if c.startswith("01172020"):
        print("AES", n - 22, c)
for n, c in enumerate(c for c in commands[22:] if not c.startswith("01172020")):
    print("ADV", n, c)
partial = re.findall(r'"WrittenHex": "([0-9a-f]*)"', text)
print("PARTIAL", sys.argv[2], partial[-1] if partial else None)
