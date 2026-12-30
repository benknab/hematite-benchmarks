"""Disposable restart trials. Never pass the live index to the child."""
import hashlib
import http.client
import json
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time

from wallet import Client, sha2

node = sys.argv[1]
cases = json.load(open("/cases.json"))["cases"]


def start(root):
    return subprocess.Popen(["/hematite", "--spenttxouts", "--daemon-dir", "/node",
        "--daemon-rpc-addr", node, "--blocks-dir", "/blocks", "--db-dir", str(root)],
        stderr=subprocess.PIPE, text=True)


def verify(proc, begin):
    for line in proc.stderr:
        if "serving on" in line:
            break
        if not line.startswith(("sync:", "batch ", "merge ", "indexed ")):
            raise RuntimeError(line)
    else:
        raise RuntimeError(proc.wait())
    c = Client()
    (tip,), _, _ = c.call("blockchain.headers.subscribe", [[]])
    elapsed = time.monotonic()-begin
    block = sha2(bytes.fromhex(tip["hex"]))[::-1].hex()
    conn = http.client.HTTPConnection(node)
    conn.request("GET", f"/rest/blockhashbyheight/{tip['height']}.hex")
    response = conn.getresponse()
    assert response.status == 200 and response.read().decode().strip() == block
    for row in cases:
        (raw,), _, _ = c.call("blockchain.transaction.get", [[row["txid"]]])
        assert hashlib.sha256(bytes.fromhex(raw)).hexdigest() == row["digest"]
    c.close()
    return dict(height=tip["height"], block=block, seconds=elapsed, verified=len(cases))


for trial in range(3):
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        ix = root / "mainnet"
        ix.mkdir()
        stock = Path("/stock")
        lines = (stock / "manifest").read_text().splitlines()
        keep = lines[:2]
        for line in lines[2:]:
            if line.startswith("segment ") and int(line.split()[2]) < 982092:
                keep.append(line)
                path = stock / (line.split()[1]+".seg")
                (ix/path.name).symlink_to(path)
        (ix/"manifest").write_text("\n".join(keep+["end", ""]))
        proc = start(root)
        try:
            for line in proc.stderr:
                if line.startswith("batch from=982092 "):
                    print(line.strip(), flush=True)
                    break
            else:
                raise RuntimeError("no catch-up batch")
            for stage, sig in [("catchup", signal.SIGKILL), ("term", signal.SIGTERM),
                               ("steady", signal.SIGKILL)]:
                proc.send_signal(sig)
                code = proc.wait()
                assert code == -sig or (sig == signal.SIGTERM and code == 0)
                begin = time.monotonic()
                proc = start(root)
                print(json.dumps(dict(stage=stage, trial=trial, exit=code, **verify(proc, begin))),
                      flush=True)
        finally:
            proc.terminate()
            proc.wait()
