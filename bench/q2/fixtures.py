"""Inside each server namespace. Validate JSON once, then freeze exact reply bodies."""
import hashlib
import http.client
import json
import random
import socket
import struct
import sys
from pathlib import Path

assert __debug__
chain, host = sys.argv[1:]
reg = chain == "regtest"
assert chain in ("mainnet", "regtest")
rest, electrum, daemon = (3002,60401,18443) if reg else (3000,50001,8332)
cases = json.load(open("/cases"))
out = Path("/out")
rng = random.Random(20270102)
core = http.client.HTTPConnection(host, daemon, timeout=60)
api = http.client.HTTPConnection("127.0.0.1", rest, timeout=60)
sock = socket.create_connection(("127.0.0.1",electrum), timeout=60)
reader = sock.makefile("rb")


def get(conn, path):
    conn.request("GET",path)
    r = conn.getresponse()
    b = r.read()
    assert r.status == 200, (r.status,path)
    return b


def block(h):
    bh = get(core,f"/rest/blockhashbyheight/{h}.hex").decode().strip()
    b = json.loads(get(core,f"/rest/block/{bh}.json"))
    assert b["height"] == h and b["hash"] == bh
    return b


def sha(b):
    return hashlib.sha256(b).digest()


def request(path, *params):
    if path.startswith("/"):
        q = f"GET {path} HTTP/1.1\r\nHost: localhost\r\n\r\n".encode()
        body = get(api,path)
        return q,body,json.loads(body)
    q = json.dumps(dict(id=1,method=path,params=params),separators=(",",":")).encode()+b"\n"
    sock.sendall(q)
    body = reader.readline()
    r = json.loads(body)
    assert not r.get("error") and r["id"] == 1, r.get("error")
    return q,body,r["result"]


def freeze(label, entries):
    with (out/label).open("xb") as f:
        http = label.startswith("rest-")
        f.write(struct.pack("<III",rest if http else electrum,http,len(entries)))
        for q,body,_ in entries:
            f.write(struct.pack("<II",len(q),len(body))+q+body)
    print(json.dumps(dict(method=label,lengths=[len(b) for _,b,_ in entries],
                          digests=[sha(b).hex() for _,b,_ in entries])),flush=True)


def one(label, req, valid):
    assert valid(req[2]), (label,str(req[2])[:100])
    freeze(label,[req])


def tx_pair(tx, h):
    txid = tx["txid"]
    a = request("/tx/"+txid)
    e = request("blockchain.transaction.get",txid)
    assert e[2] == tx["hex"] and a[2]["txid"] == txid and a[2]["status"]["block_height"] == h
    assert len(a[2]["vin"]) == len(tx["vin"])
    assert [v["scriptpubkey"] for v in a[2]["vout"]] == [v["scriptPubKey"]["hex"] for v in tx["vout"]]
    return a,e


request("server.version","q2","1.4")
tip = json.loads(get(core,"/rest/chaininfo.json"))
assert tip["chain"] == ("regtest" if reg else "main")
one("rest-tip",request("/blocks/tip/height"),lambda n:n == tip["blocks"])
print(json.dumps(dict(tip=tip["blocks"],anchor=tip["bestblockhash"],population=cases["total"],
                      cutoff=cases["tip"])),flush=True)
scripts = json.load(open("/scripts"))["scripts"] if not reg else []
funding = block(101) if reg else None
for group,hist,coins in [("normal",1,1),("busy",315,96)]:
    if reg:
        tx, pos = (funding["tx"][316],1) if hist == 1 else (funding["tx"][1],0)
        balance = 652 if hist == 1 else 96*546
    else:
        row = next(r for r in scripts if r["history"]==hist and r["utxos"]==coins and
                   r["kind"] == ("pubkeyhash" if hist==1 else "scripthash"))
        tx = next(t for t in block(row["height"])["tx"] if t["txid"]==row["txid"])
        pos,balance = row["pos"],row["balance"]
    spk = tx["vout"][pos]["scriptPubKey"]
    digest = sha(bytes.fromhex(spk["hex"]))
    assert reg or digest.hex()==row["script"]
    base = "/address/"+spk["address"]
    key = digest[::-1].hex()
    prefix = "blockchain.scripthash."
    a = request(base)
    c = a[2]["chain_stats"]
    assert c["tx_count"]==hist and c["funded_txo_sum"]-c["spent_txo_sum"]==balance
    assert a[2]["mempool_stats"]["tx_count"] == 0
    freeze("rest-"+group,[a])
    page = request(base+"/txs")
    u = request(base+"/utxo")
    eh = request(prefix+"get_history",key)
    eu = request(prefix+"listunspent",key)
    assert len(eh[2])==hist and tx["txid"] in {v["tx_hash"] for v in eh[2]}
    assert len(page[2])==min(hist,25)
    assert {v["txid"] for v in page[2]} <= {v["tx_hash"] for v in eh[2]}
    assert len(u[2]) == len(eu[2]) == coins and sum(v["value"] for v in u[2])==balance
    assert sorted((v["txid"],v["vout"],v["value"]) for v in u[2]) == sorted(
        (v["tx_hash"],v["tx_pos"],v["value"]) for v in eu[2])
    freeze("rest-"+group+"-txs",[page])
    freeze("rest-"+group+"-utxo",[u])
    freeze("el-"+group+"-history",[eh])
    if hist>1:
        freeze("el-busy-unspent",[eu])
    one("el-"+group+"-balance",request(prefix+"get_balance",key),
        lambda r:r==dict(confirmed=balance,unconfirmed=0))
    print(json.dumps(dict(group=group,history=hist,coins=coins,kind=spk["type"],balance=balance)),flush=True)

b = block(750 if reg else 600000)
tx = min((t for t in b["tx"][1:] if len(t["vin"])==1),key=lambda t:abs(t["size"]-232))
h = b["height"]
txid = tx["txid"]
pos = b["tx"].index(tx)
print(json.dumps(dict(height=h,block=b["hash"],size=tx["size"],position=pos,txs=len(b["tx"]))),flush=True)
a,e = tx_pair(tx,h)
freeze("rest-tx",[a])
freeze("el-tx",[e])
one("rest-block",request("/block/"+b["hash"]+"/txs"),
    lambda page:[t["txid"] for t in page]==[t["txid"] for t in b["tx"][:25]])


def proof(p):
    root = bytes.fromhex(txid)[::-1]
    k = pos
    for step in p["merkle"]:
        other = bytes.fromhex(step)[::-1]
        root = sha(sha(other+root if k&1 else root+other))
        k >>= 1
    return k==0 and p["pos"]==pos and p["block_height"]==h and root[::-1].hex()==b["merkleroot"]


one("rest-proof",request("/tx/"+txid+"/merkle-proof"),proof)
one("el-proof",request("blockchain.transaction.get_merkle",txid,h),proof)
for label, draws in cases["cases"].items():
    pairs = []
    for height, index in draws:
        b = block(height)
        if index is None:
            index = rng.randrange(len(b["tx"]))
        tx = b["tx"][index]
        pairs.append(tx_pair(tx,height))
        print(json.dumps(dict(sample=label,height=height,index=index,size=tx["size"],
                              coinbase=index==0,block=b["hash"])),flush=True)
    for method,items in zip(("rest","el"),zip(*pairs)):
        freeze(method+"-"+label,items)
