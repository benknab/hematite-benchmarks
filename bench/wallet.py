"""Loopback-only sequential benchmarks. Feed JSON on stdin; retain JSONL stdout."""
import hashlib
import http.client
import json
import socket
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock

output = Lock()


def emit(**row):
    with output:
        print(json.dumps(dict(time=time.time(), **row)), flush=True)


class Client:
    def __init__(self):
        self.sock = socket.create_connection(("127.0.0.1", 50001), timeout=30)
        self.reader = self.sock.makefile("rb")
        self.call("server.version", [["benchmark", "1.4"]])

    def close(self):
        self.reader.close()
        self.sock.close()

    def call(self, method, params):
        calls = [dict(id=i, method=method, params=p) for i, p in enumerate(params)]
        wire = json.dumps(calls if len(calls) > 1 else calls[0]).encode() + b"\n"
        start = time.perf_counter_ns()
        self.sock.sendall(wire)
        while True:
            line = self.reader.readline()
            if not line:
                raise EOFError("connection closed")
            answer = json.loads(line)
            if isinstance(answer, dict) and "method" in answer:
                emit(notification=answer["method"])
                continue
            break
        ns = time.perf_counter_ns() - start
        replies = answer if isinstance(answer, list) else [answer]
        replies.sort(key=lambda r: r["id"])
        assert [r["id"] for r in replies] == list(range(len(calls)))
        for r in replies:
            if r.get("error"):
                raise RuntimeError(r["error"])
        return [r["result"] for r in replies], ns, len(line)


def get_http(conn, path):
    start = time.perf_counter_ns()
    conn.request("GET", path)
    res = conn.getresponse()
    raw = res.read()
    ns = time.perf_counter_ns() - start
    assert res.status == 200, (res.status, path)
    return raw, ns, len(raw)


def sha2(raw):
    return hashlib.sha256(hashlib.sha256(raw).digest()).digest()


def check_proof(proof, row, header):
    assert proof["block_height"] == row["height"]
    digest = bytes.fromhex(row["txid"])[::-1]
    pos = proof["pos"]
    for sibling in proof["merkle"]:
        other = bytes.fromhex(sibling)[::-1]
        digest = sha2(other + digest if pos & 1 else digest + other)
        pos >>= 1
    assert pos == 0 and digest == header[36:68]


def proofs(data, conn):
    c = Client()
    for trial in range(3):
        for i, row in enumerate(data["cases"]):
            height, txid = row["height"], row["txid"]
            for name, params in [("block.header", [height]), ("block.headers", [height, 10]),
                                 ("transaction.get", [txid]), ("transaction.get_merkle", [txid, height])]:
                (result,), ns, size = c.call("blockchain." + name, [params])
                if name == "block.header":
                    header = bytes.fromhex(result)
                    assert sha2(header)[::-1].hex() == row["block"]
                elif name == "block.headers":
                    raw = bytes.fromhex(result["hex"])
                    assert result["count"] == 10 and len(raw) == 800 and raw[:80] == header
                    for j in range(80, 800, 80):
                        assert raw[j+4:j+36] == sha2(raw[j-80:j])
                elif name == "transaction.get":
                    assert hashlib.sha256(bytes.fromhex(result)).hexdigest() == row["digest"]
                else:
                    check_proof(result, row, header)
                emit(method=name, case=i, trial=trial, ns=ns, size=size)
            raw, ns, size = get_http(conn, f"/tx/{txid}/merkle-proof")
            check_proof(json.loads(raw), row, header)
            emit(method="esplora.proof", case=i, trial=trial, ns=ns, size=size)
    c.close()


def classify(data, conn):
    for n in (1, 10, 20, 21, 50, 100):
        c = Client()
        try:
            results, ns, size = c.call("server.ping", [[] for _ in range(n)])
            assert results == [None] * n
            emit(batch=n, outcome="accepted", ns=ns, size=size)
        except (EOFError, OSError, RuntimeError) as e:
            emit(batch=n, outcome=str(e))
        finally:
            c.close()
    rows = data["used"] + [dict(script=s) for s in data["empty"]]
    for i, row in enumerate(rows):
        raw, ns, size = get_http(conn, "/scripthash/" + row["script"])
        stats = json.loads(raw)
        chain = stats["chain_stats"]
        count = chain["tx_count"]
        assert (count > 0) == ("txid" in row), i
        emit(case=i, method="esplora.stats", ns=ns, size=size, history=count,
             mempool=stats["mempool_stats"]["tx_count"],
             utxos=chain["funded_txo_count"] - chain["spent_txo_count"],
             balance=chain["funded_txo_sum"] - chain["spent_txo_sum"])


