"""Verify phase 1 artifacts before starting the background workload."""
from collections import Counter
import ctypes
import json
import os
from pathlib import Path
import struct
import subprocess


def report(name, *args):
    text = subprocess.check_output(["python3", name+".py", *args], text=True)
    Path(name+".jsonl").write_text(text)
    return list(map(json.loads, text.splitlines()))


def wait_outputs():
    # The replay and recovery shells redirect stdout to regular files.
    # Subscribe before inspecting them so the last close cannot be missed.
    libc = ctypes.CDLL(None, use_errno=True)
    fd = libc.inotify_init1(os.O_CLOEXEC)
    assert fd >= 0
    try:
        waiting = {}
        for path, marker, count in [("paired.log", "identical:", 30),
                                    ("recovery.log", '{"stage":', 9)]:
            watch = libc.inotify_add_watch(fd, os.fsencode(path), 8)  # IN_CLOSE_WRITE
            assert watch >= 0
            if Path(path).read_text().count(marker) < count:
                waiting[watch] = path
        print("Waiting for output files:", list(waiting.values()), flush=True)
        while waiting:
            buf = os.read(fd, 4096)
            for watch, mask, _, _ in struct.iter_unpack("iIII", buf):
                if mask & 8:
                    waiting.pop(watch, None)
    finally:
        os.close(fd)


wait_outputs()
paired = report("paired_report")
assert len(paired) == 12
restarts = [json.loads(line) for line in Path("recovery.log").read_text().splitlines()
            if line.startswith("{")]
assert len(restarts) == 9
assert {(r["stage"], r["trial"]) for r in restarts if r["verified"] == 64} == {
    (stage, i) for stage in ("catchup", "term", "steady") for i in range(3)}
sizes = [10, 50, 200, 1000, 2000]
rows = report("phase_report", "hematite-sequential-1.jsonl",
              *(f"hematite-mixed-{n}.jsonl" for n in sizes))
assert Counter((r["n"], r["trial"]) for r in rows if "n" in r) == Counter(
    (n, t) for n in sizes for t in range(4))
assert all(r["count"] == 24*r["n"] for r in rows if "n" in r)
assert sum(r["count"] for r in rows if "outcome" in r) == 27000
assert all(r["group"] == "heavy" for r in rows if r.get("outcome", "ok") != "ok")
print("Replay, restarts and query trials verified", flush=True)
if len(Path("notify.jsonl").read_text().splitlines()) < 11:
    assert subprocess.check_output(["docker", "wait", os.getenv("BENCH_PREFIX", "hematite") + "-notify"], text=True).strip() == "0"
notifications = report("notify_report")
assert len(notifications) == 10 and all(r["clients"] == 1000 for r in notifications)
print("Ten blocks verified; starting 24-hour soak", flush=True)
subprocess.run(["python3", "run_phase.py", "soak"], check=True)
