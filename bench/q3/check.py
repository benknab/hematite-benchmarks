"""Audit archived samples against the public fixture and recompute CSV percentiles."""
from collections import Counter
import csv
import gzip
import hashlib
import json
from pathlib import Path
import sys

assert __debug__
root = Path(sys.argv[1])
raw = gzip.decompress((root/"wallet.json.gz").read_bytes())
assert hashlib.sha256(raw).hexdigest()=="2d9ddb060425c28ad613a5c52e0ae05b7bfa8f61bad5b31e854d28c82f8b991c"
fixture = json.loads(raw)
scripts = fixture["rows"]
assert len({s["key"] for s in scripts})==len(scripts)==10000
assert Counter(s["era"] for s in scripts)==dict.fromkeys([180000,350000,600000,980519],2500)
for s in scripts:
    lines = s["history"]
    assert lines[0]["tx_hash"]==s["funding"] and lines[0]["height"]==s["height"]
    text = "".join("{}:{}:".format(x["tx_hash"],x["height"]) for x in lines)
    assert hashlib.sha256(text.encode()).hexdigest()==s["status"]
    assert all(str(x["height"]) in fixture["anchors"] for x in lines)


def verify(row,values,prefix=""):
    v = sorted(values)
    n = len(v)
    expected = [(v[(n-1)//2]+v[n//2])/2,v[(95*n-1)//100],v[-1]]
    for k,value in zip(("p50_ms","p95_ms","max_ms"),expected):
        assert float(row[prefix+k])==round(value,3)


def csv_rows(name):
    with (root/name).open() as f:
        return list(csv.DictReader(f))


cases = {}
for row in csv_rows("wallets.csv"):
    label,size = row["run"],int(row["used"])
    *samples,footer = map(json.loads,(root/(label+".jsonl")).read_text().splitlines())
    group = [s for s in samples if s["size"]==size]
    assert len(group)==int(row["sessions"])
    for r in group:
        offset = r["worker"]*2500
        selected = (scripts[offset:]+scripts[:offset])[:size]
        history = [h for s in selected for h in s["history"]]
        assert r["entries"]==len(history)
        assert r["transactions"]==len({h["tx_hash"] for h in history})
        assert r["headers"]==len({h["height"] for h in history})
        assert r["types"]==Counter(s["kind"] for s in selected)
        assert r["watched"]==size+40+2*((size//2+5)//10)
        m = r["ms"]
        phases = sum(t for k,t in m.items() if k not in ("refresh","reconnect","usable"))
        assert abs(phases-m["usable"])<0.1
        assert abs((r["end"]-r["start"])*1000-sum(m[k] for k in ("usable","refresh","reconnect")))<1000
    for phase in ("usable","refresh","reconnect"):
        verify(row,[s["ms"][phase] for s in group],"" if phase=="usable" else phase+"_")
    cases[label,size] = group
for r in csv_rows("phases.csv"):
    verify(r,[s["ms"][r["phase"]] for s in cases[r["run"],int(r["used"])]])
events = list(map(json.loads,(root/"payments.jsonl").read_text().splitlines()))
for r in csv_rows("payments.csv"):
    verify(r,[max(x[r["measure"]] for x in e[r["event"]]) for e in events if e["clients"]==int(r["listeners"])])
print("Checked fixture, session counts, phases and percentiles:",sum(map(len,cases.values())),"restores")