def wallet(data):
    for trial in range(3):
        for used, unused in [(10, 20), (100, 40), (1000, 100), (3000, 200)]:
            rows = data["used"][:used] + data["empty"][:unused]
            assert len(rows) == used + unused
            for batch in ([1, 10, 20], [10, 20, 1], [20, 1, 10])[trial]:
                tags = dict(trial=trial, used=used, unused=unused, batch=batch)
                for reconnect in (False, True):
                    start = time.perf_counter_ns()
                    c = Client()
                    methods = ["subscribe"] if reconnect else [
                        "subscribe", "get_history", "get_balance", "listunspent"]
                    for method in methods:
                        selected = rows[:used] if method == "get_history" else rows
                        for offset in range(0, len(selected), batch):
                            page = selected[offset:offset+batch]
                            params = [[bytes.fromhex(r["script"])[::-1].hex()] for r in page]
                            results, ns, size = c.call("blockchain.scripthash." + method, params)
                            for row, res in zip(page, results, strict=True):
                                if method == "subscribe":
                                    if reconnect:
                                        assert res == row["status"]
                                    else:
                                        row["status"] = res
                                    assert bool(res) == bool(row["history"])
                                elif method == "get_history":
                                    assert len(res) == row["history"]
                                    assert any(t["tx_hash"] == row["txid"] and
                                               t["height"] == row["height"] for t in res)
                                    text = "".join(f"{t['tx_hash']}:{t['height']}:" for t in res)
                                    assert hashlib.sha256(text.encode()).hexdigest() == row["status"]
                                elif method == "get_balance":
                                    assert res == dict(confirmed=row["balance"], unconfirmed=0)
                                else:
                                    assert len(res) == row["utxos"]
                                    assert sum(u["value"] for u in res) == row["balance"]
                            emit(**tags, method=method, offset=offset, count=len(page),
                                 reconnect=reconnect, ns=ns, size=size)
                    emit(**tags, reconnect=reconnect, elapsed_ns=time.perf_counter_ns()-start)
                    c.close()


def subscriptions(data):
    def mark(phase):
        emit(phase=phase, trial=trial, distinct=distinct)
        if sys.stdin.readline().strip() != "ok":
            raise RuntimeError("sampler disconnected")

    def fill(item):
        i, client = item
        header, ns, _ = client.call("blockchain.headers.subscribe", [[]])
        assert header[0]["height"] >= data["height"]
        if header[0]["height"] == data["height"]:
            assert sha2(bytes.fromhex(header[0]["hex"]))[::-1].hex() == data["block"]
        for offset in range(0, 200, 20):
            base = i * 200 if distinct else 0
            keys = [[hashlib.sha256(f"sub:{data['seed']}:{base+j}".encode()).hexdigest()]
                    for j in range(offset, offset+20)]
            values, ns, size = client.call("blockchain.scripthash.subscribe", keys)
            assert values == [None] * 20
            emit(client=i, trial=trial, distinct=distinct, offset=offset, ns=ns, size=size)

    def reference():
        c = Client()
        try:
            while not stop.is_set():
                values, ns, _ = c.call("blockchain.scripthash.get_balance", [[key] for key in data["empty"][:10]])
                assert values == [dict(confirmed=0, unconfirmed=0)] * 10
                emit(reference_ns=ns)
                stop.wait(0.1)
        finally:
            c.close()

    with ThreadPoolExecutor(max_workers=17) as pool:
        stop = Event()
        ref = pool.submit(reference)
        try:
            for trial in range(3):
                for distinct in ([True, False] if trial == 1 else [False, True]):
                    mark("before")
                    clients = list(pool.map(lambda _: Client(), range(100)))
                    try:
                        mark("connected")
                        start = time.perf_counter_ns()
                        list(pool.map(fill, enumerate(clients)))
                        emit(setup_ns=time.perf_counter_ns()-start, trial=trial, distinct=distinct)
                        mark("subscribed")
                        for c in clients:
                            values, ns, _ = c.call("server.ping", [[]])
                            assert values == [None]
                            emit(ping_ns=ns, trial=trial, distinct=distinct)
                    finally:
                        for c in clients:
                            c.close()
                    mark("closed")
        finally:
            stop.set()
            ref.result()


if __name__ == "__main__":
    data = json.loads(sys.stdin.readline())
    conn = http.client.HTTPConnection("127.0.0.1", 3000, timeout=30)
    if sys.argv[1] == "proofs":
        proofs(data, conn)
    elif sys.argv[1] == "classify":
        classify(data, conn)
    elif sys.argv[1] == "wallet":
        wallet(data)
    elif sys.argv[1] == "subscriptions":
        subscriptions(data)
    else:
        raise ValueError(sys.argv[1])
