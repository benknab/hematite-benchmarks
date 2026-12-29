"""Reconstruct Casa's funding window from Core, without wallet data."""
import os
import hashlib
import http.client
import json
from pathlib import Path
import random
import subprocess
import sys

from probe import core, SEED


def build(out):
    ip = json.loads(subprocess.check_output(["docker", "inspect", os.environ["CORE_CONTAINER"]]))[0]["NetworkSettings"]["Networks"][os.environ["CORE_NETWORK"]]["IPAddress"]
    conn = http.client.HTTPConnection(ip, 8332, timeout=90)
    tip = json.loads(core("getblockchaininfo"))
    candidates = {}
    hashes = []
    block = core("getblockhash", 599900)
    for height in range(599900, 600101):
        conn.request("GET", f"/rest/block/{block}.json")
        res = conn.getresponse()
        if res.status != 200:
            raise RuntimeError((height, res.status))
        data = json.loads(res.read())
        assert data["height"] == height and data["hash"] == block
        hashes.append(block)
        for tx in data["tx"]:
            for vout in tx["vout"]:
                script = vout["scriptPubKey"]
                if "address" not in script or not vout["value"]:
                    continue
                key = hashlib.sha256(bytes.fromhex(script["hex"])).hexdigest()
                if key not in candidates:
                    candidates[key] = (height, tx["txid"], vout["n"], script["type"],
                                       len(tx["vin"]), len(tx["vout"]))
        block = data["nextblockhash"]
    conn.close()
    assert hashes[-1] == core("getblockhash", 600100)
    assert core("getblockhash", tip["blocks"]) == tip["bestblockhash"]
    sample = random.Random(SEED).sample(sorted(candidates), 4096)
    payload = dict(seed=SEED, height=tip["blocks"], block=tip["bestblockhash"],
                   hashes=hashes, unique=len(candidates),
                   used=[dict(script=k, height=candidates[k][0], txid=candidates[k][1],
                              pos=candidates[k][2], kind=candidates[k][3],
                              inputs=candidates[k][4], outputs=candidates[k][5]) for k in sample],
                   empty=[hashlib.sha256(f"empty:{SEED}:{i}".encode()).hexdigest()
                          for i in range(1024)])
    encoded = json.dumps(payload, sort_keys=True).encode()
    with (out / "corpus.json").open("xb") as f:
        f.write(encoded)
    print(len(hashes), len(candidates), len(sample), hashlib.sha256(encoded).hexdigest())


if __name__ == "__main__":
    build(Path(sys.argv[1]))
