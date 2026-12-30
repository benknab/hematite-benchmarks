"""Time receipt of ten consecutive headers on every loopback connection."""
import asyncio
import hashlib
import json
import sys
import time


async def main(n):
    keys = [hashlib.sha256(f"notify:{i}".encode()).hexdigest() for i in range(20)]
    calls = [dict(id=0, method="blockchain.headers.subscribe", params=[])]
    calls += [dict(id=i+1, method="blockchain.scripthash.subscribe", params=[key])
              for i, key in enumerate(keys)]
    wire = b"".join(json.dumps(c).encode()+b"\n" for c in calls)
    peers = []
    for i in range(n):
        reader, writer = await asyncio.open_connection("127.0.0.1", 50001)
        writer.write(wire)
        for j in range(len(calls)):
            reply = json.loads(await reader.readline())
            assert reply["id"] == j
            if j == 0:
                if i == 0:
                    initial = reply["result"]
                assert reply["result"] == initial
            else:
                assert reply["result"] is None
        peers.append((reader, writer))
    print(json.dumps(dict(start=initial, clients=n, time=time.time())), flush=True)

    async def receive(reader, writer):
        while True:
            try:
                raw = await asyncio.wait_for(reader.readline(), 60)
            except TimeoutError:
                writer.write(b'{"id":21,"method":"server.ping","params":[]}\n')
                continue
            when = time.time_ns()
            obj = json.loads(raw)
            if obj.get("id") == 21:
                assert obj["result"] is None
                continue
            assert obj["method"] == "blockchain.headers.subscribe"
            return obj["params"][0], when

    prev = initial
    for _ in range(10):
        events = await asyncio.gather(*(receive(*pair) for pair in peers))
        header = events[0][0]
        assert all(h == header for h, _ in events)
        assert header["height"] == prev["height"] + 1
        raw = bytes.fromhex(header["hex"])
        assert raw[4:36] == digest(prev)
        print(json.dumps(dict(height=header["height"], block=digest(header)[::-1].hex(),
                              arrivals=[t for _, t in events])), flush=True)
        prev = header


def digest(header):
    return hashlib.sha256(hashlib.sha256(bytes.fromhex(header["hex"])).digest()).digest()


asyncio.run(main(int(sys.argv[1])))
