"""Export timings, aggregates and verification records without scripts, addresses or txids."""
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path

assert __debug__
out = Path("export-reviewed")
out.mkdir()


def save(name, value):
    raw = json.dumps(value, separators=(",",":")).encode()+b"\n"
    if len(raw)>100000:
        raw = gzip.compress(raw,mtime=0)
        name += ".gz"
    (out/name).write_bytes(raw)


for name in ("hours","summary","rounds","headers","sync-merges","catalog-changes","groups"):
    save(name+".json",json.load(open(name+".json")))

block_rows = list(map(json.loads,open("blocks.jsonl")))
start, end = block_rows[0],block_rows[-1]
cases = block_rows[1:-1]
assert len(cases)==len({r["tx"] for r in cases})==len({r["height"] for r in cases})==1000
assert all(r["transaction"] and r["header"] and r["proof"] and r["digest"]==r["expected"] for r in cases)
save("blocks.json",[{k:r[k] for k in ("height","block","pos","digest","expected","header","transaction","proof")}
                    for r in cases])
scan = json.load(open("scan.json"))
checked = list(map(json.loads,open("checked.jsonl")))
assert len(checked)==400
save("checked.json",checked)
anchor = dict(height=scan["height"],block=scan["bestblock"])
snapshots = {}
for label in ("before","after"):
    data = list(map(json.loads,open(label+".jsonl")))
    snapshots[label] = dict(start=data[0]["start"],end=data[-1]["end"])
assert any(s["start"]==s["end"]==anchor for s in snapshots.values())
by_era = []
for lo,hi in zip(start["bounds"], start["bounds"][1:]):
    outputs = [c for c in checked if lo<=c["height"]<hi]
    blocks = [c for c in cases if lo<=c["height"]<hi]
    assert len(outputs)==100 and len(blocks)==250
    by_era.append(dict(first=lo,last=hi-1,blocks=len(blocks),scripts=len(outputs),
        outputs=sum(c["core_count"] for c in outputs),nonempty=sum(bool(c["core_count"]) for c in outputs),
        unspent=sum(c["source_unspent"] for c in outputs)))
report = dict(start=start,end=end,scan_anchor=anchor,scan_outputs=len(scan["unspents"]),
              snapshots=snapshots,eras=by_era,types=Counter(r["kind"] for r in checked),
              limited=Counter(m for r in checked for m in r["limits"]),
              checks={k:dict(Counter(str(r[k]) for r in checked)) for k in
                      ("set_ok","balance_ok","outpoint_ok","rest_ok","mempool")})
save("verification.json",report)
print(report)
with (out/"SHA256SUMS").open("x") as f:
    for path in sorted(out.iterdir()):
        if path.name!="SHA256SUMS":
            print(hashlib.sha256(path.read_bytes()).hexdigest(), " "+path.name,file=f)
