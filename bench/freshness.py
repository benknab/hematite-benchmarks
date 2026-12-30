"""Passive Core rawtx sampler and loopback Electrum observers. No wallet access."""
import asyncio
import hashlib
import json
import sys
import time


def emit(**row):
    print(json.dumps(dict(t=time.time(), **row)), flush=True)


def parse(raw):
    # Strip marker, flag and witness before hashing a SegWit transaction.
    p = 6 if raw[4:6] == b"\0\1" else 4
    start = p

    def compact():
        nonlocal p
        x = raw[p]
        p += 1
        if x < 253:
            return x
        size = 1 << (x-252)
        p += size
        return int.from_bytes(raw[p-size:p], "little")

    inputs = compact()
    if raw[p:p+32] == bytes(32):
        return None
    for _ in range(inputs):
        p += 36
        size = compact()
        p += size+4
    scripts = []
    for _ in range(compact()):
        value = int.from_bytes(raw[p:p+8], "little")
        p += 8
        size = compact()
        script = raw[p:p+size]
        p += size
        if value and script[:2] in (b"\0\x14", b"\x51\x20"):
            scripts.append(hashlib.sha256(script).digest()[::-1].hex())
    tx = raw[:4]+raw[start:p]+raw[-4:]
    return hashlib.sha256(hashlib.sha256(tx).digest()).digest()[::-1].hex(), scripts


def observe():
    import zmq
    s = zmq.Context().socket(zmq.SUB)
    s.connect(sys.argv[2])
    s.subscribe(b"rawtx")
    s.rcvtimeo = 60000
    last = -3
    seen = set()
    previous = None
    while True:
        _, raw, seq = s.recv_multipart()
        at = time.time()
        seq = int.from_bytes(seq, "little")
        if previous is not None and seq != (previous+1) % 2**32:
            emit(gap=seq-previous-1)
        previous = seq
        if at-last < 3:
            continue
        parsed = parse(raw)
        if parsed:
            tx, keys = parsed
            for key in keys:
                if key not in seen:
                    seen.add(key)
                    emit(at=at, tx=tx, key=key)
                    last = at
                    break


async def client():
    reader, writer = await asyncio.open_connection("127.0.0.1", 50001)
    pending = {}
    events = {}
    serial = 0

    async def read():
        while True:
            line = await reader.readline()
            now = time.time()
            if not line:
                raise EOFError
            row = json.loads(line)
            if "method" in row:
                if row["method"] == "blockchain.scripthash.subscribe":
                    key, status = row["params"]
                    if key in events and status:
                        events[key].put_nowait(now)
                continue
            f = pending.pop(row["id"])
            if row.get("error"):
                f.set_exception(RuntimeError(row["error"]))
            else:
                f.set_result((row["result"], now))

    async def call(method, params):
        nonlocal serial
        serial += 1
        f = pending[serial] = asyncio.get_running_loop().create_future()
        writer.write(json.dumps(dict(id=serial, method=method, params=params)).encode()+b"\n")
        return await asyncio.wait_for(f, 30)

    async def sample(row):
        key, tx = row["key"], row["tx"]
        q = events[key] = asyncio.Queue()
        sent = time.time()
        status, reply = await call("blockchain.scripthash.subscribe", [key])
        first = reply if status else None
        while True:
            if first is None:
                try:
                    first = await asyncio.wait_for(q.get(), max(.001, row["at"]+30-time.time()))
                except TimeoutError:
                    entries, checked = await call("blockchain.scripthash.get_history", [key])
                    emit(case=row["case"], sent=sent, reply=reply, timeout=True,
                         present=any(x["tx_hash"] == tx for x in entries), checked=checked)
                    return
            entries, checked = await call("blockchain.scripthash.get_history", [key])
            if any(x["tx_hash"] == tx and x["height"] <= 0 for x in entries):
                emit(case=row["case"], sent=sent, reply=reply, first=first,
                     initial=first == reply, checked=checked)
                return
            first = None

    async def safe_sample(row):
        try:
            await sample(row)
        except RuntimeError as err:
            emit(case=row["case"], refusal=str(err))

    async def reference():
        key = hashlib.sha256(b"freshness-empty").hexdigest()
        assert (await call("blockchain.scripthash.subscribe", [key]))[0] is None
        emit(ready=True)
        while True:
            begin = time.time()
            value, end = await call("blockchain.scripthash.get_balance", [key])
            assert value == {"confirmed": 0, "unconfirmed": 0}
            emit(balance_ms=(end-begin)*1000)
            await asyncio.sleep(max(0, 1-(time.time()-begin)))

    async with asyncio.TaskGroup() as group:
        r = group.create_task(read())
        await call("server.version", ["bench", "1.4"])
        ref = group.create_task(reference())
        tasks = []
        while line := await asyncio.to_thread(sys.stdin.readline):
            tasks.append(group.create_task(safe_sample(json.loads(line))))
        await asyncio.gather(*tasks)
        ref.cancel()
        r.cancel()
    writer.close()


if sys.argv[1] == "screen":
    import http.client
    for line in sys.stdin:
        key = bytes.fromhex(json.loads(line)["key"])[::-1].hex()
        conn = http.client.HTTPConnection("127.0.0.1", 3000, timeout=30)
        conn.request("GET", "/scripthash/"+key)
        res = conn.getresponse()
        assert res.status == 200
        print(json.loads(res.read())["chain_stats"]["tx_count"], flush=True)
        conn.close()
elif sys.argv[1] == "observe":
    observe()
else:
    asyncio.run(client())
