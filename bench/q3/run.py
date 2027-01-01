"""Health-guarded mainnet client runs. Only mount the selected public cases."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

assert __debug__
os.umask(0o077)
env = os.environ
image = "python:3.13-slim-bookworm@sha256:e7eb637a371cde6969075753238611dfda78dc9eeea4b5790708ebf4f1addee7"


def health():
    apps = json.loads(subprocess.check_output(["docker","inspect",env["LIVE_CONTAINER"],
        env["CORE_CONTAINER"],*env["WATCH_CONTAINERS"].split()],timeout=10))
    for i,app in enumerate(apps):
        state = app["State"]
        assert state["Running"] and not state["OOMKilled"],i
        assert state.get("Health",{}).get("Status")!="unhealthy",i
    assert not apps[0]["HostConfig"]["PortBindings"]
    ram = int(next(l for l in open("/proc/meminfo") if l.startswith("MemAvailable")).split()[1])
    assert ram > 8*1024**2
    psi = Path("/proc/pressure/memory").read_text().splitlines()[1].split()
    short,long = [float(field.split("=")[1]) for field in psi[1:3]]
    if env.get("PRESSURE_AWARE"):
        assert long<4 and short<8,(short,long)
    else:
        assert long<2 and short<(5 if sys.argv[1]=="first" else 2),(short,long)
    return [(app["Id"],app["State"]["Pid"],app["RestartCount"]) for app in apps]


def test(label,size,n,count):
    assert health()==baseline
    name = env["BENCH_PREFIX"]+"-restore"
    cmd = ["docker","run","--rm","--name",name,"--network","container:"+baseline[0][0],
           "--read-only","--cap-drop=ALL","--security-opt=no-new-privileges",
           "--user",f"{os.getuid()}:{os.getgid()}"]
    for src in ("client.py","wallet_run.py","private/wallet.json"):
        cmd += ["-v",f"{Path(src).resolve()}:/{Path(src).name}:ro"]
    if label=="first":
        cmd += ["-e","WARMUP=1"]
    elif env.get("PRESSURE_AWARE"):
        cmd += ["-e","PRESSURE_AWARE=1"]
    cmd += [image,"python","-B","/wallet_run.py",str(size),str(n),str(count)]
    with open(f"{label}-{size}-{n}.jsonl","xb") as f, subprocess.Popen(cmd,stdout=f) as proc:
        try:
            while True:
                try:
                    rc = proc.wait(timeout=3)
                    assert rc==0,(size,n,rc)
                    break
                except subprocess.TimeoutExpired:
                    assert health()==baseline
        finally:
            if proc.poll() is None:
                subprocess.run(["docker","stop","-t","2",name],timeout=10)
    assert health()==baseline
    print(time.time(),label,size,n,"complete",flush=True)


baseline = health()
if sys.argv[1]=="pilot":
    test("pilot",10,1,1)
elif sys.argv[1]=="first":
    test("first",10000,1,1)
elif sys.argv[1]=="paired":
    for i,size in enumerate([10,100,1000,3000,10000]):
        for n in ((1,4) if i%2==0 else (4,1)):
            if len(sys.argv)>2 and f"{size}-{n}" not in sys.argv[2:]:
                continue
            test("paired",size,n,5)
elif sys.argv[1]=="mixed":
    test("sustained","mixed",4,60)
else:
    raise ValueError(sys.argv[1])
