"""Synthetic restore with local txid and SPV checks. No private keys."""
from collections import Counter
import json
import multiprocessing as mp
import sys
import time
from client import Client, sha, hash256, status

assert __debug__
sizes = [10,100,1000,3000,10000]
data = json.load(open("/wallet.json"))
rows = data["rows"]
assert len(rows)==len({r["key"] for r in rows})==10000
clock = time.perf_counter_ns


def parse(txid, raw, keys):
    """Rebuild the non-witness txid; keep inputs and outputs relevant to this wallet."""
    i = 4
    witness = raw[i:i+2]==b"\0\x01"
    if witness:
        i += 2
    start = i

    def take(n):
        nonlocal i
        i += n
        assert i<=len(raw)
        return raw[i-n:i]

    def compact():
        b = take(1)[0]
        return b if b<253 else int.from_bytes(take(1<<(b-252)),"little")

    inputs = []
    for _ in range(compact()):
        inputs.append((take(32)[::-1].hex(),int.from_bytes(take(4),"little")))
        take(compact()+4)
    outputs = {}
    for j in range(compact()):
        amount = int.from_bytes(take(8),"little")
        key = sha(take(compact()))[::-1].hex()
        if key in keys:
            outputs[(txid,j)] = (key,amount)
    end = i
    if witness:
        for _ in inputs:
            for _ in range(compact()):
                take(compact())
    lock = take(4)
    assert i==len(raw) and hash256(raw[:4]+raw[start:end]+lock)[::-1].hex()==txid
    return inputs,outputs


def addresses(selected):
    # Two synthetic branches, internal holes and a final gap of 20 on each.
    chains = []
    for branch in range(2):
        keys = []
        for i,row in enumerate(selected[branch::2]):
            if i%10==4:
                keys.append(sha(f"hole-{branch}-{i}".encode()).hex())
            keys.append(row["key"])
        keys.extend(sha(f"tail-{branch}-{j}".encode()).hex() for j in range(20))
        chains.append(keys)
    return chains


def discover(c,chains,expected):
    for branch in chains:
        gap = 0
        for i in range(0,len(branch),20):
            batch = branch[i:i+20]
            values = c.scripts("subscribe",batch)
            for key,actual in zip(batch,values,strict=True):
                assert gap<20
                assert actual==expected.get(key), "subscription changed"
                gap = 0 if actual else gap+1
        assert gap==20


def proof(p,txid,h,root):
    assert p["block_height"]==h
    pos = p["pos"]
    digest = bytes.fromhex(txid)[::-1]
    for step in p["merkle"]:
        other = bytes.fromhex(step)[::-1]
        digest = hash256(other+digest if pos&1 else digest+other)
        pos >>= 1
    assert pos==0 and digest==root


