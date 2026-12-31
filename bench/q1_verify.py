"""Read-only loopback Electrum client. Core supplies all expected block data."""
import hashlib
import http.client
import json
import random
import socket
import sys
import time
from decimal import Decimal


def emit(**row):
    print(json.dumps(row, separators=(",", ":")), flush=True)


def digest(b):
    return hashlib.sha256(b).digest()


def block_id(header):
    assert len(header) == 80
    return digest(digest(header))[::-1].hex()


def rest(path):
    conn = http.client.HTTPConnection(sys.argv[2], 8332, timeout=90)
    conn.request("GET", "/rest/"+path)
    response = conn.getresponse()
    body = response.read()
    conn.close()
    assert response.status == 200, (path, response.status)
    return body


def blockhash(height):
    return rest(f"blockhashbyheight/{height}.hex").decode().strip()


sock = socket.create_connection(("127.0.0.1", 50001), timeout=90)
stream = sock.makefile("rb")


def call(method, *params):
    sock.sendall(json.dumps(dict(id=1, method=method, params=params)).encode()+b"\n")
    while True:
        r = json.loads(stream.readline())
        if "method" in r:
            continue
        assert r["id"] == 1
        if r.get("error"):
            raise RuntimeError(r["error"])
        return r["result"]


def anchor():
    tip = call("blockchain.headers.subscribe")
    h = tip["height"]
    bh = block_id(bytes.fromhex(tip["hex"]))
    assert blockhash(h) == bh
    return dict(height=h, block=bh)


def check_block(height, rng, scripts):
    bh = blockhash(height)
    block = json.loads(rest(f"block/{bh}.json"), parse_float=Decimal)
    assert block["height"] == height and block["hash"] == bh
    pos = rng.randrange(len(block["tx"]))
    tx = block["tx"][pos]
    txid = tx["txid"]
    header = bytes.fromhex(call("blockchain.block.header", height))
    raw = bytes.fromhex(call("blockchain.transaction.get", txid))
    proof = call("blockchain.transaction.get_merkle", txid, height)
    root = bytes.fromhex(txid)[::-1]
    index = pos
    for sibling in proof["merkle"]:
        other = bytes.fromhex(sibling)[::-1]
        assert len(other) == 32
        root = digest(digest(other+root if index & 1 else root+other))
        index >>= 1
    checks = dict(header=block_id(header) == bh, transaction=raw == bytes.fromhex(tx["hex"]),
                  proof=proof["pos"] == pos and proof["block_height"] == height and
                  index == 0 and root == header[36:68] and root[::-1].hex() == block["merkleroot"])
    emit(height=height, block=bh, tx=txid, pos=pos, digest=digest(raw).hex(),
         expected=digest(bytes.fromhex(tx["hex"])).hex(), branch=proof["merkle"], **checks)
    assert all(checks.values()), (height, checks)
    # One positive, standard output per transaction. Keep scripts only on the host.
    for v in tx["vout"]:
        spk = v["scriptPubKey"]
        if v["value"] and spk["type"] in ("pubkey", "pubkeyhash", "scripthash",
                                         "witness_v0_keyhash", "witness_v0_scripthash",
                                         "witness_v1_taproot"):
            if spk["hex"] not in scripts:
                scripts[spk["hex"]] = dict(height=height, tx=txid, n=v["n"], kind=spk["type"],
                                           sats=int(v["value"]*100000000))
                break


def blocks():
    start = anchor()
    seed = 2026123101
    rng = random.Random(seed)
    bounds = [1, 250000, 500000, 750000, start["height"]-144]
    emit(start=start, seed=seed, bounds=bounds, time=time.time())
    scripts = {}
    for lo, hi in zip(bounds, bounds[1:]):
        pool = {}
        for height in sorted(rng.sample(range(lo, hi), 250)):
            try:
                check_block(height, rng, pool)
            except Exception:
                emit(failed_height=height)
                raise
        choices = [k for k in pool if k not in scripts]
        for k in rng.sample(choices, 100):
            scripts[k] = pool[k]
    assert blockhash(start["height"]) == start["block"]
    with open("/work/scripts.json", "x") as f:
        json.dump(scripts, f)
    emit(end=anchor(), time=time.time(), scripts=len(scripts))


def utxos():
    scripts = json.load(open("/work/scripts.json"))
    emit(start=anchor())
    def esplora(path):
        conn = http.client.HTTPConnection("127.0.0.1",3000,timeout=60)
        conn.request("GET",path)
        response = conn.getresponse()
        body = response.read()
        conn.close()
        assert response.status == 200, response.status
        return json.loads(body)
    for i, (script, source) in enumerate(scripts.items()):
        key = digest(bytes.fromhex(script))[::-1].hex()
        limits = []
        def query(name):
            try:
                return call("blockchain.scripthash."+name, key)
            except RuntimeError as err:
                if "Too many history entries" not in str(err):
                    raise
                limits.append(name)
                return None
        mem = query("get_mempool")
        balance = query("get_balance")
        coins = query("listunspent")
        summary = esplora("/scripthash/"+digest(bytes.fromhex(script)).hex())
        chain = summary["chain_stats"]
        spent = esplora(f"/tx/{source['tx']}/outspend/{source['n']}")
        emit(case=i,mempool=summary["mempool_stats"]["tx_count"] or (len(mem) if mem else 0),
             balance=balance, coins=coins, limits=limits,
             rest_balance=chain["funded_txo_sum"]-chain["spent_txo_sum"],
             spent=spent["spent"] and spent["status"]["confirmed"])
    emit(end=anchor())


assert __debug__
call("server.version", "q1-check", "1.4")
{"blocks": blocks, "utxos": utxos}[sys.argv[1]]()
