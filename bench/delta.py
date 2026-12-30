"""Check new funding against Core, advancing only known unspent funding."""
import os
import hashlib
import http.client
import json
from pathlib import Path
import subprocess

data = json.load(open("canonical.json"))
scripts = {r["script"]: r for r in data["scripts"]}
ip = json.loads(subprocess.check_output(["docker", "inspect", os.environ["CORE_CONTAINER"]]))[0]["NetworkSettings"]["Networks"][os.environ["CORE_NETWORK"]]["IPAddress"]
conn = http.client.HTTPConnection(ip, 8332, timeout=90)


def get(path):
    conn.request("GET", "/rest/"+path+".json")
    response = conn.getresponse()
    assert response.status == 200
    return json.loads(response.read())


info = get("chaininfo")
prev = data["block"]
new = {}
for h in range(data["height"]+1, info["blocks"]+1):
    block = get("blockhashbyheight/"+str(h))["blockhash"]
    body = get("block/"+block)
    assert body["previousblockhash"] == prev and body["height"] == h
    prev = block
    for tx in body["tx"]:
        touched = set()
        for vin in tx["vin"]:
            out = vin.get("txid"), vin.get("vout")
            if out in new:
                key, value = new.pop(out)
                scripts[key]["balance"] -= value
                scripts[key]["utxos"] -= 1
                touched.add(key)
        for v in tx["vout"]:
            key = hashlib.sha256(bytes.fromhex(v["scriptPubKey"]["hex"])).hexdigest()
            if key in scripts:
                value = round(v["value"]*1e8)
                print(h, tx["txid"], key, value)
                new[tx["txid"], v["n"]] = key, value
                scripts[key]["balance"] += value
                scripts[key]["utxos"] += 1
                touched.add(key)
        for key in touched:
            scripts[key]["history"] += 1
assert prev == info["bestblockhash"]
data.update(height=info["blocks"], block=prev)
Path("current.json").write_text(json.dumps(data, sort_keys=True))
