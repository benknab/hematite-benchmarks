"""Local-only regtest payments. Requires isolated, disposable Core and no peers."""
import base64
from concurrent.futures import ThreadPoolExecutor
import http.client
import json
from pathlib import Path
import random
import struct
import time
from client import Client, sha, hash256, status

if not __debug__:
    raise SystemExit("Assertions required")
auth = base64.b64encode(Path("/cookie").read_bytes().strip()).decode()
rpc = http.client.HTTPConnection("127.0.0.1",18443,timeout=30)


def call(method,*params):
    rpc.request("POST","/",json.dumps(dict(id=1,method=method,params=params)),
                {"Authorization":"Basic "+auth,"Content-Type":"application/json"})
    r = json.loads(rpc.getresponse().read())
    if r.get("error"):
        raise RuntimeError(r["error"])
    return r["result"]


def guard():
    if call("getblockchaininfo")["chain"]!="regtest" or call("getconnectioncount")!=0:
        raise SystemExit("Requires isolated regtest")
    assert not call("getrawmempool")


def verify(c, key, txid, height, start):
    note = c.receive()
    notified = time.monotonic_ns()
    assert note["method"]=="blockchain.scripthash.subscribe" and note["params"][0]==key
    hist, = c.scripts("get_history",[key])
    assert len(hist)==1 and hist[0]["tx_hash"]==txid and hist[0]["height"]==height
    assert note["params"][1]==status(hist)
    balance, = c.scripts("get_balance",[key])
    assert balance==dict(confirmed=value if height else 0,unconfirmed=0 if height else value)
    raw, = c.batch("blockchain.transaction.get",[[txid]])
    assert hash256(bytes.fromhex(raw))[::-1].hex()==txid
    if height:
        header, = c.batch("blockchain.block.header",[[height]])
        proof, = c.batch("blockchain.transaction.get_merkle",[[txid,height]])
        assert hash256(bytes.fromhex(header))[::-1].hex()==bh
        assert proof["pos"]==1 and proof["block_height"]==height and len(proof["merkle"])==1
        assert hash256(bytes.fromhex(proof["merkle"][0])[::-1]+bytes.fromhex(txid)[::-1])==bytes.fromhex(header)[36:68]
    return dict(notice_ms=(notified-start)/1e6,verified_ms=(time.monotonic_ns()-start)/1e6)


guard()
assert call("getblockcount")==110
value = 5_000_000_000-10000
rng = random.Random(2027010302)
with ThreadPoolExecutor(4) as pool:
    for i in range(48):
        guard()
        n = (1,4,4,1)[i%4]
        clients = [Client(60401) for _ in range(n)]
        prev = call("getblock",call("getblockhash",i+1))["tx"][0]
        script = b"\0\x14"+sha(f"synthetic-{i}".encode())[:20]
        key = sha(script)[::-1].hex()
        raw = (b"\x02\0\0\0\x01"+bytes.fromhex(prev)[::-1]+bytes(4)+b"\x02\x01\x51"+b"\xff"*4+
               b"\x01"+struct.pack("<QB",value,len(script))+script+bytes(4))
        txid = hash256(raw)[::-1].hex()
        check = call("testmempoolaccept",[raw.hex()])[0]
        assert check["allowed"], check.get("reject-reason")
        for c in clients:
            c.sock.settimeout(15)
            assert c.scripts("subscribe",[key])==[None]
        # Vary submission phase relative to the server's poll interval.
        time.sleep(rng.uniform(0.01,0.31))
        start = time.monotonic_ns()
        assert call("sendrawtransaction",raw.hex())==txid
        accepted = time.monotonic_ns()
        incoming = list(pool.map(lambda c:verify(c,key,txid,0,accepted),clients))
        time.sleep(rng.uniform(0.01,0.31))
        mine = time.monotonic_ns()
        bh = call("generateblock","raw(51)",[txid])["hash"]
        mined = time.monotonic_ns()
        confirmed = list(pool.map(lambda c:verify(c,key,txid,111+i,mined),clients))
        print(json.dumps(dict(case=i,clients=n,time=time.time(),height=111+i,
            submit_ms=(accepted-start)/1e6,mine_ms=(mined-mine)/1e6,
            incoming=incoming,confirmed=confirmed)),flush=True)
        for c in clients:
            c.close()
guard()
