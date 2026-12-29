"""Run from the live measurement directory after corpus.py, with a pinned cases.json."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from probe import IMAGE


def clients():
    data = json.loads(Path("corpus.json").read_bytes())
    stats = [x for x in map(json.loads, Path("classify.jsonl").read_text().splitlines())
             if "case" in x]
    rows = data["used"] + [dict(script=s) for s in data["empty"]]
    out = dict(used=[], empty=[])
    for i, (row, info) in enumerate(zip(rows, stats, strict=True)):
        assert info["case"] == i
        if info["mempool"] or info["history"] > 500 or info["utxos"] > 500:
            continue
        out["used" if info["history"] else "empty"].append(row | info)
    assert len(out["used"]) >= 3000 and len(out["empty"]) >= 200
    return json.dumps(out).encode()


def counters(pid):
    root = Path("/proc") / str(pid)
    cg = Path("/sys/fs/cgroup") / (root / "cgroup").read_text().split("::")[1].strip().lstrip("/")
    return dict(time=time.time(), status=(root / "status").read_text(),
                stat=(root / "stat").read_text(), **{name: (cg / name).read_text()
                for name in ("cpu.stat", "io.stat", "memory.stat", "memory.events")})


if __name__ == "__main__":
    os.umask(0o077)
    stage = sys.argv[1]
    app = json.loads(subprocess.check_output(["docker", "inspect", os.environ["LIVE_CONTAINER"]]))[0]
    assert app["State"]["Running"] and not app["HostConfig"]["PortBindings"]
    pid = app["State"]["Pid"]
    if stage == "wallet":
        data = clients()
    elif stage == "proofs":
        data = Path(sys.argv[2]).read_bytes()
    elif stage in ("classify", "subscriptions"):
        data = Path("corpus.json").read_bytes()
    else:
        raise ValueError(stage)
    script = Path(__file__).with_name("wallet.py").resolve()
    metadata = dict(input_sha256=hashlib.sha256(data).hexdigest(),
                    client_sha256=hashlib.sha256(script.read_bytes()).hexdigest(),
                    before=counters(pid))
    with open(stage + ".jsonl", "xb") as log:
        command = ["docker", "run", "--rm", "-i", "--network",
            "container:" + app["Id"], "--user", "65534:65534", "--read-only",
            "--cap-drop=ALL", "--security-opt=no-new-privileges", "--oom-score-adj=900",
            "-v", f"{script}:/wallet.py:ro", IMAGE, "python", "-B", "/wallet.py", stage]
        if stage == "subscriptions":
            with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
                proc.stdin.write(data.strip() + b"\n")
                proc.stdin.flush()
                for line in proc.stdout:
                    row = json.loads(line)
                    if "phase" in row:
                        row["server"] = counters(pid)
                        proc.stdin.write(b"ok\n")
                        proc.stdin.flush()
                    log.write(json.dumps(row).encode() + b"\n")
                result = subprocess.CompletedProcess(command, proc.wait())
        else:
            result = subprocess.run(command, input=data, stdout=log)
    metadata.update(after=counters(pid), returncode=result.returncode)
    Path(stage + ".json").write_text(json.dumps(metadata))
    result.check_returncode()
