"""Public funding events from Core. Only read JSON and hashes via private REST."""
from collections import Counter
import http.client
import json
import random
import sys
from decimal import Decimal
from client import Client, sha, status

assert __debug__
seed = 2027010301
rng = random.Random(seed)
rest = http.client.HTTPConnection(sys.argv[1],8332,timeout=60)


def get(path):
    rest.request("GET","/rest/"+path)
    r = rest.getresponse()
    b = r.read()
    assert r.status==200, r.status
    return b


def anchor(h):
    return get(f"blockhashbyheight/{h}.hex").decode().strip()


info = json.loads(get("chaininfo.json"))
assert info["chain"]=="main" and not info["initialblockdownload"]
top = int(sys.argv[2]) if len(sys.argv)>2 else info["blocks"]
assert top<=info["blocks"]
tip = anchor(top)
c = Client()
seen = set()
used = []
anchors = {}
for lo,hi in [(180000,350000),(350000,600000),(600000,850000),(top-2016,top-144)]:
    counts = Counter()
    pool = []
    for h in rng.sample(range(lo,hi),300):
        bh = anchor(h)
        data = json.loads(get(f"block/{bh}.json"),parse_float=Decimal)
        assert data["hash"]==bh and data["height"]==h
        candidates = []
        txs = data["tx"][1:]
        rng.shuffle(txs)
        for tx in txs:
            if tx["size"]>4000:
                continue
            for v in tx["vout"]:
                spk = v["scriptPubKey"]
                if not v["value"] or "address" not in spk:
                    continue
                key = sha(bytes.fromhex(spk["hex"]))[::-1].hex()
                if key in seen:
                    continue
                seen.add(key)
                candidates.append(dict(key=key,kind=spk["type"],era=lo,funding=tx["txid"],
                    height=h,vout=v["n"],sats=int(v["value"]*100000000),digest=sha(bytes.fromhex(tx["hex"])).hex()))
                break
            if len(candidates)==120:
                break
        histories = c.scripts("get_history",[v["key"] for v in candidates],allow_errors=True)
        for row,hist in zip(candidates,histories,strict=True):
            if hist is None:
                counts["limit"]+=1
            elif any(r["height"]<=0 for r in hist):
                counts["mempool"]+=1
            elif len(hist) not in (1,2) or hist[0]["tx_hash"]!=row["funding"] or hist[0]["height"]!=h:
                counts["other_history"]+=1
            else:
                pool.append(dict(row,history=hist,status=status(hist)))
            counts["screened"]+=1
        if len(pool)>=2500:
            break
    assert len(pool)>=2500, (lo,len(pool))
    rng.shuffle(pool)
    used.append(pool[:2500])
    print(json.dumps(dict(lo=lo,hi_exclusive=hi,counts=counts,eligible=len(pool),
        kinds=Counter(r["kind"] for r in used[-1]))),flush=True)
rows = [r for group in zip(*used) for r in group]
c.close()
for h in sorted({v["height"] for r in rows for v in r["history"]}):
    anchors[h] = anchor(h)
assert anchor(top)==tip
with open("/out/wallet.json","x") as f:
    json.dump(dict(seed=seed,top=top,tip=tip,rows=rows,anchors=anchors),f,separators=(",",":"))
print(json.dumps(dict(top=top,tip=tip,seed=seed,heights=len(anchors),scripts=len(rows),
                      histories=Counter(len(r["history"]) for r in rows))),flush=True)
