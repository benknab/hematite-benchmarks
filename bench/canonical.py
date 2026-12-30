"""Freeze upstream query strata from the completed index and Core REST."""
import os
import hashlib
import http.client
import json
from pathlib import Path
import random
import subprocess

root = Path(os.environ["SSD_MOUNT"]) / "hematite-19eb5c7-undo/mainnet"
live = Path("../live-20261229T230536Z")
data = json.loads((live / "corpus.json").read_bytes())
rng = random.Random(data["seed"])
ip = json.loads(subprocess.check_output(["docker", "inspect", os.environ["CORE_CONTAINER"]]))[0]["NetworkSettings"]["Networks"][os.environ["CORE_NETWORK"]]["IPAddress"]
conn = http.client.HTTPConnection(ip, 8332, timeout=90)
segments = [line.split() for line in (root / "manifest").read_text().splitlines()
            if line.startswith("segment ")]
scripts = []
rows = data["used"] + [dict(script=s) for s in data["empty"]]
stats = [r for r in map(json.loads, (live / "classify.jsonl").read_text().splitlines())
         if "case" in r]
for label, lo, hi, count in [("empty", 0, 0, 500), ("normal", 1, 50, 500),
                              ("active", 100, 500, 200), ("heavy", 1000, 10**10, 50)]:
    selected = [dict(rows[r["case"]], **r, group=label) for r in stats
                if lo <= r["history"] <= hi and not r["mempool"]][:count]
    assert len(selected) == count
    scripts.extend(selected)

cases = []
for h in rng.sample(range(1, data["height"]-144), 1000):
    _, ident, first, _, _ = next(s for s in segments if int(s[2]) <= h < int(s[2])+int(s[3]))
    with (root / f"{ident}.seg").open("rb") as f:
        f.seek(96 + (h-int(first))*144)
        header = f.read(80)
    block = hashlib.sha256(hashlib.sha256(header).digest()).digest()[::-1].hex()
    conn.request("GET", f"/rest/block/{block}.json")
    response = conn.getresponse()
    assert response.status == 200
    body = json.loads(response.read())
    assert body["height"] == h and body["hash"] == block
    tx = rng.choice(body["tx"])
    cases.append(dict(height=h, block=block, header=header.hex(), txid=tx["txid"],
                      digest=hashlib.sha256(bytes.fromhex(tx["hex"])).hexdigest(),
                      coinbase="coinbase" in tx["vin"][0], inputs=len(tx["vin"]),
                      witness=any("txinwitness" in v for v in tx["vin"]),
                      taproot=any(v["scriptPubKey"]["type"] == "witness_v1_taproot" for v in tx["vout"])))
assert len({r["txid"] for r in cases}) == 1000
encoded = json.dumps(dict(seed=data["seed"], height=data["height"], block=data["block"],
                          cases=cases, scripts=scripts), sort_keys=True).encode()
with open("canonical.json", "xb") as f:
    f.write(encoded)
print(hashlib.sha256(encoded).hexdigest(), {k: sum(bool(r[k]) for r in cases)
      for k in ("coinbase", "witness", "taproot")}, max(r["inputs"] for r in cases))
