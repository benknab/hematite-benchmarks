"""Supervise one limited mainnet import from the Linux benchmark host."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import time

NAME = os.environ["IMPORT_CONTAINER"]
SOURCE = "d5e72d0c5d4a65fa2508882b2fcfe0aa461cfda3"
IMAGE = "debian:bookworm-slim@sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c"
SSD = Path(os.environ["SSD_MOUNT"])
HDD = Path(os.environ["HDD_MOUNT"])
DB = SSD / f"hematite-{SOURCE[:7]}-run1"
BIN = Path("baseline/hematite").resolve()
GIB = 1024**3


def cmd(*args):
    return subprocess.check_output(args, timeout=15, text=True).strip()


def docker(*args):
    return cmd("docker", *args)


def snapshot():
    root = DB / "mainnet"
    try:
        manifest = (root / "manifest").read_text()
        segments = [line.split() for line in manifest.splitlines()
                    if line.startswith("segment ")]
        if not segments:
            return {}
        _, ident, first, count, _ = segments[-1]
        with (root / f"{int(ident)}.seg").open("rb") as f:
            magic, start, blocks, tx, n = struct.unpack("<8sIIII", f.read(24))
        if magic != b"HEMATIT2" or (start, blocks) != (int(first), int(count)):
            raise RuntimeError("unexpected segment header")
        return dict(height=start + blocks - 1, transactions=tx + n,
                    segments=segments, active_bytes=sum(int(s[4]) for s in segments),
                    allocated=sum(f.stat().st_blocks * 512 for f in root.iterdir()))
    except FileNotFoundError:
        return {}  # Startup or a concurrent merge. Retry at the next sample.


def pressure(resource):
    line = Path(resource).read_text().splitlines()[1]
    return float(dict(x.split("=") for x in line.split()[1:])["avg10"])


def host():
    mem = Path("/proc/meminfo").read_text().splitlines()
    return dict(available=int(next(x for x in mem if x.startswith("MemAvailable:")).split()[1])*1024,
                free=shutil.disk_usage(SSD).free, root_free=shutil.disk_usage("/").free,
                memory_stall=pressure("/proc/pressure/memory"), io_stall=pressure("/proc/pressure/io"))


def group(pid):
    path = Path(f"/proc/{pid}/cgroup").read_text().strip().split("::")[1]
    return Path("/sys/fs/cgroup") / path.lstrip("/")


def guard(h):
    if h["available"] < 12*GIB:
        raise RuntimeError("host memory reserve reached")
    if h["free"] < 500*GIB or h["root_free"] < 100*GIB:
        raise RuntimeError("disk reserve reached")
    if not SSD.is_mount() or not HDD.is_mount():
        raise RuntimeError("missing external disk")


def check_stalls(h, since, now):
    # A throttled import can itself raise global PSI. Track each peer separately.
    checks = {"host": (h["memory_stall"], 10, 120)}
    for kind, threshold, seconds in [("memory", 5, 120), ("io", 30, 180)]:
        for name, value in h["neighbor_" + kind].items():
            checks[kind + name] = (value, threshold, seconds)
    for key, (value, threshold, seconds) in checks.items():
        if value <= threshold:
            since.pop(key, None)
        elif now - since.setdefault(key, now) >= seconds:
            raise RuntimeError(f"sustained pressure: {key} above {threshold}% for {seconds}s")


def verify_resume(index, cli):
    if not index:
        raise RuntimeError("no checkpoint to resume")
    height = tx = 0
    for _, ident, first, count, size in index["segments"]:
        path = DB / "mainnet" / f"{int(ident)}.seg"
        with path.open("rb") as f:
            magic, start, blocks, offset, n = struct.unpack("<8sIIII", f.read(24))
            if (magic != b"HEMATIT2" or start != height or offset != tx
                    or start != int(first) or blocks != int(count) or blocks == 0
                    or path.stat().st_size != int(size)):
                raise RuntimeError(f"invalid checkpoint segment {ident}")
            height += blocks
            tx += n
            f.seek(64 + 144 * (blocks - 1) + 32)
            digest = hashlib.sha256(hashlib.sha256(f.read(80)).digest()).digest()
            if digest[::-1].hex() != docker(*cli, "getblockhash", str(height - 1)):
                raise RuntimeError(f"Core disagrees at height {height - 1}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--resume", type=Path, help="previous run directory")
    previous = parser.parse_args().resume
    os.umask(0o077)
    guard(host())
    if not previous and (host()["free"] < 1150*GIB or any(DB.iterdir())):
        raise RuntimeError("need empty index and 1150 GiB free")
    for path, key in [(SSD, "SSD_UUID"), (HDD, "HDD_UUID")]:
        if cmd("findmnt", "-no", "UUID", str(path)) != os.environ[key]:
            raise RuntimeError("unexpected mount")
    core = json.loads(docker("inspect", os.environ["CORE_CONTAINER"]))[0]
    watched = json.loads(docker("inspect", os.environ["CORE_CONTAINER"], *os.environ["WATCH_CONTAINERS"].split()))
    neighbors = {str(i): group(app["State"]["Pid"]) for i, app in enumerate(watched)}
    ip = core["NetworkSettings"]["Networks"][os.environ["CORE_NETWORK"]]["IPAddress"]
    cookie = next(m["Source"] for m in core["Mounts"]
                  if m["Destination"] == os.environ["CORE_DATADIR"]) + "/.cookie"
    cli = ["exec", os.environ["CORE_CONTAINER"], "bitcoin-cli", "-datadir=" + os.environ["CORE_DATADIR"]]
    chain = json.loads(docker(*cli, "getblockchaininfo"))
    if chain["chain"] != "main" or chain["pruned"] or chain["initialblockdownload"]:
        raise RuntimeError("need synced archival Core")
    initial = {}
    binary = hashlib.sha256(BIN.read_bytes()).hexdigest()
    if previous:
        old = json.loads((previous / "environment.json").read_text())
        if old["commit"] != SOURCE or old["binary"] != binary:
            raise RuntimeError("baseline changed")
        initial = snapshot()
        verify_resume(initial, cli)
    out = Path(time.strftime("run-%Y%m%dT%H%M%SZ", time.gmtime()))
    out.mkdir()
    args = [
        "run", "-d", "--name", NAME, "--network", os.environ["CORE_NETWORK"],
        "--user", os.environ["INDEX_USER"], "--read-only", "--cap-drop=ALL",
        "--security-opt=no-new-privileges", "--restart=no",
        "--memory=2g", "--memory-swap=2g", "--oom-score-adj=900",
        "--cpus=2", "--cpu-shares=128", "--pids-limit=128",
        f"--device-read-bps=/dev/{os.environ['HDD_DEVICE']}:24mb", f"--device-read-iops=/dev/{os.environ['HDD_DEVICE']}:60",
        f"--device-read-bps=/dev/{os.environ['SSD_DEVICE']}:96mb", f"--device-write-bps=/dev/{os.environ['SSD_DEVICE']}:64mb",
        "--log-opt=max-size=10m", "--log-opt=max-file=3",
        "--mount", f"type=bind,src={BIN},dst=/hematite,readonly",
        "--mount", f"type=bind,src={os.environ['CORE_BLOCKS']},dst=/blocks,readonly",
        "--mount", f"type=bind,src={cookie},dst=/node/.cookie,readonly",
        "--mount", f"type=bind,src={DB},dst=/db",
        IMAGE, "/hematite", "--network", "mainnet", "--db-dir", "/db",
        "--daemon-dir", "/node", "--blocks-dir", "/blocks",
        "--daemon-rpc-addr", f"{ip}:8332"]
    for mount, device in [(SSD, os.environ["SSD_DEVICE"]), (HDD, os.environ["HDD_DEVICE"])]:
        if cmd("findmnt", "-no", "SOURCE", str(mount)) not in (
                f"/dev/{device}1", f"/dev/{device}p1"):
            raise RuntimeError("device caps no longer match mounts")
    meta = dict(commit=SOURCE, binary=binary, previous=str(previous) if previous else None,
                initial=initial, supervisor=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                chain=chain, mempool=json.loads(docker(*cli, "getmempoolinfo")),
                core=core["Image"], kernel=cmd("uname", "-r"), cpu=cmd("lscpu"),
                disks=cmd("lsblk", "-o", "NAME,MAJ:MIN,MODEL,FSTYPE,SIZE"),
                host=host(), start=time.time())
    (out / "environment.json").write_text(json.dumps(meta, indent=2))
    start = time.monotonic()
    cid = docker(*args)
    print(out, flush=True)
    try:
        state = json.loads(docker("inspect", "-f", "{{json .State}}", cid))
        cg = group(state["Pid"])
        since = {}
        last_change = start
        initial_height = initial.get("height", -1)
        height = initial_height
        with (out / "samples.jsonl").open("x", buffering=1) as log:
            while True:
                h = host()
                # The import itself stalls on io.max. Measure neighboring services directly.
                h["neighbor_io"] = {name: pressure(path / "io.pressure")
                                    for name, path in neighbors.items()}
                h["neighbor_memory"] = {name: pressure(path / "memory.pressure")
                                        for name, path in neighbors.items()}
                stats = {k: (cg / k).read_text().strip() for k in (
                    "memory.current", "memory.peak", "memory.stat", "memory.events",
                    "memory.swap.current", "cpu.stat", "io.stat", "memory.pressure",
                    "io.pressure", "io.max", "cpu.max", "memory.max", "memory.swap.max")}
                index = snapshot()
                now = time.monotonic()
                print(json.dumps(dict(time=time.time(), elapsed=now-start, host=h,
                                      index=index, cgroup=stats)), file=log)
                guard(h)
                check_stalls(h, since, now)
                if index.get("height", -1) > height:
                    height = index["height"]
                    last_change = now
                if height >= chain["blocks"]:
                    tip = json.loads(docker(*cli, "getblockchaininfo"))
                    if height == tip["blocks"]:
                        (out / "tip.json").write_text(json.dumps(tip, indent=2))
                        print("Reached Core height", height, flush=True)
                        return
                if now-last_change > (3600 if height > initial_height else 86400):
                    raise RuntimeError("no index progress")
                if now-start > 7*86400:
                    raise RuntimeError("runtime limit")
                if "asking bitcoind for" in subprocess.check_output(
                        ["docker", "logs", "--tail", "20", cid],
                        stderr=subprocess.STDOUT, text=True, timeout=10):
                    raise RuntimeError("unexpected RPC import")
                time.sleep(10)
    finally:
        subprocess.run(["docker", "stop", "-t", "20", cid], check=True, timeout=40)


if __name__ == "__main__":
    main()
