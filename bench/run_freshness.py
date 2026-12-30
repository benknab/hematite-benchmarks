"""One clock, same events on both servers; require Core mempool membership."""
import contextlib
import json
import os
from pathlib import Path
import subprocess
import threading

os.umask(0o077)
base = ["docker", "run", "--rm", "-i", "--read-only", "--cap-drop=ALL",
        "--security-opt=no-new-privileges", "--user", "65534:65534", "--oom-score-adj=900",
        "-v", f"{Path('freshness.py').resolve()}:/test.py:ro"]
python = ["python:3.13-slim-bookworm", "python", "-B", "/test.py"]
ip = json.loads(subprocess.check_output(["docker", "inspect", os.environ["CORE_CONTAINER"]]))[0]["NetworkSettings"]["Networks"][os.environ["CORE_NETWORK"]]["IPAddress"]
with contextlib.ExitStack() as stack:
    clients = []
    for name, container in (("electrs", os.environ["ELECTRS_CONTAINER"]), ("hematite", os.environ["LIVE_CONTAINER"])):
        log = stack.enter_context(open(name+".jsonl", "x", buffering=1))
        p = stack.enter_context(subprocess.Popen(base+["--network", "container:"+container]+python+["client"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True))
        ready = p.stdout.readline()
        assert json.loads(ready)["ready"]
        log.write(ready)
        def copy(proc, sink):
            for line in proc.stdout:
                sink.write(line)
        thread = threading.Thread(target=copy, args=(p, log))
        thread.start()
        clients.append((p, thread))
    with open("core.jsonl", "x", buffering=1) as log, subprocess.Popen(
            base+["--network", "container:" + os.environ["LIVE_CONTAINER"]]+python+["screen"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as screen:
        observer = subprocess.Popen(base+["--network", os.environ["CORE_NETWORK"], "--name", os.getenv("BENCH_PREFIX", "hematite") + "-observer",
            "-e", "PYTHONPATH=/deps", "-v", f"{Path('deps').resolve()}:/deps:ro"]+python+
            ["observe", f"tcp://{ip}:28333"], stdout=subprocess.PIPE, text=True)
        n = 0
        try:
            for line in observer.stdout:
                row = json.loads(line)
                if "gap" in row:
                    log.write(line)
                    continue
                screen.stdin.write(line)
                screen.stdin.flush()
                history = int(screen.stdout.readline())
                if history:
                    print(json.dumps(dict(skipped=history, at=row["at"])), file=log)
                    continue
                row["case"] = n
                for p, _ in clients:
                    p.stdin.write(json.dumps(row)+"\n")
                    p.stdin.flush()
                result = subprocess.run(["docker", "exec", os.environ["CORE_CONTAINER"], "bitcoin-cli",
                    "-datadir=" + os.environ["CORE_DATADIR"], "getmempoolentry", row["tx"]],
                    capture_output=True, text=True)
                row["confirmed_in_pool"] = result.returncode == 0
                print(json.dumps(row), file=log)
                n += 1
                if n == 60:
                    break
            assert n == 60
        finally:
            subprocess.run(["docker", "stop", os.getenv("BENCH_PREFIX", "hematite") + "-observer"], stdout=subprocess.DEVNULL)
            observer.wait()
    for p, _ in clients:
        p.stdin.close()
    for p, thread in clients:
        thread.join()
        assert p.wait() == 0
