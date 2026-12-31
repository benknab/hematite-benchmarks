"""Supervise one mainnet import from the Linux benchmark host."""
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
SOURCE = "19eb5c76ea57f66193f01e0928da10f1280f700c"
IMAGE = "debian:bookworm-slim@sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c"
SSD = Path(os.environ["SSD_MOUNT"])
HDD = Path(os.environ["HDD_MOUNT"])
DB = SSD / f"hematite-{SOURCE[:7]}-undo"
BIN = Path("sync26/hematite").resolve()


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


def check_mounts():
    if not SSD.is_mount() or not HDD.is_mount():
        raise RuntimeError("missing external disk")
    blocks = Path(os.environ["CORE_BLOCKS"])
    if not blocks.is_absolute() or not blocks.is_dir() or not blocks.resolve().is_relative_to(HDD.resolve()):
        raise RuntimeError("CORE_BLOCKS must be a directory on the configured block storage mount")
    if blocks.stat().st_dev != HDD.stat().st_dev:
        raise RuntimeError("block directory is on an unexpected device")


def peer_pressure(neighbors, kind):
    readings = {}
    for name, path in neighbors.items():
        try:
            readings[name] = pressure(path / f"{kind}.pressure")
        except OSError:
            # A peer's cgroup can disappear during a deployment.
            continue
    return readings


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
    global SOURCE, BIN, DB, NAME
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--resume", type=Path, help="previous run directory")
    mode.add_argument("--live", type=Path, help="serve from the verified 19eb5c7 checkpoint")
    args = parser.parse_args()
    previous = args.resume or args.live
    checkpoint = DB / "mainnet"
    if args.live:
        SOURCE = "820308248b780511a5a254bf5fd33f5fde167a71"
        BIN = Path("tip26/hematite").resolve()
        DB = SSD / f"hematite-{SOURCE[:7]}-live"
        NAME = os.environ["LIVE_CONTAINER"]
    os.umask(0o077)
    check_mounts()
    if not previous and any(DB.iterdir()):
        raise RuntimeError("need empty index")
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
        if args.live:
            if (old["commit"][:7] != "19eb5c7" or
                    json.loads((previous / "queries-complete.json").read_text())["verified"] != 1024):
                raise RuntimeError("unverified live checkpoint")
            if (DB / "mainnet/manifest").read_bytes() != (checkpoint / "manifest").read_bytes():
                raise RuntimeError("live manifest differs from benchmark")
        elif old["commit"] != SOURCE or old["binary"] != binary:
            raise RuntimeError("baseline changed")
        initial = snapshot()
        verify_resume(initial, cli)
    out = Path(time.strftime(("live" if args.live else "run") + "-%Y%m%dT%H%M%SZ", time.gmtime()))
    out.mkdir()
    live = bool(args.live)
    args = [
        "run", "-d", "--name", NAME, "--network", os.environ["CORE_NETWORK"],
        "--user", os.environ["INDEX_USER"], "--read-only", "--cap-drop=ALL",
        "--security-opt=no-new-privileges", "--restart=no",
        "--oom-score-adj=900", "--pids-limit=-1",
        "--log-opt=max-size=10m", "--log-opt=max-file=3",
        "--mount", f"type=bind,src={BIN},dst=/hematite,readonly",
        "--mount", f"type=bind,src={os.environ['CORE_BLOCKS']},dst=/blocks,readonly",
        "--mount", f"type=bind,src={cookie},dst=/node/.cookie,readonly",
        "--mount", f"type=bind,src={DB},dst=/db",
        *(["--mount", f"type=bind,src={checkpoint},dst={checkpoint},readonly"] if live else []),
        IMAGE, "/hematite", "--spenttxouts", "--network", "mainnet", "--db-dir", "/db",
        "--daemon-dir", "/node", "--blocks-dir", "/blocks",
        "--daemon-rpc-addr", f"{ip}:8332"]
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
        probe = None
        with (out / "samples.jsonl").open("x", buffering=1) as log:
            while True:
                h = host()
                h["neighbor_io"] = peer_pressure(neighbors, "io")
                h["neighbor_memory"] = peer_pressure(neighbors, "memory")
                # The REST path moves undo reads into Core. These shared counters
                # also include ordinary node activity, including other clients.
                for key in ("cpu.stat", "io.stat"):
                    try:
                        h["core_" + key] = (neighbors["0"] / key).read_text().strip()
                    except OSError:
                        pass
                stats = {k: (cg / k).read_text().strip() for k in (
                    "memory.current", "memory.peak", "memory.stat", "memory.events",
                    "memory.swap.current", "cpu.stat", "io.stat", "memory.pressure",
                    "io.pressure", "io.max", "cpu.max", "memory.max", "memory.swap.max",
                    "pids.max", "cpu.weight")}
                index = snapshot()
                now = time.monotonic()
                print(json.dumps(dict(time=time.time(), elapsed=now-start, host=h,
                                      index=index, cgroup=stats)), file=log)
                check_mounts()
                height = index.get("height", -1)
                if live:
                    time.sleep(10)
                    continue
                if probe is not None:
                    if probe.poll() is not None:
                        if probe.returncode:
                            raise RuntimeError("query validation failed; inspect probe.log")
                        print("Query benchmark complete", flush=True)
                        return
                elif height >= chain["blocks"]:
                    try:
                        tip = json.loads(docker(*cli, "getblockchaininfo"))
                    except (subprocess.SubprocessError, ValueError):
                        time.sleep(10)
                        continue
                    if height == tip["blocks"]:
                        (out / "tip.json").write_text(json.dumps(tip, indent=2))
                        print("Reached Core height", height, flush=True)
                        with (out / "probe.log").open("x") as output:
                            probe = subprocess.Popen(
                                ["python3", "-u", "probe.py", str(out), cid],
                                stdout=output, stderr=subprocess.STDOUT)
                if height < chain["blocks"] - 1000:
                    try:
                        tail = subprocess.check_output(
                            ["docker", "logs", "--tail", "20", cid],
                            stderr=subprocess.STDOUT, text=True, timeout=10)
                    except subprocess.SubprocessError:
                        tail = ""
                    if "asking bitcoind for" in tail:
                        raise RuntimeError("unexpected bulk RPC import")
                time.sleep(10)
    finally:
        subprocess.run(["docker", "stop", "-t", "20", cid], check=True, timeout=40)


if __name__ == "__main__":
    main()
