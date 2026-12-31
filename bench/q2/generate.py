"""Build a synthetic chain inside the isolated Core network namespace."""
import base64
import hashlib
import http.client
import json
from pathlib import Path
import struct
import time

assert __debug__
auth = base64.b64encode(Path("/cookie").read_bytes().strip()).decode()
conn = http.client.HTTPConnection("127.0.0.1", 18443, timeout=120)


def rpc(method, *params):
    conn.request("POST", "/", json.dumps(dict(id=1, method=method, params=params)),
                 {"Authorization": "Basic "+auth, "Content-Type": "application/json"})
    r = json.loads(conn.getresponse().read())
    if r.get("error"):
        raise RuntimeError(r["error"])
    return r["result"]


def sha(b):
    return hashlib.sha256(b).digest()


def output(value, script):
    return struct.pack("<QB", value, len(script)) + script


assert rpc("getblockchaininfo")["chain"] == "regtest"
assert rpc("getconnectioncount") == 0
height = rpc("getblockcount")
assert height <= 100
if height < 100:
    rpc("generatetodescriptor", 100-height, "raw(51)")
prev = bytes.fromhex(rpc("getblock", rpc("getblockhash", 1))["tx"][0])[::-1]
value = 5_000_000_000
busy = b"\xa9\x14" + hashlib.new("ripemd160", sha(b"\x51")).digest() + b"\x87"
normal = b"\x76\xa9\x14" + sha(b"q2 normal")[:20] + b"\x88\xac"
print(json.dumps(dict(busy=busy.hex(), normal=normal.hex())), flush=True)
start = time.monotonic()
size = n = 0
for h in range(101, 1501):
    txs = []
    target = (h-100)*2_898_500//1400
    while n < target:
        # 219 transfers back to the same script, then 96 unspent outputs.
        unlock = b"" if n == 0 else b"\x01\x51" if n <= 219 else b"\x4c\x9e"+bytes(158)
        extra = b""
        script = b"\x75\x08" + struct.pack("<Q", n) + b"\x75\x51"
        if n < 219:
            script = busy
        elif n < 315:
            value -= 546
            extra = output(546, busy)
        elif n == 315:
            value -= 652
            extra = output(652, normal)
        raw = (b"\x02\0\0\0\x01" + prev + bytes(4) + bytes([len(unlock)]) + unlock
               + b"\xff"*4 + bytes([1+bool(extra)]) + output(value, script) + extra + bytes(4))
        prev = sha(sha(raw))
        size += len(raw)
        txs.append(raw.hex())
        n += 1
    block = rpc("generateblock", "raw(51)", txs)["hash"]
    if h % 100 == 0 or h == 101:
        print(json.dumps(dict(height=h, block=block, non_coinbase=n, bytes=size,
                              elapsed=time.monotonic()-start)), flush=True)
print(json.dumps(rpc("getchaintxstats")), flush=True)
