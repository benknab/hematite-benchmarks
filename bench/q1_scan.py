"""Host-only controller. One Core scan. Preserve every snapshot for offline checks."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from decimal import Decimal

os.umask(0o077)
assert __debug__
scripts = json.loads(Path("scripts.json").read_text())
assert len(scripts) == 400


def cli(*args):
    return subprocess.check_output(["docker", "exec", os.environ["CORE_CONTAINER"], "bitcoin-cli",
        "-datadir=" + os.environ["CORE_DATADIR"], "-rpcclienttimeout=0", *map(str,args)], text=True).strip()


def health():
    apps = json.loads(subprocess.check_output(["docker", "inspect", os.environ["CORE_CONTAINER"], os.environ["LIVE_CONTAINER"],
        *os.environ["WATCH_CONTAINERS"].split()]))
    assert all(r["State"]["Running"] and r["State"].get("Health", {}).get("Status") != "unhealthy"
               for r in apps)
    assert not apps[1]["HostConfig"]["PortBindings"]
    info = json.loads(cli("getblockchaininfo"))
    assert info["chain"] == "main" and not info["initialblockdownload"]
    available = int(next(x for x in open("/proc/meminfo") if x.startswith("MemAvailable:")).split()[1])
    assert available > 8*1024**2 and os.getloadavg()[0] < os.cpu_count()
    return apps[0]["NetworkSettings"]["Networks"][os.environ["CORE_NETWORK"]]["IPAddress"]


def snapshot(label):
    ip = health()
    with open(label+".jsonl", "x") as f:
        subprocess.run(["docker","run","--rm","--network","container:" + os.environ["LIVE_CONTAINER"],"--read-only",
            "--cap-drop=ALL","--security-opt=no-new-privileges","--user",f"{os.getuid()}:{os.getgid()}",
            "-v",f"{Path.cwd()}:/work:ro","python:3.13-slim-bookworm","python","-B",
            "/work/q1_verify.py","utxos",ip], stdout=f, check=True)


if sys.argv[1] == "scan":
    assert not Path("scan.json").exists()
    health()
    assert cli("scantxoutset", "status") in ("", "null"), "scan busy; defer"
    snapshot("before")
    assert cli("scantxoutset", "status") in ("", "null"), "scan busy; defer"
    with open("scan.json", "x") as f:
        print("start", time.time(), flush=True)
        f.write(cli("scantxoutset","start",json.dumps(["raw("+s+")" for s in scripts])))
    print("finish", time.time(), flush=True)
    snapshot("after")
    health()

scan = json.loads(Path("scan.json").read_text(), parse_float=Decimal)
assert scan["success"] and cli("getblockhash",scan["height"]) == scan["bestblock"]
expected = dict(height=scan["height"],block=scan["bestblock"])
by_script = {s:[] for s in scripts}
for r in scan["unspents"]:
    by_script[r["scriptPubKey"]].append([r["txid"], r["vout"], r["height"], int(r["amount"]*100000000)])
assert sum(x[3] for coins in by_script.values() for x in coins) == scan["total_amount"]*100000000
print("anchor",expected,"matched outputs",len(scan["unspents"]))
for label in ("before","after"):
    data = list(map(json.loads,open(label+".jsonl")))
    print(label,data[0],data[-1])
    if data[0]["start"] == data[-1]["end"] == expected:
        matched = data[1:-1]
        break
else:
    raise RuntimeError("no aligned tip; keep scan and reconcile intervening blocks")
assert [r["case"] for r in matched] == list(range(400))


def checksum(coins):
    return hashlib.sha256(json.dumps(sorted(coins), separators=(",",":")).encode()).hexdigest()


failures = []
with open("checked.jsonl", "x") as out:
    for (script, source), r in zip(scripts.items(), matched, strict=True):
        coins = by_script[script]
        active = r["mempool"] != 0 or bool(r["balance"] and r["balance"]["unconfirmed"])
        confirmed = sum(x[3] for x in coins)
        unspent = [source["tx"],source["n"],source["height"],source["sats"]] in coins
        have = None if r["coins"] is None else [
            [x["tx_hash"],x["tx_pos"],x["height"],x["value"]] for x in r["coins"] if x["height"] > 0]
        same = None if have is None or active else sorted(have) == sorted(coins)
        balance_ok = None if r["balance"] is None else r["balance"]["confirmed"] == confirmed
        rest_ok = r["rest_balance"] == confirmed
        outpoint_ok = r["spent"] == (not unspent)
        if same is False or balance_ok is False or not rest_ok or not outpoint_ok:
            failures.append(r["case"])
        print(json.dumps(dict(case=r["case"],height=source["height"],kind=source["kind"],
            mempool=active,limit=have is None,core_count=len(coins),source_unspent=unspent,
            core_digest=checksum(coins),index_digest=None if have is None else checksum(have),
            limits=r["limits"],balance_ok=balance_ok,set_ok=same,rest_ok=rest_ok,
            outpoint_ok=outpoint_ok)),file=out)
print("mismatches",failures)
assert not failures
