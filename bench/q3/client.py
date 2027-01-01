"""Small synchronous Electrum 1.4 client. One outstanding batch per socket."""
import hashlib
import json
import os
import socket
import time


def sha(b):
    return hashlib.sha256(b).digest()


def hash256(b):
    return sha(sha(b))


def status(history):
    return sha("".join(f"{r['tx_hash']}:{r['height']}:" for r in history).encode()).hex() if history else None


class Client:
    def __init__(self, port=50001):
        self.sock = socket.create_connection(("127.0.0.1",port),timeout=90)
        self.file = self.sock.makefile("rb")
        self.notifications = []
        self.read = self.calls = 0
        self.pause_ns = 0
        self.stage = "connect"
        assert self.batch("server.version",[["wallet-bench","1.4"]])[0][1] == "1.4"

    def close(self):
        self.file.close()
        self.sock.close()

    def receive(self):
        line = self.file.readline()
        if not line:
            raise EOFError(self.stage)
        self.read += len(line)
        return json.loads(line)

    def batch(self,method,params,allow_errors=False):
        results = []
        for i in range(0,len(params),20):
            if os.getenv("WARMUP") or os.getenv("PRESSURE_AWARE"):
                while True:
                    with open("/proc/pressure/memory") as f:
                        full = float(f.readlines()[1].split()[1].split("=")[1])
                    if full < (1.5 if os.getenv("WARMUP") else 1):
                        break
                    start_pause = time.monotonic_ns()
                    time.sleep(1)
                    self.pause_ns += time.monotonic_ns()-start_pause
            batch = [dict(id=j,method=method,params=p) for j,p in enumerate(params[i:i+20])]
            self.sock.sendall(json.dumps(batch if len(batch)>1 else batch[0],separators=(",",":")).encode()+b"\n")
            self.calls += len(batch)
            while True:
                body = self.receive()
                if isinstance(body,dict) and "method" in body:
                    self.notifications.append((time.monotonic_ns(),body))
                    continue
                break
            replies = body if isinstance(body,list) else [body]
            replies.sort(key=lambda r:r["id"])
            assert [r["id"] for r in replies] == list(range(len(batch)))
            for r in replies:
                if r.get("error"):
                    if not allow_errors or r["error"]["message"] != "Too many history entries":
                        raise RuntimeError(r["error"])
                    results.append(None)
                else:
                    results.append(r["result"])
        return results

    def scripts(self,method,keys,**kw):
        return self.batch("blockchain.scripthash."+method,[[k] for k in keys],**kw)
