"""Summarize a run without touching the live database."""
import json
from pathlib import Path
import sys


def report(run):
    env = json.loads((run / "environment.json").read_text())
    chain = env["chain"]
    print(env["commit"], "starting Core height", chain["blocks"], chain["bestblockhash"])
    targets = iter([200000, 400000, 600000, 700000, 800000, 900000, 950000, chain["blocks"]])
    target = next(targets)
    peaks = {}
    last = {}
    with (run / "samples.jsonl").open() as samples:
        for line in samples:
            if not line.endswith("\n"):
                break
            last = json.loads(line)
            index = last["index"]
            cg = last["cgroup"]
            mem = dict(row.split() for row in cg["memory.stat"].splitlines())
            for key, value in dict(anon=mem["anon"], file=mem["file"],
                                   charged=cg["memory.peak"],
                                   disk=index.get("allocated", 0)).items():
                peaks[key] = max(peaks.get(key, 0), int(value))
            while target is not None and index.get("height", -1) >= target:
                print("first sample at or above", target, "height", index["height"],
                      "elapsed_s", round(last["elapsed"], 1), "tx", index["transactions"],
                      "active_bytes", index["active_bytes"], "segments", len(index["segments"]))
                target = next(targets, None)
    if last:
        print("last sample UTC epoch", last["time"], "elapsed_s", round(last["elapsed"], 1))
        print("last sampled height", last["index"].get("height", "unavailable"))
        print("peak bytes", peaks)
        print("host", {k: last["host"][k] for k in ("available", "memory_stall", "io_stall")})
        print(last["cgroup"]["io.stat"])
        print(last["cgroup"]["memory.events"])
    print("Core height matched:", (run / "tip.json").exists())


if __name__ == "__main__":
    report(Path(sys.argv[1]))
