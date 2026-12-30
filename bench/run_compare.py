"""Run from a fresh host directory containing compare.py, wallet.py and current.json."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path.cwd().parent))
from probe import IMAGE, core
from run_wallet import counters


def healthy():
    apps = json.loads(subprocess.check_output(["docker", "inspect", *servers.values(),
                                              os.environ["CORE_CONTAINER"], os.getenv("BENCH_PREFIX", "hematite") + "-soak-100"]))
    for app in apps:
        s = app["State"]
        assert s["Running"] and not s["OOMKilled"] and s.get("Health", {}).get("Status") != "unhealthy"
    return {a["Name"][1:]: (a["Id"], a["State"]["Pid"], a["RestartCount"]) for a in apps}


def snapshot(pid):
    values = counters(pid)
    values.pop("stat")
    values["status"] = [s for s in values["status"].splitlines() if s.startswith(("VmRSS", "RssAnon"))]
    return values


os.umask(0o077)
servers = {"electrs": os.environ["ELECTRS_CONTAINER"], "hematite": os.environ["LIVE_CONTAINER"]}
initial = healthy()
assert hashlib.sha256(Path("current.json").read_bytes()).hexdigest() == "832259d36e6e01b1cc7eb095bcee34ee6e606b00b5fa0eb3b14656266d97154f"
expected = None
for trial in range(4):
    for server in (servers if trial % 2 == 0 else reversed(servers)):
        assert healthy() == initial
        cid, pid, _ = initial[servers[server]]
        base = f"{trial}-{server}"
        print(time.time(), base, flush=True)
        cmd = ["docker", "run", "--rm", "--name", os.getenv("BENCH_PREFIX", "hematite") + "-matched", "--network", "container:"+cid,
               "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges",
               "--user", "65534:65534", "--oom-score-adj=900"]
        for f in ("compare.py", "wallet.py", "current.json"):
            cmd += ["-v", f"{Path(f).resolve()}:/{f}:ro"]
        cmd += [IMAGE, "python", "-B", "/compare.py", "1000"]
        with open(base+".jsonl", "xb") as log, open(base+".stats", "x", buffering=1) as stats:
            print(json.dumps(snapshot(pid)), file=stats)
            with subprocess.Popen(cmd, stdout=log) as proc:
                try:
                    while True:
                        try:
                            rc = proc.wait(timeout=10)
                            assert rc == 0, (base, rc)
                            break
                        except subprocess.TimeoutExpired:
                            assert healthy() == initial
                            print(json.dumps(snapshot(pid)), file=stats)
                finally:
                    if proc.poll() is None:
                        subprocess.run(["docker", "stop", os.getenv("BENCH_PREFIX", "hematite") + "-matched"])
            print(json.dumps(snapshot(pid)), file=stats)
        assert healthy() == initial
        rows = list(map(json.loads, Path(base+".jsonl").read_text().splitlines()))
        assert rows[-1]["complete"] and rows[0]["block"] == core("getblockhash", rows[0]["height"])
        results = {(r["method"], r["case"]): r["digest"] for r in rows if "method" in r}
        assert len(results) == 2480
        if expected is None:
            expected = results
        assert results == expected, [k for k in results if results[k] != expected.get(k)][:5]
        print(time.time(), base, "verified", flush=True)