def restore(selected, record):
    keys = [r["key"] for r in selected]
    expected = {r["key"]:r["status"] for r in selected}
    chains = addresses(selected)
    record.update(watched=sum(map(len,chains)),types=Counter(r["kind"] for r in selected),
                  eras=Counter(r["era"] for r in selected))
    phases = record["ms"] = {}
    start = last = clock()

    def stage(next_stage):
        nonlocal last
        now = clock()
        if "stage" in record:
            phases[record["stage"]] = (now-last)/1e6
        record["stage"] = next_stage
        last = now

    stage("connect")
    c = Client()
    try:
        first_tip, = c.batch("blockchain.headers.subscribe",[[]])
        assert first_tip["height"]>=data["top"]
        stage("discovery")
        discover(c,chains,expected)
        stage("history")
        hist = c.scripts("get_history",keys)
        transactions = {}
        for r,lines in zip(selected,hist,strict=True):
            assert lines==r["history"] and status(lines)==r["status"]
            for v in lines:
                assert transactions.setdefault(v["tx_hash"],v["height"])==v["height"]
        record.update(entries=sum(map(len,hist)),transactions=len(transactions))
        stage("download")
        spent = {}
        funded = {}
        digests = {r["funding"]:r["digest"] for r in selected}
        ids = list(transactions)
        raw_bytes = 0
        for i in range(0,len(ids),20):
            part = ids[i:i+20]
            replies = c.batch("blockchain.transaction.get",[[t] for t in part])
            for txid,hex_tx in zip(part,replies,strict=True):
                raw = bytes.fromhex(hex_tx)
                raw_bytes += len(raw)
                if txid in digests:
                    assert sha(raw).hex()==digests[txid]
                inputs,outputs = parse(txid,raw,expected)
                for item in inputs:
                    spent[item] = txid
                funded.update(outputs)
        record["raw_bytes"] = raw_bytes
        stage("headers")
        heights = sorted(set(transactions.values()))
        headers = c.batch("blockchain.block.header",[[h] for h in heights])
        roots = {}
        for h,text in zip(heights,headers,strict=True):
            header = bytes.fromhex(text)
            assert len(header)==80 and hash256(header)[::-1].hex()==data["anchors"][str(h)]
            roots[h] = header[36:68]
        record["headers"] = len(heights)
        stage("proofs")
        proofs = c.batch("blockchain.transaction.get_merkle",[[t,h] for t,h in transactions.items()])
        for (t,h),p in zip(transactions.items(),proofs,strict=True):
            proof(p,t,h,roots[h])
        stage("reconcile")
        coins = {k:[] for k in keys}
        touches = {k:set() for k in keys}
        for (t,j),(key,amount) in funded.items():
            touches[key].add(t)
            if (t,j) in spent:
                touches[key].add(spent[t,j])
            else:
                coins[key].append((t,j,transactions[t],amount))
        for r in selected:
            assert funded[r["funding"],r["vout"]]==(r["key"],r["sats"])
            assert touches[r["key"]]=={x["tx_hash"] for x in r["history"]}
        record["utxos"] = sum(map(len,coins.values()))
        stage("balance")
        balances = c.scripts("get_balance",keys)
        for k,r in zip(keys,balances,strict=True):
            assert r==dict(confirmed=sum(x[3] for x in coins[k]),unconfirmed=0)
        stage("unspent")
        lists = c.scripts("listunspent",keys)
        for k,items in zip(keys,lists,strict=True):
            assert sorted((v["tx_hash"],v["tx_pos"],v["height"],v["value"]) for v in items)==sorted(coins[k])
        stage("refresh")
        phases["usable"] = (last-start)/1e6
        record.update(bytes=c.read,requests=c.calls)
        record["usable_pause_ms"] = c.pause_ns/1e6
        assert c.scripts("get_balance",keys)==balances
        assert c.scripts("listunspent",keys)==lists
        record["refresh_pause_ms"] = c.pause_ns/1e6-record["usable_pause_ms"]
        c.close()
        stage("reconnect")
        c = Client()
        tip, = c.batch("blockchain.headers.subscribe",[[]])
        assert tip["height"]>=first_tip["height"]
        discover(c,chains,expected)
        stage("complete")
        record["reconnect_pause_ms"] = c.pause_ns/1e6
        record.update(tip=tip["height"],tip_start=first_tip["height"])
    finally:
        c.close()


def worker(worker_id,n,mode,queue,barrier,stop):
    trial = 0
    try:
        while True:
            if mode=="mixed":
                size = sizes[(trial+worker_id)%len(sizes)]
            else:
                size = int(mode)
            offset = worker_id*2500
            selected = (rows[offset:]+rows[:offset])[:size]
            if trial==0 or mode!="mixed":
                barrier.wait(timeout=900)
            record = dict(size=size,mode=mode,trial=trial,clients=n,worker=worker_id,start=time.time())
            try:
                restore(selected,record)
            except Exception as exc:
                record.update(error=type(exc).__name__,reason=str(exc)[:96])
                stop.set()
                barrier.abort()
                raise
            finally:
                record.update(end=time.time())
                queue.put(record)
            trial += 1
            if stop.is_set() or (mode!="mixed" and trial==int(sys.argv[3])):
                break
    finally:
        queue.put(None)


if __name__=="__main__":
    mode,n = sys.argv[1],int(sys.argv[2])
    ctx = mp.get_context("fork")
    queue,barrier,stop = ctx.Queue(),ctx.Barrier(n),ctx.Event()
    clients = [ctx.Process(target=worker,args=(i,n,mode,queue,barrier,stop)) for i in range(n)]
    start = clock()
    for p in clients:
        p.start()
    if mode=="mixed":
        stop.wait(int(sys.argv[3]))
        stop.set()
    left = n
    while left:
        r = queue.get(timeout=1800)
        if r is None:
            left -= 1
        else:
            print(json.dumps(r,separators=(",",":")),flush=True)
    for p in clients:
        p.join()
        assert p.exitcode==0
    print(json.dumps(dict(complete=mode,clients=n,seconds=(clock()-start)/1e9)),flush=True)
