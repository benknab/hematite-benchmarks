"""Use immutable segment offsets for uniform transaction-number draws."""
import bisect
import json
import random
import struct
import sys
from pathlib import Path

root = Path(sys.argv[1])
first = []
total = 0
for line in (root/"manifest").read_text().splitlines():
    if not line.startswith("segment "):
        continue
    with (root/(line.split()[1]+".seg")).open("rb") as f:
        magic, h, count, offset, n = struct.unpack("<8s4I", f.read(24))
        assert magic == b"HEMATIT2" and len(first) == h and offset == total
        f.seek(64+144*count)
        first.extend(struct.unpack(f"<{count}I", f.read(4*count)))
        total += n
tip = len(first)-1
assert tip in (1500, 982219)
rng = random.Random(20270101)
cases = {}
for name, lo in [("height", 1), ("recent", tip-143)]:
    cases[name] = [[h, None] for h in rng.sample(range(lo, tip+1), 32)]
cases["uniform"] = []
for tx in rng.sample(range(total), 32):
    h = bisect.bisect_right(first, tx)-1
    cases["uniform"].append([h, tx-first[h]])
print(json.dumps(dict(tip=tip, total=total, cases=cases)))
