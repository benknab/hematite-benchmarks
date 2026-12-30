"""Export benchmark measurements from the lab. Exclude host configuration and process dumps."""
import gzip
import hashlib
import json
from pathlib import Path
import sys

out = Path(sys.argv[1])
out.mkdir()
phase = Path("phase1")
live = Path("live-20261229T230536Z")
stock = Path("run-20261229T091511Z")
fresh = Path("run-20261229T161740Z")


def save(name, raw):
    dest = out / name
    dest.parent.mkdir(exist_ok=True, parents=True)
    if len(raw) > 100000:
        dest = dest.with_name(dest.name+".gz")
        raw = gzip.compress(raw, mtime=0)
    dest.write_bytes(raw)


def export(path, *, partial=False):
    result = bytearray()
    with path.open("rb") as stream:
        for line in stream:
            if partial and not line.endswith(b"\n"):
                break
            row = json.loads(line)
            row.pop("host", None)
            if "status" in row:
                row["status"] = "\n".join(s for s in row["status"].splitlines()
                    if s.startswith(("Vm", "Rss", "Threads:")))
                row.pop("stat", None)
            if "server" in row:
                row["server"].pop("status", None)
                row["server"].pop("stat", None)
            if "notification" in row:
                row.pop("params", None)
            result.extend((json.dumps(row, separators=(",", ":"))+"\n").encode())
    save(str(path)+(".partial" if partial else ""), result)


for root in (stock, fresh, live):
    export(root/"samples.jsonl", partial=root == live)
for root in (fresh, live):
    export(root/"queries.jsonl")
for stage in ("proofs", "wallet", "classify", "subscriptions"):
    export(live/(stage+".jsonl"))
for path in [live/"corpus.json", fresh/"cases.json", phase/"canonical.json",
             phase/"current.json", phase/"peaks.json", phase/"paired.log",
             phase/"recovery.log", phase/"notify.jsonl", phase/"paired_report.jsonl",
             phase/"notify_report.jsonl", phase/"phase_report.jsonl"]:
    save(str(path), path.read_bytes())
for mode, sizes in [("sequential", [1]), ("mixed", [10, 50, 200, 1000, 2000]),
                    ("sharded", [200, 1000, 2000])]:
    for n in sizes:
        export(phase/f"hematite-{mode}-{n}.jsonl")
        export(phase/f"hematite-{mode}-{n}.stats")
for attempt in ("rejected-limit", "stale-tip"):
    export(phase/attempt/"hematite-sequential-1.jsonl")
soak = phase/"hematite-soak-100.jsonl"
with soak.open("rb") as stream:
    complete = any(b'"complete": "soak"' in line for line in stream)
export(soak, partial=not complete)
export(soak.with_suffix(".stats"), partial=not complete)
with (out/"SHA256SUMS").open("x") as sums:
    for path in sorted(out.rglob("*")):
        if path.is_file() and path.name != "SHA256SUMS":
            print(hashlib.sha256(path.read_bytes()).hexdigest(), " "+str(path.relative_to(out)), file=sums)
