"""Exercise the production binary on a prefix of mainnet in a disposable container.

Mount /hematite and /blocks read-only. Pass Core's private REST host:port.
The fake RPC tip leaves 101 blocks after the first 128 MiB batch on mainnet.
Stop after the second direct batch, before the final 100 RPC blocks.
"""
import http.client
import http.server
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading


class Prefix(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    fetched = []

    def log_message(self, *args):
        pass

    def reply(self, body):
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        call = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        answers = {
            "getblockchaininfo": dict(chain="main", blocks=120324, headers=120324,
                                      pruned=False, initialblockdownload=False),
            "getblockcount": 120324,
            "getbestblockhash": "00000000000097bc96839d87b442c3aba71e1f94a99c50ccb7a774f2584c7e8f",
            "getblockhash": "0000000000004ca1af5ff7bb91d0d45a9efbc039cb7d27367a1439161966201c",
        }
        # The next RPC batch may arrive before the test reads the log line.
        if isinstance(call, list) or call["method"] not in answers:
            self.send_error(404)
            return
        if call["method"] == "getblockhash":
            assert call["params"] == [120224]
        self.reply(json.dumps(dict(id=call["id"], result=answers[call["method"]],
                                   error=None)).encode())

    def do_GET(self):
        assert re.fullmatch(r"/rest/spenttxouts/[0-9a-f]{64}\.bin", self.path)
        core = http.client.HTTPConnection(sys.argv[1], timeout=15)
        try:
            core.request("GET", self.path)
            response = core.getresponse()
            body = response.read()
            assert response.status == 200 and body
            self.fetched.append(self.path)
            self.reply(body)
        finally:
            core.close()


with tempfile.TemporaryDirectory() as work, http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0), Prefix) as server:
    for name in ["xor.dat", *(f"blk{i:05}.dat" for i in range(6))]:
        source = Path("/blocks") / name
        if source.exists():
            (Path(work) / name).symlink_to(source)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    proc = subprocess.Popen([
        "/hematite", "--spenttxouts", "--cookie", "test:test",
        "--daemon-rpc-addr", f"127.0.0.1:{server.server_port}",
        "--blocks-dir", work, "--db-dir", work,
    ], stderr=subprocess.PIPE, text=True)
    try:
        for line in proc.stderr:
            print(line, end="", flush=True)
            if line.startswith("batch from=120124 blocks=101 "):
                assert Prefix.fetched
                print(f"Verified {len(Prefix.fetched)} Core REST requests and second append")
                break
            if not line.startswith(("direct import:", "batch from=0 ", "indexed 120124 ")):
                raise RuntimeError("unexpected startup or missing undo batch")
        else:
            raise RuntimeError("importer exited before undo batch")
    finally:
        proc.kill()
        proc.wait()
        server.shutdown()
