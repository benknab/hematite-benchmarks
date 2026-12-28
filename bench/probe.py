"""Verify and time loopback Electrum and Esplora calls after mainnet sync."""
import os
import hashlib
import http.client
import json
from pathlib import Path
import random
import socket
import statistics
import subprocess
import sys
import time

IMAGE = "python:3.13-slim-bookworm@sha256:e7eb637a371cde6969075753238611dfda78dc9eeea4b5790708ebf4f1addee7"
SEED = 212758


def core(*args):
    return subprocess.check_output(
        ["docker", "exec", os.environ["CORE_CONTAINER"], "bitcoin-cli", "-datadir=" + os.environ["CORE_DATADIR"],
         *map(str, args)], text=True, timeout=60).strip()


def corpus(tip):
    rng = random.Random(SEED)
    heights = rng.sample(range(1, tip["blocks"] - 144), 64)
    for height in heights:
        block = core("getblockhash", height)
        txids = json.loads(core("getblock", block, 1))["tx"]
        txid = rng.choice(txids)
        raw = bytes.fromhex(core("getrawtransaction", txid, 0, block))
        yield dict(height=height, block=block, txid=txid,
                   digest=hashlib.sha256(raw).hexdigest())


def request(conn, path):
    conn.request("GET", path)
    response = conn.getresponse()
    body = response.read()
    if response.status != 200:
        raise RuntimeError(f"{path}: HTTP {response.status}")
    return body.decode().strip()


def measure(data):
    tip = data["tip"]
    # A height match can precede mempool sync and listener startup.
    deadline = time.monotonic() + 3600
    while True:
        conn = http.client.HTTPConnection("127.0.0.1", 3000, timeout=30)
        try:
            block = request(conn, f"/block-height/{tip['blocks']}")
            if block != tip["bestblockhash"]:
                raise RuntimeError("Core tip hash mismatch; check for reorg")
            break
        except OSError:
            conn.close()
            if time.monotonic() >= deadline:
                raise
            time.sleep(5)

    sock = socket.create_connection(("127.0.0.1", 50001), timeout=30)
    reader = sock.makefile("rb")

    def rpc(method, *params):
        body = json.dumps(dict(id=1, method=method, params=params))
        sock.sendall(body.encode() + b"\n")
        result = json.loads(reader.readline())
        if result.get("error") or result.get("id") != 1:
            raise RuntimeError(str(result)[:300])
        return result["result"]

    rpc("server.version", "hematite-bench", "1.4")
    for repeat in range(4):
        for i, row in enumerate(data["cases"]):
            height, block, txid = row["height"], row["block"], row["txid"]
            calls = [
                ("electrum.header", lambda: rpc("blockchain.block.header", height)),
                ("esplora.header", lambda: request(conn, f"/block/{block}/header")),
                ("electrum.tx", lambda: rpc("blockchain.transaction.get", txid)),
                ("esplora.tx", lambda: request(conn, f"/tx/{txid}/hex")),
            ]
            if (i + repeat) % 2:
                calls.reverse()
            for name, call in calls:
                start = time.perf_counter_ns()
                raw = call()
                ns = time.perf_counter_ns() - start
                digest = hashlib.sha256(bytes.fromhex(raw)).digest()
                if name.endswith(".header"):
                    valid = hashlib.sha256(digest).digest()[::-1].hex() == block
                else:
                    valid = digest.hex() == row["digest"]
                print(json.dumps(dict(method=name, case=i, repeat=repeat, ns=ns,
                                      hex_chars=len(raw), valid=valid)), flush=True)
                if not valid:
                    raise RuntimeError(f"mismatch: {name} case {i}")


def run(out, cid):
    tip = json.loads((out / "tip.json").read_text())
    data = dict(seed=SEED, tip=tip, cases=list(corpus(tip)))
    payload = json.dumps(data).encode()
    (out / "cases.json").write_bytes(payload)
    print("corpus sha256", hashlib.sha256(payload).hexdigest())
    results = out / "queries.jsonl"
    with results.open("xb") as log:
        subprocess.run(["docker", "run", "--rm", "-i", "--network", f"container:{cid}",
                        "--user", "65534:65534", "--read-only", "--cap-drop=ALL",
                        "--security-opt=no-new-privileges", "--cpus=1", "--memory=128m",
                        "--memory-swap=128m", "--pids-limit=32",
                        "--mount", f"type=bind,src={Path(__file__).resolve()},dst=/probe.py,readonly",
                        IMAGE, "python", "-B", "/probe.py", "--client"],
                       input=payload, stdout=log, check=True, timeout=7200)
    rows = [json.loads(line) for line in results.read_text().splitlines()]
    if len(rows) != len(data["cases"]) * 16 or not all(r["valid"] for r in rows):
        raise RuntimeError("incomplete or incorrect responses")
    for name in sorted({r["method"] for r in rows}):
        for first in (True, False):
            ms = [r["ns"]/1e6 for r in rows if r["method"] == name and (r["repeat"] == 0) == first]
            print(name, "initial" if first else "repeat", len(ms),
                  "median_ms", statistics.median(ms), "max_ms", max(ms))
    (out / "queries-complete.json").write_text(json.dumps({"verified": len(rows)}))


if __name__ == "__main__":
    if sys.argv[1] == "--client":
        measure(json.load(sys.stdin))
    else:
        run(Path(sys.argv[1]), sys.argv[2])
