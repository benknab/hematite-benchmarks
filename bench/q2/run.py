"""Host controller: one generator at a time, no access to wallet RPC."""
import json
import os
from pathlib import Path
import random
import struct
import subprocess
import sys
import tempfile
import time

assert __debug__
os.umask(0o077)
env = os.environ
targets = {"mainnet":env["LIVE_CONTAINER"], "regtest":env["REG_INDEX"]}
neighbors = [env["CORE_CONTAINER"],env["REG_CORE"],*env["WATCH_CONTAINERS"].split()]
image = "debian:bookworm-slim@sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c"


def health():
    apps = json.loads(subprocess.check_output(
        ["docker","inspect",*targets.values(),*neighbors], timeout=10))
    for i, app in enumerate(apps):
        state = app["State"]
        assert state["Running"] and not state["OOMKilled"], i
        assert state.get("Health",{}).get("Status") != "unhealthy", i
    assert all(not a["HostConfig"]["PortBindings"] for a in (apps[0],apps[1],apps[3]))
    assert apps[3]["HostConfig"]["NetworkMode"]=="none"
    assert apps[1]["HostConfig"]["NetworkMode"]=="container:"+apps[3]["Id"]
    ram = int(next(l for l in open("/proc/meminfo") if l.startswith("MemAvailable")).split()[1])
    assert ram > 8*1024**2
    assert float(Path("/proc/pressure/memory").read_text().splitlines()[1].split()[1].split("=")[1]) < 2
    return [(a["Id"],a["State"]["Pid"],a["RestartCount"]) for a in apps]


def counters(pid):
    cg = Path("/sys/fs/cgroup") / Path(f"/proc/{pid}/cgroup").read_text().split("::")[1].strip().lstrip("/")
    cpu = int((cg/"cpu.stat").read_text().split()[1])
    io = sum(int(s.split()[1].split("=")[1]) for s in (cg/"io.stat").read_text().splitlines())
    return cpu,io


def payload(chain,method):
    b = (Path(chain)/method).read_bytes()
    if method=="rest-tip" and chain=="mainnet":
        # A new tip between this call and the last read invalidates the run.
        height = subprocess.check_output(["docker","exec",env["CORE_CONTAINER"],"bitcoin-cli",
            "-datadir="+env["CORE_DATADIR"],"getblockcount"],timeout=10).strip()
        assert height.isdigit() and len(height)==struct.unpack_from("<I",b,16)[0]
        b = b[:-len(height)]+height
    return b


def run(chain,method,trial,duration):
    assert health()==baseline
    cid,pid,_ = baseline[list(targets).index(chain)]
    seed = 20270103+trial
    name = env["BENCH_PREFIX"]+"-client"
    cmd = ["docker","run","--rm","--name",name,"-i","--network","container:"+cid,
           "--read-only","--cap-drop=ALL","--security-opt=no-new-privileges","--user","65534:65534",
           "-v",f"{Path.cwd()}/load:/load:ro",image,"/load",str(duration),str(seed)]
    data = payload(chain,method)
    a = time.time()
    c0,r0 = counters(pid)
    with tempfile.TemporaryFile() as output, subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=output) as p:
        try:
            p.stdin.write(data)
            p.stdin.close()
            while True:
                try:
                    p.wait(timeout=2)
                    break
                except subprocess.TimeoutExpired:
                    assert health()==baseline and time.time()-a < duration+30
            output.seek(0)
            result = json.load(output)
        finally:
            if p.poll() is None:
                subprocess.run(["docker","stop","-t","1",name],timeout=10)
    c1,r1 = counters(pid)
    result.update(chain=chain,method=method,trial=trial,seconds=duration,seed=seed,
                  start=a,stop=time.time(),server_cpu_us=c1-c0,server_read_delta=r1-r0)
    print(json.dumps(result,separators=(",",":")),flush=True)
    assert not p.returncode and not result["error"] and min(result["threads"])>0, (chain,method,trial)
    assert health()==baseline


def plan():
    names = sorted(p.name for p in Path("regtest").iterdir())
    assert len(names)==23 and names==sorted(p.name for p in Path("mainnet").iterdir())
    rng = random.Random(20270104)
    for trial in range(6):
        rng.shuffle(names)
        for name in names:
            yield name,trial,1
    for trial,name in enumerate(["el-tx","rest-tx","el-uniform","rest-uniform"]):
        yield name,trial,60


baseline = health()
done = set()
for file in sys.argv[1:]:
    for r in map(json.loads,open(file)):
        if not r["error"] and min(r["threads"]):
            done.add((r["method"],r["trial"],r["seconds"],r["chain"]))
for method,trial,duration in plan():
    for chain in (list(targets) if trial%2 else list(targets)[::-1]):
        if (method,trial,duration,chain) not in done:
            run(chain,method,trial,duration)
