"""Host-side safety checks and sampling. Run from $LAB_ROOT/phase1."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path.cwd().parent))
from run_wallet import counters, IMAGE


def inspect():
    apps = json.loads(subprocess.check_output(["docker", "inspect", os.environ["LIVE_CONTAINER"],
        os.environ["CORE_CONTAINER"], *os.environ["WATCH_CONTAINERS"].split()]))
    for app in apps:
        state = app["State"]
        assert state["Running"] and state.get("Health", {}).get("Status") != "unhealthy", app["Name"]
    assert not apps[0]["HostConfig"]["PortBindings"]
    return apps[0]


def run(mode, n):
    app = inspect()
    pid = app["State"]["Pid"]
    label = f"hematite-{mode}-{n}"
    name = os.getenv("BENCH_PREFIX", "hematite") + f"-{mode}-{n}"
    cmd = ["docker", "run", "--rm", "--name", name, "--network", "container:"+app["Id"],
           "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges",
           "--user", "65534:65534", "--oom-score-adj=900", "--ulimit", "nofile=65536:65536",
           "--tmpfs", "/tmp"]
    for f in ["phase.py", "wallet.py", "current.json", "peaks.json"]:
        cmd += ["-v", f"{Path(f).resolve()}:/{f}:ro"]
    cmd += [IMAGE, "python", "-B", "/phase.py", mode, str(n)]
    with open(label+".jsonl", "xb") as log, open(label+".stats", "x", buffering=1) as stats:
        def sample():
            row = counters(pid)
            row["fds"] = int(subprocess.check_output(["docker", "exec", app["Id"], "sh", "-c",
                                                      "ls /proc/1/fd | wc -l"]))
            print(json.dumps(row), file=stats)
            assert "oom_kill 0\n" in row["memory.events"]
        sample()
        proc = subprocess.Popen(cmd, stdout=log)
        try:
            while True:
                try:
                    rc = proc.wait(timeout=10 if mode == "soak" else 1)
                    assert rc == 0, (mode, n, rc)
                    break
                except subprocess.TimeoutExpired:
                    assert inspect()["Id"] == app["Id"]
                    sample()
            sample()
        finally:
            if proc.poll() is None:
                subprocess.run(["docker", "stop", name])
                proc.wait()
    print(time.time(), name, "complete", flush=True)


os.umask(0o077)
if sys.argv[1] == "soak":
    run("soak", 100)
elif sys.argv[1] == "sequential":
    run("sequential", 1)
elif sys.argv[1] == "sharded":
    for n in (200, 1000, 2000):
        run("sharded", n)
else:
    for n in map(int, sys.argv[1:]):
        run("mixed", n)
