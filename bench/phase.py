"""Loopback Electrum client for the fixed corpus, mixed trials and soak."""
import asyncio
import hashlib
import json
import multiprocessing
import random
import sys
import time

from wallet import check_proof

data = json.load(open("/current.json"))
cases = data["cases"]
scripts = data["scripts"]
for row, peak in zip(scripts, json.load(open("/peaks.json")), strict=True):
    row["peak"] = peak
timer = time.perf_counter_ns


def emit(**row):
    print(json.dumps(dict(t=time.time(), **row)), flush=True)


class Peer:
    async def open(self, i):
        self.reader, self.writer = await asyncio.open_connection("127.0.0.1", 50001, limit=16000000)
        await self.call("headers.subscribe", [], {})
        for j in range(20):
            row = scripts[(20*i+j) % 1200]
            await self.call("scripthash.subscribe", [key(row)], row)

    async def call(self, name, params, row):
        wire = json.dumps(dict(id=1, method="blockchain."+name, params=params)).encode()+b"\n"
        start = timer()
        self.writer.write(wire)
        while True:
            line = await self.reader.readline()
            ns = timer()-start
            if not line:
                raise EOFError(name)
            reply = json.loads(line)
            if "method" in reply:
                emit(notification=reply["method"], params=reply["params"])
                continue
            break
        assert reply["id"] == 1
        if reply.get("error"):
            assert reply["error"]["message"] == "Too many history entries", reply
            # Index.utxos limits the historical peak, even for an empty wallet.
            if name.endswith("listunspent") and row["utxos"] <= 500 and row["peak"] > 500:
                return ns, len(line), "historical_limit"
            assert ((name.endswith("get_history") and row["history"] > 500) or
                    (name.endswith("listunspent") and row["utxos"] > 500)), (name, row)
            return ns, len(line), "limit"
        result = reply["result"]
        if name == "transaction.get":
            assert hashlib.sha256(bytes.fromhex(result)).hexdigest() == row["digest"]
        elif name == "transaction.get_merkle":
            check_proof(result, row, bytes.fromhex(row["header"]))
        elif name == "block.header":
            assert result == row["header"]
        elif name == "headers.subscribe":
            assert result["height"] >= data["height"] and len(bytes.fromhex(result["hex"])) == 80
        elif name == "estimatefee":
            assert isinstance(result, (float, int))
        elif name == "scripthash.subscribe":
            assert bool(result) == bool(row["history"])
        elif name.endswith("get_history"):
            assert len(result) == row["history"], row
            if result:
                assert any(x["tx_hash"] == row["txid"] and x["height"] == row["height"] for x in result)
        elif name.endswith("get_balance"):
            assert result["confirmed"] == row["balance"], (row, result)
        elif name.endswith("listunspent"):
            assert len(result) == row["utxos"] and sum(x["value"] for x in result) == row["balance"], row
        return ns, len(line), "ok"


def key(row):
    return bytes.fromhex(row["script"])[::-1].hex()


def queries():
    for i, row in enumerate(cases):
        h, tx = row["height"], row["txid"]
        if i < 500:
            yield "block.header", [h], row
            yield "transaction.get_merkle", [tx, h], row
            yield "headers.subscribe", [], {}
            yield "estimatefee", [6], {}
        yield "transaction.get", [tx], row
    for row in scripts:
        for method in ["get_balance", "get_history", "listunspent"]:
            yield "scripthash."+method, [key(row)], row


async def sequential():
    p = Peer()
    p.reader, p.writer = await asyncio.open_connection("127.0.0.1", 50001, limit=16000000)
    for trial in range(4):
        for i, (name, params, row) in enumerate(queries()):
            ns, size, outcome = await p.call(name, params, row)
            emit(trial=trial, case=i, method=name, group=row.get("group"), ns=ns, size=size, outcome=outcome)
    p.writer.close()


async def mixed(n, soak=False, worker=0, workers=1, barrier=None):
    pool = [q for q in queries() if q[2].get("group") != "heavy"]
    peers = [Peer() for _ in range(n)]
    for i in range(0, n, 50):
        await asyncio.gather(*(peers[j].open(j+worker*n) for j in range(i, min(i+50, n))))
    emit(connected=n, worker=worker)
    async def work(i, p):
        rng = random.Random(data["seed"]+i+worker*n+trial*n*workers)
        timings = []
        for _ in range(12 if soak else 24):
            name, params, row = rng.choice(pool)
            ns, size, outcome = await p.call(name, params, row)
            assert outcome == "ok"
            timings.append((name, ns, size))
            if soak:
                await asyncio.sleep(5)
        return timings
    end = timer() + 86400*10**9
    trial = 0
    while True:
        if barrier:
            barrier.wait()
        cpu = time.process_time()
        start = timer()
        results = await asyncio.gather(*(work(i, p) for i, p in enumerate(peers)))
        elapsed = timer()-start
        record = dict(n=n, trial=trial, elapsed=elapsed, cpu=time.process_time()-cpu,
                      start=start, worker=worker, results=results)
        if barrier:
            with open(f"/tmp/{worker}.jsonl", "a") as stream:
                print(json.dumps(record), file=stream)
        else:
            emit(**record)
        trial += 1
        if (soak and timer() >= end) or (not soak and trial == 4):
            break
    for p in peers:
        p.writer.close()


async def main():
    mode = sys.argv[1]
    if mode == "sequential":
        await sequential()
    else:
        await mixed(int(sys.argv[2]), mode == "soak")
    emit(complete=mode)


def shard(n, worker, workers, barrier):
    try:
        asyncio.run(mixed(n, worker=worker, workers=workers, barrier=barrier))
    except BaseException:
        barrier.abort()
        raise


if __name__ == "__main__":
    if sys.argv[1] != "sharded":
        asyncio.run(main())
    else:
        n = int(sys.argv[2])
        workers = 4
        assert n % workers == 0
        ctx = multiprocessing.get_context("fork")
        barrier = ctx.Barrier(workers)
        clients = [ctx.Process(target=shard, args=(n//workers, i, workers, barrier))
                   for i in range(workers)]
        for p in clients:
            p.start()
        for p in clients:
            p.join()
            assert p.exitcode == 0
        logs = [list(map(json.loads, open(f"/tmp/{i}.jsonl"))) for i in range(workers)]
        for trial, rows in enumerate(zip(*logs, strict=True)):
            assert all(r["trial"] == trial for r in rows)
            elapsed = max(r["start"]+r["elapsed"] for r in rows)-min(r["start"] for r in rows)
            emit(n=n, trial=trial, elapsed=elapsed, cpu=sum(r["cpu"] for r in rows),
                 results=[c for r in rows for c in r["results"]])
        emit(complete="sharded")
